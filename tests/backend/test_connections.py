"""Taking a database connection out of a workflow."""

from __future__ import annotations

import pytest

from api.utils.connections import CONSUMED_FIELDS, ConnectionRejected, prepare, scoped_connection_id
from api.utils.db_hosts import DatabaseHostPolicy, HostRefused
from api.utils.dag_factory import render_dag

USER = "3f0a1c22-9b41-4d0e-8a77-2c1f5b6e0a19"
PASSWORD = "s3cret-value"


def policy(*entries):
    return DatabaseHostPolicy(tuple(entries), resolver=lambda host: (_ for _ in ()).throw(HostRefused("unresolvable")))


def field(name, value):
    return {"name": name, "value": value, "type": "string"}


def connection_task(**overrides):
    values = {
        "conn id": "omop",
        "conn type": "postgres",
        "host": "10.20.30.40",
        "schema": "omop",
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
        "config": [field(name, value) for name, value in values.items()],
        "dependencies": [],
    }


def csv_task():
    return {"id": "read", "content": "CSV", "type": "Extraction", "subtype": "", "config": [field("filename", "in.csv")], "dependencies": []}


def workflow(*tasks):
    return {"dag_id": "Load", "tasks": list(tasks)}


ALLOWED = policy("10.20.0.0/16")


def test_a_filled_in_connection_is_taken_out_and_described():
    redacted, specs = prepare(workflow(csv_task(), connection_task()), USER, ALLOWED)

    [spec] = specs
    assert spec.connection_id == f"user_{USER.replace('-', '_')}__omop"
    assert (spec.host, spec.port, spec.schema, spec.login, spec.password) == ("10.20.30.40", 5432, "omop", "loader", PASSWORD)
    connect = next(t for t in redacted["tasks"] if t["id"] == "connect")
    assert [item["name"] for item in connect["config"]] == ["conn id"]


def test_nothing_of_the_connection_but_its_name_reaches_the_compiled_dag():
    redacted, _ = prepare(workflow(csv_task(), connection_task(schema="clinical_cdm")), USER, ALLOWED)

    source = render_dag(redacted, USER)

    for secret in (PASSWORD, "loader", "10.20.30.40", "clinical_cdm"):
        assert secret not in source, secret
    assert "conn_id='omop'" in source


def test_the_workflow_it_was_given_is_not_changed():
    original = workflow(csv_task(), connection_task())
    snapshot = repr(original)
    prepare(original, USER, ALLOWED)
    assert repr(original) == snapshot


def test_a_task_that_is_not_a_connection_is_left_alone():
    task = csv_task()
    task["config"].append(field("password", "not-a-connection-secret"))
    redacted, specs = prepare(workflow(task), USER, ALLOWED)
    assert specs == [] and redacted["tasks"][0]["config"] == task["config"]


def test_a_template_with_nothing_filled_in_is_accepted_and_stores_nothing():
    blank = connection_task(host="", schema="", login="", password="")
    redacted, specs = prepare(workflow(blank), USER, ALLOWED)
    assert specs == []
    assert [item["name"] for item in redacted["tasks"][0]["config"]] == ["conn id"]


@pytest.mark.parametrize("missing", ["host", "schema", "login", "password"])
def test_a_connection_that_is_half_filled_in_is_refused(missing):
    with pytest.raises(ConnectionRejected, match=f"incomplete: {missing}"):
        prepare(workflow(connection_task(**{missing: ""})), USER, ALLOWED)


def test_the_port_defaults_and_is_checked():
    _, [spec] = prepare(workflow(connection_task(port="")), USER, ALLOWED)
    assert spec.port == 5432
    for bad in ("abc", "0", "65536", "-1", "5432; drop"):
        with pytest.raises(ConnectionRejected, match="Port"):
            prepare(workflow(connection_task(port=bad)), USER, ALLOWED)


@pytest.mark.parametrize("conn_type", ["mysql", "ssh", "http", "sqlite"])
def test_only_postgres_connections_are_stored(conn_type):
    with pytest.raises(ConnectionRejected, match="PostgreSQL"):
        prepare(workflow(connection_task(**{"conn type": conn_type})), USER, ALLOWED)


@pytest.mark.parametrize("host", ["127.0.0.1", "169.254.169.254", "10.99.0.1", "203.0.113.9", "localhost"])
def test_a_host_that_is_not_listed_or_is_never_acceptable_is_refused(host):
    with pytest.raises(ConnectionRejected, match="not permitted"):
        prepare(workflow(connection_task(host=host)), USER, ALLOWED)


def test_no_list_means_no_database():
    with pytest.raises(ConnectionRejected, match="not permitted"):
        prepare(workflow(connection_task()), USER, policy())


@pytest.mark.parametrize("name", ["", "a b", "../x", "a.b", "x" * 65, "omop;drop"])
def test_a_connection_name_that_is_not_plain_is_refused(name):
    with pytest.raises(ConnectionRejected, match="Connection name"):
        prepare(workflow(connection_task(**{"conn id": name})), USER, ALLOWED)


def test_a_refusal_does_not_repeat_the_credentials():
    with pytest.raises(ConnectionRejected) as caught:
        prepare(workflow(connection_task(host="203.0.113.9")), USER, ALLOWED)
    assert PASSWORD not in str(caught.value) and "loader" not in str(caught.value)


def test_a_spec_does_not_print_its_credentials():
    _, [spec] = prepare(workflow(connection_task()), USER, ALLOWED)
    assert PASSWORD not in repr(spec) and "loader" not in repr(spec)


def test_two_connections_in_one_workflow_are_both_taken_out():
    second = connection_task(**{"conn id": "staging"})
    second["id"] = "connect_two"
    _, specs = prepare(workflow(connection_task(), second), USER, ALLOWED)
    assert [s.connection_id.split("__")[1] for s in specs] == ["omop", "staging"]


def test_the_id_a_user_gets_is_theirs_alone():
    other = "11111111-2222-3333-4444-555555555555"
    assert scoped_connection_id(USER, "omop") != scoped_connection_id(other, "omop")
    assert scoped_connection_id(USER, f"user_{other.replace('-', '_')}__omop").startswith(f"user_{USER.replace('-', '_')}__")


def test_the_consumed_fields_are_the_ones_prepare_removes():
    redacted, _ = prepare(workflow(connection_task()), USER, ALLOWED)
    remaining = {item["name"].replace(" ", "_") for item in redacted["tasks"][0]["config"]}
    assert remaining.isdisjoint(CONSUMED_FIELDS["create_connection"])
