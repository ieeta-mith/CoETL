"""Behavioural tests for the write_to_db loading component."""

from __future__ import annotations

import pytest
import sqlalchemy

from conftest import call_component

pytest.importorskip("airflow.sdk", reason="Airflow is not installed in this environment")

from airflow.providers.postgres.hooks.postgres import PostgresHook  # noqa: E402

from components.loading.postgres.write_to_db import write_to_db  # noqa: E402


@pytest.fixture
def sqlite_dsn(monkeypatch, tmp_path):
    dsn = f"sqlite:///{tmp_path / 'test.db'}"
    monkeypatch.setattr(PostgresHook, "get_sqlalchemy_engine", lambda self: sqlalchemy.create_engine(dsn))
    return dsn


def test_writes_records_to_a_new_table(sqlite_dsn):
    records = [{"id": 1, "name": "alice"}, {"id": 2, "name": "bob"}]

    call_component(write_to_db, data={"people": records}, table_name="people")

    engine = sqlalchemy.create_engine(sqlite_dsn)
    try:
        with engine.connect() as conn:
            rows = conn.execute(sqlalchemy.text("SELECT id, name FROM people ORDER BY id")).fetchall()
    finally:
        engine.dispose()

    assert [tuple(row) for row in rows] == [(1, "alice"), (2, "bob")]


def test_replaces_an_existing_table(sqlite_dsn):
    call_component(write_to_db, data={"people": [{"id": 1, "name": "alice"}]}, table_name="people")
    call_component(write_to_db, data={"people": [{"id": 2, "name": "bob"}]}, table_name="people")

    engine = sqlalchemy.create_engine(sqlite_dsn)
    try:
        with engine.connect() as conn:
            rows = conn.execute(sqlalchemy.text("SELECT id, name FROM people")).fetchall()
    finally:
        engine.dispose()

    assert [tuple(row) for row in rows] == [(2, "bob")]


def test_sanitises_the_table_name(sqlite_dsn):
    call_component(write_to_db, data={"my_people": [{"id": 1}]}, table_name="my people.extra")

    engine = sqlalchemy.create_engine(sqlite_dsn)
    try:
        with engine.connect() as conn:
            rows = conn.execute(sqlalchemy.text("SELECT id FROM my_people")).fetchall()
    finally:
        engine.dispose()

    assert [tuple(row) for row in rows] == [(1,)]
