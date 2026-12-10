"""Join two datasets on specified keys."""

from __future__ import annotations

from typing import Dict, List, Tuple

import pandas as pd
from airflow.sdk import task

from components.utils.pandas_io import to_records


def _parse_join_keys(join_keys: str, left_columns: List[str], right_columns: List[str]) -> Tuple[str, str]:
    """Parse a join key specification into a ``(left_key, right_key)`` column pair."""
    if not join_keys.strip():
        common_columns = set(left_columns) & set(right_columns)
        if common_columns:
            key = next(iter(common_columns))
            return key, key
        raise ValueError("No join keys specified and no common column names found")

    if "=" in join_keys:
        parts = join_keys.split("=")
        if len(parts) == 2:
            left_key = parts[0].strip().split(".")[-1]
            right_key = parts[1].strip().split(".")[-1]

            if left_key not in left_columns:
                raise ValueError(f"Left join key '{left_key}' not found in left dataset columns: {left_columns}")
            if right_key not in right_columns:
                raise ValueError(f"Right join key '{right_key}' not found in right dataset columns: {right_columns}")

            return left_key, right_key

    key = join_keys.strip()
    if key not in left_columns:
        raise ValueError(f"Join key '{key}' not found in left dataset columns: {left_columns}")
    if key not in right_columns:
        raise ValueError(f"Join key '{key}' not found in right dataset columns: {right_columns}")

    return key, key


@task
def data_join(
    left_data: Dict[str, object], right_data: Dict[str, object], join_type: str = "inner", join_keys: str = ""
) -> Dict[str, object]:
    """Join two datasets based on specified keys.

    Args:
        left_data: Left dataset (extraction or transformation result).
        right_data: Right dataset (extraction or transformation result).
        join_type: Type of join (inner, left, right, outer, cross).
        join_keys: Join keys (e.g. ``left.id = right.customer_id``).

    Returns:
        Dictionary containing joined data and metadata.
    """
    left_input = left_data.get("data", [])
    right_input = right_data.get("data", [])

    if not left_input or not right_input:
        raise ValueError("Both datasets must contain data for joining")

    left_df = pd.DataFrame(left_input)
    right_df = pd.DataFrame(right_input)

    original_left_shape = left_df.shape
    original_right_shape = right_df.shape

    left_suffix, right_suffix = "_left", "_right"

    if join_type.lower() == "cross":
        left_df["_merge_key"] = 1
        right_df["_merge_key"] = 1
        joined_df = pd.merge(left_df, right_df, on="_merge_key", suffixes=(left_suffix, right_suffix))
        joined_df = joined_df.drop("_merge_key", axis=1)
        left_key = right_key = None
    else:
        left_key, right_key = _parse_join_keys(join_keys, left_df.columns, right_df.columns)
        how = join_type.lower() if join_type.lower() in ("inner", "left", "right", "outer") else "inner"
        joined_df = pd.merge(
            left_df, right_df, left_on=left_key, right_on=right_key, how=how, suffixes=(left_suffix, right_suffix)
        )

    final_shape = joined_df.shape

    join_stats = {
        "left_rows": original_left_shape[0],
        "left_columns": original_left_shape[1],
        "right_rows": original_right_shape[0],
        "right_columns": original_right_shape[1],
        "final_rows": final_shape[0],
        "final_columns": final_shape[1],
        "join_type": join_type,
        "join_keys": join_keys,
        "left_key": left_key,
        "right_key": right_key,
    }

    return {
        "data": to_records(joined_df),
        "filename": f"joined_{left_data.get('filename', 'left')}_{right_data.get('filename', 'right')}.csv",
        "join_stats": join_stats,
        "shape": final_shape,
    }
