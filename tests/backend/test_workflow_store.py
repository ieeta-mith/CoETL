"""The workflow store, against a mock REST API.

What matters is what goes on the wire - whose token, which filters, which columns - and that what
the database says in an error does not come back out.
"""

from __future__ import annotations

import asyncio
import json
import logging

import httpx
import pytest

from api.services.workflows import (
    CollaboratorNotAllowed,
    NotPermitted,
    StoreError,
    WorkflowExists,
    WorkflowNotFound,
    WorkflowStore,
)
from api.utils.auth import CurrentUser

ALICE = CurrentUser(id="11111111-1111-1111-1111-111111111111", email="a@example.com", token="alices-token")
BOB = CurrentUser(id="22222222-2222-2222-2222-222222222222", email="b@example.com", token="bobs-token")
ANON = "public-anon-key"
DEFINITION = {"schedule": None, "start_date": None, "tasks": [{"id": "t", "content": "CSV"}]}
ROW = {"id": 7, "name": "My Workflow", "slug": "my_workflow", "definition": DEFINITION, "status": "draft"}


class Recorder:
    def __init__(self, response: httpx.Response | None = None):
        self.requests: list[httpx.Request] = []
        self.response = response or httpx.Response(200, json=[ROW])

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.response


def store_with(recorder) -> WorkflowStore:
    return WorkflowStore("http://supabase-envoy:8000", ANON, transport=httpx.MockTransport(recorder))


def run(coro):
    return asyncio.run(coro)


def test_listing_asks_for_the_summary_columns_of_the_callers_rows_only():
    recorder = Recorder()
    run(store_with(recorder).list(ALICE))

    request = recorder.requests[0]
    assert request.method == "GET" and request.url.path == "/rest/v1/workflows"
    assert request.url.params["namespace_id"] == f"eq.{ALICE.id}"
    assert "definition" not in request.url.params["select"]
    assert request.url.params["order"] == "last_edit.desc"


def test_every_call_carries_the_callers_own_token_and_the_public_key():
    recorder = Recorder()
    store = store_with(recorder)

    async def calls():
        await store.list(ALICE)
        await store.list(BOB)
        await store.get(ALICE, "my_workflow")

    run(calls())

    assert [r.headers["authorization"] for r in recorder.requests] == [
        "Bearer alices-token", "Bearer bobs-token", "Bearer alices-token",
    ]
    assert all(r.headers["apikey"] == ANON for r in recorder.requests)


def test_reading_one_workflow_filters_on_owner_and_slug_and_includes_the_definition():
    recorder = Recorder()
    row = run(store_with(recorder).get(ALICE, "my_workflow"))

    request = recorder.requests[0]
    assert request.url.params["namespace_id"] == f"eq.{ALICE.id}" and request.url.params["slug"] == "eq.my_workflow"
    assert "definition" in request.url.params["select"]
    assert row["name"] == "My Workflow"


def test_a_workflow_that_is_not_there_is_not_found():
    with pytest.raises(WorkflowNotFound):
        run(store_with(Recorder(httpx.Response(200, json=[]))).get(ALICE, "nothing"))


def test_creating_sends_the_owner_from_the_token_and_asks_for_the_row_back():
    recorder = Recorder(httpx.Response(201, json=[ROW]))
    run(store_with(recorder).create(ALICE, "My Workflow", "my_workflow", DEFINITION))

    request = recorder.requests[0]
    assert request.method == "POST"
    assert json.loads(request.content) == {
        "user_id": ALICE.id, "name": "My Workflow", "slug": "my_workflow", "definition": DEFINITION,
    }
    assert request.headers["prefer"] == "return=representation"


def test_a_name_that_already_exists_is_a_conflict():
    duplicate = httpx.Response(409, json={"code": "23505", "message": "duplicate key value violates unique constraint", "details": "Key (user_id, slug)=(...)", "hint": None})
    with pytest.raises(WorkflowExists):
        run(store_with(Recorder(duplicate)).create(ALICE, "My Workflow", "my_workflow", DEFINITION))


def test_updating_sends_only_the_definition_for_the_callers_row():
    recorder = Recorder()
    run(store_with(recorder).update(ALICE, "my_workflow", DEFINITION))

    request = recorder.requests[0]
    assert request.method == "PATCH"
    assert json.loads(request.content) == {"definition": DEFINITION}
    assert request.url.params["namespace_id"] == f"eq.{ALICE.id}" and request.url.params["slug"] == "eq.my_workflow"


def test_updating_a_row_that_matched_nothing_is_not_found():
    with pytest.raises(WorkflowNotFound):
        run(store_with(Recorder(httpx.Response(200, json=[]))).update(ALICE, "nothing", DEFINITION))


def test_deleting_filters_on_owner_and_slug_and_nothing_matched_is_not_found():
    recorder = Recorder()
    run(store_with(recorder).delete(ALICE, "my_workflow"))
    request = recorder.requests[0]
    assert request.method == "DELETE" and request.url.params["slug"] == "eq.my_workflow"
    assert request.url.params["namespace_id"] == f"eq.{ALICE.id}"

    with pytest.raises(WorkflowNotFound):
        run(store_with(Recorder(httpx.Response(200, json=[]))).delete(ALICE, "nothing"))


def test_a_refusal_is_a_store_error_that_does_not_repeat_what_the_database_said(caplog):
    refusal = httpx.Response(
        400,
        json={"code": "23514", "message": "new row for relation workflows violates check constraint (SECRET-DETAIL)", "details": "Failing row contains (SECRET-DETAIL)", "hint": None},
    )
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(StoreError) as caught:
            run(store_with(Recorder(refusal)).create(ALICE, "My Workflow", "my_workflow", DEFINITION))

    assert "SECRET-DETAIL" not in str(caught.value) and "SECRET-DETAIL" not in caplog.text
    assert ALICE.token not in caplog.text
    assert "My Workflow" not in caplog.text


@pytest.mark.parametrize("operation", ["list", "get", "update", "delete", "create"])
def test_an_unreachable_store_is_a_store_error(operation, caplog):
    def refuse(request):
        raise httpx.ConnectError("refused connecting to http://supabase-envoy:8000")

    store = store_with(refuse)
    calls = {
        "list": lambda: store.list(ALICE),
        "get": lambda: store.get(ALICE, "w"),
        "update": lambda: store.update(ALICE, "w", DEFINITION),
        "delete": lambda: store.delete(ALICE, "w"),
        "create": lambda: store.create(ALICE, "W", "w", DEFINITION),
    }
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(StoreError):
            run(calls[operation]())
    assert "supabase-envoy" not in caplog.text


def test_recording_a_run_sets_only_the_status_and_the_time_for_the_owners_row():
    from datetime import datetime, timezone

    recorder = Recorder()
    ran_at = datetime(2026, 10, 19, 12, 0, tzinfo=timezone.utc)
    run(store_with(recorder).record_run(ALICE, "my_workflow", "running", ran_at))

    request = recorder.requests[0]
    assert request.method == "PATCH" and request.url.path == "/rest/v1/workflows"
    assert request.url.params["namespace_id"] == f"eq.{ALICE.id}" and request.url.params["slug"] == "eq.my_workflow"
    assert json.loads(request.content) == {"status": "running", "last_run": "2026-10-19T12:00:00+00:00"}
    assert request.headers["authorization"] == "Bearer alices-token"


def test_recording_a_state_without_a_time_leaves_the_last_run_alone():
    recorder = Recorder()
    run(store_with(recorder).record_run(ALICE, "my_workflow", "queued"))
    assert json.loads(recorder.requests[0].content) == {"status": "queued"}


def test_recording_a_run_on_a_workflow_that_is_not_the_callers_is_not_found():
    with pytest.raises(WorkflowNotFound):
        run(store_with(Recorder(httpx.Response(200, json=[]))).record_run(BOB, "my_workflow", "success"))


def test_a_failure_recording_a_run_does_not_repeat_what_the_database_said(caplog):
    body = {"code": "42501", "message": "secret detail", "details": None, "hint": None}
    with caplog.at_level(logging.ERROR), pytest.raises(StoreError):
        run(store_with(Recorder(httpx.Response(403, json=body))).record_run(ALICE, "my_workflow", "failed"))
    assert "secret detail" not in caplog.text



# --- sharing -------------------------------------------------------------------------------------

from api.services.workflows import CollaboratorExists, CollaboratorNotFound, TooManyCollaborators  # noqa: E402

ENTRY = {"id": 3, "workflow_id": 7, "email": "bob@example.com", "role": "editor"}


def test_a_shared_workflow_is_asked_for_by_its_owner_and_name():
    recorder = Recorder()
    run(store_with(recorder).get(BOB, "my_workflow", owner=ALICE.id))
    request = recorder.requests[0]
    assert request.url.params["namespace_id"] == f"eq.{ALICE.id}" and request.url.params["slug"] == "eq.my_workflow"
    assert request.headers["authorization"] == "Bearer bobs-token", "as the person asking: the database decides what they see"


def test_the_detail_asks_for_the_owner_and_the_sharing_the_database_shows_the_caller():
    recorder = Recorder()
    run(store_with(recorder).get(ALICE, "my_workflow"))
    select = recorder.requests[0].url.params["select"]
    assert "user_id" in select and "workflow_collaborators(" in select


def test_a_collaborator_changes_the_owners_row_not_their_own():
    recorder = Recorder()
    run(store_with(recorder).update(BOB, "my_workflow", DEFINITION, owner=ALICE.id))
    request = recorder.requests[0]
    assert request.url.params["namespace_id"] == f"eq.{ALICE.id}" and request.headers["authorization"] == "Bearer bobs-token"


def test_the_shared_list_is_everything_that_is_not_the_callers_own():
    recorder = Recorder()
    run(store_with(recorder).list_shared(BOB))
    request = recorder.requests[0]
    assert request.url.params["namespace_id"] == f"neq.{BOB.id}"
    assert "definition" not in request.url.params["select"]


def test_sharing_sends_the_address_the_role_and_who_shared_it_as_the_owner():
    recorder = Recorder(httpx.Response(201, json=[ENTRY]))
    entry = run(store_with(recorder).add_collaborator(ALICE, 7, "bob@example.com", "editor"))

    request = recorder.requests[0]
    assert request.method == "POST" and request.url.path == "/rest/v1/workflow_collaborators"
    assert json.loads(request.content) == {
        "workflow_id": 7, "email": "bob@example.com", "role": "editor", "invited_by_email": "a@example.com",
    }
    assert request.headers["authorization"] == "Bearer alices-token" and entry["id"] == 3


def test_an_address_that_is_already_shared_with_is_a_conflict():
    body = {"code": "23505", "message": "duplicate key", "details": None, "hint": None}
    with pytest.raises(CollaboratorExists):
        run(store_with(Recorder(httpx.Response(409, json=body))).add_collaborator(ALICE, 7, "bob@example.com", "editor"))


def test_the_limit_on_people_is_its_own_error():
    body = {"code": "23514", "message": "A workflow can be shared with at most 50 people", "details": None, "hint": None}
    with pytest.raises(TooManyCollaborators):
        run(store_with(Recorder(httpx.Response(400, json=body))).add_collaborator(ALICE, 7, "bob@example.com", "editor"))


def test_another_refusal_is_a_store_error_that_repeats_nothing(caplog):
    body = {"code": "22001", "message": "SECRET-DETAIL bob@example.com", "details": None, "hint": None}
    with caplog.at_level(logging.DEBUG), pytest.raises(StoreError) as caught:
        run(store_with(Recorder(httpx.Response(400, json=body))).add_collaborator(ALICE, 7, "bob@example.com", "editor"))
    assert "SECRET-DETAIL" not in str(caught.value) + caplog.text and "bob@example.com" not in caplog.text


@pytest.mark.parametrize("operation", ["add", "change"])
def test_a_role_the_organization_does_not_allow_is_its_own_error_that_repeats_nothing(operation, caplog):
    body = {"code": "23514", "message": "SECRET-DETAIL bob@example.com", "details": None, "hint": None}
    store = store_with(Recorder(httpx.Response(400, json=body)))
    call = (
        store.add_collaborator(ALICE, 7, "bob@example.com", "editor")
        if operation == "add"
        else store.set_collaborator_role(ALICE, 7, 3, "editor")
    )
    with caplog.at_level(logging.DEBUG), pytest.raises(CollaboratorNotAllowed) as caught:
        run(call)
    assert "SECRET-DETAIL" not in str(caught.value) + caplog.text and "bob@example.com" not in caplog.text


def test_changing_a_role_sends_the_role_alone_for_one_entry_of_one_workflow():
    recorder = Recorder(httpx.Response(200, json=[ENTRY]))
    run(store_with(recorder).set_collaborator_role(ALICE, 7, 3, "viewer"))
    request = recorder.requests[0]
    assert request.method == "PATCH" and json.loads(request.content) == {"role": "viewer"}
    assert request.url.params["workflow_id"] == "eq.7" and request.url.params["id"] == "eq.3"


@pytest.mark.parametrize("operation", ["role", "remove"])
def test_an_entry_the_caller_has_no_say_over_is_not_found(operation):
    recorder = Recorder(httpx.Response(200, json=[]))
    store = store_with(recorder)
    call = store.set_collaborator_role(BOB, 7, 3, "editor") if operation == "role" else store.remove_collaborator(BOB, 7, 3)
    with pytest.raises(CollaboratorNotFound):
        run(call)


def test_removing_an_entry_deletes_one_entry_of_one_workflow():
    recorder = Recorder(httpx.Response(200, json=[ENTRY]))
    run(store_with(recorder).remove_collaborator(ALICE, 7, 3))
    request = recorder.requests[0]
    assert request.method == "DELETE" and request.url.params["workflow_id"] == "eq.7" and request.url.params["id"] == "eq.3"
