"""Behavioural tests for the cohort harmonization component."""

from __future__ import annotations

import csv as csv_module

import pytest

from conftest import call_component

pytest.importorskip("airflow.sdk", reason="Airflow is not installed in this environment")

from components.transformation.cohorts.harmonize import harmonize  # noqa: E402


def harmonized(cohort_key_value_rows, cohort_mapping_rows, **kwargs):
    return call_component(
        harmonize,
        {"data": cohort_key_value_rows, "filename": "cohort.csv"},
        {"data": cohort_mapping_rows},
        **kwargs,
    )


def rows_for(result, variable):
    return [row for row in result["data"] if row["Variable"] == variable]


def test_resolves_variable_names_to_concepts(cohort_key_value_rows, cohort_mapping_rows):
    result = harmonized(cohort_key_value_rows, cohort_mapping_rows)

    assert rows_for(result, "Age")[0]["VariableConcept"] == "2000000488"
    assert rows_for(result, "Trail Making Test A")[0]["VariableConcept"] == "2000000210"


def test_drops_variables_mapped_to_concept_zero(cohort_key_value_rows, cohort_mapping_rows):
    result = harmonized(cohort_key_value_rows, cohort_mapping_rows)

    assert rows_for(result, "Notes") == []


def test_passes_unmapped_variables_through_unresolved(cohort_key_value_rows, cohort_mapping_rows):
    rows = cohort_key_value_rows + [
        {"Patient ID": "P1", "Date of neuropsychological testing": "2019-03-04", "Variable": "Unknown", "Measure": "7"}
    ]

    result = harmonized(rows, cohort_mapping_rows)

    # Nothing is lost silently: the row survives, with no concept attached to it.
    assert rows_for(result, "Unknown")[0]["VariableConcept"] is None


def test_one_variable_mapping_to_two_concepts_emits_two_rows(cohort_key_value_rows, cohort_mapping_rows):
    mappings = cohort_mapping_rows + [
        {"sourceCode": "cohort.csv", "sourceName": "Age", "targetConceptId": "2000000999", "targetConceptName": "age2", "targetDomainId": "Observation"}
    ]

    result = harmonized(cohort_key_value_rows, mappings)

    concepts = {row["VariableConcept"] for row in rows_for(result, "Age")}
    assert concepts == {"2000000488", "2000000999"}


def test_resolves_a_coded_measure_to_a_measure_concept(cohort_key_value_rows, cohort_mapping_rows):
    result = harmonized(cohort_key_value_rows, cohort_mapping_rows)

    male = [row for row in rows_for(result, "Sex") if row["Patient ID"] == "P1"][0]
    assert male["MeasureConcept"] == "8507"
    # A coded measure is accounted for, so it is not also recorded as a number or as text.
    assert male["MeasureNumber"] is None
    assert male["MeasureString"] is None


def test_records_an_uncoded_numeric_measure_as_a_number(cohort_key_value_rows, cohort_mapping_rows):
    result = harmonized(cohort_key_value_rows, cohort_mapping_rows)

    age = rows_for(result, "Age")[0]
    assert age["MeasureNumber"] == 72.0
    assert age["MeasureString"] is None


def test_reads_a_decimal_comma_as_a_decimal_point(cohort_mapping_rows):
    rows = [{"Patient ID": "P1", "Variable": "Height", "Measure": "1,75"}]

    result = call_component(harmonize, {"data": rows, "filename": "cohort.csv"}, {"data": cohort_mapping_rows})

    assert result["data"][0]["MeasureNumber"] == 1.75


def test_records_an_uncoded_text_measure_as_text(cohort_mapping_rows):
    rows = [{"Patient ID": "P1", "Variable": "Impression", "Measure": "stable"}]

    result = call_component(harmonize, {"data": rows, "filename": "cohort.csv"}, {"data": cohort_mapping_rows})

    assert result["data"][0]["MeasureString"] == "stable"
    assert result["data"][0]["MeasureNumber"] is None


def test_drops_rows_with_no_measure(cohort_mapping_rows):
    rows = [
        {"Patient ID": "P1", "Variable": "Age", "Measure": "72"},
        {"Patient ID": "P2", "Variable": "Age", "Measure": None},
    ]

    result = call_component(harmonize, {"data": rows, "filename": "cohort.csv"}, {"data": cohort_mapping_rows})

    assert [row["Patient ID"] for row in result["data"]] == ["P1"]


def test_reports_how_many_mapping_rules_were_applied(cohort_key_value_rows, cohort_mapping_rows):
    result = harmonized(cohort_key_value_rows, cohort_mapping_rows)

    assert result["mappings_applied"] == len(cohort_mapping_rows)
    assert result["filename"] == "cohort.csv"


def test_loads_mappings_from_a_file_path(local_inputs, tmp_path, cohort_key_value_rows, cohort_mapping_rows):
    path = tmp_path / "mappings.csv"
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv_module.DictWriter(handle, fieldnames=list(cohort_mapping_rows[0]))
        writer.writeheader()
        writer.writerows(cohort_mapping_rows)

    result = call_component(
        harmonize, {"data": cohort_key_value_rows, "filename": "cohort.csv"}, str(path)
    )

    assert rows_for(result, "Age")[0]["VariableConcept"] == "2000000488"


def test_no_mappings_returns_the_data_unchanged(cohort_key_value_rows):
    payload = {"data": cohort_key_value_rows, "filename": "cohort.csv"}

    assert call_component(harmonize, payload, {}) == payload


def test_no_data_raises(cohort_mapping_rows):
    with pytest.raises(ValueError, match="No valid data received"):
        call_component(harmonize, {}, {"data": cohort_mapping_rows})


def test_a_mapping_table_missing_its_columns_raises(cohort_key_value_rows):
    with pytest.raises(ValueError, match="missing required columns"):
        call_component(
            harmonize,
            {"data": cohort_key_value_rows, "filename": "cohort.csv"},
            {"data": [{"sourceCode": "cohort.csv"}]},
        )


def test_adhoc_rules_recode_a_cohorts_own_answers(cohort_mapping_rows):
    rows = [{"Patient ID": "P1", "Variable": "Sex", "Measure": "1"}]
    # 2000000609 is the sex concept, which the ad-hoc rules recode into an OMOP gender concept.
    mappings = [
        {"sourceCode": "cohort.csv", "sourceName": "Sex", "targetConceptId": "2000000609", "targetConceptName": "sex", "targetDomainId": "Observation"}
    ]

    result = call_component(
        harmonize,
        {"data": rows, "filename": "cohort.csv"},
        {"data": mappings},
        adhoc_harmonization=True,
    )

    assert result["data"][0]["MeasureConcept"] == 8507
    assert result["adhoc_harmonization"] is True


def test_adhoc_rules_are_off_unless_asked_for(cohort_mapping_rows):
    rows = [{"Patient ID": "P1", "Variable": "Sex", "Measure": "1"}]
    mappings = [
        {"sourceCode": "cohort.csv", "sourceName": "Sex", "targetConceptId": "2000000609", "targetConceptName": "sex", "targetDomainId": "Observation"}
    ]

    result = call_component(harmonize, {"data": rows, "filename": "cohort.csv"}, {"data": mappings})

    assert result["data"][0]["MeasureConcept"] is None
