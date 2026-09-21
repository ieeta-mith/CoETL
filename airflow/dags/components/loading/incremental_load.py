"""Load data incrementally, inserting new records and updating existing ones by key."""

from __future__ import annotations

import os
from datetime import datetime
from typing import Dict, List, Optional

import pandas as pd
from airflow.sdk import task
from sqlalchemy import create_engine, inspect, text

SHARED_DATA_DIR = "/shared_data/"


def _row_keys(frame: pd.DataFrame, key_cols: List[str]) -> pd.Series:
    """Build a single composite-key string per row, for membership comparisons."""
    return frame[key_cols].apply(lambda row: "|".join(row.astype(str)), axis=1)


def _filter_by_timestamp(frame: pd.DataFrame, timestamp_column: Optional[str], last_sync_timestamp: Optional[str]) -> pd.DataFrame:
    """Keep only rows newer than ``last_sync_timestamp``, if both are given."""
    if not (timestamp_column and last_sync_timestamp):
        return frame
    try:
        sync_time = pd.to_datetime(last_sync_timestamp)
        return frame[pd.to_datetime(frame[timestamp_column]) > sync_time]
    except (ValueError, TypeError):
        return frame


def _delete_matching_rows(engine, table_name: str, key_cols: List[str], rows: pd.DataFrame) -> None:
    """Delete every row in ``table_name`` whose key columns match a row in ``rows``.

    Values are bound as query parameters rather than interpolated into the SQL string, so a key
    value containing a quote or SQL metacharacter cannot alter the statement being executed.
    """
    clauses = []
    params: Dict[str, object] = {}
    for i, (_, row) in enumerate(rows.iterrows()):
        column_clauses = []
        for col in key_cols:
            param_name = f"{col}_{i}"
            column_clauses.append(f'"{col}" = :{param_name}')
            params[param_name] = row[col]
        clauses.append(f"({' AND '.join(column_clauses)})")

    query = text(f'DELETE FROM "{table_name}" WHERE {" OR ".join(clauses)}')
    with engine.begin() as conn:
        conn.execute(query, params)


def _incremental_load_to_database(
    new_df: pd.DataFrame,
    connection_string: str,
    key_cols: List[str],
    timestamp_column: Optional[str],
    last_sync_timestamp: Optional[str],
    delete_detection: bool,
    data: Dict[str, object],
) -> Dict[str, object]:
    """Perform an incremental load into a database table."""
    table_name = (data.get("table_name") or data.get("filename", "incremental_table")).split(".")[0]
    table_name = table_name.replace("-", "_").replace(" ", "_")

    engine = create_engine(connection_string)
    try:
        existing_df = pd.read_sql_table(table_name, engine) if inspect(engine).has_table(table_name) else None

        inserts = updates = deletes = 0

        if existing_df is None or len(existing_df) == 0:
            new_df.to_sql(table_name, engine, if_exists="replace", index=False)
            inserts = len(new_df)
        else:
            filtered_new_df = _filter_by_timestamp(new_df, timestamp_column, last_sync_timestamp)

            if len(filtered_new_df) == 0:
                return {
                    "data": [{"message": "No new data to process"}],
                    "filename": f"incremental_load_{table_name}.csv",
                    "destination": connection_string,
                    "table_name": table_name,
                    "inserts": 0,
                    "updates": 0,
                    "deletes": 0,
                }

            existing_keys = _row_keys(existing_df, key_cols)
            new_keys = _row_keys(filtered_new_df, key_cols)

            insert_df = filtered_new_df[~new_keys.isin(existing_keys)]
            update_df = filtered_new_df[new_keys.isin(existing_keys)]

            if len(insert_df) > 0:
                insert_df.to_sql(table_name, engine, if_exists="append", index=False)
                inserts = len(insert_df)

            if len(update_df) > 0:
                _delete_matching_rows(engine, table_name, key_cols, update_df)
                update_df.to_sql(table_name, engine, if_exists="append", index=False)
                updates = len(update_df)

            if delete_detection:
                deletes = int((~existing_keys.isin(new_keys)).sum())

        return {
            "data": [{"message": f"Incremental load completed: {inserts} inserts, {updates} updates, {deletes} deletes"}],
            "filename": f"incremental_load_{table_name}.csv",
            "destination": connection_string,
            "table_name": table_name,
            "inserts": inserts,
            "updates": updates,
            "deletes": deletes,
            "last_sync_timestamp": datetime.now().isoformat(),
            "key_columns": key_cols,
            "timestamp_column": timestamp_column,
        }
    finally:
        engine.dispose()


def _incremental_load_to_file(
    new_df: pd.DataFrame,
    destination: str,
    key_cols: List[str],
    timestamp_column: Optional[str],
    last_sync_timestamp: Optional[str],
) -> Dict[str, object]:
    """Perform an incremental load into a local file, merging by key column."""
    file_path = destination if destination.startswith("/") else os.path.join(SHARED_DATA_DIR, destination)
    os.makedirs(os.path.dirname(file_path) or SHARED_DATA_DIR, exist_ok=True)

    existing_df = None
    if os.path.exists(file_path):
        file_ext = os.path.splitext(destination)[1].lower()
        try:
            if file_ext == ".json":
                existing_df = pd.read_json(file_path)
            elif file_ext == ".parquet":
                existing_df = pd.read_parquet(file_path)
            else:
                existing_df = pd.read_csv(file_path, dtype=str)
        except (OSError, ValueError):
            existing_df = None

    inserts = updates = 0

    if existing_df is None or len(existing_df) == 0:
        combined_df = new_df
        inserts = len(new_df)
    else:
        filtered_new_df = _filter_by_timestamp(new_df, timestamp_column, last_sync_timestamp)

        existing_keys = _row_keys(existing_df, key_cols)
        new_keys = _row_keys(filtered_new_df, key_cols)

        kept_existing = existing_df[~existing_keys.isin(new_keys)]
        combined_df = pd.concat([kept_existing, filtered_new_df], ignore_index=True)

        inserts = int((~new_keys.isin(existing_keys)).sum())
        updates = int(new_keys.isin(existing_keys).sum())

    file_ext = os.path.splitext(destination)[1].lower()
    if file_ext == ".json":
        combined_df.to_json(file_path, orient="records", indent=2)
    elif file_ext == ".parquet":
        combined_df.to_parquet(file_path, index=False)
    else:
        combined_df.to_csv(file_path, index=False)

    return {
        "data": [{"message": f"Incremental load completed: {inserts} inserts, {updates} updates"}],
        "filename": f"incremental_load_{os.path.basename(destination)}",
        "destination": destination,
        "file_path": file_path,
        "inserts": inserts,
        "updates": updates,
        "total_rows": len(combined_df),
        "last_sync_timestamp": datetime.now().isoformat(),
        "key_columns": key_cols,
        "timestamp_column": timestamp_column,
    }


@task
def incremental_load(
    data: Dict[str, object],
    destination: str,
    key_columns: str,
    timestamp_column: Optional[str] = None,
    last_sync_timestamp: Optional[str] = None,
    delete_detection: bool = False,
) -> Dict[str, object]:
    """Load data incrementally based on key columns and timestamps.

    Args:
        data: Input data from a transformation task.
        destination: Destination table (database connection string) or file path.
        key_columns: Columns identifying a unique record, comma-separated.
        timestamp_column: Column tracking record updates, used to filter to new rows.
        last_sync_timestamp: Timestamp of the previous sync.
        delete_detection: Whether to count existing records missing from the new data.

    Returns:
        Dictionary containing incremental load results and metadata.
    """
    input_data = data.get("data", [])
    if not input_data:
        raise ValueError("No data provided for incremental loading")

    new_df = pd.DataFrame(input_data)

    key_cols = [col.strip() for col in key_columns.split(",")]
    missing_key_cols = [col for col in key_cols if col not in new_df.columns]
    if missing_key_cols:
        raise ValueError(f"Key columns not found in data: {missing_key_cols}")

    if timestamp_column and timestamp_column not in new_df.columns:
        raise ValueError(f"Timestamp column '{timestamp_column}' not found in data")

    if destination.startswith(("postgresql://", "mysql://", "sqlite:///")):
        return _incremental_load_to_database(
            new_df, destination, key_cols, timestamp_column, last_sync_timestamp, delete_detection, data
        )
    return _incremental_load_to_file(new_df, destination, key_cols, timestamp_column, last_sync_timestamp)
