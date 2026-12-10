"""Check that a database connection the workflow refers to exists, and pass its name on.

The connection itself - host, database, login and password - is not created here. It is stored when
the workflow is submitted, by the API, so that those details are never written into the workflow
or the DAG file, and a task cannot write to the orchestrator's own database in any case.
"""

from __future__ import annotations

from typing import Optional

from airflow.exceptions import AirflowNotFoundException
from airflow.sdk import BaseHook, task

from components.utils.connections import scoped_connection_id

SUPPORTED_TYPE = "postgres"


@task
def create_connection(conn_id: str = "my_postgres", user_id: Optional[str] = None) -> str:
    """Confirm the caller's PostgreSQL connection exists.

    Args:
        conn_id: The connection's name, as the workflow gave it.
        user_id: Owning user id; connections are looked up under the user's own ids only.

    Returns:
        The connection's name, for downstream components to reference.

    Raises:
        ValueError: If the user has no such connection, or it is not a PostgreSQL one.
    """
    try:
        connection = BaseHook.get_connection(scoped_connection_id(user_id, conn_id))
    except AirflowNotFoundException:
        raise ValueError(
            f"There is no connection named '{conn_id}'. Fill in its host, database, login and "
            "password, and submit the workflow again."
        ) from None

    if connection.conn_type != SUPPORTED_TYPE:
        raise ValueError(f"Connection '{conn_id}' is not a PostgreSQL connection")
    return conn_id
