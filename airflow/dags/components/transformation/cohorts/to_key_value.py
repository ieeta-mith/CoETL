"""Turn a wide cohort export into one row per measurement.

Cohort exports arrive with a column per measurement: a row is a patient visit, and the tests
taken at it are spread across the header. Everything downstream works a measurement at a time, so
this reshapes each row into as many rows as it has measurement columns, repeating the identifying
columns against each one.

Which columns are which can be given directly, read from a pair of mapping files, or guessed. The
guess treats the first two columns as identifiers and everything after them as measurements.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from airflow.sdk import task

from components.utils.pandas_io import to_records

logger = logging.getLogger(__name__)


@task
def to_key_value(
    data: Dict[str, Any],
    fixed_columns: Optional[List[str]] = None,
    measurement_columns: Optional[List[str]] = None,
    headers_file: Optional[str] = None,
    measures_file: Optional[str] = None,
    variable_column_name: str = "Variable",
    measure_column_name: str = "Measure",
) -> Dict[str, Any]:
    """Reshape a wide frame into one row per measurement."""
    if not data or "data" not in data:
        raise ValueError("No valid data received for key-value transformation.")

    frame = pd.DataFrame(data["data"])
    frame.columns = frame.columns.str.strip()
    logger.info("Reshaping %d rows across %d columns", len(frame), len(frame.columns))

    fixed_columns, measurement_columns = _resolve_columns(
        frame, data, fixed_columns, measurement_columns, headers_file, measures_file
    )

    missing_fixed = [column for column in fixed_columns if column not in frame.columns]
    if missing_fixed:
        raise ValueError(f"Fixed columns not found in data: {missing_fixed}")

    missing_measurements = [column for column in measurement_columns if column not in frame.columns]
    if missing_measurements:
        raise ValueError(f"Measurement columns not found in data: {missing_measurements}")

    identifiers = frame[fixed_columns]
    measurements = frame[measurement_columns]

    # Each source row becomes one row per measurement column, so its identifying columns are
    # repeated that many times and the measurements are unrolled in the same order.
    repeated = pd.DataFrame(
        np.repeat(identifiers.values, len(measurement_columns), axis=0),
        columns=identifiers.columns,
    )
    unrolled = pd.DataFrame(
        [
            (variable, value)
            for row in measurements.to_dict(orient="records")
            for variable, value in row.items()
        ],
        columns=[variable_column_name, measure_column_name],
    )

    output = repeated.reset_index(drop=True).merge(
        unrolled.reset_index(drop=True), left_index=True, right_index=True
    )

    logger.info("Reshaped into %d rows in key-value form", len(output))

    return {
        "data": to_records(output),
        "filename": data.get("filename", "unknown"),
        "fixed_columns": fixed_columns,
        "measurement_columns": measurement_columns,
        "output_rows": len(output),
    }


def _resolve_columns(
    frame: pd.DataFrame,
    data: Dict[str, Any],
    fixed_columns: Optional[List[str]],
    measurement_columns: Optional[List[str]],
    headers_file: Optional[str],
    measures_file: Optional[str],
) -> Tuple[List[str], List[str]]:
    """Decide which columns identify a row and which hold its measurements."""
    if fixed_columns and measurement_columns:
        return fixed_columns, measurement_columns

    if headers_file and measures_file and data.get("filename"):
        try:
            column_mappings = parse_column_files(headers_file, measures_file)
        except OSError as exc:
            logger.warning("Could not read the column mapping files: %s", exc)
        else:
            mapping = column_mappings.get(data["filename"])
            if mapping is None:
                logger.warning("No column mapping found for file: %s", data["filename"])
            else:
                fixed_columns = fixed_columns or mapping.get("fixed_columns", [])
                measurement_columns = measurement_columns or mapping.get("measurement_columns", [])
                logger.info("Loaded column mappings for file: %s", data["filename"])

    if not fixed_columns:
        fixed_columns = list(frame.columns[:2])
        logger.info("Assuming the identifying columns are: %s", fixed_columns)

    if not measurement_columns:
        measurement_columns = [column for column in frame.columns if column not in fixed_columns]
        logger.info("Assuming %d measurement columns", len(measurement_columns))

    return fixed_columns, measurement_columns


def parse_column_files(headers_path: str, measures_path: str) -> Dict[str, Dict[str, List[str]]]:
    """Read which columns belong to which file from a pair of ``file=col<TAB>col`` listings."""
    column_mappings: Dict[str, Dict[str, List[str]]] = {}

    with open(headers_path, "r", encoding="utf-8") as headers:
        for line in headers:
            entry = _parse_column_line(line)
            if entry is not None:
                file_name, columns = entry
                column_mappings[file_name] = {"fixed_columns": columns}

    with open(measures_path, "r", encoding="utf-8") as measures:
        for line in measures:
            entry = _parse_column_line(line)
            if entry is None:
                continue
            file_name, columns = entry
            if file_name in column_mappings:
                column_mappings[file_name]["measurement_columns"] = columns

    return column_mappings


def _parse_column_line(line: str) -> Optional[Tuple[str, List[str]]]:
    """Read one ``file=col<TAB>col`` line, or return ``None`` if it carries nothing."""
    line = line.strip()
    if not line or "=" not in line:
        return None
    file_name, _, columns = line.partition("=")
    return file_name, [column.strip() for column in columns.split("\t") if column.strip()]
