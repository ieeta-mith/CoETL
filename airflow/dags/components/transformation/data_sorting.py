"""Sort data by one or more columns."""

from __future__ import annotations

from typing import Dict, List, Optional

import pandas as pd
from airflow.sdk import task

from components.utils.pandas_io import to_records


def _ascending_list(sort_cols: List[str], sort_order: str, custom_order: Optional[str]) -> List[bool]:
    """Resolve the per-column ascending/descending flags."""
    if sort_order.lower() == "custom" and custom_order:
        orders = [order.strip().lower() for order in custom_order.split(",")]
        while len(orders) < len(sort_cols):
            orders.append("asc")
        return [order == "asc" for order in orders[: len(sort_cols)]]

    return [sort_order.lower() == "asc"] * len(sort_cols)


@task
def data_sorting(
    data: Dict[str, object], sort_columns: str, sort_order: str = "asc", custom_order: Optional[str] = None
) -> Dict[str, object]:
    """Sort data by specified columns and order.

    Args:
        data: Input data from an extraction or transformation task.
        sort_columns: Columns to sort by, comma-separated.
        sort_order: Sort order (asc, desc, custom).
        custom_order: Per-column sort order when ``sort_order`` is ``custom``
            (e.g. ``asc,desc,asc``).

    Returns:
        Dictionary containing sorted data and metadata.
    """
    input_data = data.get("data", [])
    if not input_data:
        raise ValueError("No data provided for sorting")

    frame = pd.DataFrame(input_data)
    original_shape = frame.shape

    sort_cols = [col.strip() for col in sort_columns.split(",")]
    missing_columns = [col for col in sort_cols if col not in frame.columns]
    if missing_columns:
        raise ValueError(f"Sort columns not found: {missing_columns}")

    ascending = _ascending_list(sort_cols, sort_order, custom_order)

    sorted_frame = frame.sort_values(by=sort_cols, ascending=ascending, na_position="last")
    sorted_frame = sorted_frame.reset_index(drop=True)

    final_shape = sorted_frame.shape

    sort_stats = {
        "original_rows": original_shape[0],
        "original_columns": original_shape[1],
        "final_rows": final_shape[0],
        "final_columns": final_shape[1],
        "sort_columns": sort_cols,
        "sort_order": sort_order,
        "custom_order": custom_order,
        "ascending_order": ascending,
    }

    return {
        "data": to_records(sorted_frame),
        "filename": f"sorted_{data.get('filename', 'data')}.csv",
        "sort_stats": sort_stats,
        "shape": final_shape,
    }
