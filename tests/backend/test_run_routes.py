"""A workflow's runs: whose they are, what is passed on, and how much of a result is."""

from __future__ import annotations

import logging
import time

import jwt
import pytest
from fastapi.testclient import TestClient

from api.config import Settings
from api.main import create_app
from fake_store import FakeStore
from api.utils.airflow_api import AirflowAPIError, ResponseTooLarge

SECRET = "s" * 64
ALICE_ID = "11111111-1111-1111-1111-111111111111"
BOB_ID = "22222222-2222-2222-2222-222222222222"
ALICE_DAG = f"user_{ALICE_ID.replace('-', '_')}_my_workflow"
RUN = "manual__2026-10-19T09:26:26.554393+00:00"


def token_for(user_id: str, email: str) -> str:
    now = int(time.time())
    claims = {"sub": user_id, "aud": "authenticated", "role": "authenticated", "email": email, "exp": now + 3600}
    return jwt.encode(claims, SECRET, algorithm="HS256")


ALICE = token_for(ALICE_ID, "alice@example.com")
BOB = token_for(BOB_ID, "bob@example.com")


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def airflow_run(run_id=RUN, **extra) -> dict:
    """What Airflow sends for a run: the few fields the history shows among many it does not."""
    return {
        "dag_run_id": run_id, "dag_id": ALICE_DAG, "run_type": "manual", "state": "success",
        "logical_date": None, "run_after": "2026-10-19T09:26:26Z", "start_date": "2026-10-19T09:26:27Z",
        "end_date": "2026-10-19T09:26:33Z", "duration": 6.6,
        "conf": {"note": "INTERNAL-CONF"}, "triggering_user_name": "INTERNAL-ADMIN", "bundle_version": "x",
        **extra,
    }


def airflow_task(task_id, **extra) -> dict:
    return {
        "task_id": task_id, "dag_id": ALICE_DAG, "state": "success", "start_date": "2026-10-19T09:26:28Z",
        "end_date": "2026-10-19T09:26:30Z", "duration": 2.0, "try_number": 1,
        "hostname": "INTERNAL-HOST", "unixname": "airflow", "pool": "default_pool", **extra,
    }


class FakeAirflow:
    def __init__(self):
        self.runs: dict[str, list[dict]] = {ALICE_DAG: [airflow_run()]}
        self.tasks: list[dict] = [airflow_task("write"), airflow_task("read")]
        self.results: dict[str, object] = {"read": {"data": [{"person_id": "1001", "diagnosis": "SECRET-VALUE"}]}}
        self.calls: list[tuple] = []
        self.fail_for: set[str] = set()
        self.too_large = False
        self.broken = False

    async def get_dag_runs(self, dag_id, *, limit=10, offset=0):
        self.calls.append(("runs", dag_id, limit, offset))
        if self.broken or dag_id in self.fail_for:
            raise AirflowAPIError("Airflow request failed", status_code=502)
        if dag_id not in self.runs:
            raise AirflowAPIError("Airflow request failed", status_code=404)
        runs = self.runs[dag_id]
        return runs[offset : offset + limit], len(runs)

    async def get_dag_run(self, dag_id, run_id):
        self.calls.append(("run", dag_id, run_id))
        for run in self.runs.get(dag_id, []):
            if run["dag_run_id"] == run_id:
                return run
        raise AirflowAPIError("Airflow request failed", status_code=404)

    async def get_task_instances(self, dag_id, run_id):
        self.calls.append(("tasks", dag_id, run_id))
        return list(self.tasks)

    async def get_task_return_value(self, dag_id, run_id, task_id, *, max_bytes):
        self.calls.append(("result", dag_id, run_id, task_id, max_bytes))
        if self.broken:
            raise AirflowAPIError("Airflow request failed", status_code=502)
        if self.too_large:
            raise ResponseTooLarge()
        if run_id not in [r["dag_run_id"] for r in self.runs.get(dag_id, [])]:
            raise AirflowAPIError("Airflow request failed", status_code=404)
        if task_id in self.results:
            return True, self.results[task_id]
        return False, None

    async def aclose(self):
        pass


@pytest.fixture
def airflow(monkeypatch):
    fake = FakeAirflow()
    monkeypatch.setattr("api.main.build_client", lambda settings: fake)
    return fake


@pytest.fixture
def store(monkeypatch):
    fake = FakeStore()
    fake.seed(ALICE_ID, "My Workflow", "my_workflow", {"tasks": [{"id": "read"}, {"id": "write"}]})
    monkeypatch.setattr("api.main.WorkflowStore", lambda base, key: fake)
    return fake


@pytest.fixture
def client(airflow, store, tmp_path):
    settings = Settings(
        airflow_api_url="http://airflow:8080", airflow_username="u", airflow_password="p",
        supabase_url="http://supabase-envoy:8000", supabase_anon_key="anon", jwt_secret=SECRET,
        frontend_url="https://coetl.example", dag_output_dir=str(tmp_path / "dags"),
    )
    with TestClient(create_app(settings)) as test_client:
        yield test_client


def get(client, path, token=ALICE, **kwargs):
    return client.get(path, headers=bearer(token), **kwargs)


# --- who may ask ---------------------------------------------------------------------------

ROUTES = [
    "/api/workflows/my_workflow/runs",
    f"/api/workflows/my_workflow/runs/{RUN}",
    f"/api/workflows/my_workflow/runs/{RUN}/tasks/read/output",
    "/api/runs/latest?slugs=my_workflow",
]


@pytest.mark.parametrize("path", ROUTES)
def test_every_route_needs_a_signed_in_user(client, airflow, path):
    assert client.get(path).status_code == 401
    assert airflow.calls == []


@pytest.mark.parametrize("path", ROUTES[:3])
def test_another_users_workflow_has_no_runs_to_see(client, airflow, path):
    response = get(client, path, token=BOB)
    assert response.status_code == 404
    assert response.json() == get(client, "/api/workflows/nothing_here/runs", token=BOB).json()
    assert airflow.calls == []


def test_the_dag_that_is_asked_about_is_named_from_the_callers_own_id(client, airflow):
    get(client, "/api/workflows/my_workflow/runs")
    get(client, f"/api/workflows/my_workflow/runs/{RUN}")
    get(client, f"/api/workflows/my_workflow/runs/{RUN}/tasks/read/output")
    assert {call[1] for call in airflow.calls} == {ALICE_DAG}


def test_the_latest_runs_are_asked_for_under_the_callers_id_so_another_users_name_finds_nothing(client, airflow):
    body = get(client, "/api/runs/latest?slugs=my_workflow", token=BOB).json()
    assert body == {}
    assert airflow.calls == [("runs", f"user_{BOB_ID.replace('-', '_')}_my_workflow", 1, 0)]


# --- the list ------------------------------------------------------------------------------


def test_the_list_passes_on_the_fields_the_history_shows_and_no_others(client):
    body = get(client, "/api/workflows/my_workflow/runs").json()
    assert body["total"] == 1
    [run] = body["runs"]
    assert set(run) == {"dag_run_id", "run_type", "state", "logical_date", "run_after", "start_date", "end_date", "duration"}
    assert "INTERNAL" not in str(body)


def test_a_page_is_asked_for_by_size_and_offset(client, airflow):
    get(client, "/api/workflows/my_workflow/runs?limit=5&offset=10")
    assert airflow.calls[-1] == ("runs", ALICE_DAG, 5, 10)


@pytest.mark.parametrize("query", ["limit=0", "limit=101", "limit=x", "offset=-1"])
def test_a_page_outside_the_limits_is_refused(client, airflow, query):
    assert get(client, f"/api/workflows/my_workflow/runs?{query}").status_code == 422
    assert airflow.calls == []


def test_a_workflow_airflow_has_not_read_yet_has_no_runs(client, airflow):
    del airflow.runs[ALICE_DAG]
    assert get(client, "/api/workflows/my_workflow/runs").json() == {"runs": [], "total": 0}


def test_an_airflow_failure_is_an_error_and_says_nothing_about_airflow(client, airflow):
    airflow.broken = True
    response = get(client, "/api/workflows/my_workflow/runs")
    assert response.status_code == 502 and response.json() == {"detail": "Airflow request failed"}


def test_an_unavailable_store_is_a_bad_gateway(client, store):
    store.unavailable = True
    assert get(client, "/api/workflows/my_workflow/runs").status_code == 502


# --- one run -------------------------------------------------------------------------------


def test_a_run_comes_with_its_tasks_in_the_order_the_workflow_lists_them(client):
    body = get(client, f"/api/workflows/my_workflow/runs/{RUN}").json()
    assert body["run"]["dag_run_id"] == RUN
    assert [t["task_id"] for t in body["tasks"]] == ["read", "write"]


def test_a_tasks_record_loses_what_a_person_has_no_use_for(client):
    body = get(client, f"/api/workflows/my_workflow/runs/{RUN}").json()
    assert set(body["tasks"][0]) == {"task_id", "state", "start_date", "end_date", "duration", "try_number"}
    assert "INTERNAL" not in str(body)


def test_a_task_the_workflow_does_not_list_goes_last(client, airflow):
    airflow.tasks = [airflow_task("extra"), airflow_task("write"), airflow_task("read")]
    body = get(client, f"/api/workflows/my_workflow/runs/{RUN}").json()
    assert [t["task_id"] for t in body["tasks"]] == ["read", "write", "extra"]


def test_a_run_that_does_not_exist_is_not_found(client):
    response = get(client, "/api/workflows/my_workflow/runs/manual__2000-01-01T00:00:00+00:00")
    assert response.status_code == 404 and response.json() == {"detail": "Run not found"}


@pytest.mark.parametrize("run_id", ["a b", "x;y", "x%2F..%2Fimport", "x" * 251])
def test_a_run_id_that_is_not_one_is_refused_before_airflow_hears_of_it(client, airflow, run_id):
    assert get(client, f"/api/workflows/my_workflow/runs/{run_id}").status_code in (404, 422)
    assert airflow.calls == []


# --- a task's result -----------------------------------------------------------------------

OUTPUT = f"/api/workflows/my_workflow/runs/{RUN}/tasks"


def test_a_result_is_shown_as_a_table(client):
    body = get(client, f"{OUTPUT}/read/output").json()
    assert body["has_output"] is True
    [data] = body["preview"]["entries"].values()
    assert data["kind"] == "table" and data["columns"] == ["person_id", "diagnosis"] and data["total_rows"] == 1


def test_a_task_that_returned_nothing_says_so(client):
    assert get(client, f"{OUTPUT}/write/output").json() == {"task_id": "write", "has_output": False, "preview": None}


def test_a_result_is_read_no_further_than_the_limit(client, airflow):
    from api.routes.runs import MAX_RESULT_BYTES

    get(client, f"{OUTPUT}/read/output")
    assert airflow.calls[-1][-1] == MAX_RESULT_BYTES


def test_a_result_that_is_too_large_is_not_an_error(client, airflow):
    airflow.too_large = True
    body = get(client, f"{OUTPUT}/read/output").json()
    assert body == {"task_id": "read", "has_output": True, "preview": {"kind": "too_large"}}


def test_a_large_result_is_cut_however_large_it_is(client, airflow):
    airflow.results["read"] = {"data": [{"person_id": i, "note": "n" * 1000} for i in range(20_000)]}
    response = get(client, f"{OUTPUT}/read/output")
    assert response.status_code == 200 and len(response.content) < 100_000
    assert response.json()["preview"]["entries"]["data"]["total_rows"] == 20_000


def test_the_values_in_a_result_are_never_logged(client, caplog):
    with caplog.at_level(logging.DEBUG):
        assert "SECRET-VALUE" in get(client, f"{OUTPUT}/read/output").text
    assert "SECRET-VALUE" not in caplog.text


def test_a_result_of_a_run_that_does_not_exist_is_not_found(client):
    response = get(client, "/api/workflows/my_workflow/runs/manual__2000-01-01T00:00:00+00:00/tasks/read/output")
    assert response.status_code == 404


@pytest.mark.parametrize("task_id", ["a-b", "a b", "x.y", "a" * 101])
def test_a_task_id_that_is_not_one_is_refused(client, airflow, task_id):
    assert get(client, f"{OUTPUT}/{task_id}/output").status_code in (404, 422)
    assert airflow.calls == []


def test_an_airflow_failure_reading_a_result_is_an_error(client, airflow):
    airflow.broken = True
    assert get(client, f"{OUTPUT}/read/output").status_code == 502


# --- the latest run of several workflows ---------------------------------------------------


def test_the_latest_run_of_each_workflow_that_has_one(client, airflow):
    airflow.runs[f"user_{ALICE_ID.replace('-', '_')}_other"] = []
    body = get(client, "/api/runs/latest?slugs=my_workflow,other,never_run").json()
    assert list(body) == ["my_workflow"] and body["my_workflow"]["state"] == "success"
    assert "INTERNAL" not in str(body)


def test_one_workflow_that_cannot_be_read_does_not_fail_the_others(client, airflow, caplog):
    airflow.runs[f"user_{ALICE_ID.replace('-', '_')}_broken"] = []
    airflow.fail_for.add(f"user_{ALICE_ID.replace('-', '_')}_broken")
    with caplog.at_level(logging.WARNING):
        body = get(client, "/api/runs/latest?slugs=my_workflow,broken").json()
    assert list(body) == ["my_workflow"] and "broken" in caplog.text


def test_a_name_asked_for_twice_is_asked_of_airflow_once(client, airflow):
    get(client, "/api/runs/latest?slugs=my_workflow,my_workflow")
    assert [c for c in airflow.calls if c[0] == "runs"] == [("runs", ALICE_DAG, 1, 0)]


@pytest.mark.parametrize("slugs", ["", ",", "Not A Slug", "a-b", "a," + ",".join(f"w{i}" for i in range(25)), "../x"])
def test_names_that_are_not_workflow_names_are_refused(client, airflow, slugs):
    assert get(client, "/api/runs/latest", params={"slugs": slugs}).status_code == 422
    assert airflow.calls == []


# --- a workflow shared with the caller -------------------------------------------------------------

OTHERS = {"editor": "bob", "executor": "dan", "analyst": "cara", "viewer": "vic"}
TOKEN = {name: token_for(f"{i}-0000-0000-0000-000000000000", f"{name}@example.com")
         for i, name in zip(("33333333", "44444444", "55555555", "66666666"), ("bob", "dan", "cara", "vic"))}
AS = f"?owner={ALICE_ID}"


@pytest.fixture
def shared(store):
    row = store.rows[0]
    for role, name in OTHERS.items():
        store.share(row, f"{name}@example.com", role)
    return row


LOGS = {"editor": 200, "executor": 200, "analyst": 403, "viewer": 403}


@pytest.mark.parametrize("role", LOGS)
def test_the_runs_and_their_tasks_are_shown_only_to_the_roles_that_may_access_the_logs(client, airflow, shared, role):
    token = TOKEN[OTHERS[role]]
    runs = get(client, f"/api/workflows/my_workflow/runs{AS}", token=token)
    detail = get(client, f"/api/workflows/my_workflow/runs/{RUN}{AS}", token=token)
    assert runs.status_code == detail.status_code == LOGS[role]
    if LOGS[role] == 200:
        assert runs.json()["total"] == 1 and [t["task_id"] for t in detail.json()["tasks"]] == ["read", "write"]
        assert {call[1] for call in airflow.calls} == {ALICE_DAG}, "the owner's DAG, whoever asks"
    else:
        assert airflow.calls == [], "and Airflow is not asked"


RESULTS = {"editor": 200, "executor": 200, "analyst": 403, "viewer": 403}


@pytest.mark.parametrize("role", RESULTS)
def test_what_a_task_returned_is_shown_only_to_the_roles_that_may_see_it(client, airflow, shared, role):
    response = get(client, f"{OUTPUT}/read/output{AS}", token=TOKEN[OTHERS[role]])
    assert response.status_code == RESULTS[role]
    assert ("SECRET-VALUE" in response.text) is (RESULTS[role] == 200)
    if RESULTS[role] != 200:
        assert not [c for c in airflow.calls if c[0] == "result"], "and it is not even fetched"


def test_the_owner_sees_the_results_of_their_own_workflow(client):
    assert get(client, f"{OUTPUT}/read/output").status_code == 200


def test_someone_it_is_not_shared_with_sees_no_runs_whatever_owner_they_name(client, airflow, shared):
    outsider = token_for("77777777-0000-0000-0000-000000000000", "out@example.com")
    for path in (f"/api/workflows/my_workflow/runs{AS}", f"/api/workflows/my_workflow/runs/{RUN}{AS}", f"{OUTPUT}/read/output{AS}"):
        assert get(client, path, token=outsider).status_code == 404
    assert airflow.calls == []


def test_the_latest_run_of_a_shared_workflow_is_not_looked_up_for_a_role_without_logs(client, airflow, shared):
    key = f"{ALICE_ID}~my_workflow"
    for name in ("cara", "vic"):
        assert get(client, "/api/runs/latest", token=TOKEN[name], params={"shared": key}).json() == {}
    assert airflow.calls == []


def test_the_latest_run_of_a_shared_workflow_is_found_only_when_it_is_shared_with_the_caller(client, airflow, shared):
    key = f"{ALICE_ID}~my_workflow"
    bob = TOKEN["bob"]
    assert list(get(client, "/api/runs/latest", token=bob, params={"shared": key}).json()) == [key]

    outsider = token_for("77777777-0000-0000-0000-000000000000", "out@example.com")
    airflow.calls.clear()
    assert get(client, "/api/runs/latest", token=outsider, params={"shared": key}).json() == {}
    assert airflow.calls == [], "an owner and a name guessed are not enough to reach a run"


def test_a_shared_name_that_is_not_an_owner_and_a_name_is_refused(client, airflow, shared):
    bob = TOKEN["bob"]
    for bad in ("my_workflow", f"{ALICE_ID}~", "x~my_workflow", f"{ALICE_ID}~Not A Slug", f"{ALICE_ID}~../x"):
        assert get(client, "/api/runs/latest", token=bob, params={"shared": bad}).status_code == 422
    assert airflow.calls == []


def test_own_and_shared_workflows_can_be_asked_for_together(client, airflow, shared, store):
    store.seed(TOKEN_ID := "33333333-0000-0000-0000-000000000000", "Bobs", "bobs", {"tasks": []})
    airflow.runs[f"user_{TOKEN_ID.replace('-', '_')}_bobs"] = [airflow_run()]
    body = get(client, "/api/runs/latest", token=TOKEN["bob"], params={"slugs": "bobs", "shared": f"{ALICE_ID}~my_workflow"}).json()
    assert set(body) == {"bobs", f"{ALICE_ID}~my_workflow"}
