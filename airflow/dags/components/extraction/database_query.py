"""Execute a SQL query against a database connection produced by a loading component."""

from __future__ import annotations

import json
from typing import Any, Dict, Optional

import pandas as pd
from airflow.sdk import task
from sqlalchemy import create_engine
from sqlalchemy.engine import URL

from components.utils.pandas_io import to_records


def _build_engine(conn_info: Dict[str, Any]):
    """Build a SQLAlchemy engine from a connection descriptor.

    Built through ``URL.create`` rather than an interpolated string, so a password containing
    characters like ``@`` or ``/`` cannot be misread as part of the connection string.
    """
    db_type = conn_info.get("type", "postgresql").lower()

    if db_type == "postgresql":
        url = URL.create(
            "postgresql+psycopg2",
            username=conn_info.get("username", conn_info.get("login", "postgres")),
            password=conn_info.get("password", ""),
            host=conn_info.get("host", "localhost"),
            port=conn_info.get("port", 5432),
            database=conn_info.get("database", conn_info.get("schema", "postgres")),
        )
    elif db_type == "sqlite":
        url = URL.create("sqlite", database=conn_info.get("database", ":memory:"))
    else:
        raise ValueError(f"Unsupported database type: {db_type}")

    return create_engine(url)


@task
def database_query(
    connection: Dict[str, Any], query: str, parameters: Optional[str] = None
) -> Dict[str, object]:
    """Execute a SQL query against a database connection.

    Args:
        connection: Database connection info from a ``create_connection`` component.
        query: SQL query to execute.
        parameters: Query parameters as a JSON object.

    Returns:
        Dictionary containing query results and metadata.
    """
    params = json.loads(parameters) if parameters else None

    engine = _build_engine(connection.get("connection_info", {}))
    try:
        frame = pd.read_sql_query(query, engine, params=params)

        return {
            "data": to_records(frame),
            "filename": f"query_result_{hash(query)}.csv",
            "query": query,
            "row_count": len(frame),
        }
    finally:
        engine.dispose()
