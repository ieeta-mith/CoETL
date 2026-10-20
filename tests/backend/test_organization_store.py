"""The organization store, against a mock REST API.

What matters is what goes on the wire - whose token, which filters, which columns - what each answer of
the database means to the caller, and that what the database says in an error does not come back out.
"""

from __future__ import annotations

import asyncio
import json
import logging

import httpx
import pytest

from api.services.organizations import (
    InvalidChange,
    MemberExists,
    MemberNotFound,
    NotPermitted,
    OrganizationNotFound,
    OrganizationStore,
    StoreError,
    TooManyMembers,
)
from api.utils.auth import CurrentUser

ALICE = CurrentUser(id="11111111-1111-1111-1111-111111111111", email="A@Example.com", token="alices-token")
BOB = CurrentUser(id="22222222-2222-2222-2222-222222222222", email="b@example.com", token="bobs-token")
ANON = "public-anon-key"
ORG_ID = "33333333-3333-3333-3333-333333333333"
ORG = {"id": ORG_ID, "name": "Acme", "description": None, "owner_id": ALICE.id, "owner_email": "a@example.com", "transfer_to_member": None}
ENTRY = {"id": 3, "email": "bob@example.com", "role": "member", "invited_by_email": "a@example.com", "created_at": "2026-10-20T10:00:00+00:00"}


class Recorder:
    def __init__(self, response: httpx.Response | None = None):
        self.requests: list[httpx.Request] = []
        self.response = response or httpx.Response(200, json=[ORG])

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.response


def store_with(recorder) -> OrganizationStore:
    return OrganizationStore("http://supabase-envoy:8000", ANON, transport=httpx.MockTransport(recorder))


def run(coro):
    return asyncio.run(coro)


def refusal(status: int, code: str, message: str = "refused (SECRET-DETAIL)") -> httpx.Response:
    return httpx.Response(status, json={"code": code, "message": message, "details": "Failing row contains (SECRET-DETAIL)", "hint": None})


# --- reading -----------------------------------------------------------------------------------------


def test_listing_asks_for_the_organizations_with_the_people_the_database_shows_the_caller():
    recorder = Recorder()
    run(store_with(recorder).list(ALICE))

    request = recorder.requests[0]
    assert request.method == "GET" and request.url.path == "/rest/v1/organizations"
    assert request.url.params["order"] == "name.asc"
    # The organization names the member it is offered to as well as being named by each member, so
    # the relationship to embed is said, or the database cannot choose between the two.
    assert "organization_members!organization_id(" in request.url.params["select"]
    assert "user_id" not in request.url.params, "no filter on the caller: the policies decide who is in what"


def test_every_call_carries_the_callers_own_token_and_the_public_key_and_never_the_service_role():
    recorder = Recorder()
    store = store_with(recorder)

    async def calls():
        await store.list(ALICE)
        await store.list(BOB)
        await store.get(ALICE, ORG_ID)

    run(calls())

    assert [r.headers["authorization"] for r in recorder.requests] == ["Bearer alices-token", "Bearer bobs-token", "Bearer alices-token"]
    assert all(r.headers["apikey"] == ANON for r in recorder.requests)


def test_reading_one_filters_on_its_id():
    recorder = Recorder()
    assert run(store_with(recorder).get(ALICE, ORG_ID))["id"] == ORG_ID
    assert recorder.requests[0].url.params["id"] == f"eq.{ORG_ID}"


def test_an_organization_the_database_does_not_show_is_not_found():
    with pytest.raises(OrganizationNotFound):
        run(store_with(Recorder(httpx.Response(200, json=[]))).get(ALICE, ORG_ID))


# --- making, changing, deleting ----------------------------------------------------------------------


def test_creating_sends_the_owner_from_the_token_and_nothing_the_database_decides():
    recorder = Recorder(httpx.Response(201, json=[ORG]))
    run(store_with(recorder).create(ALICE, "Acme", "A group"))

    request = recorder.requests[0]
    assert request.method == "POST" and request.url.path == "/rest/v1/organizations"
    assert json.loads(request.content) == {"owner_id": ALICE.id, "name": "Acme", "description": "A group"}
    assert request.headers["prefer"] == "return=representation"


def test_updating_sends_the_values_for_one_organization():
    recorder = Recorder()
    run(store_with(recorder).update(ALICE, ORG_ID, {"name": "New"}))
    request = recorder.requests[0]
    assert request.method == "PATCH" and json.loads(request.content) == {"name": "New"}
    assert request.url.params["id"] == f"eq.{ORG_ID}"


def test_a_change_that_matched_nothing_is_not_found():
    for call in (lambda s: s.update(BOB, ORG_ID, {"name": "x"}), lambda s: s.delete(BOB, ORG_ID)):
        with pytest.raises(OrganizationNotFound):
            run(call(store_with(Recorder(httpx.Response(200, json=[])))))


def test_deleting_filters_on_the_id():
    recorder = Recorder()
    run(store_with(recorder).delete(ALICE, ORG_ID))
    request = recorder.requests[0]
    assert request.method == "DELETE" and request.url.params["id"] == f"eq.{ORG_ID}"


def test_an_offer_names_the_member_and_taking_it_back_names_none():
    recorder = Recorder()
    store = store_with(recorder)
    run(store.offer(ALICE, ORG_ID, 3))
    run(store.offer(ALICE, ORG_ID, None))
    assert [json.loads(r.content) for r in recorder.requests] == [{"transfer_to_member": 3}, {"transfer_to_member": None}]


def test_taking_an_organization_sets_the_owner_to_the_caller_and_to_no_one_else():
    recorder = Recorder()
    run(store_with(recorder).take(BOB, ORG_ID))
    assert json.loads(recorder.requests[0].content) == {"owner_id": BOB.id}
    assert recorder.requests[0].headers["authorization"] == "Bearer bobs-token"


# --- the people in it --------------------------------------------------------------------------------


def test_adding_sends_the_address_the_role_and_who_added_it_in_lower_case():
    recorder = Recorder(httpx.Response(201, json=[ENTRY]))
    entry = run(store_with(recorder).add_member(ALICE, ORG_ID, "bob@example.com", "member"))

    request = recorder.requests[0]
    assert request.method == "POST" and request.url.path == "/rest/v1/organization_members"
    assert json.loads(request.content) == {
        "organization_id": ORG_ID, "email": "bob@example.com", "role": "member", "invited_by_email": "a@example.com",
    }
    assert entry["id"] == 3


def test_an_address_that_is_already_in_is_a_conflict():
    with pytest.raises(MemberExists):
        run(store_with(Recorder(refusal(409, "23505"))).add_member(ALICE, ORG_ID, "bob@example.com", "member"))


def test_the_limit_on_people_is_its_own_error():
    with pytest.raises(TooManyMembers):
        run(store_with(Recorder(refusal(400, "23514", "An organization can have at most 200 members"))).add_member(ALICE, ORG_ID, "bob@example.com", "member"))


def test_a_policy_that_refuses_is_not_permitted_and_a_check_that_fails_is_an_invalid_change():
    with pytest.raises(NotPermitted):
        run(store_with(Recorder(refusal(403, "42501"))).add_member(BOB, ORG_ID, "x@example.com", "admin"))
    with pytest.raises(InvalidChange):
        run(store_with(Recorder(refusal(400, "23514", "The owner already belongs to the organization"))).add_member(ALICE, ORG_ID, "a@example.com", "member"))


def test_changing_a_role_sends_the_role_alone_for_one_entry_of_one_organization():
    recorder = Recorder(httpx.Response(200, json=[ENTRY]))
    run(store_with(recorder).set_member_role(ALICE, ORG_ID, 3, "viewer"))
    request = recorder.requests[0]
    assert request.method == "PATCH" and json.loads(request.content) == {"role": "viewer"}
    assert request.url.params["organization_id"] == f"eq.{ORG_ID}" and request.url.params["id"] == "eq.3"


def test_removing_deletes_one_entry_of_one_organization():
    recorder = Recorder(httpx.Response(200, json=[ENTRY]))
    run(store_with(recorder).remove_member(ALICE, ORG_ID, 3))
    request = recorder.requests[0]
    assert request.method == "DELETE" and request.url.params["organization_id"] == f"eq.{ORG_ID}" and request.url.params["id"] == "eq.3"


@pytest.mark.parametrize("operation", ["role", "remove"])
def test_an_entry_the_caller_has_no_say_over_is_not_found(operation):
    store = store_with(Recorder(httpx.Response(200, json=[])))
    call = store.set_member_role(BOB, ORG_ID, 3, "viewer") if operation == "role" else store.remove_member(BOB, ORG_ID, 3)
    with pytest.raises(MemberNotFound):
        run(call)


# --- when it goes wrong -------------------------------------------------------------------------------


def test_any_other_refusal_is_a_store_error_that_repeats_nothing_the_database_said(caplog):
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(StoreError) as caught:
            run(store_with(Recorder(refusal(400, "22001"))).add_member(ALICE, ORG_ID, "private.person@example.com", "member"))
    assert "SECRET-DETAIL" not in str(caught.value) + caplog.text
    assert "private.person" not in caplog.text and ALICE.token not in caplog.text


@pytest.mark.parametrize("operation", ["list", "get", "create", "update", "delete", "add", "role", "remove"])
def test_an_unreachable_store_is_a_store_error(operation, caplog):
    def refuse(request):
        raise httpx.ConnectError("refused connecting to http://supabase-envoy:8000")

    store = store_with(refuse)
    calls = {
        "list": lambda: store.list(ALICE),
        "get": lambda: store.get(ALICE, ORG_ID),
        "create": lambda: store.create(ALICE, "Acme", None),
        "update": lambda: store.update(ALICE, ORG_ID, {"name": "x"}),
        "delete": lambda: store.delete(ALICE, ORG_ID),
        "add": lambda: store.add_member(ALICE, ORG_ID, "bob@example.com", "member"),
        "role": lambda: store.set_member_role(ALICE, ORG_ID, 3, "viewer"),
        "remove": lambda: store.remove_member(ALICE, ORG_ID, 3),
    }
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(StoreError):
            run(calls[operation]())
    assert "supabase-envoy" not in caplog.text and ALICE.token not in caplog.text
