"""Filter data by row conditions and column selection."""

from __future__ import annotations

import re
from typing import Dict, Optional

import pandas as pd
from airflow.sdk import task

from components.utils.pandas_io import to_records


def _convert_to_pandas_query(conditions: str) -> str:
    """Convert SQL-like ``AND``/``OR`` conditions to pandas query syntax (``&``/``|``)."""
    conditions = re.sub(r"\bAND\b", " & ", conditions, flags=re.IGNORECASE)
    conditions = re.sub(r"\bOR\b", " | ", conditions, flags=re.IGNORECASE)
    return conditions


def _apply_manual_filters(frame: pd.DataFrame, conditions: str) -> pd.DataFrame:
    """Apply simple ``column operator value`` conditions manually, for when ``query()`` fails.

    Only the operators ``=``, ``>``, ``<``, ``>=`` and ``<=`` are recognised, matching the longer
    operator first so ``>=``/``<=`` are not mistaken for ``>``/``<``. A clause on a non-numeric
    column is skipped for every operator except ``=``, where it falls back to a string comparison.
    """
    and_conditions = re.split(r"\bAND\b", conditions, flags=re.IGNORECASE)
    mask = pd.Series([True] * len(frame), index=frame.index)

    for condition in and_conditions:
        condition = condition.strip()

        if "=" in condition and not any(op in condition for op in ("!=", ">=", "<=")):
            column, _, value = condition.partition("=")
            column, value = column.strip(), value.strip().strip("'\"")
            if column not in frame.columns:
                continue
            try:
                numeric_value = float(value)
                mask &= pd.to_numeric(frame[column], errors="coerce") == numeric_value
            except ValueError:
                mask &= frame[column].astype(str) == value

        elif ">=" in condition:
            column, _, value = condition.partition(">=")
            column, value = column.strip(), value.strip()
            if column in frame.columns:
                try:
                    mask &= pd.to_numeric(frame[column], errors="coerce") >= float(value)
                except ValueError:
                    pass

        elif "<=" in condition:
            column, _, value = condition.partition("<=")
            column, value = column.strip(), value.strip()
            if column in frame.columns:
                try:
                    mask &= pd.to_numeric(frame[column], errors="coerce") <= float(value)
                except ValueError:
                    pass

        elif ">" in condition:
            column, _, value = condition.partition(">")
            column, value = column.strip(), value.strip()
            if column in frame.columns:
                try:
                    mask &= pd.to_numeric(frame[column], errors="coerce") > float(value)
                except ValueError:
                    pass

        elif "<" in condition:
            column, _, value = condition.partition("<")
            column, value = column.strip(), value.strip()
            if column in frame.columns:
                try:
                    mask &= pd.to_numeric(frame[column], errors="coerce") < float(value)
                except ValueError:
                    pass

    return frame[mask]


def _apply_filter_conditions(frame: pd.DataFrame, conditions: str) -> pd.DataFrame:
    """Apply row filter conditions to a frame, falling back to manual parsing on failure."""
    try:
        return frame.query(_convert_to_pandas_query(conditions))
    except Exception:
        # `query()` rejects a wide range of malformed expressions (syntax errors, unknown
        # names, unsupported literals) - user-authored filter strings are expected to hit all
        # of them, so any failure falls back to the more permissive manual parser rather than
        # failing the whole component over one unusual condition string.
        return _apply_manual_filters(frame, conditions)


@task
def data_filtering(
    data: Dict[str, object],
    filter_conditions: str,
    columns_to_keep: Optional[str] = None,
    limit_rows: Optional[int] = None,
) -> Dict[str, object]:
    """Filter data based on conditions and column selection.

    Args:
        data: Input data from an extraction or transformation task.
        filter_conditions: Filter conditions (e.g. ``age > 18 AND status = 'active'``).
        columns_to_keep: Columns to keep, comma-separated; leave empty to keep all.
        limit_rows: Maximum number of rows to return.

    Returns:
        Dictionary containing filtered data and metadata.
    """
    input_data = data.get("data", [])
    if not input_data:
        raise ValueError("No data provided for filtering")

    frame = pd.DataFrame(input_data)
    original_shape = frame.shape

    filtered = _apply_filter_conditions(frame, filter_conditions) if filter_conditions.strip() else frame.copy()
    rows_after_filter = len(filtered)

    if columns_to_keep and columns_to_keep.strip():
        columns_list = [col.strip() for col in columns_to_keep.split(",")]
        existing_columns = [col for col in columns_list if col in filtered.columns]
        if existing_columns:
            filtered = filtered[existing_columns]

    if limit_rows and limit_rows > 0:
        filtered = filtered.head(limit_rows)

    final_shape = filtered.shape

    filter_stats = {
        "original_rows": original_shape[0],
        "original_columns": original_shape[1],
        "rows_after_conditions": rows_after_filter,
        "final_rows": final_shape[0],
        "final_columns": final_shape[1],
        "filter_conditions": filter_conditions,
        "columns_selected": columns_to_keep,
        "row_limit_applied": limit_rows,
    }

    return {
        "data": to_records(filtered),
        "filename": f"filtered_{data.get('filename', 'data')}.csv",
        "filter_stats": filter_stats,
        "shape": final_shape,
    }
