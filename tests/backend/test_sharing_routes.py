"""Sharing a workflow, and what each person it is shared with can then do.

Every check here is made twice over in the real thing: by the role table in the API, and by the
policies in the database. These tests are about the API's half, against a store that behaves as the
database does, and about where things end up - a shared workflow is the owner's, so its DAG, its
connections and its files are in the owner's namespace whoever changes it.
"""

from __future__ import annotations

import json
import logging

import pytest

from test_workflow_routes import (  # noqa: F401  (fixtures and helpers are shared with the file they belong to)
    ALICE, ALICE_ID, BOB, BOB_ID, PASSWORD, airflow, bearer, client, connection_task, dag_files, db_client,
    execute, execution, make_client, payload, saved, storage, store_fake, token_for,
)

DAN_ID, CARA_ID, VIC_ID, OUT_ID = (f"{n}{n}{n}{n}{n}{n}{n}{n}-0000-0000-0000-000000000000" for n in "3456")
DAN, CARA, VIC, OUT = (token_for(i, f"{n}@example.com") for i, n in ((DAN_ID, "dan"), (CARA_ID, "cara"), (VIC_ID, "vic"), (OUT_ID, "out")))
OWNER_DAG = f"user_{ALICE_ID.replace('-', '_')}_my_workflow"
BASE = "/api/workflows/my_workflow"
AS = f"?owner={ALICE_ID}"

PEOPLE = {"bob@example.com": "editor", "dan@example.com": "executor", "cara@example.com": "analyst", "vic@example.com": "viewer"}
TOKENS = {"editor": BOB, "executor": DAN, "analyst": CARA, "viewer": VIC}


@pytest.fixture
def shared(client, store_fake):
    """Alice's workflow, shared with one person in each role."""
    saved(client)
    row = store_fake.rows[0]
    for email, role in PEOPLE.items():
        store_fake.share(row, email, role)
    return row


def call(client, method, path, token, **kwargs):
    return client.request(method, path, headers=bearer(token), **kwargs)


# --- the list ----------------------------------------------------------------------------------


def test_the_owner_adds_changes_and_removes_people(client, store_fake):
    saved(client)
    added = client.post(f"{BASE}/collaborators", json={"email": "New@Example.com", "role": "viewer"}, headers=bearer(ALICE))
    assert added.status_code == 201 and added.json()["email"] == "new@example.com" and added.json()["role"] == "viewer"
    entry = added.json()["id"]

    listed = client.get(f"{BASE}/collaborators", headers=bearer(ALICE)).json()["collaborators"]
    assert [e["email"] for e in listed] == ["new@example.com"]
    assert set(listed[0]) == {"id", "email", "role", "created_at"}

    changed = client.put(f"{BASE}/collaborators/{entry}", json={"role": "editor"}, headers=bearer(ALICE))
    assert changed.status_code == 200 and changed.json()["role"] == "editor"

    assert client.delete(f"{BASE}/collaborators/{entry}", headers=bearer(ALICE)).status_code == 200
    assert client.get(f"{BASE}/collaborators", headers=bearer(ALICE)).json() == {"collaborators": []}


def test_an_address_with_no_account_is_shared_with_all_the_same(client, store_fake):
    """Nothing looks an address up, so nothing can say whether it has an account."""
    saved(client)
    first = client.post(f"{BASE}/collaborators", json={"email": "someone@example.com", "role": "viewer"}, headers=bearer(ALICE))
    second = client.post(f"{BASE}/collaborators", json={"email": "nobody-at-all@example.org", "role": "viewer"}, headers=bearer(ALICE))
    assert first.status_code == second.status_code == 201
    assert set(first.json()) == set(second.json())


@pytest.mark.parametrize("body", [
    {"email": "not-an-address", "role": "viewer"},
    {"email": "a@example.com", "role": "owner"},
    {"email": "a@example.com", "role": "admin"},
    {"email": "a@example.com"},
    {"role": "viewer"},
])
def test_an_invitation_that_is_not_one_is_refused(client, store_fake, body):
    saved(client)
    assert client.post(f"{BASE}/collaborators", json=body, headers=bearer(ALICE)).status_code == 422
    assert store_fake.rows[0]["workflow_collaborators"] == []


def test_an_owner_cannot_share_with_themselves(client, store_fake):
    saved(client)
    response = client.post(f"{BASE}/collaborators", json={"email": "ALICE@example.com", "role": "viewer"}, headers=bearer(ALICE))
    assert response.status_code == 422 and store_fake.rows[0]["workflow_collaborators"] == []


def test_the_same_address_twice_is_a_conflict(client, shared):
    response = client.post(f"{BASE}/collaborators", json={"email": "BOB@example.com", "role": "viewer"}, headers=bearer(ALICE))
    assert response.status_code == 409


def test_a_workflow_is_shared_with_at_most_fifty_people(client, store_fake):
    saved(client)
    for i in range(50):
        assert client.post(f"{BASE}/collaborators", json={"email": f"p{i}@example.com", "role": "viewer"}, headers=bearer(ALICE)).status_code == 201
    assert client.post(f"{BASE}/collaborators", json={"email": "p50@example.com", "role": "viewer"}, headers=bearer(ALICE)).status_code == 422


@pytest.mark.parametrize("role", ["editor", "executor", "analyst", "viewer"])
def test_no_one_but_the_owner_can_manage_the_list(client, shared, role):
    token = TOKENS[role]
    for method, path, body in (
        ("GET", f"{BASE}/collaborators", None),
        ("POST", f"{BASE}/collaborators", {"email": "x@example.com", "role": "viewer"}),
        ("PUT", f"{BASE}/collaborators/1", {"role": "editor"}),
    ):
        # Their own namespace has no such workflow: without ?owner= it is simply not theirs.
        assert call(client, method, path, token, json=body).status_code == 404, (method, path)
    assert len(shared["workflow_collaborators"]) == 4


def test_an_outsider_cannot_see_or_change_the_list(client, shared):
    for method, path, body in (("GET", f"{BASE}/collaborators", None), ("DELETE", f"{BASE}/collaborators/1{AS}", None)):
        assert call(client, method, path, OUT, json=body).status_code == 404
    assert len(shared["workflow_collaborators"]) == 4


def test_a_collaborator_gives_up_their_own_access_and_no_one_elses(client, shared):
    mine = next(e for e in shared["workflow_collaborators"] if e["email"] == "vic@example.com")
    theirs = next(e for e in shared["workflow_collaborators"] if e["email"] == "bob@example.com")

    assert call(client, "DELETE", f"{BASE}/collaborators/{theirs['id']}{AS}", VIC).status_code == 404
    assert any(e["email"] == "bob@example.com" for e in shared["workflow_collaborators"])

    assert call(client, "DELETE", f"{BASE}/collaborators/{mine['id']}{AS}", VIC).status_code == 200
    assert call(client, "GET", f"{BASE}{AS}", VIC).status_code == 404


def test_taking_access_back_takes_effect_at_once(client, shared):
    assert call(client, "GET", f"{BASE}{AS}", VIC).status_code == 200
    entry = next(e for e in shared["workflow_collaborators"] if e["email"] == "vic@example.com")
    client.delete(f"{BASE}/collaborators/{entry['id']}", headers=bearer(ALICE))
    assert call(client, "GET", f"{BASE}{AS}", VIC).status_code == 404


def test_a_promotion_takes_effect_at_once(client, shared):
    assert call(client, "PUT", f"{BASE}{AS}", VIC, json=payload(dag_id="My Workflow")).status_code == 403
    entry = next(e for e in shared["workflow_collaborators"] if e["email"] == "vic@example.com")
    client.put(f"{BASE}/collaborators/{entry['id']}", json={"role": "editor"}, headers=bearer(ALICE))
    assert call(client, "PUT", f"{BASE}{AS}", VIC, json=payload(dag_id="My Workflow")).status_code == 200


def test_the_list_a_collaborator_is_on_shows_who_shared_it_and_what_they_may_do(client, shared):
    [item] = call(client, "GET", "/api/shared", BOB).json()
    assert item["name"] == "My Workflow" and item["owner_id"] == ALICE_ID and item["role"] == "editor"
    assert item["shared_by"] == "owner@example.com"
    assert item["permissions"]["structure"] is True and item["permissions"]["share"] is False
    assert "definition" not in item and "workflow_collaborators" not in item


def test_the_shared_list_holds_no_workflow_that_is_not_shared_with_the_caller(client, shared):
    assert call(client, "GET", "/api/shared", OUT).json() == []
    assert call(client, "GET", "/api/shared", ALICE).json() == []


def test_the_shared_list_needs_a_signed_in_user(client):
    assert client.get("/api/shared").status_code == 401


def test_an_address_matches_whatever_the_case_of_the_one_in_the_token(client, shared):
    mixed = token_for(BOB_ID, "BOB@Example.COM")
    assert call(client, "GET", f"{BASE}{AS}", mixed).status_code == 200


# --- what each role can do to the workflow -------------------------------------------------------

READ = {"owner": 200, "editor": 200, "executor": 200, "analyst": 200, "viewer": 200}


@pytest.mark.parametrize("role", ["editor", "executor", "analyst", "viewer"])
def test_every_collaborator_can_open_the_workflow_and_is_told_their_role(client, shared, role):
    body = call(client, "GET", f"{BASE}{AS}", TOKENS[role]).json()
    assert body["role"] == role and body["owner_id"] == ALICE_ID and body["name"] == "My Workflow"
    assert body["permissions"]["view"] is True


def test_the_owner_is_told_they_are_the_owner(client, shared):
    body = client.get(BASE, headers=bearer(ALICE)).json()
    assert body["role"] == "owner"
    assert all(granted for capability, granted in body["permissions"].items() if capability != "request_deletion")
    assert body["permissions"]["request_deletion"] is False, "a personal workflow is not put up for deletion"


def test_a_workflow_that_is_not_shared_is_missing_whatever_is_asked(client, shared):
    assert call(client, "GET", f"{BASE}{AS}", OUT).status_code == 404
    # And the name in their own namespace is not the owner's.
    assert call(client, "GET", BASE, BOB).status_code == 404


def test_naming_an_owner_who_shared_nothing_is_missing(client, shared):
    assert call(client, "GET", f"{BASE}?owner={BOB_ID}", ALICE).status_code == 404


@pytest.mark.parametrize("owner", ["nobody", "1234", ALICE_ID + "0", "../x"])
def test_an_owner_that_is_not_an_id_is_refused(client, shared, owner):
    assert call(client, "GET", f"{BASE}?owner={owner}", BOB).status_code == 422


EDIT = {"editor": 200, "executor": 403, "analyst": 403, "viewer": 403}


@pytest.mark.parametrize("role", EDIT)
def test_only_an_editor_can_change_the_workflow(client, shared, tmp_path, store_fake, role):
    before = [f.read_text() for f in dag_files(tmp_path)]
    body = payload(dag_id="My Workflow")
    body["tasks"][0]["config"][0]["value"] = "changed.csv"

    response = call(client, "PUT", f"{BASE}{AS}", TOKENS[role], json=body)
    assert response.status_code == EDIT[role], response.text
    changed = store_fake.rows[0]["definition"]["tasks"][0]["config"][0]["value"] == "changed.csv"
    assert changed is (EDIT[role] == 200)
    if EDIT[role] != 200:
        assert [f.read_text() for f in dag_files(tmp_path)] == before


def test_an_editors_change_is_compiled_in_the_owners_namespace_not_their_own(client, shared, tmp_path):
    body = payload(dag_id="My Workflow")
    body["tasks"][0]["config"][0]["value"] = "changed.csv"
    response = call(client, "PUT", f"{BASE}{AS}", BOB, json=body).json()

    assert response["dag_id"] == OWNER_DAG
    [file] = dag_files(tmp_path)
    assert f"user_{ALICE_ID.replace('-', '_')}" in str(file) and BOB_ID.replace("-", "_") not in str(file)
    assert f"USER_ID = '{ALICE_ID}'" in file.read_text()


def test_an_editor_cannot_rename_it(client, shared):
    assert call(client, "PUT", f"{BASE}{AS}", BOB, json=payload(dag_id="Another Name")).status_code == 422


PARAMETERS = {"editor": 200, "executor": 200, "analyst": 403, "viewer": 403}


@pytest.mark.parametrize("role", PARAMETERS)
def test_an_editor_and_an_executor_can_run_it_with_new_values_and_the_rest_cannot(client, shared, airflow, store_fake, role):
    body = execution()
    body["tasks"][0]["config"][0]["value"] = "other.csv"
    response = call(client, "POST", f"{BASE}/execute{AS}", TOKENS[role], json=body)

    assert response.status_code == PARAMETERS[role], response.text
    assert bool(airflow.triggered) is (PARAMETERS[role] == 200)
    saved_value = store_fake.rows[0]["definition"]["tasks"][0]["config"][0]["value"]
    assert (saved_value == "other.csv") is (PARAMETERS[role] == 200), "the values are saved as an owner's would be"
    if PARAMETERS[role] == 200:
        assert airflow.triggered == [OWNER_DAG], "and run in the owner's namespace"


def test_an_executors_values_are_compiled_in_the_owners_namespace(client, shared, tmp_path):
    body = execution()
    body["tasks"][0]["config"][0]["value"] = "other.csv"
    call(client, "POST", f"{BASE}/execute{AS}", DAN, json=body)
    [file] = dag_files(tmp_path)
    assert f"user_{ALICE_ID.replace('-', '_')}" in str(file) and DAN_ID.replace("-", "_") not in str(file)
    assert f"USER_ID = '{ALICE_ID}'" in file.read_text() and "other.csv" in file.read_text()


def _with(edit):
    body = execution()
    edit(body)
    return body


STRUCTURE_EDITS = {
    "a task removed": lambda b: b["tasks"].clear() or b["tasks"].append({**execution()["tasks"][0], "id": "other_id"}),
    "a task added": lambda b: b["tasks"].append({"id": "keys", "content": "To key value", "type": "Transformation", "subtype": "Cohorts", "config": [], "dependencies": ["read_input"]}),
    "a task of another kind": lambda b: b["tasks"][0].update(content="To key value", type="Transformation", subtype="Cohorts"),
    "a dependency": lambda b: b["tasks"][0].update(dependencies=["read_input"]),
    "a field added": lambda b: b["tasks"][0]["config"].append({"name": "extra", "value": "x", "type": "string"}),
    "a field removed": lambda b: b["tasks"][0]["config"].clear(),
}


@pytest.mark.parametrize("edit", list(STRUCTURE_EDITS), ids=list(STRUCTURE_EDITS))
def test_an_executor_cannot_change_the_structure_by_running_it_with_other_tasks(client, shared, airflow, store_fake, tmp_path, edit):
    before_definition = json.dumps(store_fake.rows[0]["definition"], sort_keys=True)
    before_files = [f.read_text() for f in dag_files(tmp_path)]

    response = call(client, "POST", f"{BASE}/execute{AS}", DAN, json=_with(STRUCTURE_EDITS[edit]))
    assert response.status_code == 403 and "not its structure" in response.json()["detail"]
    assert json.dumps(store_fake.rows[0]["definition"], sort_keys=True) == before_definition
    assert [f.read_text() for f in dag_files(tmp_path)] == before_files and airflow.triggered == []


def test_an_editor_can_change_the_structure_by_running_it(client, shared, store_fake):
    body = _with(STRUCTURE_EDITS["a field added"])
    assert call(client, "POST", f"{BASE}/execute{AS}", BOB, json=body).status_code == 200
    assert any(f["name"] == "extra" for f in store_fake.rows[0]["definition"]["tasks"][0]["config"])


def test_an_executor_can_set_a_schedule_and_it_is_saved(client, shared, store_fake, airflow, tmp_path):
    response = call(client, "POST", f"{BASE}/execute{AS}", DAN, json=execution(schedule="0 9 * * *"))
    assert response.status_code == 200 and response.json()["mode"] == "recurring"
    assert store_fake.rows[0]["definition"]["schedule"] == "0 9 * * *" and store_fake.rows[0]["status"] == "queued"
    assert "schedule='0 9 * * *'" in dag_files(tmp_path)[0].read_text()


def test_an_executors_run_notes_how_it_went_as_an_editors_does(client, shared, store_fake):
    call(client, "POST", f"{BASE}/execute{AS}", DAN, json=execution())
    assert store_fake.rows[0]["status"] == "success" and store_fake.rows[0]["last_run"] is not None


def test_an_executor_cannot_make_or_replace_a_connection_either(db_client, store_fake, airflow):
    saved(db_client)
    store_fake.share(store_fake.rows[0], "dan@example.com", "executor")
    body = execution()
    body["tasks"].append(connection_task())
    # A connection task the workflow does not have is structure; one it has, with details, is the owner's to set.
    assert call(db_client, "POST", f"{BASE}/execute{AS}", DAN, json=body).status_code == 403
    assert airflow.connections == []


def test_an_editor_can_use_the_owners_connections_by_name_but_not_make_or_replace_one(db_client, store_fake, airflow, tmp_path):
    saved(db_client)
    row = store_fake.rows[0]
    store_fake.share(row, "bob@example.com", "editor")

    body = execution()
    body["tasks"].append(connection_task(host="", schema="", login="", password=""))
    assert call(db_client, "POST", f"{BASE}/execute{AS}", BOB, json=body).status_code == 200

    body = execution()
    body["tasks"].append(connection_task())
    refused = call(db_client, "POST", f"{BASE}/execute{AS}", BOB, json=body)
    assert refused.status_code == 403 and "Only the owner" in refused.json()["detail"]
    assert airflow.connections == []
    assert PASSWORD not in refused.text

    owners = db_client.post(f"{BASE}/execute", json=body, headers=bearer(ALICE))
    assert owners.status_code == 200
    assert [c["connection_id"] for c in airflow.connections] == [f"user_{ALICE_ID.replace('-', '_')}__omop"]


def test_there_is_no_way_to_run_a_workflow_that_skips_the_checks_on_its_values(client, shared, airflow):
    """Running goes through the one route that checks the values it is given."""
    assert call(client, "POST", f"{BASE}/run{AS}", DAN).status_code in (404, 405)
    assert airflow.triggered == []


COPY = {"editor": 200, "analyst": 200, "executor": 403, "viewer": 403}


@pytest.mark.parametrize("role", COPY)
def test_an_editor_and_an_analyst_can_copy_it(client, shared, store_fake, tmp_path, role):
    response = call(client, "POST", f"{BASE}/copy{AS}", TOKENS[role])
    assert response.status_code == COPY[role], response.text
    copies = [r for r in store_fake.rows if r["name"].endswith("copy")]
    assert len(copies) == (1 if COPY[role] == 200 else 0)


def test_a_copy_belongs_to_whoever_made_it(client, shared, store_fake, tmp_path):
    body = call(client, "POST", f"{BASE}/copy{AS}", CARA).json()
    [copy] = [r for r in store_fake.rows if r["name"].endswith("copy")]
    assert copy["user_id"] == CARA_ID and copy["workflow_collaborators"] == []
    assert body["dag_id"] == f"user_{CARA_ID.replace('-', '_')}_my_workflow_copy"
    assert any(CARA_ID.replace("-", "_") in str(f) for f in dag_files(tmp_path))


@pytest.mark.parametrize("role", ["editor", "executor", "analyst", "viewer"])
def test_every_collaborator_can_download_the_definition_and_it_holds_no_connection(db_client, store_fake, role):
    saved(db_client)
    store_fake.share(store_fake.rows[0], "bob@example.com", "editor")
    store_fake.share(store_fake.rows[0], "dan@example.com", "executor")
    store_fake.share(store_fake.rows[0], "cara@example.com", "analyst")
    store_fake.share(store_fake.rows[0], "vic@example.com", "viewer")
    response = call(db_client, "GET", f"{BASE}/download{AS}", TOKENS[role])
    assert response.status_code == 200 and response.json()["dag_id"] == "My Workflow"
    assert PASSWORD not in response.text


def test_no_collaborator_can_delete_the_workflow(client, shared, store_fake, tmp_path):
    for role in TOKENS:
        # They can see it, so they are told they may not; naming it without the owner finds nothing.
        assert call(client, "DELETE", f"{BASE}{AS}", TOKENS[role]).status_code == 403
        assert call(client, "DELETE", BASE, TOKENS[role]).status_code == 404
    assert len(store_fake.rows) == 1 and dag_files(tmp_path)


PAUSE = {"editor": 200, "executor": 200, "analyst": 403, "viewer": 403}


@pytest.mark.parametrize("role", PAUSE)
def test_whoever_may_run_it_may_pause_its_schedule(client, shared, airflow, role):
    assert execute(client, schedule="0 9 * * *").status_code == 200
    response = call(client, "POST", f"{BASE}/schedule/pause{AS}", TOKENS[role])
    assert response.status_code == PAUSE[role]
    assert airflow.pauses == ([(OWNER_DAG, True)] if PAUSE[role] == 200 else [])


def test_the_log_of_a_collaborators_change_names_the_workflow_and_never_its_values(client, shared, caplog):
    body = payload(dag_id="My Workflow")
    body["tasks"][0]["config"][0]["value"] = "patients-with-a-diagnosis.csv"
    with caplog.at_level(logging.DEBUG):
        call(client, "PUT", f"{BASE}{AS}", BOB, json=body)
    assert "my_workflow" in caplog.text and "patients-with-a-diagnosis" not in caplog.text


# --- execution logs are not for every role --------------------------------------------------------

LOGS = {"editor": True, "executor": True, "analyst": False, "viewer": False}


@pytest.mark.parametrize("role", LOGS)
def test_how_a_workflow_last_ran_is_shown_only_to_the_roles_that_may_see_its_logs(client, shared, store_fake, role):
    store_fake.rows[0].update(status="success", last_run="2026-10-19T10:00:00+00:00")
    detail = call(client, "GET", f"{BASE}{AS}", TOKENS[role]).json()
    listed = call(client, "GET", "/api/shared", TOKENS[role]).json()[0]
    for body in (detail, listed):
        assert (body["status"] == "success") is LOGS[role] and (body["last_run"] is not None) is LOGS[role]


def test_the_owner_sees_how_it_ran(client, shared, store_fake):
    store_fake.rows[0].update(status="success")
    assert client.get(BASE, headers=bearer(ALICE)).json()["status"] == "success"


def test_whether_the_schedule_is_paused_is_shown_only_to_the_roles_that_may_see_the_logs(client, shared, airflow):
    assert execute(client, schedule="0 9 * * *").status_code == 200
    assert call(client, "GET", f"{BASE}{AS}", BOB).json()["paused"] is False
    assert call(client, "GET", f"{BASE}{AS}", CARA).json()["paused"] is None
    assert call(client, "GET", f"{BASE}{AS}", CARA).json()["schedule"] == "0 9 * * *", "the schedule is structure's neighbour, not a log"

