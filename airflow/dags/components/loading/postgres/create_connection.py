"""Register a PostgreSQL connection in Airflow for later components to use by id."""

from __future__ import annotations

from airflow.models import Connection
from airflow.sdk import task
from airflow.settings import Session


@task
def create_connection(
    login: str,
    password: str,
    conn_id: str = "my_postgres",
    conn_type: str = "postgres",
    host: str = "postgres",
    schema: str = "airflow",
    port: int = 5432,
) -> str:
    """Create a PostgreSQL connection in Airflow if one with this id doesn't already exist.

    Args:
        login: Database username.
        password: Database password.
        conn_id: Airflow connection id to create or reuse.
        conn_type: Airflow connection type.
        host: Database host.
        schema: Database name.
        port: Database port.

    Returns:
        The connection id, for downstream components to reference.
    """
    session = Session()
    try:
        existing = session.query(Connection).filter(Connection.conn_id == conn_id).first()
        if existing:
            return conn_id

        session.add(
            Connection(
                conn_id=conn_id, conn_type=conn_type, host=host, schema=schema, login=login, password=password, port=port
            )
        )
        session.commit()
        return conn_id
    finally:
        session.close()
