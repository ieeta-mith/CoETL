"""The Airflow REST API v2 client, against a mocked Airflow.

Every request is served by an `httpx.MockTransport`, so the suite asserts the exact requests the
client makes -- which matters most where v2 differs from the API this client replaced: a bearer
token instead of Basic auth, `logical_date` instead of `execution_date`, and a trigger body that
is required rather than empty.
"""

from __future__ import annotations

import asyncio
import logging
import json
from datetime import datetime, timezone

import httpx
import pytest

from api.utils.airflow_api import AirflowAPIError, AirflowClient

API_BASE = "http://airflow-apiserver:8080/api/v2"
TOKEN_URL = "http://airflow-apiserver:8080/auth/token"
TOKEN = "a.jwt.token"


class FakeAirflow:
    """Records requests and answers them from a queue of responses per path."""

    def __init__(self, routes: dict[str, list[httpx.Response]]):
        self.routes = routes
        self.requests: list[httpx.Request] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        key = f"{request.method} {request.url.path}"
        queued = self.routes.get(key)
        if not queued:
            return httpx.Response(404, json={"detail": f"no route for {key}"})
        # The last response for a path repeats, so a test only lists the states it cares about.
        return queued.pop(0) if len(queued) > 1 else queued[0]

    @property
    def paths(self) -> list[str]:
        return [f"{r.method} {r.url.path}" for r in self.requests]


def build(routes, **kwargs) -> tuple[AirflowClient, FakeAirflow]:
    airflow = FakeAirflow({"POST /auth/token": [httpx.Response(201, json={"access_token": TOKEN})], **routes})
    client = AirflowClient(
        API_BASE,
        TOKEN_URL,
        "coetl-service",
        "a-password",
        transport=httpx.MockTransport(airflow.handler),
        **kwargs,
    )
    return client, airflow


def run(coro):
    return asyncio.run(coro)


async def with_client(client, coro):
    try:
        return await coro
    finally:
        await client.aclose()


def call(client, coro):
    return run(with_client(client, coro))


# --- authentication ------------------------------------------------------------------------


def test_credentials_are_exchanged_for_a_bearer_token():
    client, airflow = build({"GET /api/v2/dags/w": [httpx.Response(200, json={"dag_id": "w"})]})
    call(client, client.get_dag("w"))

    token_request = airflow.requests[0]
    assert token_request.url == TOKEN_URL
    assert json.loads(token_request.content) == {
        "username": "coetl-service",
        "password": "a-password",
    }
    assert airflow.requests[1].headers["Authorization"] == f"Bearer {TOKEN}"


def test_the_token_is_fetched_once_and_reused():
    client, airflow = build({"GET /api/v2/dags/w": [httpx.Response(200, json={"dag_id": "w"})]})

    async def two_calls():
        await client.get_dag("w")
        await client.get_dag("w")

    call(client, two_calls())
    assert airflow.paths.count("POST /auth/token") == 1


# What Airflow answers to a token it will not accept: 401 for one that has expired, 403 for one it cannot
# verify, which is what a token signed with a secret that has since been replaced gets.
REJECTIONS = [(401, "Token Expired"), (403, "Invalid JWT token")]


@pytest.mark.parametrize(("status", "detail"), REJECTIONS)
def test_a_rejected_token_is_replaced_and_the_call_retried(status, detail):
    """A token that expired, or whose secret was replaced, costs one retry rather than a failed request."""
    client, airflow = build(
        {
            "GET /api/v2/dags/w": [
                httpx.Response(status, json={"detail": detail}),
                httpx.Response(200, json={"dag_id": "w"}),
            ]
        }
    )
    assert call(client, client.get_dag("w")) == {"dag_id": "w"}
    assert airflow.paths.count("POST /auth/token") == 2


def test_the_new_token_is_the_one_the_retry_carries():
    routes = {
        "POST /auth/token": [httpx.Response(201, json={"access_token": "old"}), httpx.Response(201, json={"access_token": "new"})],
        "GET /api/v2/dags/w": [httpx.Response(403, json={}), httpx.Response(200, json={"dag_id": "w"})],
    }
    airflow = FakeAirflow(routes)
    client = AirflowClient(API_BASE, TOKEN_URL, "u", "p", transport=httpx.MockTransport(airflow.handler))
    call(client, client.get_dag("w"))
    assert [r.headers.get("authorization") for r in airflow.requests if r.url.path.endswith("/dags/w")] == ["Bearer old", "Bearer new"]


@pytest.mark.parametrize(("status", "detail"), REJECTIONS)
def test_a_token_that_is_still_rejected_is_an_error(status, detail):
    client, _ = build({"GET /api/v2/dags/w": [httpx.Response(status, json={"detail": detail})]})
    with pytest.raises(AirflowAPIError) as raised:
        call(client, client.get_dag("w"))
    assert raised.value.status_code == 502


def test_a_refusal_that_a_new_token_does_not_change_is_tried_once_more_and_no_more():
    """A 403 that is a real refusal costs one extra login, and is then returned as it was."""
    client, airflow = build({"GET /api/v2/dags/w": [httpx.Response(403, json={"detail": "no"}), httpx.Response(403, json={"detail": "no"})]})
    with pytest.raises(AirflowAPIError):
        call(client, client.get_dag("w"))
    assert airflow.paths.count("GET /api/v2/dags/w") == 2 and airflow.paths.count("POST /auth/token") == 2


def test_bad_service_credentials_are_an_error():
    airflow = FakeAirflow({"POST /auth/token": [httpx.Response(401, json={"detail": "bad"})]})
    client = AirflowClient(
        API_BASE, TOKEN_URL, "u", "p", transport=httpx.MockTransport(airflow.handler)
    )
    with pytest.raises(AirflowAPIError):
        call(client, client.get_dag("w"))


def test_a_token_response_without_a_token_is_an_error():
    airflow = FakeAirflow({"POST /auth/token": [httpx.Response(201, json={})]})
    client = AirflowClient(
        API_BASE, TOKEN_URL, "u", "p", transport=httpx.MockTransport(airflow.handler)
    )
    with pytest.raises(AirflowAPIError):
        call(client, client.get_dag("w"))


# --- triggering ----------------------------------------------------------------------------


def test_a_run_is_triggered_with_an_explicit_null_logical_date():
    """v2 requires the field; sending it as null is what marks the run as manually triggered."""
    client, airflow = build(
        {
            "POST /api/v2/dags/w/dagRuns": [
                httpx.Response(200, json={"dag_run_id": "manual__1", "state": "queued"})
            ]
        }
    )
    result = call(client, client.trigger_dag_run("w"))

    body = json.loads(airflow.requests[-1].content)
    assert body == {"logical_date": None}
    assert result["dag_run_id"] == "manual__1"


def test_a_triggered_run_can_carry_configuration():
    client, airflow = build(
        {"POST /api/v2/dags/w/dagRuns": [httpx.Response(200, json={"dag_run_id": "r"})]}
    )
    call(client, client.trigger_dag_run("w", conf={"limit": 5}, run_id="chosen"))
    assert json.loads(airflow.requests[-1].content) == {
        "logical_date": None,
        "conf": {"limit": 5},
        "dag_run_id": "chosen",
    }


def test_triggering_a_conflicting_run_reports_the_conflict():
    client, _ = build(
        {"POST /api/v2/dags/w/dagRuns": [httpx.Response(409, json={"detail": "already exists"})]}
    )
    with pytest.raises(AirflowAPIError) as raised:
        call(client, client.trigger_dag_run("w"))
    assert raised.value.status_code == 409


# --- waiting -------------------------------------------------------------------------------


def test_a_schedule_is_paused_by_changing_only_that_field():
    client, airflow = build({"PATCH /api/v2/dags/w": [httpx.Response(200, json={"dag_id": "w", "is_paused": True})]})
    call(client, client.set_paused("w", True))

    [request] = [r for r in airflow.requests if r.method == "PATCH"]
    assert request.url.params["update_mask"] == "is_paused"
    assert json.loads(request.content) == {"is_paused": True}


def test_a_schedule_is_resumed_with_false():
    client, airflow = build({"PATCH /api/v2/dags/w": [httpx.Response(200, json={})]})
    call(client, client.set_paused("w", False))
    assert json.loads([r for r in airflow.requests if r.method == "PATCH"][0].content) == {"is_paused": False}


@pytest.mark.parametrize(("answered", "reported"), [(404, 404), (422, 502), (500, 502)])
def test_pausing_a_dag_that_airflow_refuses_is_an_error(answered, reported, caplog):
    client, _ = build({"PATCH /api/v2/dags/w": [httpx.Response(answered, json={"detail": "SECRET-DETAIL"})]})
    with caplog.at_level(logging.DEBUG), pytest.raises(AirflowAPIError) as raised:
        call(client, client.set_paused("w", True))
    assert raised.value.status_code == reported and "SECRET-DETAIL" not in caplog.text


def test_waiting_for_a_dag_polls_until_it_is_registered():
    """A DAG file exists before Airflow has parsed it, so triggering it straight away races."""
    client, airflow = build(
        {
            "GET /api/v2/dags/w": [
                httpx.Response(404, json={"detail": "not found"}),
                httpx.Response(404, json={"detail": "not found"}),
                httpx.Response(200, json={"dag_id": "w"}),
            ]
        }
    )
    assert call(client, client.wait_for_dag("w", timeout=5, interval=0)) is True
    assert airflow.paths.count("GET /api/v2/dags/w") == 3


def test_waiting_for_a_dag_gives_up():
    client, _ = build({"GET /api/v2/dags/w": [httpx.Response(404, json={"detail": "no"})]})
    with pytest.raises(AirflowAPIError) as raised:
        call(client, client.wait_for_dag("w", timeout=0, interval=0))
    assert raised.value.status_code == 504


SINCE = datetime(2026, 10, 19, 12, 0, 0, tzinfo=timezone.utc)


def parsed(at: str, **extra) -> httpx.Response:
    return httpx.Response(200, json={"dag_id": "w", "last_parsed_time": at, "has_import_errors": False, **extra})


def test_waiting_for_a_parse_returns_once_the_file_has_been_read_again():
    """A DAG that exists is not enough: its file has just been rewritten, and the old version is
    what a run would start from until Airflow reads the new one."""
    client, airflow = build(
        {
            "GET /api/v2/dags/w": [
                parsed("2026-10-19T11:59:30Z"),
                parsed("2026-10-19T11:59:59.9Z"),
                parsed("2026-10-19T12:00:05Z"),
            ]
        }
    )
    dag = call(client, client.wait_for_dag_parse("w", SINCE, timeout=5, interval=0))
    assert dag["last_parsed_time"] == "2026-10-19T12:00:05Z"
    assert airflow.paths.count("GET /api/v2/dags/w") == 3


def test_a_new_dag_is_waited_for_as_well():
    client, _ = build(
        {"GET /api/v2/dags/w": [httpx.Response(404, json={"detail": "no"}), parsed("2026-10-19T12:00:01Z")]}
    )
    assert call(client, client.wait_for_dag_parse("w", SINCE, timeout=5, interval=0))["dag_id"] == "w"


def test_a_time_without_an_offset_is_read_as_utc():
    client, _ = build({"GET /api/v2/dags/w": [parsed("2026-10-19T12:00:01")]})
    call(client, client.wait_for_dag_parse("w", SINCE, timeout=5, interval=0))


FILE = "users/user_1/user_1_w.py"


def import_errors(*entries) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "import_errors": [{"filename": name, "timestamp": at, "stack_trace": "SECRET-SOURCE"} for name, at in entries],
            "total_entries": len(entries),
        },
    )


def test_a_file_that_cannot_be_imported_is_an_error_not_a_run_of_the_old_version():
    """The parse time of a file that fails to import does not move, so it is the import error
    recorded after the rewrite that says so."""
    client, airflow = build(
        {
            "GET /api/v2/dags/w": [parsed("2026-10-19T11:00:00Z", has_import_errors=True)],
            "GET /api/v2/importErrors": [import_errors((FILE, "2026-10-19T12:00:03Z"))],
        }
    )
    with pytest.raises(AirflowAPIError) as raised:
        call(client, client.wait_for_dag_parse("w", SINCE, file=FILE, timeout=5, interval=0))
    assert raised.value.status_code == 502
    [request] = [r for r in airflow.requests if r.url.path.endswith("/importErrors")]
    assert request.url.params["filename_pattern"] == FILE


def test_a_new_dag_whose_file_cannot_be_imported_is_an_error_too():
    client, _ = build(
        {
            "GET /api/v2/dags/w": [httpx.Response(404, json={"detail": "no"})],
            "GET /api/v2/importErrors": [import_errors((FILE, "2026-10-19T12:00:03Z"))],
        }
    )
    with pytest.raises(AirflowAPIError) as raised:
        call(client, client.wait_for_dag_parse("w", SINCE, file=FILE, timeout=5, interval=0))
    assert raised.value.status_code == 502


def test_an_import_error_from_before_the_rewrite_is_not_held_against_it():
    client, _ = build(
        {
            "GET /api/v2/dags/w": [
                parsed("2026-10-19T11:00:00Z", has_import_errors=True),
                parsed("2026-10-19T12:00:01Z"),
            ],
            "GET /api/v2/importErrors": [import_errors((FILE, "2026-10-19T11:00:00Z"))],
        }
    )
    call(client, client.wait_for_dag_parse("w", SINCE, file=FILE, timeout=5, interval=0))


def test_another_files_import_error_is_not_held_against_this_one():
    client, _ = build(
        {
            "GET /api/v2/dags/w": [parsed("2026-10-19T11:00:00Z"), parsed("2026-10-19T12:00:01Z")],
            "GET /api/v2/importErrors": [import_errors(("users/user_2/user_2_w.py", "2026-10-19T12:00:03Z"))],
        }
    )
    call(client, client.wait_for_dag_parse("w", SINCE, file=FILE, timeout=5, interval=0))


def test_the_text_of_an_import_error_is_not_logged(caplog):
    client, _ = build(
        {
            "GET /api/v2/dags/w": [httpx.Response(404, json={"detail": "no"})],
            "GET /api/v2/importErrors": [import_errors((FILE, "2026-10-19T12:00:03Z"))],
        }
    )
    with caplog.at_level(logging.DEBUG), pytest.raises(AirflowAPIError):
        call(client, client.wait_for_dag_parse("w", SINCE, file=FILE, timeout=5, interval=0))
    assert "SECRET-SOURCE" not in caplog.text


def test_waiting_for_a_parse_gives_up():
    client, _ = build({"GET /api/v2/dags/w": [parsed("2026-10-19T11:00:00Z")]})
    with pytest.raises(AirflowAPIError) as raised:
        call(client, client.wait_for_dag_parse("w", SINCE, timeout=0, interval=0))
    assert raised.value.status_code == 504


def test_a_dag_with_no_parse_time_is_not_taken_for_current():
    client, _ = build({"GET /api/v2/dags/w": [httpx.Response(200, json={"dag_id": "w", "last_parsed_time": None})]})
    with pytest.raises(AirflowAPIError):
        call(client, client.wait_for_dag_parse("w", SINCE, timeout=0, interval=0))


def test_an_unexpected_answer_while_waiting_for_a_parse_is_an_error():
    client, _ = build({"GET /api/v2/dags/w": [httpx.Response(500, json={"detail": "boom"})]})
    with pytest.raises(AirflowAPIError) as raised:
        call(client, client.wait_for_dag_parse("w", SINCE, timeout=5, interval=0))
    assert raised.value.status_code == 502


def test_waiting_for_a_run_returns_the_state_it_finished_in():
    client, _ = build(
        {
            "GET /api/v2/dags/w/dagRuns/r": [
                httpx.Response(200, json={"state": "running"}),
                httpx.Response(200, json={"state": "success"}),
            ]
        }
    )
    assert call(client, client.wait_for_dag_run("w", "r", timeout=5, interval=0)) == "success"


def test_waiting_for_a_run_hands_back_the_state_it_reached():
    """A run that outlasts the wait is reported as still running, not as a failure."""
    client, _ = build(
        {"GET /api/v2/dags/w/dagRuns/r": [httpx.Response(200, json={"state": "running"})]}
    )
    assert call(client, client.wait_for_dag_run("w", "r", timeout=0, interval=0)) == "running"


# --- reading -------------------------------------------------------------------------------


def test_runs_are_ordered_by_when_they_were_due_and_come_with_their_count():
    """A run started by hand has no logical date, so ordering by it would set every one of them
    apart from the runs a schedule made."""
    client, airflow = build(
        {
            "GET /api/v2/dags/w/dagRuns": [
                httpx.Response(200, json={"dag_runs": [{"dag_run_id": "r"}], "total_entries": 41})
            ]
        }
    )
    runs, total = call(client, client.get_dag_runs("w", limit=5, offset=10))

    assert runs == [{"dag_run_id": "r"}] and total == 41
    params = airflow.requests[-1].url.params
    assert params["order_by"] == "-run_after"
    assert params["limit"] == "5" and params["offset"] == "10"


def test_a_real_run_id_is_encoded_as_one_piece_of_the_path():
    """A run id has ':' and '+' in it."""
    client, airflow = build({})
    with pytest.raises(AirflowAPIError):
        call(client, client.get_dag_run("w", "manual__2026-10-19T09:26:26.554393+00:00"))
    [request] = [r for r in airflow.requests if r.url.path.startswith("/api/")]
    assert request.url.raw_path.decode() == "/api/v2/dags/w/dagRuns/manual__2026-10-19T09%3A26%3A26.554393%2B00%3A00"


@pytest.mark.parametrize("run_id", ["x/../../importErrors", "a?b=c#d", "../x"])
def test_a_run_id_with_separators_in_it_cannot_reach_another_path(run_id):
    client, airflow = build({})
    with pytest.raises(AirflowAPIError):
        call(client, client.get_dag_run("w", run_id))
    [request] = [r for r in airflow.requests if r.url.path.startswith("/api/")]
    assert request.url.raw_path.decode().count("/") == 6  # /api/v2/dags/w/dagRuns/<one piece>
    assert request.url.query == b""


def test_a_return_value_is_read_with_its_json_intact():
    client, airflow = build(
        {
            "GET /api/v2/dags/w/dagRuns/r/taskInstances/t/xcomEntries/return_value": [
                httpx.Response(200, json={"key": "return_value", "value": {"data": [{"a": 1}]}})
            ]
        }
    )
    assert call(client, client.get_task_return_value("w", "r", "t", max_bytes=10_000)) == (True, {"data": [{"a": 1}]})


def test_a_task_with_no_return_value_has_none_to_read():
    client, _ = build({})
    assert call(client, client.get_task_return_value("w", "r", "t", max_bytes=10_000)) == (False, None)


def test_a_compressed_return_value_is_decoded_once():
    """Airflow compresses a large answer. It is decoded as it arrives, so it must not be again."""
    import gzip

    payload = json.dumps({"key": "return_value", "value": {"data": [{"a": "x" * 50}] * 100}}).encode()
    response = httpx.Response(200, content=gzip.compress(payload), headers={"content-encoding": "gzip"})
    client, _ = build({"GET /api/v2/dags/w/dagRuns/r/taskInstances/t/xcomEntries/return_value": [response]})

    found, value = call(client, client.get_task_return_value("w", "r", "t", max_bytes=1_000_000))
    assert found and len(value["data"]) == 100


def test_the_limit_counts_what_a_compressed_answer_becomes_not_what_it_was():
    """A small download that unpacks to a large one is still a large one."""
    import gzip

    from api.utils.airflow_api import ResponseTooLarge

    payload = json.dumps({"value": "x" * 200_000}).encode()
    assert len(gzip.compress(payload)) < 2_000
    response = httpx.Response(200, content=gzip.compress(payload), headers={"content-encoding": "gzip"})
    client, _ = build({"GET /api/v2/dags/w/dagRuns/r/taskInstances/t/xcomEntries/return_value": [response]})
    with pytest.raises(ResponseTooLarge):
        call(client, client.get_task_return_value("w", "r", "t", max_bytes=50_000))


def test_a_return_value_larger_than_the_limit_is_refused_as_it_arrives():
    from api.utils.airflow_api import ResponseTooLarge

    big = httpx.Response(200, json={"value": "x" * 5_000})
    client, _ = build({"GET /api/v2/dags/w/dagRuns/r/taskInstances/t/xcomEntries/return_value": [big]})
    with pytest.raises(ResponseTooLarge) as raised:
        call(client, client.get_task_return_value("w", "r", "t", max_bytes=1_000))
    assert raised.value.status_code == 413


def test_a_return_value_that_is_refused_is_refused_even_without_a_declared_size():
    from api.utils.airflow_api import ResponseTooLarge

    async def chunks():
        for _ in range(10):
            yield b"x" * 500

    response = httpx.Response(200, content=chunks())
    client, _ = build({"GET /api/v2/dags/w/dagRuns/r/taskInstances/t/xcomEntries/return_value": [response]})
    with pytest.raises(ResponseTooLarge):
        call(client, client.get_task_return_value("w", "r", "t", max_bytes=1_000))


@pytest.mark.parametrize("status", [401, 403])
def test_a_rejected_token_is_replaced_on_a_bounded_read_as_well(status):
    routes = {
        "POST /auth/token": [httpx.Response(201, json={"access_token": "t1"}), httpx.Response(201, json={"access_token": "t2"})],
        "GET /api/v2/dags/w/dagRuns/r/taskInstances/t/xcomEntries/return_value": [
            httpx.Response(status, json={}),
            httpx.Response(200, json={"value": 1}),
        ],
    }
    airflow = FakeAirflow(routes)
    client = AirflowClient(API_BASE, TOKEN_URL, "u", "p", transport=httpx.MockTransport(airflow.handler))
    assert call(client, client.get_task_return_value("w", "r", "t", max_bytes=1_000)) == (True, 1)


def test_task_instances_are_unwrapped():
    client, _ = build(
        {
            "GET /api/v2/dags/w/dagRuns/r/taskInstances": [
                httpx.Response(200, json={"task_instances": [{"task_id": "clean"}]})
            ]
        }
    )
    assert call(client, client.get_task_instances("w", "r")) == [{"task_id": "clean"}]


def test_xcom_entries_are_returned_with_their_values():
    """The collection endpoint returns keys only, so each value is fetched by key."""
    base = "/api/v2/dags/w/dagRuns/r/taskInstances/clean/xcomEntries"
    client, airflow = build(
        {
            f"GET {base}": [
                httpx.Response(200, json={"xcom_entries": [{"key": "return_value"}], "total_entries": 1})
            ],
            f"GET {base}/return_value": [
                httpx.Response(200, json={"key": "return_value", "value": [{"id": 1}]})
            ],
        }
    )
    entries = call(client, client.get_task_xcom_entries("w", "r", "clean"))
    assert entries == [{"key": "return_value", "value": [{"id": 1}]}]
    assert f"GET {base}/return_value" in airflow.paths


def test_a_task_with_no_xcoms_is_not_an_error():
    base = "/api/v2/dags/w/dagRuns/r/taskInstances/clean/xcomEntries"
    client, _ = build({f"GET {base}": [httpx.Response(404, json={"detail": "not found"})]})
    assert call(client, client.get_task_xcom_entries("w", "r", "clean")) == []


def test_an_unreadable_xcom_value_leaves_the_entry_in_place():
    base = "/api/v2/dags/w/dagRuns/r/taskInstances/clean/xcomEntries"
    client, _ = build(
        {
            f"GET {base}": [httpx.Response(200, json={"xcom_entries": [{"key": "big"}]})],
            f"GET {base}/big": [httpx.Response(500, json={"detail": "too large"})],
        }
    )
    assert call(client, client.get_task_xcom_entries("w", "r", "clean")) == [
        {"key": "big", "value": None}
    ]


# --- failures ------------------------------------------------------------------------------


def test_an_unreachable_airflow_is_reported_as_unavailable():
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    client = AirflowClient(
        API_BASE, TOKEN_URL, "u", "p", transport=httpx.MockTransport(refuse)
    )
    with pytest.raises(AirflowAPIError) as raised:
        call(client, client.get_dag("w"))
    assert raised.value.status_code == 503


def test_an_airflow_error_does_not_reach_the_caller():
    """Airflow's own message names internal hosts and configuration; it stays in the log."""
    client, _ = build(
        {
            "GET /api/v2/dags/w": [
                httpx.Response(
                    500,
                    json={"detail": "psycopg2 could not connect to airflow-db:5432 as airflow"},
                )
            ]
        }
    )
    with pytest.raises(AirflowAPIError) as raised:
        call(client, client.get_dag("w"))
    assert raised.value.status_code == 502
    assert "airflow-db" not in str(raised.value)
    assert "psycopg2" not in str(raised.value)


# --- storing a database connection ---------------------------------------------------------

CONNECTION = dict(host="omop.example.org", port=5432, schema="omop", login="loader", password="s3cret-value")


def test_a_connection_is_created_with_the_details_it_was_given():
    client, airflow = build({"POST /api/v2/connections": [httpx.Response(201, json={})]})
    call(client, client.upsert_connection("user_x__omop", **CONNECTION))

    request = airflow.requests[-1]
    assert json.loads(request.content) == {
        "connection_id": "user_x__omop",
        "conn_type": "postgres",
        "host": "omop.example.org",
        "port": 5432,
        "schema": "omop",
        "login": "loader",
        "password": "s3cret-value",
    }


def test_a_connection_that_exists_is_replaced():
    client, airflow = build(
        {
            "POST /api/v2/connections": [httpx.Response(409, json={"detail": "already exists"})],
            "PATCH /api/v2/connections/user_x__omop": [httpx.Response(200, json={})],
        }
    )
    call(client, client.upsert_connection("user_x__omop", **CONNECTION))

    assert airflow.paths[-2:] == ["POST /api/v2/connections", "PATCH /api/v2/connections/user_x__omop"]
    assert json.loads(airflow.requests[-1].content)["password"] == "s3cret-value"


def test_a_refused_connection_does_not_repeat_what_was_submitted(caplog):
    """Airflow's validation errors can echo the input, which here is a password."""
    echoed = httpx.Response(422, json={"detail": [{"msg": "bad", "input": "s3cret-value"}]})
    client, _ = build({"POST /api/v2/connections": [echoed]})

    with caplog.at_level(logging.DEBUG):
        with pytest.raises(AirflowAPIError) as caught:
            call(client, client.upsert_connection("user_x__omop", **CONNECTION))

    assert "s3cret-value" not in str(caught.value)
    assert "s3cret-value" not in caplog.text
    assert caught.value.status_code == 502


def test_a_failed_replacement_is_an_error_too(caplog):
    client, _ = build(
        {
            "POST /api/v2/connections": [httpx.Response(409, json={})],
            "PATCH /api/v2/connections/user_x__omop": [httpx.Response(500, text="s3cret-value in a trace")],
        }
    )
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(AirflowAPIError):
            call(client, client.upsert_connection("user_x__omop", **CONNECTION))
    assert "s3cret-value" not in caplog.text
