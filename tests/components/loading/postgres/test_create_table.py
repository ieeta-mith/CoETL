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
    result = call_component(create_table, columns="id, first_name, last_name", table_name="people")

    assert result == {"table": "people"}
    assert _columns(sqlite_db_path, "people") == {"id", "first_name", "last_name"}


def test_accepts_a_list_of_columns(sqlite_db_path):
    call_component(create_table, columns=["id", "name"], table_name="things")

    assert _columns(sqlite_db_path, "things") == {"id", "name"}


def test_sanitises_the_table_name(sqlite_db_path):
    result = call_component(create_table, columns="id", table_name="my table.extra")

    assert result == {"table": "my_table"}
    assert _columns(sqlite_db_path, "my_table") == {"id"}


def test_is_a_no_op_for_an_existing_table(sqlite_db_path):
    call_component(create_table, columns=["id", "name"], table_name="people")
    # Must not raise even though the table already exists.
    result = call_component(create_table, columns=["id", "name"], table_name="people")

    assert result == {"table": "people"}
