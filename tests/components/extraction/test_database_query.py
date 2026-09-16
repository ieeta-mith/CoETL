"""Tests for the database query extraction component.

The SQLite-backed tests need no external service and cover the component's actual logic: engine
selection, parameter binding and result shaping. The Postgres-backed test is marked
``integration`` and talks to a real server, so it only runs where one is reachable - start one
with, for example:

    docker run --rm -d -p 5432:5432 -e POSTGRES_PASSWORD=postgres postgres:17-alpine

and point ``TEST_POSTGRES_DSN`` at it if it is not on the default host/port/credentials below.
"""

from __future__ import annotations

import os

import pytest
import sqlalchemy

from conftest import call_component

pytest.importorskip("airflow.sdk", reason="Airflow is not installed in this environment")

from components.extraction.database_query import database_query  # noqa: E402

DEFAULT_POSTGRES_DSN = "postgresql+psycopg2://postgres:postgres@localhost:5432/postgres"


def test_sqlite_query_returns_rows(tmp_path):
    connection = {"connection_info": {"type": "sqlite", "database": str(tmp_path / "test.db")}}

    engine = sqlalchemy.create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    with engine.begin() as conn:
        conn.execute(sqlalchemy.text("CREATE TABLE people (id INTEGER, name TEXT)"))
        conn.execute(sqlalchemy.text("INSERT INTO people VALUES (1, 'alice'), (2, 'bob')"))
    engine.dispose()

    result = call_component(database_query, connection, "SELECT * FROM people ORDER BY id")

    assert result["data"] == [{"id": 1, "name": "alice"}, {"id": 2, "name": "bob"}]
    assert result["row_count"] == 2


def test_sqlite_query_accepts_bound_parameters(tmp_path):
    connection = {"connection_info": {"type": "sqlite", "database": str(tmp_path / "test.db")}}
    engine = sqlalchemy.create_engine(f"sqlite:///{tmp_path / 'test.db'}")
    with engine.begin() as conn:
        conn.execute(sqlalchemy.text("CREATE TABLE people (id INTEGER, name TEXT)"))
        conn.execute(sqlalchemy.text("INSERT INTO people VALUES (1, 'alice'), (2, 'bob')"))
    engine.dispose()

    result = call_component(
        database_query,
        connection,
        "SELECT * FROM people WHERE name = :name",
        parameters='{"name": "bob"}',
    )

    assert result["data"] == [{"id": 2, "name": "bob"}]


def test_unsupported_database_type_raises():
    connection = {"connection_info": {"type": "oracle"}}

    with pytest.raises(ValueError, match="Unsupported database type"):
        call_component(database_query, connection, "SELECT 1")


@pytest.fixture
def postgres_dsn():
    dsn = os.environ.get("TEST_POSTGRES_DSN", DEFAULT_POSTGRES_DSN)
    engine = sqlalchemy.create_engine(dsn)
    try:
        with engine.connect():
            pass
    except sqlalchemy.exc.OperationalError:
        pytest.skip("no reachable Postgres integration target")
    finally:
        engine.dispose()
    return dsn


@pytest.mark.integration
def test_postgres_query_returns_rows(postgres_dsn):
    url = sqlalchemy.make_url(postgres_dsn)
    connection = {
        "connection_info": {
            "type": "postgresql",
            "host": url.host,
            "port": url.port,
            "database": url.database,
            "username": url.username,
            "password": url.password,
        }
    }

    setup_engine = sqlalchemy.create_engine(postgres_dsn)
    with setup_engine.begin() as conn:
        conn.execute(sqlalchemy.text("DROP TABLE IF EXISTS coetl_test_people"))
        conn.execute(sqlalchemy.text("CREATE TABLE coetl_test_people (id INTEGER, name TEXT)"))
        conn.execute(sqlalchemy.text("INSERT INTO coetl_test_people VALUES (1, 'alice'), (2, 'bob')"))
    setup_engine.dispose()

    result = call_component(database_query, connection, "SELECT * FROM coetl_test_people ORDER BY id")

    assert result["data"] == [{"id": 1, "name": "alice"}, {"id": 2, "name": "bob"}]
