"""Write a workflow's data to a PostgreSQL table, adding to it if it already exists."""

from __future__ import annotations

from typing import Dict, Optional

import pandas as pd
from airflow.providers.postgres.hooks.postgres import PostgresHook
from airflow.sdk import task

from components.utils.connections import scoped_connection_id


@task
def write_to_db(
    data: Dict[str, object],
    table_name: str,
    conn_id: str = "my_postgres",
    user_id: Optional[str] = None,
) -> None:
    """Append a DataFrame to a PostgreSQL table, creating the table if there is none.

    Rows are added as they are: nothing is matched against what the table already holds, so a
    workflow that runs twice writes its rows twice.

    Args:
        data: A dict keyed by table name, holding the records to write under ``table_name``.
        table_name: Name of both the key to read from ``data`` and the table to write.
        conn_id: Name of the target database's connection, as the workflow gave it.
        user_id: Owning user id; only the user's own connections can be used.
    """
    table_name = table_name.strip().replace(" ", "_").split(".")[0]

    frame = pd.DataFrame(data[table_name])

    hook = PostgresHook(postgres_conn_id=scoped_connection_id(user_id, conn_id))
    engine = hook.get_sqlalchemy_engine()
    try:
        frame.to_sql(table_name, engine, if_exists="append", index=False)
    finally:
        engine.dispose()
