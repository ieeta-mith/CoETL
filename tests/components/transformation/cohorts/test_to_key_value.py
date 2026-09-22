"""Behavioural tests for the wide-to-key-value cohort transformation."""

from __future__ import annotations

import pytest

from conftest import call_component

pytest.importorskip("airflow.sdk", reason="Airflow is not installed in this environment")

from components.transformation.cohorts.to_key_value import (  # noqa: E402
    parse_column_files,
    to_key_value,
)

IDENTIFIERS = ["Patient ID", "Date of neuropsychological testing"]
MEASUREMENTS = ["Age", "Sex", "Trail Making Test A"]


def test_emits_one_row_per_measurement(cohort_wide_rows):
    result = call_component(
        to_key_value,
        {"data": cohort_wide_rows, "filename": "cohort.csv"},
        fixed_columns=IDENTIFIERS,
        measurement_columns=MEASUREMENTS,
    )

    assert result["output_rows"] == len(cohort_wide_rows) * len(MEASUREMENTS)
    assert len(result["data"]) == 6


def test_pairs_each_measurement_with_its_own_row(cohort_wide_rows):
    result = call_component(
        to_key_value,
        {"data": cohort_wide_rows, "filename": "cohort.csv"},
        fixed_columns=IDENTIFIERS,
        measurement_columns=MEASUREMENTS,
    )

    first_patient = [row for row in result["data"] if row["Patient ID"] == "P1"]
    assert [(row["Variable"], row["Measure"]) for row in first_patient] == [
        ("Age", "72"),
        ("Sex", "1"),
        ("Trail Making Test A", "48"),
    ]
    # The identifying columns are repeated against every measurement, not just the first.
    assert {row["Date of neuropsychological testing"] for row in first_patient} == {"2019-03-04"}


def test_names_the_key_and_value_columns_as_asked(cohort_wide_rows):
    result = call_component(
        to_key_value,
        {"data": cohort_wide_rows},
        fixed_columns=IDENTIFIERS,
        measurement_columns=MEASUREMENTS,
        variable_column_name="concept",
        measure_column_name="value",
    )

    assert set(result["data"][0]) == {*IDENTIFIERS, "concept", "value"}


def test_guesses_the_first_two_columns_as_identifiers(cohort_wide_rows):
    result = call_component(to_key_value, {"data": cohort_wide_rows})

    assert result["fixed_columns"] == IDENTIFIERS
    assert result["measurement_columns"] == MEASUREMENTS


def test_strips_whitespace_from_column_names():
    rows = [{" Patient ID ": "P1", " Age": "72"}]

    result = call_component(to_key_value, {"data": rows})

    assert result["fixed_columns"] == ["Patient ID", "Age"]


def test_unknown_fixed_column_raises(cohort_wide_rows):
    with pytest.raises(ValueError, match="Fixed columns not found"):
        call_component(
            to_key_value,
            {"data": cohort_wide_rows},
            fixed_columns=["Nope"],
            measurement_columns=MEASUREMENTS,
        )


def test_unknown_measurement_column_raises(cohort_wide_rows):
    with pytest.raises(ValueError, match="Measurement columns not found"):
        call_component(
            to_key_value,
            {"data": cohort_wide_rows},
            fixed_columns=IDENTIFIERS,
            measurement_columns=["Nope"],
        )


def test_no_data_raises():
    with pytest.raises(ValueError, match="No valid data received"):
        call_component(to_key_value, {})


def test_reads_the_column_split_from_mapping_files(tmp_path, cohort_wide_rows):
    headers = tmp_path / "headers.txt"
    measures = tmp_path / "measures.txt"
    headers.write_text("cohort.csv=Patient ID\tDate of neuropsychological testing\n", encoding="utf-8")
    measures.write_text("cohort.csv=Age\tSex\n", encoding="utf-8")

    result = call_component(
        to_key_value,
        {"data": cohort_wide_rows, "filename": "cohort.csv"},
        headers_file=str(headers),
        measures_file=str(measures),
    )

    assert result["fixed_columns"] == IDENTIFIERS
    assert result["measurement_columns"] == ["Age", "Sex"]


def test_falls_back_to_guessing_when_the_mapping_files_are_unreadable(cohort_wide_rows):
    result = call_component(
        to_key_value,
        {"data": cohort_wide_rows, "filename": "cohort.csv"},
        headers_file="/nonexistent/headers.txt",
        measures_file="/nonexistent/measures.txt",
    )

    assert result["fixed_columns"] == IDENTIFIERS


def test_parse_column_files_ignores_blank_lines(tmp_path):
    headers = tmp_path / "headers.txt"
    measures = tmp_path / "measures.txt"
    headers.write_text("\ncohort.csv=Patient ID\tVisit\n\n", encoding="utf-8")
    measures.write_text("cohort.csv=Age\nother.csv=Age\n", encoding="utf-8")

    mappings = parse_column_files(str(headers), str(measures))

    assert mappings == {"cohort.csv": {"fixed_columns": ["Patient ID", "Visit"], "measurement_columns": ["Age"]}}
