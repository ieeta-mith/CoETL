"""Organizations, the people in them, and handing one over, through the routes.

Every check here is made twice over in the real thing: by the role table in the API, and by the policies
in the database. These tests are about the API's half, against a store that behaves as the database
does (`fake_organizations.py`, whose rules are written from the migration, not from the API's table).
"""

from __future__ import annotations

import logging

import pytest

from fake_organizations import FakeOrganizations
from test_workflow_routes import (  # noqa: F401  (fixtures and helpers are shared with the file they belong to)
    ALICE, ALICE_ID, BOB, airflow, bearer, make_client, storage, store_fake, token_for,
)

CARA_ID, DAN_ID, VIC_ID, OUT_ID = (f"{n}{n}{n}{n}{n}{n}{n}{n}-0000-0000-0000-000000000000" for n in "3456")
CARA, DAN, VIC, OUT = (token_for(i, f"{n}@example.com") for i, n in ((CARA_ID, "cara"), (DAN_ID, "dan"), (VIC_ID, "vic"), (OUT_ID, "out")))

# Alice owns it; the others hold the role their token is named for.
TOKENS = {"owner": ALICE, "admin": BOB, "manager": CARA, "member": DAN, "viewer": VIC, "outsider": OUT}
PEOPLE = {"bob@example.com": "admin", "cara@example.com": "manager", "dan@example.com": "member", "vic@example.com": "viewer"}
GRANTABLE = ["admin", "manager", "member", "viewer"]


@pytest.fixture
def orgs(monkeypatch):
    fake = FakeOrganizations()
    monkeypatch.setattr("api.main.OrganizationStore", lambda base, key: fake)
    return fake


@pytest.fixture
def client(make_client, orgs):
    """The application, started after the store has been replaced, which is when it picks the store up."""
    with make_client() as test_client:
        yield test_client


@pytest.fixture
def org(client, orgs):
    """Alice's organization, with one person in each role."""
    row = orgs.seed(ALICE_ID, "alice@example.com")
    for email, role in PEOPLE.items():
        orgs.enroll(row, email, role)
    return row


def call(client, method, path, who, **kwargs):
    return client.request(method, path, headers=bearer(TOKENS[who]), **kwargs)


def url(row, tail=""):
    return f"/api/organizations/{row['id']}{tail}"


def entry_of(row, email):
    return next(e["id"] for e in row["organization_members"] if e["email"] == email)


# --- who is asking ----------------------------------------------------------------------------


@pytest.mark.parametrize(("method", "tail", "body"), [
    ("GET", "", None), ("PUT", "", {"name": "x"}), ("DELETE", "", None),
    ("POST", "/members", {"email": "a@example.com", "role": "viewer"}), ("PUT", "/members/1", {"role": "viewer"}),
    ("DELETE", "/members/1", None), ("POST", "/transfer", {"entry": 1}), ("DELETE", "/transfer", None),
    ("POST", "/transfer/accept", None),
])
def test_every_route_needs_a_signed_in_user(client, org, method, tail, body):
    assert client.request(method, url(org, tail), json=body).status_code == 401
    assert client.get("/api/organizations").status_code == 401
    assert client.post("/api/organizations", json={"name": "x"}).status_code == 401


def test_an_id_that_is_not_an_id_is_refused_before_anything_is_asked(client, orgs):
    assert client.get("/api/organizations/not-an-id", headers=bearer(ALICE)).status_code == 422
    assert orgs.calls == []


# --- making and listing --------------------------------------------------------------------------


def test_whoever_makes_an_organization_owns_it(client, orgs):
    response = client.post("/api/organizations", json={"name": "  Acme  ", "description": "  A group  "}, headers=bearer(ALICE))
    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "Acme" and body["description"] == "A group"
    assert body["role"] == "owner" and body["owner_email"] == "alice@example.com"
    assert body["permissions"]["delete"] and body["can_grant"] == GRANTABLE and body["member_count"] == 1
    assert orgs.rows[0]["owner_id"] == ALICE_ID


@pytest.mark.parametrize("body", [{}, {"name": ""}, {"name": "   "}, {"name": "x" * 101}, {"name": "a", "description": "d" * 501}])
def test_an_organization_that_is_not_one_is_refused(client, orgs, body):
    assert client.post("/api/organizations", json=body, headers=bearer(ALICE)).status_code == 422
    assert orgs.rows == []


def test_a_blank_description_is_no_description(client, orgs):
    body = client.post("/api/organizations", json={"name": "Acme", "description": "   "}, headers=bearer(ALICE)).json()
    assert body["description"] is None


def test_the_list_is_the_organizations_the_caller_is_in_with_their_role_in_each(client, org, orgs):
    other = orgs.seed(OUT_ID, "out@example.com", "Other")
    orgs.enroll(other, "alice@example.com", "viewer")
    mine = {o["name"]: o for o in client.get("/api/organizations", headers=bearer(ALICE)).json()}
    assert {n: o["role"] for n, o in mine.items()} == {"Acme": "owner", "Other": "viewer"}
    assert mine["Other"]["permissions"]["view_workflows"] and not mine["Other"]["permissions"]["create_workflows"]
    assert client.get("/api/organizations", headers=bearer(token_for("77777777-0000-0000-0000-000000000000", "no@example.com"))).json() == []


@pytest.mark.parametrize(("who", "role", "grants", "count"), [
    ("owner", "owner", GRANTABLE, 5), ("admin", "admin", GRANTABLE, 5), ("manager", "manager", ["member", "viewer"], 5),
    ("member", "member", [], None), ("viewer", "viewer", [], None),
])
def test_each_role_is_shown_what_it_may_do_and_how_many_people_are_in_it_only_if_it_manages_them(client, org, who, role, grants, count):
    [mine] = call(client, "GET", "/api/organizations", who).json()
    assert mine["role"] == role and mine["can_grant"] == grants and mine["member_count"] == count
    assert mine["owner_email"] == "alice@example.com"


# --- reading one ----------------------------------------------------------------------------------


@pytest.mark.parametrize("who", ["owner", "admin", "manager"])
def test_those_who_manage_people_see_everyone_with_the_owner_first(client, org, who):
    body = call(client, "GET", url(org), who).json()
    assert [m["role"] for m in body["members"]] == ["owner", "admin", "manager", "member", "viewer"]
    assert body["members"][0] == {"id": None, "email": "alice@example.com", "role": "owner", "invited_by_email": None, "created_at": org["created_at"]}
    assert all(set(m) == {"id", "email", "role", "invited_by_email", "created_at"} for m in body["members"])


@pytest.mark.parametrize("who", ["member", "viewer"])
def test_everyone_else_is_shown_the_organization_and_not_who_is_in_it(client, org, who):
    body = call(client, "GET", url(org), who).json()
    assert body["members"] is None and body["member_count"] is None
    assert body["entry_id"] == entry_of(org, f"{'dan' if who == 'member' else 'vic'}@example.com")


def test_someone_who_is_not_in_it_cannot_tell_it_from_one_that_does_not_exist(client, org):
    missing = call(client, "GET", "/api/organizations/99999999-9999-9999-9999-999999999999", "outsider")
    hidden = call(client, "GET", url(org), "outsider")
    assert missing.status_code == hidden.status_code == 404 and missing.json() == hidden.json()
    for method, tail, body in (("PUT", "", {"name": "x"}), ("DELETE", "", None), ("POST", "/members", {"email": "a@example.com", "role": "viewer"}),
                               ("PUT", "/members/1", {"role": "viewer"}), ("DELETE", "/members/1", None), ("POST", "/transfer/accept", None)):
        assert call(client, method, url(org, tail), "outsider", json=body).status_code == 404, (method, tail)


def test_the_id_may_be_in_capitals(client, org):
    assert client.get(f"/api/organizations/{org['id'].upper()}", headers=bearer(ALICE)).status_code == 200


# --- settings and deleting --------------------------------------------------------------------------


@pytest.mark.parametrize("who", ["owner", "admin"])
def test_the_owner_and_an_admin_change_the_settings(client, org, who):
    response = call(client, "PUT", url(org), who, json={"name": "  New name  ", "description": "About"})
    assert response.status_code == 200 and response.json()["name"] == "New name" and response.json()["description"] == "About"
    assert org["name"] == "New name"


def test_a_description_can_be_cleared_and_a_name_alone_leaves_it(client, org):
    org["description"] = "About"
    call(client, "PUT", url(org), "owner", json={"name": "Renamed"})
    assert org["description"] == "About"
    call(client, "PUT", url(org), "owner", json={"description": None})
    assert org["description"] is None and org["name"] == "Renamed"


@pytest.mark.parametrize("who", ["manager", "member", "viewer"])
def test_no_one_else_changes_the_settings(client, org, who):
    assert call(client, "PUT", url(org), who, json={"name": "Hijacked"}).status_code == 403
    assert org["name"] == "Acme"


@pytest.mark.parametrize("body", [{}, {"name": ""}, {"name": "   "}, {"name": "x" * 101}, {"description": "d" * 501}])
def test_settings_that_are_not_settings_are_refused(client, org, body):
    assert call(client, "PUT", url(org), "owner", json=body).status_code == 422
    assert org["name"] == "Acme"


def test_the_owner_deletes_the_organization(client, org, orgs):
    assert call(client, "DELETE", url(org), "owner").json() == {"status": "success"}
    assert orgs.rows == []


@pytest.mark.parametrize("who", ["admin", "manager", "member", "viewer"])
def test_no_one_but_the_owner_deletes_it(client, org, orgs, who):
    assert call(client, "DELETE", url(org), who).status_code == 403
    assert orgs.rows == [org]


# --- adding people -----------------------------------------------------------------------------------


@pytest.mark.parametrize(("who", "allowed"), [
    ("owner", GRANTABLE), ("admin", GRANTABLE), ("manager", ["member", "viewer"]), ("member", []), ("viewer", []),
])
def test_a_role_adds_only_the_roles_the_table_lets_it(client, org, who, allowed):
    for role in GRANTABLE:
        response = call(client, "POST", url(org, "/members"), who, json={"email": f"new-{role}@example.com", "role": role})
        assert response.status_code == (201 if role in allowed else 403), (who, role)
    assert sorted(e["role"] for e in org["organization_members"] if e["email"].startswith("new-")) == sorted(allowed)


def test_an_address_is_kept_in_lower_case_and_shown_without_who_else_it_was_for(client, org):
    response = call(client, "POST", url(org, "/members"), "owner", json={"email": "New.Person@Example.COM", "role": "member"})
    assert response.status_code == 201
    assert response.json()["email"] == "new.person@example.com"
    assert set(response.json()) == {"id", "email", "role", "invited_by_email", "created_at"}
    assert response.json()["invited_by_email"] == "alice@example.com"


def test_an_address_with_no_account_is_added_all_the_same(client, org):
    """Nothing looks an address up, so nothing can say whether it has an account."""
    first = call(client, "POST", url(org, "/members"), "owner", json={"email": "someone@example.com", "role": "viewer"})
    second = call(client, "POST", url(org, "/members"), "owner", json={"email": "nobody-at-all@example.org", "role": "viewer"})
    assert first.status_code == second.status_code == 201 and set(first.json()) == set(second.json())


@pytest.mark.parametrize("body", [
    {"email": "not-an-address", "role": "viewer"}, {"email": "a@example.com", "role": "owner"}, {"email": "a@example.com", "role": "god"},
    {"email": "a@example.com"}, {"role": "viewer"},
])
def test_an_invitation_that_is_not_one_is_refused(client, org, body):
    assert call(client, "POST", url(org, "/members"), "owner", json=body).status_code == 422
    assert len(org["organization_members"]) == 4


@pytest.mark.parametrize("who", ["owner", "admin"])
def test_the_owner_is_not_added_to_their_own_organization_and_no_one_adds_themself(client, org, who):
    assert call(client, "POST", url(org, "/members"), who, json={"email": "ALICE@example.com", "role": "member"}).status_code == 422
    assert call(client, "POST", url(org, "/members"), who, json={"email": f"{'alice' if who == 'owner' else 'bob'}@example.com", "role": "member"}).status_code in (422, 409)
    assert len(org["organization_members"]) == 4


def test_the_same_address_twice_is_a_conflict(client, org):
    assert call(client, "POST", url(org, "/members"), "manager", json={"email": "DAN@example.com", "role": "viewer"}).status_code == 409


def test_an_organization_holds_at_most_two_hundred_people(client, orgs):
    row = orgs.seed(ALICE_ID, "alice@example.com")
    for i in range(200):
        orgs.enroll(row, f"p{i}@example.com", "viewer")
    response = call(client, "POST", url(row, "/members"), "owner", json={"email": "p200@example.com", "role": "viewer"})
    assert response.status_code == 422 and "200" in response.json()["detail"]


def test_an_address_is_not_written_to_the_log(client, org, caplog):
    with caplog.at_level(logging.DEBUG):
        call(client, "POST", url(org, "/members"), "owner", json={"email": "private.person@example.com", "role": "member"})
        call(client, "DELETE", url(org, f"/members/{entry_of(org, 'private.person@example.com')}"), "owner")
    assert "private.person" not in caplog.text


# --- changing roles and removing people ---------------------------------------------------------------


@pytest.mark.parametrize(("actor", "target", "new", "status"), [
    ("owner", "vic", "admin", 200), ("owner", "bob", "viewer", 200), ("admin", "cara", "admin", 200), ("admin", "bob", "member", 200),
    ("admin", "dan", "manager", 200), ("manager", "vic", "member", 200), ("manager", "dan", "viewer", 200),
    ("manager", "vic", "manager", 403), ("manager", "vic", "admin", 403), ("manager", "cara", "member", 403), ("manager", "bob", "member", 403),
    ("member", "vic", "member", 404), ("viewer", "dan", "viewer", 404), ("member", "dan", "manager", 403), ("viewer", "vic", "admin", 403),
    ("outsider", "vic", "member", 404),
])
def test_a_role_moves_someone_only_between_roles_it_manages(client, org, actor, target, new, status):
    before = {e["email"]: e["role"] for e in org["organization_members"]}
    email = f"{target}@example.com"
    response = call(client, "PUT", url(org, f"/members/{entry_of(org, email)}"), actor, json={"role": new})
    assert response.status_code == status, response.text
    after = {e["email"]: e["role"] for e in org["organization_members"]}
    assert after == ({**before, email: new} if status == 200 else before)


def test_a_role_that_cannot_be_given_is_refused(client, org):
    entry = entry_of(org, "vic@example.com")
    for role in ("owner", "god", ""):
        assert call(client, "PUT", url(org, f"/members/{entry}"), "owner", json={"role": role}).status_code == 422


def test_an_entry_that_is_not_there_is_not_found(client, org):
    assert call(client, "PUT", url(org, "/members/9999"), "owner", json={"role": "viewer"}).status_code == 404
    assert call(client, "DELETE", url(org, "/members/9999"), "owner").status_code == 404


@pytest.mark.parametrize(("actor", "target", "status"), [
    ("owner", "bob", 200), ("owner", "vic", 200), ("admin", "cara", 200), ("admin", "bob", 200),
    ("manager", "dan", 200), ("manager", "vic", 200), ("manager", "bob", 403), ("manager", "cara", 200),
    ("member", "vic", 404), ("viewer", "dan", 404), ("outsider", "vic", 404),
])
def test_a_role_removes_only_the_people_it_manages_and_anyone_may_leave(client, org, actor, target, status):
    email = f"{target}@example.com"
    response = call(client, "DELETE", url(org, f"/members/{entry_of(org, email)}"), actor)
    assert response.status_code == status, response.text
    assert (email not in [e["email"] for e in org["organization_members"]]) == (status == 200)


def test_a_manager_cannot_remove_another_manager(client, org, orgs):
    orgs.enroll(org, "second.manager@example.com", "manager")
    entry = entry_of(org, "second.manager@example.com")
    assert call(client, "DELETE", url(org, f"/members/{entry}"), "manager").status_code == 403
    assert call(client, "DELETE", url(org, f"/members/{entry}"), "admin").status_code == 200


@pytest.mark.parametrize("who", ["member", "viewer"])
def test_a_person_gives_up_their_own_place_and_no_longer_sees_the_organization(client, org, who):
    email = f"{'dan' if who == 'member' else 'vic'}@example.com"
    mine = call(client, "GET", url(org), who).json()["entry_id"]
    assert call(client, "DELETE", url(org, f"/members/{mine}"), who).status_code == 200
    assert call(client, "GET", url(org), who).status_code == 404
    assert email not in [e["email"] for e in org["organization_members"]]


def test_the_owner_has_no_place_to_remove(client, org):
    """An owner is handed over, never removed: no entry names them."""
    assert all(e["role"] != "owner" for e in org["organization_members"])
    assert call(client, "DELETE", url(org, "/members/0"), "owner").status_code == 422


# --- handing it over ------------------------------------------------------------------------------------


def test_the_owner_offers_it_to_a_member_and_that_member_takes_it(client, org):
    dan = entry_of(org, "dan@example.com")
    offered = call(client, "POST", url(org, "/transfer"), "owner", json={"entry": dan})
    assert offered.status_code == 200
    assert offered.json()["transfer"] == {"pending": True, "to": "dan@example.com", "to_me": False}

    seen_by_dan = call(client, "GET", url(org), "member").json()
    assert seen_by_dan["transfer"] == {"pending": True, "to": "dan@example.com", "to_me": True}
    assert seen_by_dan["members"] is None, "the member is told it is theirs to take, and not who else is in it"
    assert call(client, "GET", url(org), "viewer").json()["transfer"] == {"pending": True, "to": None, "to_me": False}
    assert call(client, "GET", url(org), "owner").json()["role"] == "owner", "nothing has changed hands yet"

    taken = call(client, "POST", url(org, "/transfer/accept"), "member")
    assert taken.status_code == 200
    body = taken.json()
    assert body["role"] == "owner" and body["owner_email"] == "dan@example.com" and body["transfer"]["pending"] is False
    assert body["permissions"]["delete"]
    assert org["owner_id"] == DAN_ID

    roles = {m["email"]: m["role"] for m in body["members"]}
    assert roles["alice@example.com"] == "admin", "the one who gave it up stays on as an admin"
    assert roles["dan@example.com"] == "owner" and len([r for r in roles.values() if r == "owner"]) == 1
    assert call(client, "DELETE", url(org), "owner").status_code == 403, "Alice is an admin now"
    assert call(client, "DELETE", url(org), "member").status_code == 200, "and Dan owns it"


def test_an_offer_can_be_taken_back(client, org):
    call(client, "POST", url(org, "/transfer"), "owner", json={"entry": entry_of(org, "dan@example.com")})
    assert call(client, "DELETE", url(org, "/transfer"), "owner").json()["transfer"]["pending"] is False
    assert call(client, "POST", url(org, "/transfer/accept"), "member").status_code == 404


@pytest.mark.parametrize("who", ["admin", "manager", "member", "viewer"])
def test_only_the_owner_makes_or_withdraws_an_offer(client, org, who):
    entry = entry_of(org, "dan@example.com")
    assert call(client, "POST", url(org, "/transfer"), who, json={"entry": entry}).status_code == 403
    assert call(client, "DELETE", url(org, "/transfer"), who).status_code == 403
    assert org["transfer_to_member"] is None


def test_only_a_member_of_this_organization_can_be_offered_it(client, org, orgs):
    other = orgs.seed(OUT_ID, "out@example.com", "Other")
    stranger = orgs.enroll(other, "stranger@example.com", "member")
    assert call(client, "POST", url(org, "/transfer"), "owner", json={"entry": stranger["id"]}).status_code == 404
    assert call(client, "POST", url(org, "/transfer"), "owner", json={"entry": 0}).status_code == 422
    assert org["transfer_to_member"] is None


@pytest.mark.parametrize("who", ["owner", "admin", "manager", "viewer"])
def test_only_the_one_it_was_offered_to_can_take_it(client, org, who):
    call(client, "POST", url(org, "/transfer"), "owner", json={"entry": entry_of(org, "dan@example.com")})
    assert call(client, "POST", url(org, "/transfer/accept"), who).status_code == 404
    assert org["owner_id"] == ALICE_ID


def test_an_offer_goes_with_the_person_it_was_made_to(client, org):
    dan = entry_of(org, "dan@example.com")
    call(client, "POST", url(org, "/transfer"), "owner", json={"entry": dan})
    assert call(client, "DELETE", url(org, f"/members/{dan}"), "manager").status_code == 200
    assert org["transfer_to_member"] is None
    call(client, "POST", url(org, "/members"), "manager", json={"email": "dan@example.com", "role": "member"})
    assert call(client, "POST", url(org, "/transfer/accept"), "member").status_code == 404


# --- when the store is down ------------------------------------------------------------------------------


@pytest.mark.parametrize(("method", "tail", "body"), [
    ("GET", "", None), ("PUT", "", {"name": "x"}), ("DELETE", "", None), ("POST", "/members", {"email": "a@example.com", "role": "viewer"}),
    ("POST", "/transfer", {"entry": 1}), ("POST", "/transfer/accept", None),
])
def test_an_unavailable_store_is_a_bad_gateway_that_says_nothing_more(client, org, orgs, method, tail, body):
    orgs.unavailable = True
    response = call(client, method, url(org, tail), "owner", json=body)
    assert response.status_code == 502 and response.json() == {"detail": "The organization store is unavailable"}
    assert call(client, "GET", "/api/organizations", "owner").status_code == 502
