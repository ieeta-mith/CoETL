"""Create a PostgreSQL table with text columns, if it doesn't already exist."""

from __future__ import annotations

from typing import Dict, List, Union

from airflow.providers.postgres.hooks.postgres import PostgresHook
from airflow.sdk import task


@task
def create_table(columns: Union[List[str], str], table_name: str, conn_id: str = "my_postgres") -> Dict[str, str]:
    """Create a table in a PostgreSQL database, with every column typed as ``TEXT``.

    Args:
        columns: Column names, as a list or a comma-separated string.
        table_name: Name of the table to create.
        conn_id: Airflow connection id of the target database.

    Returns:
        Dictionary naming the created (or already-existing) table.
    """
    table_name = table_name.strip().replace(" ", "_").split(".")[0]

    if isinstance(columns, str):
        columns = [col.strip().replace(" ", "_") for col in columns.split(",")]

    hook = PostgresHook(postgres_conn_id=conn_id)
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
