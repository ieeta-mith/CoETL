"""Behavioural tests for the create_connection loading component.

Airflow's own connection store is a SQLAlchemy-mapped table (``airflow.models.Connection``)
reached through ``airflow.settings.Session``. Rather than requiring a fully migrated Airflow
metadata database, these tests point that session at a throwaway SQLite database holding just the
one table the component touches.
"""

from __future__ import annotations

import pytest
import sqlalchemy
from sqlalchemy.orm import sessionmaker

from conftest import call_component

pytest.importorskip("airflow.sdk", reason="Airflow is not installed in this environment")

from airflow.models import Connection  # noqa: E402

import components.loading.postgres.create_connection as create_connection_module  # noqa: E402
from components.loading.postgres.create_connection import create_connection  # noqa: E402


@pytest.fixture
def fake_session_factory(tmp_path, monkeypatch):
    engine = sqlalchemy.create_engine(f"sqlite:///{tmp_path / 'connections.db'}")
    Connection.metadata.create_all(bind=engine, tables=[Connection.__table__])
    factory = sessionmaker(bind=engine)
    monkeypatch.setattr(create_connection_module, "Session", factory)
    return factory


def test_creates_a_connection_with_the_given_fields(fake_session_factory):
    result = call_component(
        create_connection,
        login="scott",
        password="tiger",
        conn_id="warehouse",
        conn_type="postgres",
        host="warehouse.internal",
        schema="analytics",
        port=5433,
    )

    assert result == "warehouse"

    session = fake_session_factory()
    try:
        stored = session.query(Connection).filter(Connection.conn_id == "warehouse").one()
        assert stored.login == "scott"
        assert stored.host == "warehouse.internal"
        assert stored.schema == "analytics"
        assert stored.port == 5433
    finally:
        session.close()


def test_uses_local_dev_defaults_when_only_credentials_are_given(fake_session_factory):
    call_component(create_connection, login="airflow", password="airflow", conn_id="default_style")

    session = fake_session_factory()
    try:
        stored = session.query(Connection).filter(Connection.conn_id == "default_style").one()
        assert stored.host == "postgres"
        assert stored.schema == "airflow"
        assert stored.port == 5432
    finally:
        session.close()


def test_is_idempotent_for_an_existing_conn_id(fake_session_factory):
    call_component(create_connection, login="original", password="original-pw", conn_id="dup")
    result = call_component(create_connection, login="different", password="different-pw", conn_id="dup")

    assert result == "dup"

    session = fake_session_factory()
    try:
        # The second call must not have overwritten the original credentials.
        stored = session.query(Connection).filter(Connection.conn_id == "dup").one()
        assert stored.login == "original"
    finally:
        session.close()
