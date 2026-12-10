"""Create a PostgreSQL table with text columns, if it doesn't already exist."""

from __future__ import annotations

from typing import Dict, List, Optional, Union

from airflow.providers.postgres.hooks.postgres import PostgresHook
from airflow.sdk import task

from components.utils.connections import scoped_connection_id


@task
def create_table(
    columns: Union[List[str], str],
    table_name: str,
    conn_id: str = "my_postgres",
    user_id: Optional[str] = None,
) -> Dict[str, str]:
    """Create a table in a PostgreSQL database, with every column typed as ``TEXT``.

    Args:
        columns: Column names, as a list or a comma-separated string.
        table_name: Name of the table to create.
        conn_id: Name of the target database's connection, as the workflow gave it.
        user_id: Owning user id; only the user's own connections can be used.

    Returns:
        Dictionary naming the created (or already-existing) table.
    """
    table_name = table_name.strip().replace(" ", "_").split(".")[0]

    if isinstance(columns, str):
        columns = [col.strip().replace(" ", "_") for col in columns.split(",")]

    hook = PostgresHook(postgres_conn_id=scoped_connection_id(user_id, conn_id))
    conn = hook.get_conn()
    cursor = conn.cursor()
    try:
        column_defs = ", ".join(f'"{col}" TEXT' for col in columns)
        cursor.execute(f'CREATE TABLE IF NOT EXISTS "{table_name}" ({column_defs});')
        conn.commit()
    finally:
        cursor.close()
        conn.close()

    return {"table": table_name}
