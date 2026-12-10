"""Behavioural tests for the write_to_db loading component."""

from __future__ import annotations

import pytest
import sqlalchemy

from conftest import call_component

pytest.importorskip("airflow.sdk", reason="Airflow is not installed in this environment")

from airflow.providers.postgres.hooks.postgres import PostgresHook  # noqa: E402

from components.loading.postgres.write_to_db import write_to_db  # noqa: E402

USER = "3f0a1c22-9b41-4d0e-8a77-2c1f5b6e0a19"
OTHER = "11111111-2222-3333-4444-555555555555"


@pytest.fixture
def used_connections(monkeypatch):
    """The connection ids the component asked Airflow's hook for."""
    seen: list = []
    original = PostgresHook.__init__

    def recording_init(self, *args, **kwargs):
        seen.append(kwargs.get("postgres_conn_id"))
        original(self, *args, **kwargs)

    monkeypatch.setattr(PostgresHook, "__init__", recording_init)
    return seen


@pytest.fixture
def sqlite_dsn(monkeypatch, tmp_path):
    dsn = f"sqlite:///{tmp_path / 'test.db'}"
    monkeypatch.setattr(PostgresHook, "get_sqlalchemy_engine", lambda self: sqlalchemy.create_engine(dsn))
    return dsn


def test_writes_records_to_a_new_table(sqlite_dsn):
    records = [{"id": 1, "name": "alice"}, {"id": 2, "name": "bob"}]

    call_component(write_to_db, data={"people": records}, table_name="people", user_id=USER)

    engine = sqlalchemy.create_engine(sqlite_dsn)
    try:
        with engine.connect() as conn:
            rows = conn.execute(sqlalchemy.text("SELECT id, name FROM people ORDER BY id")).fetchall()
    finally:
        engine.dispose()

    assert [tuple(row) for row in rows] == [(1, "alice"), (2, "bob")]


def rows_of(dsn, query):
    engine = sqlalchemy.create_engine(dsn)
    try:
        with engine.connect() as conn:
            return [tuple(row) for row in conn.execute(sqlalchemy.text(query)).fetchall()]
    finally:
        engine.dispose()


def test_adds_to_an_existing_table(sqlite_dsn):
    call_component(write_to_db, data={"people": [{"id": 1, "name": "alice"}]}, table_name="people", user_id=USER)
    call_component(write_to_db, data={"people": [{"id": 2, "name": "bob"}]}, table_name="people", user_id=USER)

    assert rows_of(sqlite_dsn, "SELECT id, name FROM people ORDER BY id") == [(1, "alice"), (2, "bob")]


def test_a_repeated_row_is_written_again(sqlite_dsn):
    """No key is looked at: running a workflow twice writes its rows twice, by design."""
    data = {"people": [{"id": 1, "name": "alice"}]}
    call_component(write_to_db, data=data, table_name="people", user_id=USER)
    call_component(write_to_db, data=data, table_name="people", user_id=USER)

    assert rows_of(sqlite_dsn, "SELECT id, name FROM people") == [(1, "alice"), (1, "alice")]


def test_adds_to_a_table_that_was_made_beforehand(sqlite_dsn):
    engine = sqlalchemy.create_engine(sqlite_dsn)
    with engine.begin() as conn:
        conn.execute(sqlalchemy.text("CREATE TABLE people (id TEXT, name TEXT)"))
    engine.dispose()

    call_component(write_to_db, data={"people": [{"id": "1", "name": "alice"}]}, table_name="people", user_id=USER)

    assert rows_of(sqlite_dsn, "SELECT id, name FROM people") == [("1", "alice")]


def test_sanitises_the_table_name(sqlite_dsn):
    call_component(write_to_db, data={"my_people": [{"id": 1}]}, table_name="my people.extra", user_id=USER)

    engine = sqlalchemy.create_engine(sqlite_dsn)
    try:
        with engine.connect() as conn:
            rows = conn.execute(sqlalchemy.text("SELECT id FROM my_people")).fetchall()
    finally:
        engine.dispose()

    assert [tuple(row) for row in rows] == [(1,)]


def test_it_uses_the_users_own_connection(sqlite_dsn, used_connections):
    call_component(write_to_db, data={"t": [{"a": 1}]}, table_name="t", conn_id="warehouse", user_id=USER)

    assert used_connections == [f"user_{USER.replace('-', '_')}__warehouse"]


def test_a_connection_another_user_made_is_not_reachable_by_naming_it(sqlite_dsn, used_connections):
    """The name a workflow gives is looked up under the workflow owner's id, whatever it says."""
    call_component(write_to_db, data={"t": [{"a": 1}]}, table_name="t", conn_id=f"user_{OTHER}__warehouse", user_id=USER)

    assert used_connections == [f"user_{USER.replace('-', '_')}__user_{OTHER}__warehouse"]
    assert not any(used.startswith(f"user_{OTHER.replace('-', '_')}") for used in used_connections)


@pytest.mark.parametrize("user_id", [None, "", "../x"])
def test_it_refuses_to_run_without_a_user(sqlite_dsn, user_id):
    with pytest.raises(ValueError, match="belongs to a user"):
        call_component(write_to_db, data={"t": [{"a": 1}]}, table_name="t", user_id=user_id)


def test_the_migrate_output_shape_is_what_it_reads(sqlite_dsn):
    """Migrate returns `{"person": [...], "observation": [...]}`, keyed by table name."""
    migrated = {"person": [{"person_id": 1}], "observation": [{"observation_id": 7, "person_id": 1}]}

    call_component(write_to_db, data=migrated, table_name="person", user_id=USER)
    call_component(write_to_db, data=migrated, table_name="observation", user_id=USER)

    engine = sqlalchemy.create_engine(sqlite_dsn)
    try:
        with engine.connect() as conn:
            persons = conn.execute(sqlalchemy.text("SELECT person_id FROM person")).fetchall()
            observations = conn.execute(sqlalchemy.text("SELECT observation_id FROM observation")).fetchall()
    finally:
        engine.dispose()
    assert [tuple(r) for r in persons] == [(1,)] and [tuple(r) for r in observations] == [(7,)]
