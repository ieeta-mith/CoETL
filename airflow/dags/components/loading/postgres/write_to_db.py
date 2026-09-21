"""Write a workflow's data to a PostgreSQL table, replacing it if it already exists."""

from __future__ import annotations

from typing import Dict

import pandas as pd
from airflow.providers.postgres.hooks.postgres import PostgresHook
from airflow.sdk import task


@task
def write_to_db(data: Dict[str, object], table_name: str, conn_id: str = "my_postgres") -> None:
    """Write a DataFrame to a PostgreSQL table.

    Args:
        data: A dict keyed by table name, holding the records to write under ``table_name``.
        table_name: Name of both the key to read from ``data`` and the table to write.
        conn_id: Airflow connection id of the target database.
    """
    table_name = table_name.strip().replace(" ", "_").split(".")[0]

    frame = pd.DataFrame(data[table_name])

    hook = PostgresHook(postgres_conn_id=conn_id)
    engine = hook.get_sqlalchemy_engine()
    try:
        frame.to_sql(table_name, engine, if_exists="replace", index=False)
    finally:
        engine.dispose()
