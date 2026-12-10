"""Load data in batches to a database, a file, or a directory of batch files."""

from __future__ import annotations

import concurrent.futures
import math
import os
from typing import Dict, List

import pandas as pd
from airflow.sdk import task
from sqlalchemy import create_engine

from components.utils.paths import resolve_within

SHARED_DATA_DIR = "/shared_data/"


def _load_batch_to_db(batch: pd.DataFrame, connection_string: str, table_name: str, if_exists: str) -> int:
    """Load a single batch to a database table; returns the number of rows loaded."""
    engine = create_engine(connection_string)
    try:
        batch.to_sql(table_name, engine, if_exists=if_exists, index=False)
        return len(batch)
    finally:
        engine.dispose()


def _load_to_database(
    frame: pd.DataFrame, connection_string: str, load_mode: str, batch_size: int, parallel_workers: int, data: Dict[str, object]
) -> Dict[str, object]:
    """Load a frame to a database table in batches, optionally in parallel."""
    table_name = data.get("filename", "batch_load_table").split(".")[0].replace("-", "_").replace(" ", "_")
    if_exists = {"append": "append", "overwrite": "replace", "upsert": "append"}.get(load_mode, "append")

    total_rows = len(frame)
    batches = [frame[i : i + batch_size] for i in range(0, total_rows, batch_size)]

    # The first batch decides whether the table is created fresh or appended to (per `load_mode`)
    # - running it concurrently with the rest would race multiple threads to create the same
    # table. It always runs first and alone; only the remaining batches run in parallel.
    rows_loaded = [_load_batch_to_db(batches[0], connection_string, table_name, if_exists)]
    remaining_batches = batches[1:]

    if parallel_workers > 1 and len(remaining_batches) > 1:
        with concurrent.futures.ThreadPoolExecutor(max_workers=parallel_workers) as executor:
            futures = [
                executor.submit(_load_batch_to_db, batch, connection_string, table_name, "append")
                for batch in remaining_batches
            ]
            rows_loaded += [future.result() for future in concurrent.futures.as_completed(futures)]
    else:
        rows_loaded += [_load_batch_to_db(batch, connection_string, table_name, "append") for batch in remaining_batches]

    total_loaded = sum(rows_loaded)

    return {
        "data": [{"message": f"Successfully loaded {total_loaded} rows to {table_name}"}],
        "filename": f"batch_load_{table_name}.csv",
        "destination": connection_string,
        "table_name": table_name,
        "total_rows": total_rows,
        "rows_loaded": total_loaded,
        "batches_processed": len(batches),
        "successful_batches": len(rows_loaded),
        "load_mode": load_mode,
    }


def _load_to_file(frame: pd.DataFrame, destination: str, load_mode: str, data: Dict[str, object]) -> Dict[str, object]:
    """Load a frame to a single file, appending or overwriting depending on ``load_mode``."""
    file_path = resolve_within(SHARED_DATA_DIR, destination)
    os.makedirs(os.path.dirname(file_path), exist_ok=True)

    file_exists = os.path.exists(file_path)
    append = load_mode == "append" and file_exists
    file_ext = os.path.splitext(destination)[1].lower()

    if file_ext == ".csv":
        if append:
            frame.to_csv(file_path, mode="a", index=False, header=False)
        else:
            frame.to_csv(file_path, index=False)
    elif file_ext == ".json":
        if append:
            try:
                combined = pd.concat([pd.read_json(file_path), frame], ignore_index=True)
                combined.to_json(file_path, orient="records", indent=2)
            except (ValueError, OSError):
                frame.to_json(file_path, orient="records", indent=2)
        else:
            frame.to_json(file_path, orient="records", indent=2)
    elif file_ext == ".parquet":
        frame.to_parquet(file_path, index=False)
    else:
        frame.to_csv(file_path, index=False)

    return {
        "data": [{"message": f"Successfully loaded {len(frame)} rows to {destination}"}],
        "filename": f"batch_load_{os.path.basename(destination)}",
        "destination": destination,
        "file_path": file_path,
        "rows_loaded": len(frame),
        "load_mode": load_mode,
        "file_format": file_ext,
    }


def _load_to_directory(frame: pd.DataFrame, destination: str, batch_size: int, load_mode: str, data: Dict[str, object]) -> Dict[str, object]:
    """Load a frame to a directory as a series of batch CSV files."""
    destination = resolve_within(SHARED_DATA_DIR, destination)
    os.makedirs(destination, exist_ok=True)
    base_filename = data.get("filename", "batch_load_data").split(".")[0]

    total_rows = len(frame)
    files_created: List[str] = []

    for i in range(0, total_rows, batch_size):
        batch_num = i // batch_size
        filename = f"{base_filename}_batch_{batch_num:04d}.csv"
        frame[i : i + batch_size].to_csv(os.path.join(destination, filename), index=False)
        files_created.append(filename)

    return {
        "data": [{"message": f"Successfully created {len(files_created)} batch files"}],
        "filename": f"batch_load_directory_{base_filename}.csv",
        "destination": destination,
        "rows_loaded": total_rows,
        "files_created": len(files_created),
        "file_list": files_created,
        "load_mode": load_mode,
    }


@task
def batch_load(
    data: Dict[str, object], destination: str, load_mode: str = "append", batch_size: int = 1000, parallel_workers: int = 1
) -> Dict[str, object]:
    """Load data in batches to various destinations.

    Args:
        data: Input data from a transformation task.
        destination: Database connection string, file path, or directory path.
        load_mode: How to handle existing data (append, overwrite, upsert).
        batch_size: Number of records per batch.
        parallel_workers: Number of parallel load threads for a database destination.

    Returns:
        Dictionary containing load results and metadata.
    """
    input_data = data.get("data", [])
    if not input_data:
        raise ValueError("No data provided for batch loading")

    frame = pd.DataFrame(input_data)

    if destination.startswith(("postgresql://", "mysql://", "sqlite:///")):
        return _load_to_database(frame, destination, load_mode, batch_size, parallel_workers, data)
    if destination.endswith((".csv", ".json", ".parquet")):
        return _load_to_file(frame, destination, load_mode, data)
    if destination.startswith("/") or os.path.isdir(os.path.join(SHARED_DATA_DIR, destination)):
        return _load_to_directory(frame, destination, batch_size, load_mode, data)
    raise ValueError(f"Unsupported destination type: {destination}")
