"""Workflows that belong to an organization, and who may do what to them.

An organization's workflow is in the organization's namespace - its DAG, its connections and its files -
whoever made it. The organization role decides who may make workflows and who may open any of them; each
person's access to one workflow is the role they were given on it. These tests drive the routes against a
store that behaves as the database does (the migration is tested against the real database separately).
"""

from __future__ import annotations

import logging

import pytest

from fake_organizations import FakeOrganizations
from test_workflow_routes import (  # noqa: F401  (fixtures and helpers are shared with the file they belong to)
    ALICE, ALICE_ID, BOB, BOB_ID, PASSWORD, airflow, bearer, connection_task, dag_files, execution, make_client,
    payload, storage, store_fake, token_for, upload,
)

CARA_ID, DAN_ID, VIC_ID, EVE_ID, OUT_ID = (f"{n}{n}{n}{n}{n}{n}{n}{n}-0000-0000-0000-000000000000" for n in "34567")
CARA, DAN, VIC, EVE, OUT = (
    token_for(i, f"{n}@example.com")
    for i, n in ((CARA_ID, "cara"), (DAN_ID, "dan"), (VIC_ID, "vic"), (EVE_ID, "eve"), (OUT_ID, "out"))
)
# alice owns the organization; bob is an admin, cara a manager, dan and eve members, vic a viewer; out is no one's.
PEOPLE = {
    "owner": ALICE, "admin": BOB, "manager": CARA, "member": DAN, "other member": EVE, "viewer": VIC, "outsider": OUT,
}
MEMBERS = {"bob@example.com": "admin", "cara@example.com": "manager", "dan@example.com": "member",
           "eve@example.com": "member", "vic@example.com": "viewer"}


@pytest.fixture
def orgs(monkeypatch, store_fake):
    fake = FakeOrganizations()
    monkeypatch.setattr("api.main.OrganizationStore", lambda base, key: fake)
    store_fake.directory = fake
    return fake


@pytest.fixture
def org(orgs):
    row = orgs.seed(ALICE_ID, "alice@example.com", "Acme")
    for email, role in MEMBERS.items():
        orgs.enroll(row, email, role)
    return row


@pytest.fixture
def client(org, make_client):
    with make_client() as test_client:
        yield test_client


def namespace(org) -> str:
    return org["id"]


def dag_of(org, slug="my_workflow") -> str:
    return f"user_{org['id'].replace('-', '_')}_{slug}"


def base(slug="my_workflow") -> str:
    return f"/api/workflows/{slug}"


def at(org) -> str:
    return f"?owner={org['id']}"


def call(client, method, path, token, **kwargs):
    return client.request(method, path, headers=bearer(token), **kwargs)


def make(client, org, token=DAN, name="My Workflow", **overrides):
    return client.post(f"/api/workflows/new?organization={org['id']}", json=payload(dag_id=name, **overrides), headers=bearer(token))


@pytest.fixture
def made(client, org, store_fake):
    """A workflow dan made for the organization."""
    assert make(client, org).status_code == 200
    return store_fake.rows[0]


# --- making one ----------------------------------------------------------------------------------


@pytest.mark.parametrize("who", ["owner", "admin", "manager", "member"])
def test_whoever_may_make_workflows_makes_one_in_the_organizations_namespace(client, org, store_fake, tmp_path, who):
    response = make(client, org, PEOPLE[who])

    assert response.status_code == 200, response.text
    assert response.json()["dag_id"] == dag_of(org)
    [row] = store_fake.rows
    assert row["organization_id"] == org["id"] and row["namespace_id"] == org["id"]
    [written] = dag_files(tmp_path)
    assert org["id"].replace("-", "_") in str(written)


def test_the_person_who_made_it_is_recorded_and_it_is_not_in_their_own_namespace(client, org, store_fake):
    make(client, org, DAN)
    assert store_fake.rows[0]["user_id"] == DAN_ID
    assert client.get(base(), headers=bearer(DAN)).status_code == 404, "without ?owner= it is not their own"


def test_a_viewer_of_the_organization_cannot_make_one(client, org, store_fake, tmp_path):
    response = make(client, org, VIC)
    assert response.status_code == 403
    assert store_fake.rows == [] and dag_files(tmp_path) == []


def test_someone_outside_the_organization_finds_nothing_to_make_one_in(client, org, store_fake, tmp_path):
    assert make(client, org, OUT).status_code == 404
    assert store_fake.rows == [] and dag_files(tmp_path) == []


def test_an_organization_that_does_not_exist_is_the_same_answer(client, org):
    missing = {"id": "00000000-0000-0000-0000-00000000ffff"}
    assert make(client, missing, ALICE).status_code == 404


@pytest.mark.parametrize("organization", ["nobody", "1234", "../x"])
def test_an_organization_that_is_not_an_id_is_refused(client, organization):
    response = client.post(f"/api/workflows/new?organization={organization}", json=payload(), headers=bearer(ALICE))
    assert response.status_code == 422


def test_a_name_is_taken_for_the_whole_organization_but_not_against_the_persons_own(client, org, store_fake):
    assert make(client, org, DAN).status_code == 200
    taken = make(client, org, EVE)
    assert taken.status_code == 409 and "organization" in taken.json()["detail"]
    # The same name is free in the person's own namespace, and the other way round.
    assert client.post("/api/workflows/new", json=payload(), headers=bearer(DAN)).status_code == 200
    assert len(store_fake.rows) == 2


def test_a_workflow_for_an_organization_is_not_in_the_persons_own_list(client, org):
    make(client, org, DAN)
    client.post("/api/workflows/new", json=payload(dag_id="Mine"), headers=bearer(DAN))
    assert [w["slug"] for w in client.get("/api/workflows/all", headers=bearer(DAN)).json()] == ["mine"]


def test_a_workflow_that_cannot_be_compiled_is_taken_back_by_the_person_who_made_it(client, org, store_fake, monkeypatch):
    """The creator cannot delete a workflow, except one left exactly as it was first saved."""

    def refuse(*args, **kwargs):
        raise OSError("read-only")

    monkeypatch.setattr("api.routes.workflows.generate_dag", refuse)
    assert make(client, org, DAN).status_code == 500
    assert store_fake.rows == []


# --- connections ---------------------------------------------------------------------------------


@pytest.fixture
def db_client(org, make_client):
    with make_client(database_allowed_hosts=("10.20.0.0/16",)) as test_client:
        yield test_client


def with_connection(client, org, token):
    body = payload(dag_id="With Connection")
    body["tasks"].append(connection_task())
    return client.post(f"/api/workflows/new?organization={org['id']}", json=body, headers=bearer(token))


@pytest.mark.parametrize("who", ["manager", "member"])
def test_only_the_owner_and_admins_set_up_the_connections_every_workflow_of_the_organization_runs_with(db_client, org, airflow, store_fake, who):
    refused = with_connection(db_client, org, PEOPLE[who])
    assert refused.status_code == 403 and "owner and admins" in refused.json()["detail"]
    assert airflow.connections == [] and store_fake.rows == []
    assert PASSWORD not in refused.text


@pytest.mark.parametrize("who", ["owner", "admin"])
def test_a_connection_set_up_by_the_owner_or_an_admin_is_the_organizations_not_theirs(db_client, org, airflow, who):
    assert with_connection(db_client, org, PEOPLE[who]).status_code == 200
    assert [c["connection_id"] for c in airflow.connections] == [f"user_{org['id'].replace('-', '_')}__omop"]


def test_a_member_uses_the_organizations_connection_by_name(client, org, airflow):
    body = payload(dag_id="Uses It")
    body["tasks"].append(connection_task(host="", schema="", login="", password=""))
    assert client.post(f"/api/workflows/new?organization={org['id']}", json=body, headers=bearer(DAN)).status_code == 200
    assert airflow.connections == []


# --- opening one ---------------------------------------------------------------------------------


def test_the_person_who_made_it_is_its_owner_but_cannot_delete_it(client, org, made):
    body = client.get(base() + at(org), headers=bearer(DAN)).json()
    assert body["role"] == "owner" and body["owner_id"] == org["id"] and body["created_by"] == DAN_ID
    assert body["organization"] == {"id": org["id"], "name": "Acme"}
    assert body["permissions"]["delete"] is False and body["permissions"]["request_deletion"] is True
    assert body["permissions"]["structure"] and body["permissions"]["share"]


@pytest.mark.parametrize("who", ["owner", "admin"])
def test_the_owner_and_admins_open_every_workflow_of_the_organization_and_may_do_anything(client, org, made, who):
    body = client.get(base() + at(org), headers=bearer(PEOPLE[who])).json()
    assert body["role"] == "owner" and all(v for k, v in body["permissions"].items() if k != "request_deletion")


def test_a_manager_may_read_it_and_manage_who_has_a_role_but_nothing_else(client, org, made):
    body = client.get(base() + at(org), headers=bearer(CARA)).json()
    assert body["role"] == "viewer"
    assert body["permissions"]["view"] and body["permissions"]["share"]
    assert not any(body["permissions"][c] for c in ("run", "structure", "delete", "results", "logs"))


@pytest.mark.parametrize("who", ["other member", "viewer", "outsider"])
def test_everyone_else_finds_nothing_until_they_are_given_a_role(client, org, made, who):
    assert call(client, "GET", base() + at(org), PEOPLE[who]).status_code == 404


def test_a_workflow_is_asked_for_in_the_namespace_that_has_it(client, org, made):
    # The organization's id is the namespace; the creator's own id is not.
    assert call(client, "GET", base() + f"?owner={DAN_ID}", DAN).status_code == 404


# --- giving roles ----------------------------------------------------------------------------


def give(client, org, token, email, role, slug="my_workflow"):
    return call(client, "POST", f"/api/workflows/{slug}/collaborators{at(org)}", token, json={"email": email, "role": role})


def test_the_same_person_has_a_different_role_on_each_workflow(client, org, store_fake):
    make(client, org, DAN, "First")
    make(client, org, DAN, "Second")
    assert give(client, org, DAN, "eve@example.com", "viewer", "first").status_code == 201
    assert give(client, org, DAN, "eve@example.com", "analyst", "second").status_code == 201

    first = client.get(base("first") + at(org), headers=bearer(EVE)).json()
    second = client.get(base("second") + at(org), headers=bearer(EVE)).json()
    assert (first["role"], second["role"]) == ("viewer", "analyst")


def test_a_role_given_lets_that_person_in_and_to_exactly_what_the_role_allows(client, org, made):
    assert give(client, org, DAN, "eve@example.com", "executor").status_code == 201
    body = client.get(base() + at(org), headers=bearer(EVE)).json()
    assert body["role"] == "executor" and body["permissions"]["run"] and not body["permissions"]["structure"]
    assert body["permissions"]["share"] is False and body["permissions"]["delete"] is False


def test_an_organization_workflow_is_shared_only_with_people_who_belong_to_the_organization(client, org, made, store_fake):
    for address in ("out@example.com", "nobody@example.org"):
        assert give(client, org, DAN, address, "viewer").status_code == 422
    assert store_fake.rows[0]["workflow_collaborators"] == []


def test_a_viewer_of_the_organization_can_only_be_given_viewing(client, org, made):
    assert give(client, org, DAN, "vic@example.com", "editor").status_code == 422
    assert give(client, org, DAN, "vic@example.com", "viewer").status_code == 201


def test_raising_a_viewer_of_the_organization_above_viewing_is_refused_when_changing_a_role_too(client, org, made):
    entry = give(client, org, DAN, "vic@example.com", "viewer").json()["id"]
    response = call(client, "PUT", f"/api/workflows/my_workflow/collaborators/{entry}{at(org)}", DAN, json={"role": "executor"})
    assert response.status_code == 422


@pytest.mark.parametrize("who", ["manager", "admin", "owner"])
def test_a_manager_an_admin_and_the_owner_manage_the_roles_on_every_workflow_of_the_organization(client, org, made, who):
    token = PEOPLE[who]
    added = give(client, org, token, "eve@example.com", "editor")
    assert added.status_code == 201, added.text
    entry = added.json()["id"]
    listed = call(client, "GET", f"/api/workflows/my_workflow/collaborators{at(org)}", token).json()["collaborators"]
    assert [e["email"] for e in listed] == ["eve@example.com"]
    assert call(client, "PUT", f"/api/workflows/my_workflow/collaborators/{entry}{at(org)}", token, json={"role": "viewer"}).status_code == 200
    assert call(client, "DELETE", f"/api/workflows/my_workflow/collaborators/{entry}{at(org)}", token).status_code == 200


def test_a_manager_cannot_give_themselves_a_role(client, org, made):
    assert give(client, org, CARA, "cara@example.com", "editor").status_code == 422


@pytest.mark.parametrize("who", ["viewer", "other member", "outsider"])
def test_nobody_else_manages_the_roles_of_a_workflow_they_were_not_made_the_owner_of(client, org, made, who):
    assert give(client, org, PEOPLE[who], "eve@example.com", "viewer").status_code == 404


def test_someone_given_a_role_can_give_it_up_but_not_manage_the_list(client, org, made):
    entry = give(client, org, DAN, "eve@example.com", "editor").json()["id"]
    assert give(client, org, EVE, "vic@example.com", "viewer").status_code == 403
    assert call(client, "DELETE", f"/api/workflows/my_workflow/collaborators/{entry}{at(org)}", EVE).status_code == 200
    assert call(client, "GET", base() + at(org), EVE).status_code == 404


# --- what a role then allows -------------------------------------------------------------------


def test_an_executor_runs_it_in_the_organizations_namespace(client, org, made, airflow):
    give(client, org, DAN, "eve@example.com", "executor")
    response = client.post(f"/api/workflows/my_workflow/execute{at(org)}", json=execution(), headers=bearer(EVE))
    assert response.status_code == 200, response.text
    assert airflow.triggered == [dag_of(org)]


def test_an_editor_changes_its_structure_and_it_is_recompiled_for_the_organization(client, org, made, tmp_path):
    give(client, org, DAN, "eve@example.com", "editor")
    body = payload()
    body["tasks"][0]["config"][0]["value"] = "other.csv"
    assert client.put(base() + at(org), json=body, headers=bearer(EVE)).status_code == 200
    [written] = dag_files(tmp_path)
    assert org["id"].replace("-", "_") in str(written) and "other.csv" in written.read_text()


def test_a_manager_with_no_role_cannot_run_or_change_it(client, org, made, airflow):
    assert client.post(f"/api/workflows/my_workflow/execute{at(org)}", json=execution(), headers=bearer(CARA)).status_code == 403
    assert client.put(base() + at(org), json=payload(), headers=bearer(CARA)).status_code == 403
    assert airflow.triggered == []


# --- deleting ------------------------------------------------------------------------------------


def test_the_person_who_made_it_cannot_delete_it(client, org, made, store_fake, tmp_path):
    assert call(client, "DELETE", base() + at(org), DAN).status_code == 403
    assert len(store_fake.rows) == 1 and dag_files(tmp_path)


def test_they_ask_for_it_to_be_deleted_and_an_admin_agrees(client, org, made, store_fake, tmp_path):
    asked = call(client, "POST", base() + "/deletion-request" + at(org), DAN)
    assert asked.status_code == 200 and asked.json()["deletion_requested_at"]
    assert client.get(base() + at(org), headers=bearer(BOB)).json()["deletion_requested_at"]

    assert call(client, "DELETE", base() + at(org), BOB).status_code == 200
    assert store_fake.rows == [] and dag_files(tmp_path) == []


def test_an_admin_can_turn_the_request_down_and_the_workflow_stays(client, org, made, store_fake):
    call(client, "POST", base() + "/deletion-request" + at(org), DAN)
    assert call(client, "DELETE", base() + "/deletion-request" + at(org), BOB).status_code == 200
    assert store_fake.rows[0]["deletion_requested_at"] is None and len(store_fake.rows) == 1


def test_the_person_who_asked_can_take_the_request_back(client, org, made, store_fake):
    call(client, "POST", base() + "/deletion-request" + at(org), DAN)
    assert call(client, "DELETE", base() + "/deletion-request" + at(org), DAN).status_code == 200
    assert store_fake.rows[0]["deletion_requested_at"] is None


@pytest.mark.parametrize("who", ["manager", "viewer", "outsider", "other member"])
def test_nobody_else_asks_for_it_to_be_deleted(client, org, made, store_fake, who):
    assert call(client, "POST", base() + "/deletion-request" + at(org), PEOPLE[who]).status_code in (403, 404)
    assert store_fake.rows[0]["deletion_requested_at"] is None


def test_an_editor_given_a_role_cannot_ask_for_it_either(client, org, made, store_fake):
    give(client, org, DAN, "eve@example.com", "editor")
    assert call(client, "POST", base() + "/deletion-request" + at(org), EVE).status_code == 403
    assert call(client, "DELETE", base() + "/deletion-request" + at(org), EVE).status_code == 403
    assert call(client, "DELETE", base() + at(org), EVE).status_code == 403
    assert store_fake.rows[0]["deletion_requested_at"] is None and len(store_fake.rows) == 1


def test_an_owner_deletes_one_without_it_having_been_asked_for(client, org, made, store_fake):
    assert call(client, "DELETE", base() + at(org), ALICE).status_code == 200 and store_fake.rows == []


def test_a_personal_workflow_is_deleted_by_its_owner_and_is_not_put_up_for_deletion(client, store_fake):
    client.post("/api/workflows/new", json=payload(), headers=bearer(DAN))
    assert call(client, "POST", base() + "/deletion-request", DAN).status_code == 409
    assert call(client, "DELETE", base(), DAN).status_code == 200 and store_fake.rows == []


def test_a_workflow_whose_dag_cannot_be_removed_is_kept(client, org, made, store_fake, monkeypatch):
    def refuse(*args, **kwargs):
        raise OSError("read-only")

    monkeypatch.setattr("api.routes.workflows.remove_dag", refuse)
    assert call(client, "DELETE", base() + at(org), BOB).status_code == 500
    assert len(store_fake.rows) == 1


# --- the list ------------------------------------------------------------------------------------


def listed(client, token):
    return {w["slug"]: w for w in client.get("/api/organization-workflows", headers=bearer(token)).json()}


def test_the_list_holds_the_workflows_a_person_has_a_way_into_and_nothing_else(client, org, made):
    give(client, org, DAN, "eve@example.com", "viewer")
    make(client, org, DAN, "Private")
    client.post("/api/workflows/new", json=payload(dag_id="Personal"), headers=bearer(DAN))

    assert set(listed(client, DAN)) == {"my_workflow", "private"}
    assert set(listed(client, ALICE)) == set(listed(client, BOB)) == set(listed(client, CARA)) == {"my_workflow", "private"}
    assert set(listed(client, EVE)) == {"my_workflow"}
    assert listed(client, VIC) == listed(client, OUT) == {}


def test_each_entry_says_whose_it_is_what_the_caller_may_do_and_whether_deletion_was_asked_for(client, org, made):
    call(client, "POST", base() + "/deletion-request" + at(org), DAN)
    entry = listed(client, BOB)["my_workflow"]
    assert entry["organization"] == {"id": org["id"], "name": "Acme"}
    assert entry["owner_id"] == org["id"] and entry["created_by"] == DAN_ID and entry["deletion_requested_at"]
    assert entry["role"] == "owner" and entry["permissions"]["delete"] is True


def test_how_it_last_ran_is_shown_only_to_roles_that_may_see_the_logs(client, org, made, store_fake):
    store_fake.rows[0]["status"] = "success"
    give(client, org, DAN, "eve@example.com", "analyst")
    assert listed(client, DAN)["my_workflow"]["status"] == "success"
    assert listed(client, EVE)["my_workflow"]["status"] is None


def test_the_list_needs_a_signed_in_user(client):
    assert client.get("/api/organization-workflows").status_code == 401


def test_a_workflow_an_organization_has_is_not_in_the_shared_list(client, org, made):
    give(client, org, DAN, "eve@example.com", "viewer")
    assert client.get("/api/shared", headers=bearer(EVE)).json() == []


# --- files -----------------------------------------------------------------------------------------


@pytest.mark.parametrize("who", ["owner", "admin", "manager", "member"])
def test_a_file_for_an_organization_lands_in_its_folder_with_the_callers_own_token(client, org, storage, who):
    response = client.post(
        f"/api/workflows/file_input?organization={org['id']}",
        files={"file": ("data.csv", b"a,b\n1,2\n", "text/csv")},
        headers=bearer(PEOPLE[who]),
    )
    assert response.status_code == 200, response.text
    request = storage.requests[0]
    assert request.url.path == f"/storage/v1/object/user-uploads/uploads/{org['id']}/data.csv"
    assert request.headers["authorization"] == f"Bearer {PEOPLE[who]}"


@pytest.mark.parametrize("who, status", [("viewer", 403), ("outsider", 404)])
def test_nobody_else_puts_a_file_in_an_organizations_folder(client, org, storage, who, status):
    response = client.post(
        f"/api/workflows/file_input?organization={org['id']}",
        files={"file": ("data.csv", b"a,b\n1,2\n", "text/csv")},
        headers=bearer(PEOPLE[who]),
    )
    assert response.status_code == status and storage.requests == []


def test_a_file_without_an_organization_is_still_the_callers_own(client, storage):
    assert upload(client, token=DAN).status_code == 200
    assert storage.requests[0].url.path.endswith(f"/uploads/{DAN_ID}/data.csv")


# --- copying ---------------------------------------------------------------------------------------


def test_a_copy_is_the_callers_own_unless_they_name_an_organization(client, org, made, store_fake):
    give(client, org, DAN, "eve@example.com", "analyst")
    copy = client.post(base() + "/copy" + at(org), headers=bearer(EVE))
    assert copy.status_code == 200 and store_fake.rows[1]["organization_id"] is None
    assert store_fake.rows[1]["user_id"] == EVE_ID


def test_a_copy_can_be_made_for_an_organization_the_caller_may_make_workflows_in(client, org, made, store_fake):
    give(client, org, DAN, "eve@example.com", "analyst")
    copy = client.post(base() + f"/copy?owner={org['id']}&organization={org['id']}", headers=bearer(EVE))
    assert copy.status_code == 200 and store_fake.rows[1]["organization_id"] == org["id"]


# --- what is logged --------------------------------------------------------------------------------


def test_the_log_names_the_workflow_and_the_namespace_never_its_values(client, org, caplog):
    body = payload(dag_id="Logged")
    body["tasks"][0]["config"][0]["value"] = "patients-with-a-diagnosis.csv"
    with caplog.at_level(logging.DEBUG):
        client.post(f"/api/workflows/new?organization={org['id']}", json=body, headers=bearer(DAN))
    assert "patients-with-a-diagnosis" not in caplog.text and PASSWORD not in caplog.text
