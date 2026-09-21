"""Pivot data from long to wide format."""

from __future__ import annotations

from typing import Dict

import pandas as pd
from airflow.sdk import task

from components.utils.pandas_io import to_records

VALID_AGGREGATIONS = {"sum", "mean", "count", "min", "max", "std"}


@task
def data_pivot(
    data: Dict[str, object],
    index_columns: str,
    pivot_columns: str,
    value_columns: str,
    aggregation_function: str = "sum",
) -> Dict[str, object]:
    """Pivot data to reshape from long to wide format.

    Args:
        data: Input data from an extraction or transformation task.
        index_columns: Columns to use as the row index, comma-separated.
        pivot_columns: Columns to pivot into new columns, comma-separated.
        value_columns: Columns containing values to aggregate, comma-separated.
        aggregation_function: Aggregation function for values (sum, mean, count, min, max, std).

    Returns:
        Dictionary containing pivoted data and metadata.
    """
    input_data = data.get("data", [])
    if not input_data:
        raise ValueError("No data provided for pivoting")

    frame = pd.DataFrame(input_data)
    original_shape = frame.shape

    index_cols = [col.strip() for col in index_columns.split(",")]
    pivot_cols = [col.strip() for col in pivot_columns.split(",")]
    value_cols = [col.strip() for col in value_columns.split(",")]

    missing_columns = [col for col in index_cols + pivot_cols + value_cols if col not in frame.columns]
    if missing_columns:
        raise ValueError(f"Columns not found: {missing_columns}")

    agg_func = aggregation_function.lower() if aggregation_function.lower() in VALID_AGGREGATIONS else "sum"

    pivoted = frame.pivot_table(
        index=index_cols,
        columns=pivot_cols[0] if len(pivot_cols) == 1 else pivot_cols,
        values=value_cols[0] if len(value_cols) == 1 else value_cols,
        aggfunc=agg_func,
        fill_value=0,
    )

    if isinstance(pivoted.columns, pd.MultiIndex):
        pivoted.columns = [
            "_".join(str(col).strip() for col in columns if col != "") for columns in pivoted.columns.values
        ]
    else:
        pivoted.columns = [str(col) for col in pivoted.columns]

    pivoted = pivoted.reset_index()

    final_shape = pivoted.shape

    pivot_stats = {
        "original_rows": original_shape[0],
        "original_columns": original_shape[1],
        "final_rows": final_shape[0],
        "final_columns": final_shape[1],
        "index_columns": index_cols,
        "pivot_columns": pivot_cols,
        "value_columns": value_cols,
        "aggregation_function": aggregation_function,
        "unique_pivot_values": len(pivoted.columns) - len(index_cols),
    }

    return {
        "data": to_records(pivoted),
        "filename": f"pivoted_{data.get('filename', 'data')}.csv",
        "pivot_stats": pivot_stats,
        "shape": final_shape,
    }
