"""Map a cohort's own variable and measure names onto shared concepts.

A cohort arrives in key-value form, where each row carries the source system's own name for a
variable and the value recorded against it. Harmonizing resolves both against a mapping table:
the variable name becomes a ``VariableConcept``, and where the value is itself coded - a
diagnosis, a yes/no answer - it becomes a ``MeasureConcept``. Anything left over is kept as a
number in ``MeasureNumber`` or as text in ``MeasureString``, never both.

The mapping table decides everything. Rows whose variable maps to concept ``0`` are dropped as
explicitly not of interest; rows with no mapping at all are passed through untouched, so nothing
is lost silently.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Union

import pandas as pd
from airflow.sdk import task

import components.utils.cohorts.ad_hoc as ad_hoc
from components.extraction.csv import read_csv_file
from components.utils.cohorts.state import AdHocState
from components.utils.pandas_io import to_records

logger = logging.getLogger(__name__)

MAPPING_COLUMNS = ("sourceCode", "sourceName", "targetConceptId")


@task
def harmonize(
    data: Dict[str, Any],
    mappings: Union[Dict[str, Any], str],
    adhoc_harmonization: bool = False,
    source_column: str = "Variable",
    measure_column: str = "Measure",
) -> Dict[str, Any]:
    """Resolve a cohort's variables and measures against a mapping table."""
    if not data or "data" not in data:
        raise ValueError("No valid data received for harmonization.")

    if isinstance(mappings, str):
        logger.info("Loading mappings from file: %s", mappings)
        mappings = read_csv_file(mappings)

    data_file = data.get("filename", "unknown")
    frame = pd.DataFrame.from_dict(data["data"])
    logger.info("Harmonizing %d rows from %s", len(frame), data_file)

    if not mappings or "data" not in mappings:
        logger.warning("No mappings provided for %s, returning the data unchanged", data_file)
        return data

    mappings_frame = pd.DataFrame.from_dict(mappings["data"])
    missing = [column for column in MAPPING_COLUMNS if column not in mappings_frame.columns]
    if missing:
        raise ValueError(f"Mapping table is missing required columns: {missing}")

    harmonized = harmonize_data(
        frame,
        data_file,
        mappings_frame,
        adhoc_harmonization,
        source_column,
        measure_column,
    )

    records = to_records(harmonized)
    logger.info("Harmonized %s into %d rows", data_file, len(records))

    return {
        "data": records,
        "filename": data_file,
        "mappings_applied": len(mappings_frame),
        "adhoc_harmonization": adhoc_harmonization,
    }


def harmonize_data(
    frame: pd.DataFrame,
    data_file: str,
    mappings: pd.DataFrame,
    adhoc_harmonization: bool = False,
    source_column: str = "Variable",
    measure_column: str = "Measure",
) -> pd.DataFrame:
    """Run the harmonization steps in order, each one building on the last."""
    frame = frame[pd.notnull(frame[measure_column])]
    frame = harmonize_variable_concept(frame, data_file, mappings, source_column)
    frame = harmonize_measure_concept(frame, data_file, mappings, source_column, measure_column)
    frame = harmonize_measure_number(frame, measure_column)
    frame = harmonize_measure_string(frame, measure_column)

    if adhoc_harmonization:
        frame = harmonize_measure_adhoc(frame)

    return frame


def _matching_file(mappings: pd.DataFrame, data_file: str, *, matching: bool) -> pd.DataFrame:
    """Mapping rows whose source code does (or does not) name ``data_file``.

    The variable-level mappings for a file are the ones naming it; the measure-level mappings are
    everything else, because there the source code column holds a variable name rather than a
    file name.
    """
    if mappings.empty:
        return mappings.reindex(columns=list(MAPPING_COLUMNS))

    # A file name is matched literally: it routinely contains dots and brackets, which would
    # otherwise be read as a regular expression.
    names_file = mappings["sourceCode"].str.contains(data_file, regex=False, na=False)
    selected = mappings[names_file] if matching else mappings[~names_file]
    return selected[list(MAPPING_COLUMNS)]


def harmonize_variable_concept(
    frame: pd.DataFrame,
    data_file: str,
    mappings: pd.DataFrame,
    source_column: str = "Variable",
) -> pd.DataFrame:
    """Attach a ``VariableConcept`` to every row whose variable the mapping table names.

    One source variable may map to several concepts, in which case the row is emitted once per
    concept. A mapping to concept ``0`` means "deliberately not mapped", and drops the row.
    """
    file_mappings = _matching_file(mappings, data_file, matching=True)
    rules = file_mappings.reindex(columns=["sourceName", "targetConceptId"]).to_dict(orient="records")

    harmonized: List[Dict[str, Any]] = []
    for row in frame.to_dict(orient="records"):
        matched = False
        for rule in rules:
            if str(rule["sourceName"]).strip() != str(row[source_column]).strip():
                continue
            matched = True
            if rule["targetConceptId"] != "0":
                mapped = dict(row)
                mapped["VariableConcept"] = rule["targetConceptId"]
                harmonized.append(mapped)
        if not matched:
            harmonized.append(row)

    return pd.DataFrame(harmonized, columns=frame.columns.to_list() + ["VariableConcept"])


def harmonize_measure_concept(
    frame: pd.DataFrame,
    data_file: str,
    mappings: pd.DataFrame,
    source_column: str = "Variable",
    measure_column: str = "Measure",
) -> pd.DataFrame:
    """Attach a ``MeasureConcept`` where the recorded value is itself a coded answer."""
    value_mappings = _matching_file(mappings, data_file, matching=False)
    lookup = {
        (source_code, source_name): target
        for source_code, source_name, target in value_mappings.itertuples(index=False, name=None)
    }

    frame = frame.copy()
    frame["MeasureConcept"] = [
        lookup.get((variable, measure))
        for variable, measure in zip(frame[source_column], frame[measure_column])
    ]
    return frame


def harmonize_measure_number(frame: pd.DataFrame, measure_column: str = "Measure") -> pd.DataFrame:
    """Read the measure as a number, where it is one and no concept already explains it.

    Decimal commas are read as decimal points: the cohorts this handles are European exports.
    """
    frame = frame.copy()
    numbers = pd.to_numeric(
        frame[measure_column].astype(str).str.replace(",", ".", regex=False), errors="coerce"
    )
    frame["MeasureNumber"] = numbers.where(frame["MeasureConcept"].isnull())
    return frame


def harmonize_measure_string(frame: pd.DataFrame, measure_column: str = "Measure") -> pd.DataFrame:
    """Keep the measure as text, where neither a concept nor a number accounts for it."""
    frame = frame.copy()
    unaccounted = frame["MeasureConcept"].isnull() & frame["MeasureNumber"].isnull()
    frame["MeasureString"] = frame[measure_column].where(unaccounted)
    return frame


def harmonize_measure_adhoc(frame: pd.DataFrame) -> pd.DataFrame:
    """Apply the cohort-specific rules, which may drop, rewrite or combine rows."""
    state = AdHocState()
    harmonized: List[Dict[str, Any]] = []

    for row in frame.to_dict(orient="records"):
        result = ad_hoc.harmonizer(row, state)
        if isinstance(result, list):
            harmonized += result
        else:
            harmonized.append(result)

    harmonized += ad_hoc.add_missing_rows(state)
    return pd.DataFrame(harmonized, columns=frame.columns.to_list())
