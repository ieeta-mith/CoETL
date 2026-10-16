"""Behavioural tests for the create_table loading component.

The component only issues one raw ``CREATE TABLE IF NOT EXISTS`` statement through the DB-API
cursor Airflow's hook hands back, so a SQLite connection exercises the same code path as a real
PostgreSQL one without needing a live server or a resolvable Airflow connection.
"""

from __future__ import annotations

import sqlite3

import pytest

from conftest import call_component

pytest.importorskip("airflow.sdk", reason="Airflow is not installed in this environment")

from airflow.providers.postgres.hooks.postgres import PostgresHook  # noqa: E402

from components.loading.postgres.create_table import create_table  # noqa: E402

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
def sqlite_db_path(monkeypatch, tmp_path):
    # The component closes the connection it's given after each call, exactly like a real
    # PostgresHook consumer would, so the fake hook opens a fresh one per call rather than
    # handing out one connection that would already be closed by a second call.
    path = tmp_path / "test.db"
    monkeypatch.setattr(PostgresHook, "get_conn", lambda self: sqlite3.connect(path))
    return path


def _columns(db_path, table_name: str) -> set[str]:
    connection = sqlite3.connect(db_path)
    try:
        cursor = connection.execute(f'PRAGMA table_info("{table_name}")')
        return {row[1] for row in cursor.fetchall()}
    finally:
        connection.close()


def test_creates_a_table_with_the_given_columns(sqlite_db_path):
    result = call_component(create_table, columns="id, first_name, last_name", table_name="people", user_id=USER)

    assert result == {"table": "people"}
    assert _columns(sqlite_db_path, "people") == {"id", "first_name", "last_name"}


def test_accepts_a_list_of_columns(sqlite_db_path):
    call_component(create_table, columns=["id", "name"], table_name="things", user_id=USER)

    assert _columns(sqlite_db_path, "things") == {"id", "name"}


def test_sanitises_the_table_name(sqlite_db_path):
    result = call_component(create_table, columns="id", table_name="my table.extra", user_id=USER)

    assert result == {"table": "my_table"}
    assert _columns(sqlite_db_path, "my_table") == {"id"}


def test_is_a_no_op_for_an_existing_table(sqlite_db_path):
    call_component(create_table, columns=["id", "name"], table_name="people", user_id=USER)
    # Must not raise even though the table already exists.
    result = call_component(create_table, columns=["id", "name"], table_name="people", user_id=USER)

    assert result == {"table": "people"}


def test_it_uses_the_users_own_connection(sqlite_db_path, used_connections):
    call_component(create_table, columns="id", table_name="t", conn_id="warehouse", user_id=USER)

    assert used_connections == [f"user_{USER.replace('-', '_')}__warehouse"]


def test_two_users_naming_the_same_connection_use_different_ones(sqlite_db_path, used_connections):
    call_component(create_table, columns="id", table_name="t", conn_id="warehouse", user_id=USER)
    call_component(create_table, columns="id", table_name="t", conn_id="warehouse", user_id=OTHER)

    assert len(set(used_connections)) == 2


@pytest.mark.parametrize("user_id", [None, "", "../x", "a b"])
def test_it_refuses_to_run_without_a_user(sqlite_db_path, user_id):
    with pytest.raises(ValueError, match="belongs to a user"):
        call_component(create_table, columns="id", table_name="t", user_id=user_id)


@pytest.mark.parametrize("conn_id", ["", "../x", "a b", "user_x__y;drop", "x" * 65])
def test_it_refuses_a_connection_name_that_is_not_a_plain_name(sqlite_db_path, conn_id):
    with pytest.raises(ValueError, match="Connection name"):
        call_component(create_table, columns="id", table_name="t", conn_id=conn_id, user_id=USER)
