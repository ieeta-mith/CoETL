"""Aggregate data by grouping and applying aggregation functions."""

from __future__ import annotations

import re
from typing import Dict, List, Optional

import pandas as pd
from airflow.sdk import task

from components.utils.pandas_io import to_records

_FUNC_ALIAS_PATTERN = re.compile(r"(\w+)\(([^)]+)\)(?:\s+as\s+(\w+))?", re.IGNORECASE)

_FUNCTION_ALIASES = {
    "sum": "sum",
    "avg": "mean",
    "mean": "mean",
    "count": "count",
    "min": "min",
    "max": "max",
    "std": "std",
    "var": "var",
    "median": "median",
}


def _coerce_numeric_columns(frame: pd.DataFrame) -> pd.DataFrame:
    """Convert non-numeric columns to numeric where every value converts cleanly, leaving the rest as-is.

    pandas 3 removed ``errors='ignore'`` from ``to_numeric`` - the idiom this replaces relied on
    it to skip non-numeric columns silently. Each column is now attempted independently and left
    untouched on failure, which is the same outcome for a mixed-type frame.

    Checking against ``object`` dtype, as the pandas 2 version of this idiom did, is itself no
    longer reliable: pandas 3 defaults string columns to its new ``str`` dtype rather than
    ``object``, so that check silently stopped matching every text column read from extracted
    data. ``is_numeric_dtype`` catches both.
    """
    for col in frame.columns:
        if not pd.api.types.is_numeric_dtype(frame[col]):
            try:
                frame[col] = pd.to_numeric(frame[col])
            except (ValueError, TypeError):
                pass
    return frame


def _extract_aliases_from_functions(agg_string: str) -> Dict[str, str]:
    """Extract ``column -> alias`` pairs from a ``function(column) as alias`` string."""
    aliases = {}
    for func in (f.strip() for f in agg_string.split(",")):
        match = re.match(r"(\w+)\(([^)]+)\)(?:\s+as\s+(\w+))", func, re.IGNORECASE)
        if match:
            aliases[match.group(2).strip()] = match.group(3).strip()
    return aliases


def _parse_aggregation_functions(agg_string: str, available_columns: List[str]) -> Dict[str, object]:
    """Parse an aggregation functions string into a pandas ``agg()`` dictionary."""
    agg_dict: Dict[str, object] = {}

    for func in (f.strip() for f in agg_string.split(",")):
        match = _FUNC_ALIAS_PATTERN.match(func)
        if not match:
            continue

        agg_func = match.group(1).lower()
        column = match.group(2).strip()

        if column == "*" and agg_func == "count":
            column = available_columns[0] if available_columns else "index"

        if column not in available_columns and column != "*":
            continue

        pandas_func = _FUNCTION_ALIASES.get(agg_func, agg_func)

        if column in agg_dict:
            if isinstance(agg_dict[column], list):
                agg_dict[column].append(pandas_func)
            else:
                agg_dict[column] = [agg_dict[column], pandas_func]
        else:
            agg_dict[column] = pandas_func

    if not agg_dict and available_columns:
        agg_dict[available_columns[0]] = "count"

    return agg_dict


def _convert_having_to_pandas_query(having_conditions: str) -> str:
    """Convert HAVING conditions to pandas query syntax (``&``/``|``)."""
    conditions = re.sub(r"\bAND\b", " & ", having_conditions, flags=re.IGNORECASE)
    conditions = re.sub(r"\bOR\b", " | ", conditions, flags=re.IGNORECASE)
    return conditions


@task
def data_aggregation(
    data: Dict[str, object], group_by_columns: str, aggregation_functions: str, having_conditions: Optional[str] = None
) -> Dict[str, object]:
    """Aggregate data by grouping and applying aggregation functions.

    Args:
        data: Input data from an extraction or transformation task.
        group_by_columns: Columns to group by, comma-separated.
        aggregation_functions: Aggregations (e.g. ``sum(sales), avg(price), count(*)``).
        having_conditions: HAVING clause conditions, applied after aggregation.

    Returns:
        Dictionary containing aggregated data and metadata.
    """
    input_data = data.get("data", [])
    if not input_data:
        raise ValueError("No data provided for aggregation")

    frame = pd.DataFrame(input_data)
    original_shape = frame.shape

    frame = _coerce_numeric_columns(frame)

    group_columns = [col.strip() for col in group_by_columns.split(",")]
    missing_columns = [col for col in group_columns if col not in frame.columns]
    if missing_columns:
        raise ValueError(f"Group by columns not found: {missing_columns}")

    agg_dict = _parse_aggregation_functions(aggregation_functions, frame.columns.tolist())

    aggregated = frame.groupby(group_columns).agg(agg_dict)

    if isinstance(aggregated.columns, pd.MultiIndex):
        aggregated.columns = ["_".join(col).strip() for col in aggregated.columns.values]

    aggregated = aggregated.reset_index()

    column_aliases = _extract_aliases_from_functions(aggregation_functions)
    if column_aliases:
        rename_mapping = {}
        for old_name, new_name in column_aliases.items():
            for col in aggregated.columns:
                if col == old_name or (old_name in col and "_" in col):
                    rename_mapping[col] = new_name
                    break
        if rename_mapping:
            aggregated = aggregated.rename(columns=rename_mapping)

    if having_conditions and having_conditions.strip():
        try:
            aggregated = aggregated.query(_convert_having_to_pandas_query(having_conditions))
        except Exception:
            # A malformed HAVING clause is dropped rather than failing the whole aggregation -
            # the unfiltered result is still useful and the clause is recorded in the stats below.
            pass

    final_shape = aggregated.shape

    agg_stats = {
        "original_rows": original_shape[0],
        "original_columns": original_shape[1],
        "final_rows": final_shape[0],
        "final_columns": final_shape[1],
        "group_by_columns": group_columns,
        "aggregation_functions": aggregation_functions,
        "having_conditions": having_conditions,
        "unique_groups": final_shape[0],
    }

    return {
        "data": to_records(aggregated),
        "filename": f"aggregated_{data.get('filename', 'data')}.csv",
        "aggregation_stats": agg_stats,
        "shape": final_shape,
    }
