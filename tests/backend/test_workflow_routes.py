"""Submitting a workflow and uploading an input file, end to end against stand-ins.

What is asserted is whose namespace a workflow lands in, what is refused before anything is
written, and which credential goes to storage - the user's own, for the user's own folder.
"""

from __future__ import annotations

import ast
import logging
import time
from pathlib import Path

import httpx
import jwt
import pytest
from fastapi.testclient import TestClient

from api.config import Settings
from api.main import create_app
from api.services.storage import UploadStorage
from api.services.workflows import StoreError, WorkflowExists, WorkflowNotFound

SECRET = "s" * 64
ALICE_ID = "11111111-1111-1111-1111-111111111111"
BOB_ID = "22222222-2222-2222-2222-222222222222"


def token_for(user_id: str, email: str) -> str:
    now = int(time.time())
    return jwt.encode(
        {"sub": user_id, "aud": "authenticated", "role": "authenticated", "email": email, "exp": now + 3600},
        SECRET,
        algorithm="HS256",
    )


ALICE = token_for(ALICE_ID, "alice@example.com")
BOB = token_for(BOB_ID, "bob@example.com")


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def payload(**overrides) -> dict:
    task = {
        "id": "read_input",
        "content": "CSV",
        "type": "Extraction",
        "subtype": "",
        "config": [{"name": "filename", "value": "input.csv", "type": "file"}],
        "dependencies": [],
    }
    values = {"dag_id": "My Workflow", "tasks": [task]}
    values.update(overrides)
    return values


class FakeStorage:
    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.response = httpx.Response(200, json={"Key": "k"})

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.response


@pytest.fixture
def storage():
    return FakeStorage()


class FakeAirflow:
    """Stands in for the Airflow client: remembers the connections it was asked to store."""

    def __init__(self):
        self.connections: list[dict] = []
        self.refuse = False
        self.parsed: list[tuple] = []
        self.triggered: list[str] = []
        self.run_state = "success"
        self.unloadable = False
        self.paused = False
        self.pauses: list[tuple[str, bool]] = []
        self.dag_missing = False
        self.unreadable = False

    async def upsert_connection(self, connection_id, **details):
        if self.refuse:
            from api.utils.airflow_api import AirflowAPIError

            raise AirflowAPIError("Could not store the database connection", status_code=502)
        self.connections.append({"connection_id": connection_id, **details})

    async def wait_for_dag_parse(self, dag_id, since, **kwargs):
        from api.utils.airflow_api import AirflowAPIError

        if self.unloadable:
            raise AirflowAPIError("The workflow could not be loaded", status_code=502)
        self.parsed.append((dag_id, since, kwargs.get("file")))
        return {"dag_id": dag_id, "is_paused": self.paused}

    async def get_dag(self, dag_id):
        from api.utils.airflow_api import AirflowAPIError

        if self.unreadable:
            raise AirflowAPIError("Airflow is unavailable", status_code=503)
        if self.dag_missing:
            raise AirflowAPIError("Airflow request failed", status_code=404)
        return {"dag_id": dag_id, "is_paused": self.paused}

    async def set_paused(self, dag_id, paused):
        from api.utils.airflow_api import AirflowAPIError

        if self.dag_missing:
            raise AirflowAPIError("Airflow request failed", status_code=404)
        self.pauses.append((dag_id, paused))
        self.paused = paused

    async def trigger_dag_run(self, dag_id, **kwargs):
        self.triggered.append(dag_id)
        return {"dag_run_id": "manual__1", "state": "queued"}

    async def wait_for_dag_run(self, dag_id, dag_run_id, **kwargs):
        return self.run_state

    async def aclose(self):
        pass


class FakeStore:
    """An in-memory workflow store that, like the database, shows a user only their own rows."""

    def __init__(self):
        self.rows: list[dict] = []
        self.next_id = 1
        self.unavailable = False
        self.recording_fails = False
        self.calls: list[tuple] = []

    def _check(self):
        if self.unavailable:
            raise StoreError("Could not reach the store")

    def _find(self, user, slug):
        return next((r for r in self.rows if r["user_id"] == user.id and r["slug"] == slug), None)

    async def list(self, user):
        self._check()
        self.calls.append(("list", user.id))
        rows = [r for r in self.rows if r["user_id"] == user.id]
        return [{k: v for k, v in r.items() if k not in ("definition", "user_id")} for r in rows]

    async def get(self, user, slug):
        self._check()
        row = self._find(user, slug)
        if row is None:
            raise WorkflowNotFound(slug)
        return {k: v for k, v in row.items() if k != "user_id"}

    async def create(self, user, name, slug, definition):
        self._check()
        if self._find(user, slug):
            raise WorkflowExists(slug)
        row = {
            "id": self.next_id, "user_id": user.id, "name": name, "slug": slug, "definition": definition,
            "status": "draft", "created_at": "2026-10-16T10:00:00+00:00", "last_edit": "2026-10-16T10:00:00+00:00", "last_run": None,
        }
        self.next_id += 1
        self.rows.append(row)
        return dict(row)

    async def update(self, user, slug, definition):
        self._check()
        row = self._find(user, slug)
        if row is None:
            raise WorkflowNotFound(slug)
        row["definition"] = definition
        return dict(row)

    async def record_run(self, user, slug, status, ran_at=None):
        if self.recording_fails:
            raise StoreError("Could not record a run")
        row = self._find(user, slug)
        if row is None:
            raise WorkflowNotFound(slug)
        row["status"] = status
        if ran_at is not None:
            row["last_run"] = ran_at.isoformat()

    async def delete(self, user, slug):
        self._check()
        row = self._find(user, slug)
        if row is None:
            raise WorkflowNotFound(slug)
        self.rows.remove(row)

    async def aclose(self):
        pass


@pytest.fixture
def store_fake(monkeypatch):
    fake = FakeStore()
    monkeypatch.setattr("api.main.WorkflowStore", lambda base, key: fake)
    return fake


@pytest.fixture
def airflow(monkeypatch):
    fake = FakeAirflow()
    monkeypatch.setattr("api.main.build_client", lambda settings: fake)
    return fake


@pytest.fixture
def make_client(tmp_path: Path, storage, airflow, store_fake, monkeypatch):
    monkeypatch.setattr(
        "api.main.UploadStorage",
        lambda base, key: UploadStorage(base, key, transport=httpx.MockTransport(storage)),
    )

    def build(**overrides) -> TestClient:
        values = {
            "airflow_api_url": "http://airflow:8080",
            "airflow_username": "u",
            "airflow_password": "p",
            "supabase_url": "http://supabase-envoy:8000",
            "supabase_anon_key": "anon",
            "jwt_secret": SECRET,
            "frontend_url": "https://coetl.example",
            "dag_output_dir": str(tmp_path / "dags"),
        }
        values.update(overrides)
        return TestClient(create_app(Settings(**values)))

    return build


@pytest.fixture
def client(make_client):
    with make_client() as test_client:
        yield test_client


def dag_files(tmp_path: Path) -> list[Path]:
    return sorted((tmp_path / "dags").rglob("*.py"))


# --- submitting a workflow -------------------------------------------------------------------


def test_submitting_needs_a_signed_in_user(client, tmp_path):
    response = client.post("/api/workflows/new", json=payload())
    assert response.status_code == 401
    assert dag_files(tmp_path) == []


def test_a_workflow_is_compiled_into_the_callers_namespace(client, tmp_path):
    response = client.post("/api/workflows/new", json=payload(), headers=bearer(ALICE))

    assert response.status_code == 200
    body = response.json()
    assert body["dag_id"] == f"user_{ALICE_ID.replace('-', '_')}_my_workflow"
    [written] = dag_files(tmp_path)
    assert f"user_{ALICE_ID.replace('-', '_')}" in str(written)
    source = written.read_text()
    assert "from components.extraction.csv import csv" in source
    assert f"USER_ID = '{ALICE_ID}'" in source
    assert "user_id=USER_ID" in source
    compile(source, "<generated>", "exec")


def test_the_same_name_from_two_users_stays_apart(client, tmp_path):
    client.post("/api/workflows/new", json=payload(), headers=bearer(ALICE))
    client.post("/api/workflows/new", json=payload(), headers=bearer(BOB))

    files = dag_files(tmp_path)
    assert len(files) == 2
    owners = {ALICE_ID: [], BOB_ID: []}
    for path in files:
        text = path.read_text()
        for user_id in owners:
            if f"USER_ID = '{user_id}'" in text:
                owners[user_id].append(path)
    assert len(owners[ALICE_ID]) == 1 and len(owners[BOB_ID]) == 1
    assert owners[ALICE_ID] != owners[BOB_ID]


def test_the_same_name_from_the_same_user_is_a_conflict_and_changes_nothing(client, tmp_path, store_fake):
    assert client.post("/api/workflows/new", json=payload(), headers=bearer(ALICE)).status_code == 200
    before = dag_files(tmp_path)[0].read_text()

    response = client.post("/api/workflows/new", json=payload(), headers=bearer(ALICE))

    assert response.status_code == 409
    assert len(dag_files(tmp_path)) == 1 and dag_files(tmp_path)[0].read_text() == before
    assert len(store_fake.rows) == 1


def test_two_names_that_build_the_same_dag_id_are_the_same_workflow(client):
    """Case, spaces and dashes all become the same DAG id, so they are one name."""
    assert client.post("/api/workflows/new", json=payload(dag_id="My Workflow"), headers=bearer(ALICE)).status_code == 200
    assert client.post("/api/workflows/new", json=payload(dag_id="MY-WORKFLOW"), headers=bearer(ALICE)).status_code == 409
    assert client.post("/api/workflows/new", json=payload(dag_id="my workflow"), headers=bearer(ALICE)).status_code == 409


def test_a_user_id_in_the_body_is_not_what_the_workflow_belongs_to(client, tmp_path):
    body = payload()
    body["user_id"] = BOB_ID
    response = client.post("/api/workflows/new", json=body, headers=bearer(ALICE))

    assert response.status_code == 200
    [written] = dag_files(tmp_path)
    assert f"USER_ID = '{ALICE_ID}'" in written.read_text()
    assert BOB_ID not in written.read_text()


@pytest.mark.parametrize(
    "task_type, content",
    [("Utils", "resolve_file"), ("Loading", "_load_to_database"), ("Extraction", "xml"), ("Extraction", "../csv")],
)
def test_a_component_the_editor_does_not_offer_is_refused_and_nothing_is_written(client, tmp_path, task_type, content):
    body = payload()
    body["tasks"][0].update(type=task_type, content=content)

    response = client.post("/api/workflows/new", json=body, headers=bearer(ALICE))

    assert response.status_code == 422
    assert dag_files(tmp_path) == []
    assert not (tmp_path / "dags").exists() or not list((tmp_path / "dags").rglob("*"))


@pytest.mark.parametrize(
    "task_type, subtype, content",
    [
        ("Extraction", "", "JSON"),
        ("Extraction", "", "Database Query"),
        ("Extraction", "", "REST API"),
        ("Extraction", "", "Web Scraping"),
        ("Transformation", "", "Data Cleaning"),
        ("Transformation", "", "Data Join"),
        ("Loading", "", "Batch Load"),
        ("Loading", "", "Incremental Load"),
        ("Loading", "", "File Export"),
    ],
)
def test_a_component_that_exists_but_is_not_offered_cannot_be_submitted(client, tmp_path, task_type, subtype, content):
    """These modules are still in the tree; a request cannot reach them."""
    body = payload()
    body["tasks"][0].update(type=task_type, subtype=subtype, content=content)

    response = client.post("/api/workflows/new", json=body, headers=bearer(ALICE))

    assert response.status_code == 422
    assert dag_files(tmp_path) == []


@pytest.mark.parametrize(
    "task",
    [
        {"id": "keys", "content": "To key value", "type": "Transformation", "subtype": "Cohorts"},
        {"id": "harmonized", "content": "Harmonize", "type": "Transformation", "subtype": "Cohorts"},
        {"id": "omop", "content": "Migrate", "type": "Transformation", "subtype": "Cohorts"},
        {"id": "conn", "content": "Create connection", "type": "Loading", "subtype": "Postgres"},
        {"id": "table", "content": "Create table", "type": "Loading", "subtype": "Postgres"},
        {"id": "write", "content": "Write to DB", "type": "Loading", "subtype": "Postgres"},
    ],
)
def test_every_component_that_is_offered_can_be_submitted(client, tmp_path, task):
    body = payload()
    # A connection is named; every other component compiles with no parameters filled in.
    config = [{"name": "conn id", "value": "omop"}] if task["content"] == "Create connection" else []
    body["tasks"] = [{**task, "config": config, "dependencies": []}]

    response = client.post("/api/workflows/new", json=body, headers=bearer(ALICE))

    assert response.status_code == 200
    [written] = dag_files(tmp_path)
    compile(written.read_text(), "<generated>", "exec")


@pytest.mark.parametrize("name", ["x; import os", "../escape", "a/b", "name'\n__import__('os')", ""])
def test_a_workflow_name_that_is_not_a_name_is_refused_and_nothing_is_written(client, tmp_path, name):
    response = client.post("/api/workflows/new", json=payload(dag_id=name), headers=bearer(ALICE))
    assert response.status_code == 422
    assert dag_files(tmp_path) == []


def test_a_value_that_looks_like_code_stays_a_string(client, tmp_path):
    attack = "'); import os; os.system('id') #"
    body = payload()
    body["tasks"][0]["config"][0]["value"] = attack

    assert client.post("/api/workflows/new", json=body, headers=bearer(ALICE)).status_code == 200

    tree = ast.parse(dag_files(tmp_path)[0].read_text())
    imported = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    assert "os" not in imported
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "system"]
    assert calls == []


def test_a_bad_schedule_is_refused(client, tmp_path):
    response = client.post(
        "/api/workflows/new", json=payload(schedule="__import__('os')"), headers=bearer(ALICE)
    )
    assert response.status_code == 422
    assert dag_files(tmp_path) == []


def test_an_unwritable_dag_folder_is_a_generic_500(make_client, tmp_path, caplog):
    blocker = tmp_path / "not-a-directory"
    blocker.write_text("x")
    with make_client(dag_output_dir=str(blocker)) as test_client:
        with caplog.at_level(logging.DEBUG):
            response = test_client.post("/api/workflows/new", json=payload(), headers=bearer(ALICE))

    assert response.status_code == 500
    assert response.json() == {"detail": "Could not save the workflow"}
    assert str(blocker) not in response.text


# --- uploading a file ------------------------------------------------------------------------


def upload(client, name="data.csv", content=b"a,b\n1,2\n", token=ALICE, content_type="text/csv"):
    headers = bearer(token) if token else {}
    return client.post("/api/workflows/file_input", files={"file": (name, content, content_type)}, headers=headers)


def test_uploading_needs_a_signed_in_user(client, storage):
    assert upload(client, token=None).status_code == 401
    assert storage.requests == []


def test_a_file_lands_in_the_callers_own_folder_with_the_callers_own_token(client, storage):
    response = upload(client)

    assert response.status_code == 200
    assert response.json() == {"status": "saved", "filename": "data.csv", "size": 8}
    request = storage.requests[0]
    assert request.url.path == f"/storage/v1/object/user-uploads/uploads/{ALICE_ID}/data.csv"
    assert request.headers["authorization"] == f"Bearer {ALICE}"


def test_an_unauthenticated_body_is_never_parsed(client, storage):
    """Whatever it contains - even something that is not multipart at all - the answer is a 401."""
    for body, content_type in ((b"not a multipart body", "multipart/form-data; boundary=x"), (b"{}", "application/json")):
        response = client.post("/api/workflows/file_input", content=body, headers={"Content-Type": content_type})
        assert response.status_code == 401
    assert storage.requests == []


@pytest.mark.parametrize(
    "files, data",
    [
        ({"other": ("data.csv", b"x", "text/csv")}, None),
        ({"file": ("a.csv", b"x", "text/csv"), "file2": ("b.csv", b"y", "text/csv")}, None),
        (None, {"file": "just text, not an upload"}),
    ],
)
def test_a_body_that_is_not_one_upload_is_refused(client, storage, files, data):
    response = client.post("/api/workflows/file_input", files=files, data=data, headers=bearer(ALICE))
    assert response.status_code == 400
    assert storage.requests == []


def test_the_folder_comes_from_the_token_not_from_anything_the_sender_wrote(client, storage):
    upload(client, name="data.csv", token=BOB)
    assert f"/uploads/{BOB_ID}/data.csv" in storage.requests[0].url.path
    assert ALICE_ID not in storage.requests[0].url.path


def test_the_stored_type_follows_the_extension_not_what_the_sender_claimed(client, storage):
    upload(client, name="data.csv", content_type="application/x-msdownload")
    assert b"Content-Type: text/csv" in storage.requests[0].content
    assert b"x-msdownload" not in storage.requests[0].content


@pytest.mark.parametrize(
    "name", ["../data.csv", "dir/data.csv", "data.exe", "noextension", ".hidden.csv", "data..csv", "page.html"]
)
def test_a_name_or_type_that_is_not_acceptable_is_refused_before_storage_is_touched(client, storage, name):
    assert upload(client, name=name).status_code == 400
    assert storage.requests == []


def test_an_empty_file_is_refused(client, storage):
    response = upload(client, content=b"")
    assert response.status_code == 400 and response.json() == {"detail": "File is empty"}
    assert storage.requests == []


def test_an_oversized_file_is_refused_before_the_route_reads_it(make_client, storage, monkeypatch):
    monkeypatch.setattr("api.main.MAX_UPLOAD_REQUEST_BYTES", 2000)
    monkeypatch.setattr("api.routes.workflows.MAX_UPLOAD_BYTES", 1000)
    with make_client() as test_client:
        response = upload(test_client, content=b"x" * 5000)
    assert response.status_code == 413
    assert storage.requests == []


def test_a_file_just_over_the_route_limit_is_refused_even_if_the_request_limit_let_it_by(make_client, storage, monkeypatch):
    monkeypatch.setattr("api.routes.workflows.MAX_UPLOAD_BYTES", 100)
    with make_client() as test_client:
        response = upload(test_client, content=b"x" * 101)
    assert response.status_code == 413
    assert storage.requests == []


def test_a_storage_refusal_is_a_generic_502(client, storage):
    storage.response = httpx.Response(400, json={"statusCode": "403", "message": "row-level security detail"})
    response = upload(client)
    assert response.status_code == 502
    assert response.json() == {"detail": "Could not store the file"}
    assert "row-level" not in response.text


def test_the_token_is_not_logged(client, storage, caplog):
    with caplog.at_level(logging.DEBUG):
        upload(client)
    assert ALICE not in caplog.text


# --- database connections --------------------------------------------------------------------

PASSWORD = "s3cret-value"


def connection_task(**overrides):
    values = {
        "conn id": "omop",
        "conn type": "postgres",
        "host": "10.20.30.40",
        "schema": "clinical_cdm",
        "login": "loader",
        "password": PASSWORD,
        "port": "5432",
    }
    values.update(overrides)
    return {
        "id": "connect",
        "content": "Create connection",
        "type": "Loading",
        "subtype": "Postgres",
        "config": [{"name": name, "value": value, "type": "string"} for name, value in values.items()],
        "dependencies": [],
    }


def with_connection(**overrides):
    body = payload()
    body["tasks"].append(connection_task(**overrides))
    return body


@pytest.fixture
def db_client(make_client):
    with make_client(database_allowed_hosts=("10.20.0.0/16",)) as test_client:
        yield test_client


def test_a_connection_is_stored_with_airflow_under_the_callers_own_id(db_client, airflow):
    response = db_client.post("/api/workflows/new", json=with_connection(), headers=bearer(ALICE))

    assert response.status_code == 200
    [stored] = airflow.connections
    assert stored == {
        "connection_id": f"user_{ALICE_ID.replace('-', '_')}__omop",
        "host": "10.20.30.40",
        "port": 5432,
        "schema": "clinical_cdm",
        "login": "loader",
        "password": PASSWORD,
    }


def test_nothing_of_the_connection_is_written_into_the_dag_or_answered(db_client, tmp_path):
    response = db_client.post("/api/workflows/new", json=with_connection(), headers=bearer(ALICE))

    source = dag_files(tmp_path)[0].read_text()
    for secret in (PASSWORD, "loader", "10.20.30.40", "clinical_cdm"):
        assert secret not in source, secret
        assert secret not in response.text, secret
    assert "conn_id='omop'" in source and f"USER_ID = '{ALICE_ID}'" in source
    assert "user_id=USER_ID" in source


def test_two_users_naming_a_connection_alike_store_two_connections(db_client, airflow):
    db_client.post("/api/workflows/new", json=with_connection(), headers=bearer(ALICE))
    db_client.post("/api/workflows/new", json=with_connection(host="10.20.30.41"), headers=bearer(BOB))

    ids = [c["connection_id"] for c in airflow.connections]
    assert len(set(ids)) == 2
    assert ids[0].startswith(f"user_{ALICE_ID.replace('-', '_')}__") and ids[1].startswith(f"user_{BOB_ID.replace('-', '_')}__")


def test_a_template_with_a_blank_connection_compiles_and_stores_nothing(db_client, airflow, tmp_path):
    body = with_connection(host="", schema="", login="", password="")
    assert db_client.post("/api/workflows/new", json=body, headers=bearer(ALICE)).status_code == 200
    assert airflow.connections == [] and len(dag_files(tmp_path)) == 1


@pytest.mark.parametrize("host", ["10.99.0.1", "203.0.113.9", "127.0.0.1", "169.254.169.254", "localhost"])
def test_a_host_that_is_not_allowed_is_refused_and_nothing_is_stored_or_written(db_client, airflow, tmp_path, host):
    response = db_client.post("/api/workflows/new", json=with_connection(host=host), headers=bearer(ALICE))

    assert response.status_code == 422
    assert airflow.connections == [] and dag_files(tmp_path) == []
    assert PASSWORD not in response.text


def test_with_no_list_configured_no_database_can_be_named(make_client, airflow, tmp_path):
    with make_client() as test_client:
        response = test_client.post("/api/workflows/new", json=with_connection(), headers=bearer(ALICE))
    assert response.status_code == 422 and airflow.connections == [] and dag_files(tmp_path) == []


def test_a_half_filled_connection_is_refused(db_client, airflow, tmp_path):
    response = db_client.post("/api/workflows/new", json=with_connection(password=""), headers=bearer(ALICE))
    assert response.status_code == 422 and "password" in response.json()["detail"]
    assert airflow.connections == [] and dag_files(tmp_path) == []


def test_when_airflow_cannot_store_it_nothing_is_written(db_client, airflow, tmp_path):
    airflow.refuse = True
    response = db_client.post("/api/workflows/new", json=with_connection(), headers=bearer(ALICE))

    assert response.status_code == 502
    assert response.json() == {"detail": "Could not store the database connection"}
    assert dag_files(tmp_path) == [] and PASSWORD not in response.text


def test_connections_need_a_signed_in_user(db_client, airflow):
    assert db_client.post("/api/workflows/new", json=with_connection()).status_code == 401
    assert airflow.connections == []


def test_the_credentials_are_never_logged(db_client, caplog):
    with caplog.at_level(logging.DEBUG):
        db_client.post("/api/workflows/new", json=with_connection(), headers=bearer(ALICE))
        db_client.post("/api/workflows/new", json=with_connection(host="203.0.113.9"), headers=bearer(ALICE))
    for secret in (PASSWORD, "loader"):
        assert secret not in caplog.text


@pytest.mark.parametrize(
    "task",
    [
        {"id": "conn", "content": "Create connection", "type": "Loading", "subtype": "Postgres", "config": [{"name": "conn id", "value": "omop"}]},
        {"id": "table", "content": "Create table", "type": "Loading", "subtype": "Postgres", "config": []},
        {"id": "write", "content": "Write to DB", "type": "Loading", "subtype": "Postgres", "config": []},
    ],
)
def test_each_database_task_is_given_the_callers_id(client, tmp_path, task):
    """They look up the user's own connection, so a task that was not told who it runs for cannot."""
    body = payload()
    body["tasks"] = [{**task, "dependencies": []}]

    assert client.post("/api/workflows/new", json=body, headers=bearer(ALICE)).status_code == 200

    call_line = next(
        line for line in dag_files(tmp_path)[0].read_text().splitlines() if f".override(task_id='{task['id']}')" in line
    )
    assert "user_id=USER_ID" in call_line


# --- saved workflows -------------------------------------------------------------------------

import json as jsonlib  # noqa: E402


def saved(client, name="My Workflow", token=ALICE, **overrides):
    response = client.post("/api/workflows/new", json=payload(dag_id=name, **overrides), headers=bearer(token))
    assert response.status_code == 200, response.text
    return response.json()


def test_creating_returns_the_name_and_the_slug_with_the_dag_id(client):
    body = saved(client)
    assert body["name"] == "My Workflow" and body["slug"] == "my_workflow"
    assert body["dag_id"] == f"user_{ALICE_ID.replace('-', '_')}_my_workflow"


def test_the_list_holds_only_the_callers_workflows(client):
    saved(client, "Alice One")
    saved(client, "Alice Two")
    saved(client, "Bob One", token=BOB)

    mine = client.get("/api/workflows/all", headers=bearer(ALICE)).json()
    theirs = client.get("/api/workflows/all", headers=bearer(BOB)).json()

    assert sorted(w["name"] for w in mine) == ["Alice One", "Alice Two"]
    assert [w["name"] for w in theirs] == ["Bob One"]
    assert all("definition" not in w and "user_id" not in w for w in mine)


def test_listing_needs_a_signed_in_user(client):
    assert client.get("/api/workflows/all").status_code == 401


def test_a_workflow_can_be_read_back_by_its_owner(client):
    saved(client)
    body = client.get("/api/workflows/my_workflow", headers=bearer(ALICE)).json()
    assert body["name"] == "My Workflow" and body["slug"] == "my_workflow"
    assert body["tasks"][0]["content"] == "CSV"
    assert set(body) >= {"id", "status", "created_at", "last_edit", "last_run", "schedule", "start_date", "tasks"}


def test_another_users_workflow_is_not_found_not_forbidden(client):
    """A 404 for someone else's and for one that does not exist alike: no way to probe for names."""
    saved(client)
    theirs = client.get("/api/workflows/my_workflow", headers=bearer(BOB))
    nothing = client.get("/api/workflows/no_such_workflow", headers=bearer(BOB))
    assert theirs.status_code == nothing.status_code == 404
    assert theirs.json() == nothing.json()


@pytest.mark.parametrize("slug", ["My Workflow", "..", "a.b", "a" * 101, "UPPER", "a-b", "%2e%2e"])
def test_a_name_in_the_path_that_is_not_a_slug_is_refused(client, slug):
    response = client.get(f"/api/workflows/{slug}", headers=bearer(ALICE))
    assert response.status_code in (404, 422)


def test_a_template_with_a_blank_connection_is_stored_without_one(client, store_fake):
    blank = payload(dag_id="Template")
    blank["tasks"].append(connection_task(host="", schema="", login="", password=""))

    assert client.post("/api/workflows/new", json=blank, headers=bearer(ALICE)).status_code == 200
    assert PASSWORD not in jsonlib.dumps(store_fake.rows[0]["definition"])


def test_what_is_stored_never_holds_the_password(db_client, store_fake):
    body = payload(dag_id="Filled")
    body["tasks"].append(connection_task())
    assert db_client.post("/api/workflows/new", json=body, headers=bearer(ALICE)).status_code == 200

    stored = jsonlib.dumps(store_fake.rows[0]["definition"])
    for secret in (PASSWORD, "loader", "10.20.30.40", "clinical_cdm"):
        assert secret not in stored, secret


def test_updating_replaces_the_tasks_and_the_dag_and_keeps_the_name(client, tmp_path):
    saved(client)
    body = payload(dag_id="My Workflow")
    body["tasks"].append(
        {"id": "keys", "content": "To key value", "type": "Transformation", "subtype": "Cohorts", "config": [], "dependencies": []}
    )

    response = client.put("/api/workflows/my_workflow", json=body, headers=bearer(ALICE))

    assert response.status_code == 200 and response.json()["name"] == "My Workflow"
    assert [t["content"] for t in client.get("/api/workflows/my_workflow", headers=bearer(ALICE)).json()["tasks"]] == ["CSV", "To key value"]
    [written] = dag_files(tmp_path)
    assert "to_key_value" in written.read_text()


def test_a_workflow_cannot_be_renamed_by_updating_it(client):
    saved(client)
    response = client.put("/api/workflows/my_workflow", json=payload(dag_id="Another Name"), headers=bearer(ALICE))
    assert response.status_code == 422 and "renamed" in response.json()["detail"]


def test_updating_someone_elses_workflow_changes_nothing(client, store_fake, tmp_path):
    saved(client)
    before = jsonlib.dumps(store_fake.rows[0]["definition"], sort_keys=True)

    response = client.put("/api/workflows/my_workflow", json=payload(dag_id="My Workflow"), headers=bearer(BOB))

    assert response.status_code == 404
    assert jsonlib.dumps(store_fake.rows[0]["definition"], sort_keys=True) == before
    assert not any(BOB_ID.replace("-", "_") in str(p) for p in dag_files(tmp_path))


def test_updating_an_unknown_workflow_is_a_404_and_writes_no_dag(client, tmp_path):
    response = client.put("/api/workflows/nothing", json=payload(dag_id="Nothing"), headers=bearer(ALICE))
    assert response.status_code == 404 and dag_files(tmp_path) == []


def test_deleting_removes_the_workflow_and_its_dag(client, tmp_path, store_fake):
    saved(client)
    assert len(dag_files(tmp_path)) == 1

    response = client.delete("/api/workflows/my_workflow", headers=bearer(ALICE))

    assert response.status_code == 200
    assert store_fake.rows == [] and dag_files(tmp_path) == []
    assert client.get("/api/workflows/my_workflow", headers=bearer(ALICE)).status_code == 404


def test_deleting_someone_elses_workflow_changes_nothing(client, tmp_path, store_fake):
    saved(client)
    response = client.delete("/api/workflows/my_workflow", headers=bearer(BOB))
    assert response.status_code == 404
    assert len(store_fake.rows) == 1 and len(dag_files(tmp_path)) == 1


def test_a_workflow_whose_dag_cannot_be_removed_is_kept(client, store_fake, monkeypatch):
    """A deleted workflow whose DAG stayed would keep running on its schedule."""
    saved(client)

    def refuse(*args, **kwargs):
        raise PermissionError("read-only")

    monkeypatch.setattr("api.routes.workflows.remove_dag", refuse)
    response = client.delete("/api/workflows/my_workflow", headers=bearer(ALICE))

    assert response.status_code == 500 and len(store_fake.rows) == 1


def test_a_copy_is_named_after_the_original_and_compiled(client, tmp_path):
    saved(client)
    first = client.post("/api/workflows/my_workflow/copy", headers=bearer(ALICE)).json()
    second = client.post("/api/workflows/my_workflow/copy", headers=bearer(ALICE)).json()

    assert (first["name"], second["name"]) == ("My Workflow copy", "My Workflow copy 2")
    assert len(dag_files(tmp_path)) == 3
    assert [t["content"] for t in client.get(f"/api/workflows/{first['slug']}", headers=bearer(ALICE)).json()["tasks"]] == ["CSV"]


def test_copying_someone_elses_workflow_is_a_404(client, store_fake):
    saved(client)
    assert client.post("/api/workflows/my_workflow/copy", headers=bearer(BOB)).status_code == 404
    assert len(store_fake.rows) == 1


def test_a_stored_definition_is_checked_again_before_it_is_copied(client, store_fake):
    """The table can be written to directly by its owner, so what is in it is not taken on trust."""
    saved(client)
    store_fake.rows[0]["definition"]["tasks"][0].update(content="resolve_file", type="Utils")

    response = client.post("/api/workflows/my_workflow/copy", headers=bearer(ALICE))

    assert response.status_code == 422
    assert len(store_fake.rows) == 1


def test_the_download_is_the_workflow_as_a_file_that_can_be_uploaded_again(client):
    saved(client)
    response = client.get("/api/workflows/my_workflow/download", headers=bearer(ALICE))

    assert response.status_code == 200
    assert response.headers["content-disposition"] == 'attachment; filename="my_workflow.json"'
    document = response.json()
    assert document["dag_id"] == "My Workflow" and document["tasks"][0]["content"] == "CSV"

    other = client.post(
        "/api/workflows/upload",
        files={"file": ("my_workflow.json", jsonlib.dumps(document).encode(), "application/json")},
        headers=bearer(BOB),
    )
    assert other.status_code == 200 and other.json()["name"] == "My Workflow"


def test_someone_elses_workflow_cannot_be_downloaded(client):
    saved(client)
    assert client.get("/api/workflows/my_workflow/download", headers=bearer(BOB)).status_code == 404


def upload_json(client, content: bytes, name="w.json", token=ALICE):
    return client.post("/api/workflows/upload", files={"file": (name, content, "application/json")}, headers=bearer(token))


def test_an_uploaded_workflow_is_saved_and_compiled(client, tmp_path):
    response = upload_json(client, jsonlib.dumps(payload(dag_id="Uploaded")).encode())
    assert response.status_code == 200 and response.json()["slug"] == "uploaded"
    assert len(dag_files(tmp_path)) == 1


def test_uploading_needs_a_signed_in_user_and_parses_nothing_before_that(client):
    response = client.post("/api/workflows/upload", content=b"not multipart", headers={"Content-Type": "multipart/form-data; boundary=x"})
    assert response.status_code == 401


@pytest.mark.parametrize(
    "content, name",
    [
        (b"not json", "w.json"),
        (b"[]", "w.json"),
        (b'{"dag_id": "x"}', "w.json"),
        (jsonlib.dumps(payload(tasks=[{"id": "t", "content": "resolve_file", "type": "Utils", "subtype": "", "config": [], "dependencies": []}])).encode(), "w.json"),
        (jsonlib.dumps(payload(schedule="__import__('os')")).encode(), "w.json"),
        (b"\xff\xfe\x00", "w.json"),
    ],
)
def test_a_file_that_is_not_a_valid_workflow_is_refused_and_nothing_is_saved(client, store_fake, tmp_path, content, name):
    assert upload_json(client, content, name).status_code == 422
    assert store_fake.rows == [] and dag_files(tmp_path) == []


def test_only_json_files_are_taken(client):
    assert upload_json(client, jsonlib.dumps(payload()).encode(), name="w.txt").status_code == 400


def test_an_uploaded_name_that_exists_is_a_conflict(client):
    saved(client)
    assert upload_json(client, jsonlib.dumps(payload(dag_id="My Workflow")).encode()).status_code == 409


def test_the_validation_error_does_not_echo_the_value(client):
    secret = "ECHO-THIS-VALUE"
    bad = payload(tasks=[{"id": "t", "content": secret, "type": "Extraction", "subtype": "", "config": [], "dependencies": []}])
    response = upload_json(client, jsonlib.dumps(bad).encode())
    assert response.status_code == 422 and secret not in response.text


def test_when_the_store_is_down_the_answer_is_a_generic_502(client, store_fake):
    store_fake.unavailable = True
    for method, path in (("get", "/api/workflows/all"), ("get", "/api/workflows/x"), ("delete", "/api/workflows/x")):
        response = getattr(client, method)(path, headers=bearer(ALICE))
        assert response.status_code == 502 and response.json() == {"detail": "The workflow store is unavailable"}
    created = client.post("/api/workflows/new", json=payload(), headers=bearer(ALICE))
    assert created.status_code == 502


def test_a_workflow_whose_dag_cannot_be_written_is_not_left_saved(make_client, store_fake, tmp_path):
    blocker = tmp_path / "not-a-directory"
    blocker.write_text("x")
    with make_client(dag_output_dir=str(blocker)) as test_client:
        response = test_client.post("/api/workflows/new", json=payload(), headers=bearer(ALICE))
    assert response.status_code == 500
    assert store_fake.rows == []


def test_a_workflow_whose_connection_cannot_be_stored_is_not_left_saved(db_client, airflow, store_fake):
    airflow.refuse = True
    body = payload(dag_id="Filled")
    body["tasks"].append(connection_task())
    assert db_client.post("/api/workflows/new", json=body, headers=bearer(ALICE)).status_code == 502
    assert store_fake.rows == []


def test_nothing_that_identifies_a_workflows_content_is_logged(client, caplog):
    with caplog.at_level(logging.DEBUG):
        saved(client, "Sensitive Name")
        client.post("/api/workflows/my_workflow/copy", headers=bearer(ALICE))
        client.delete("/api/workflows/sensitive_name", headers=bearer(ALICE))
    assert "input.csv" not in caplog.text


# --- running a workflow ---------------------------------------------------------------------


def execution(name="My Workflow", **overrides):
    body = payload(dag_id=name)
    body.update(overrides)
    return body


def execute(client, slug="my_workflow", token=ALICE, **overrides):
    return client.post(f"/api/workflows/{slug}/execute", json=execution(**overrides), headers=bearer(token))


def dag_text(tmp_path: Path) -> str:
    [file] = dag_files(tmp_path)
    return file.read_text(encoding="utf-8")


def test_a_workflow_with_no_schedule_runs_at_once(client, airflow, store_fake, tmp_path):
    saved(client)
    response = execute(client)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["mode"] == "now" and body["run"] == {"dag_run_id": "manual__1", "state": "success"}
    assert airflow.triggered == [f"user_{ALICE_ID.replace('-', '_')}_my_workflow"]
    assert "schedule=None" in dag_text(tmp_path)
    row = store_fake.rows[0]
    assert row["status"] == "success" and row["last_run"] is not None


def test_a_run_waits_for_the_scheduler_to_have_read_the_file_it_is_about_to_run(client, airflow, tmp_path):
    saved(client)
    execute(client)

    [(dag_id, since, file)] = airflow.parsed
    assert dag_id == f"user_{ALICE_ID.replace('-', '_')}_my_workflow"
    # The file's name inside the DAGs folder is how Airflow reports an import error against it.
    assert file == f"users/user_{ALICE_ID.replace('-', '_')}/{dag_id}.py"
    [file] = dag_files(tmp_path)
    assert since.timestamp() == pytest.approx(file.stat().st_mtime)
    assert since.tzinfo is not None


def test_the_values_a_workflow_runs_with_become_its_definition(client, store_fake):
    saved(client)
    edited = execution()
    edited["tasks"][0]["config"][0]["value"] = "other.csv"
    assert client.post("/api/workflows/my_workflow/execute", json=edited, headers=bearer(ALICE)).status_code == 200

    stored = store_fake.rows[0]["definition"]
    assert stored["tasks"][0]["config"][0]["value"] == "other.csv"
    detail = client.get("/api/workflows/my_workflow", headers=bearer(ALICE)).json()
    assert detail["tasks"][0]["config"][0]["value"] == "other.csv"


def test_a_workflow_that_is_still_running_is_reported_as_started(client, airflow, store_fake):
    saved(client)
    airflow.run_state = "running"
    body = execute(client).json()

    assert body["message"] == "Workflow started" and body["run"]["state"] == "running"
    assert store_fake.rows[0]["status"] == "running"


def test_a_failed_run_is_reported_as_failed(client, airflow, store_fake):
    saved(client)
    airflow.run_state = "failed"
    body = execute(client).json()

    assert body["run"]["state"] == "failed"
    assert store_fake.rows[0]["status"] == "failed"


def test_a_repeating_schedule_is_compiled_and_not_run(client, airflow, store_fake, tmp_path):
    saved(client)
    response = execute(client, schedule="0 9 * * 1-5")

    assert response.status_code == 200, response.text
    assert response.json()["mode"] == "recurring" and response.json()["run"] is None
    assert airflow.triggered == []
    assert "schedule='0 9 * * 1-5'" in dag_text(tmp_path)
    assert airflow.parsed, "a schedule that was never read by Airflow would never run"
    row = store_fake.rows[0]
    assert row["status"] == "queued" and row["last_run"] is None
    assert row["definition"]["schedule"] == "0 9 * * 1-5"


def test_a_run_at_a_chosen_time_is_compiled_with_that_time_in_utc(client, airflow, tmp_path):
    saved(client)
    response = execute(client, schedule="@once", start_date="2099-03-04T23:30:00+02:00")

    assert response.status_code == 200, response.text
    assert response.json()["mode"] == "later" and airflow.triggered == []
    source = dag_text(tmp_path)
    assert "schedule='@once'" in source
    assert "start_date=datetime(2099, 3, 4, 21, 30, tzinfo=timezone.utc)" in source


def test_running_now_replaces_a_schedule_the_workflow_had(client, airflow, tmp_path):
    saved(client)
    execute(client, schedule="@daily")
    assert "schedule='@daily'" in dag_text(tmp_path)

    execute(client)
    assert "schedule=None" in dag_text(tmp_path)
    assert client.get("/api/workflows/my_workflow", headers=bearer(ALICE)).json()["schedule"] is None


@pytest.mark.parametrize(
    "when",
    [
        {"schedule": "@once"},
        {"schedule": "@once", "start_date": "2020-01-01T00:00"},
        {"schedule": "@once", "start_date": "someday"},
        {"schedule": "not a schedule"},
    ],
)
def test_a_schedule_that_cannot_be_honoured_is_refused_before_anything_changes(client, airflow, store_fake, tmp_path, when):
    saved(client)
    before = dag_text(tmp_path)
    definition = dict(store_fake.rows[0]["definition"])

    assert execute(client, **when).status_code == 422
    assert dag_text(tmp_path) == before
    assert store_fake.rows[0]["definition"] == definition
    assert airflow.triggered == [] and airflow.parsed == []


def test_another_users_workflow_cannot_be_run(client, airflow, store_fake, tmp_path):
    saved(client)
    before = dag_text(tmp_path)

    response = execute(client, token=BOB)
    assert response.status_code == 404
    assert response.json() == client.get("/api/workflows/nothing_here", headers=bearer(BOB)).json()
    assert airflow.triggered == []
    assert dag_text(tmp_path) == before and store_fake.rows[0]["status"] == "draft"


def test_running_needs_a_signed_in_user(client, airflow):
    saved(client)
    assert client.post("/api/workflows/my_workflow/execute", json=execution()).status_code == 401
    assert airflow.triggered == []


def test_a_workflow_cannot_be_renamed_by_running_it(client, airflow):
    saved(client)
    assert execute(client, name="Another Name").status_code == 422
    assert airflow.triggered == []


def test_a_task_the_editor_does_not_offer_is_not_run(client, airflow):
    saved(client)
    body = execution()
    body["tasks"][0].update(content="Web Scraping", type="Extraction")
    assert client.post("/api/workflows/my_workflow/execute", json=body, headers=bearer(ALICE)).status_code == 422
    assert airflow.triggered == []


def test_a_workflow_that_airflow_cannot_load_is_not_run(client, airflow, store_fake):
    saved(client)
    airflow.unloadable = True
    response = execute(client)

    assert response.status_code == 502 and response.json() == {"detail": "The workflow could not be loaded"}
    assert airflow.triggered == []
    assert store_fake.rows[0]["status"] == "draft"


def test_not_being_able_to_note_the_run_does_not_fail_it(client, airflow, store_fake, caplog):
    saved(client)
    store_fake.recording_fails = True
    with caplog.at_level(logging.WARNING):
        response = execute(client)

    assert response.status_code == 200 and airflow.triggered
    assert "Could not record" in caplog.text


def test_connection_details_given_when_running_are_stored_with_airflow_and_nowhere_else(db_client, airflow, store_fake, tmp_path):
    saved(db_client)
    body = execution()
    body["tasks"].append(connection_task())
    response = db_client.post("/api/workflows/my_workflow/execute", json=body, headers=bearer(ALICE))

    assert response.status_code == 200, response.text
    [stored] = airflow.connections
    assert stored["connection_id"] == f"user_{ALICE_ID.replace('-', '_')}__omop"
    assert stored["password"] == PASSWORD
    for where in (dag_text(tmp_path), jsonlib.dumps(store_fake.rows[0]["definition"]), response.text):
        assert PASSWORD not in where and "loader" not in where


def test_a_connection_to_a_host_that_is_not_allowed_stops_the_run(client, airflow, store_fake):
    saved(client)
    body = execution()
    body["tasks"].append(connection_task())
    response = client.post("/api/workflows/my_workflow/execute", json=body, headers=bearer(ALICE))

    assert response.status_code == 422
    assert airflow.triggered == [] and airflow.connections == []


def test_the_log_of_a_run_names_the_workflow_and_never_its_values(client, airflow, caplog):
    saved(client)
    body = execution()
    body["tasks"][0]["config"][0]["value"] = "patients-with-a-diagnosis.csv"
    with caplog.at_level(logging.DEBUG):
        client.post("/api/workflows/my_workflow/execute", json=body, headers=bearer(ALICE))

    assert "my_workflow" in caplog.text
    assert "patients-with-a-diagnosis" not in caplog.text


# --- pausing a schedule ---------------------------------------------------------------------

PAUSE = "/api/workflows/my_workflow/schedule/pause"
RESUME = "/api/workflows/my_workflow/schedule/resume"
MY_DAG = f"user_{ALICE_ID.replace('-', '_')}_my_workflow"


def scheduled(client):
    saved(client)
    assert execute(client, schedule="0 9 * * *").status_code == 200


def test_a_schedule_can_be_paused_and_resumed(client, airflow, store_fake):
    scheduled(client)

    assert client.post(PAUSE, headers=bearer(ALICE)).json() == {"status": "success", "paused": True}
    assert airflow.pauses == [(MY_DAG, True)] and store_fake.rows[0]["status"] == "paused"

    assert client.post(RESUME, headers=bearer(ALICE)).json() == {"status": "success", "paused": False}
    assert airflow.pauses[-1] == (MY_DAG, False) and store_fake.rows[0]["status"] == "queued"


def test_a_workflow_with_no_schedule_has_nothing_to_pause(client, airflow):
    saved(client)
    for path in (PAUSE, RESUME):
        response = client.post(path, headers=bearer(ALICE))
        assert response.status_code == 409 and response.json() == {"detail": "This workflow has no schedule"}
    assert airflow.pauses == []


@pytest.mark.parametrize("path", [PAUSE, RESUME])
def test_pausing_needs_a_signed_in_user(client, airflow, path):
    scheduled(client)
    assert client.post(path).status_code == 401
    assert airflow.pauses == []


@pytest.mark.parametrize("path", [PAUSE, RESUME])
def test_another_users_schedule_cannot_be_paused(client, airflow, path):
    scheduled(client)
    response = client.post(path, headers=bearer(BOB))
    assert response.status_code == 404
    assert response.json() == client.post("/api/workflows/nothing_here/schedule/pause", headers=bearer(BOB)).json()
    assert airflow.pauses == []


def test_a_workflow_airflow_has_not_loaded_cannot_be_paused_yet(client, airflow, store_fake):
    scheduled(client)
    airflow.dag_missing = True
    response = client.post(PAUSE, headers=bearer(ALICE))
    assert response.status_code == 409 and store_fake.rows[0]["status"] == "queued"


def test_not_being_able_to_note_the_pause_does_not_undo_it(client, airflow, store_fake, caplog):
    scheduled(client)
    store_fake.recording_fails = True
    with caplog.at_level(logging.WARNING):
        assert client.post(PAUSE, headers=bearer(ALICE)).status_code == 200
    assert airflow.pauses == [(MY_DAG, True)] and "Could not record" in caplog.text


def test_choosing_a_schedule_for_a_paused_workflow_lets_it_run_again(client, airflow):
    """Compiling again leaves a DAG paused, so a new schedule would never have started a run."""
    scheduled(client)
    client.post(PAUSE, headers=bearer(ALICE))
    airflow.pauses.clear()

    assert execute(client, schedule="0 10 * * *").status_code == 200
    assert airflow.pauses == [(MY_DAG, False)]


def test_a_schedule_that_is_not_paused_is_not_touched_when_it_is_chosen(client, airflow):
    scheduled(client)
    execute(client, schedule="0 10 * * *")
    assert airflow.pauses == []


def test_the_workflow_says_whether_its_schedule_is_paused(client, airflow):
    scheduled(client)
    assert client.get("/api/workflows/my_workflow", headers=bearer(ALICE)).json()["paused"] is False
    client.post(PAUSE, headers=bearer(ALICE))
    assert client.get("/api/workflows/my_workflow", headers=bearer(ALICE)).json()["paused"] is True


def test_a_workflow_with_no_schedule_is_not_paused_or_otherwise(client):
    saved(client)
    assert client.get("/api/workflows/my_workflow", headers=bearer(ALICE)).json()["paused"] is None


def test_a_workflow_is_shown_even_when_airflow_cannot_say_whether_it_is_paused(client, airflow):
    scheduled(client)
    airflow.unreadable = True
    response = client.get("/api/workflows/my_workflow", headers=bearer(ALICE))
    assert response.status_code == 200 and response.json()["paused"] is None

