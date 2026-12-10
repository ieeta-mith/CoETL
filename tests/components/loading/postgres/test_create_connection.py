"""Behavioural tests for the create_connection component.

The component checks that the user's connection exists and is a PostgreSQL one; the connection is
stored when the workflow is submitted. The lookup is faked at the hook, since a real one goes through
Airflow's execution API.
"""

from __future__ import annotations

import pytest

from conftest import call_component

pytest.importorskip("airflow.sdk", reason="Airflow is not installed in this environment")

from airflow.exceptions import AirflowNotFoundException  # noqa: E402

import components.loading.postgres.create_connection as create_connection_module  # noqa: E402
from components.loading.postgres.create_connection import create_connection  # noqa: E402

USER = "3f0a1c22-9b41-4d0e-8a77-2c1f5b6e0a19"
OTHER = "11111111-2222-3333-4444-555555555555"


class FakeConnection:
    def __init__(self, conn_type="postgres"):
        self.conn_type = conn_type


@pytest.fixture
def store(monkeypatch):
    """Airflow's connection store: ids to connections, and a record of what was asked for."""
    connections: dict[str, FakeConnection] = {}
    asked: list[str] = []

    class FakeHook:
        @staticmethod
        def get_connection(conn_id):
            asked.append(conn_id)
            if conn_id not in connections:
                raise AirflowNotFoundException("The conn_id isn't defined")
            return connections[conn_id]

    monkeypatch.setattr(create_connection_module, "BaseHook", FakeHook)
    return connections, asked


def scoped(user, name):
    return f"user_{user.replace('-', '_')}__{name}"


def test_it_returns_the_name_of_a_connection_the_user_has(store):
    connections, _ = store
    connections[scoped(USER, "warehouse")] = FakeConnection()

    assert call_component(create_connection, conn_id="warehouse", user_id=USER) == "warehouse"


def test_it_looks_only_under_the_users_own_id(store):
    connections, asked = store
    connections[scoped(USER, "warehouse")] = FakeConnection()

    call_component(create_connection, conn_id="warehouse", user_id=USER)

    assert asked == [scoped(USER, "warehouse")]


def test_a_connection_another_user_made_is_not_found(store):
    connections, _ = store
    connections[scoped(OTHER, "warehouse")] = FakeConnection()

    with pytest.raises(ValueError, match="There is no connection named 'warehouse'"):
        call_component(create_connection, conn_id="warehouse", user_id=USER)


@pytest.mark.parametrize("conn_id", ["postgres_default", "airflow_db", "my_postgres"])
def test_a_connection_the_operator_configured_cannot_be_named(store, conn_id):
    connections, _ = store
    connections[conn_id] = FakeConnection()  # exists in the store, under its own unscoped id

    with pytest.raises(ValueError, match="There is no connection named"):
        call_component(create_connection, conn_id=conn_id, user_id=USER)


def test_a_connection_that_is_not_postgres_is_refused(store):
    connections, _ = store
    connections[scoped(USER, "other")] = FakeConnection(conn_type="mysql")

    with pytest.raises(ValueError, match="not a PostgreSQL connection"):
        call_component(create_connection, conn_id="other", user_id=USER)


def test_the_error_does_not_reveal_the_scoped_id(store):
    with pytest.raises(ValueError) as caught:
        call_component(create_connection, conn_id="warehouse", user_id=USER)
    assert USER not in str(caught.value) and "user_" not in str(caught.value)


@pytest.mark.parametrize("user_id", [None, "", "../x"])
def test_it_refuses_to_run_without_a_user(store, user_id):
    with pytest.raises(ValueError, match="belongs to a user"):
        call_component(create_connection, conn_id="warehouse", user_id=user_id)
