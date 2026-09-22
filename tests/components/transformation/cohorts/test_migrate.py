"""Behavioural tests for the OMOP migration component."""

from __future__ import annotations

import pytest

from conftest import call_component

pytest.importorskip("airflow.sdk", reason="Airflow is not installed in this environment")

from components.transformation.cohorts.migrate import migrate  # noqa: E402


def observation_file(rows, filename="observations.csv"):
    return {"data": rows, "filename": filename}


def observation_row(patient_id, date, variable="Age", measure="72", concept="2000000488", number=72.0):
    return {
        "Patient ID": patient_id,
        "Date": date,
        "Variable": variable,
        "Measure": measure,
        "VariableConcept": concept,
        "MeasureConcept": None,
        "MeasureString": None,
        "MeasureNumber": number,
    }


def test_assigns_every_person_a_surrogate_id(cohort_person_rows, cohort_mapping_rows):
    result = call_component(
        migrate,
        {"data": cohort_person_rows, "filename": "patients.csv"},
        [],
        {"data": cohort_mapping_rows},
    )

    assert [row["person_id"] for row in result["person"]] == [0, 1]
    # The cohort's own identifier is kept alongside it, so a row can still be traced back.
    assert [row["person_source_value"] for row in result["person"]] == ["P1", "P2"]


def test_maps_the_cohorts_sex_flag_to_gender_concepts(cohort_person_rows, cohort_mapping_rows):
    result = call_component(
        migrate,
        {"data": cohort_person_rows, "filename": "patients.csv"},
        [],
        {"data": cohort_mapping_rows},
    )

    assert [row["gender_concept_id"] for row in result["person"]] == [8507, 8532]


def test_splits_a_birth_date_into_year_month_and_day(cohort_person_rows, cohort_mapping_rows):
    result = call_component(
        migrate,
        {"data": cohort_person_rows, "filename": "patients.csv"},
        [],
        {"data": cohort_mapping_rows},
    )

    first = result["person"][0]
    assert (first["year_of_birth"], first["month_of_birth"], first["day_of_birth"]) == (1947, 2, 11)


def test_leaves_unmapped_omop_fields_empty(cohort_person_rows, cohort_mapping_rows):
    result = call_component(
        migrate,
        {"data": cohort_person_rows, "filename": "patients.csv"},
        [],
        {"data": cohort_mapping_rows},
    )

    assert result["person"][0]["care_site_id"] is None
    assert result["person"][0]["race_concept_id"] is None


def test_picks_the_patient_file_out_of_several(cohort_person_rows, cohort_mapping_rows):
    files = [
        {"data": [{"Patient ID": "X"}], "filename": "visits.csv"},
        {"data": cohort_person_rows, "filename": "patients.csv"},
    ]

    result = call_component(migrate, files, [], {"data": cohort_mapping_rows})

    assert len(result["person"]) == 2


def test_no_patient_file_raises(cohort_mapping_rows):
    with pytest.raises(ValueError, match="no file names patients"):
        call_component(migrate, [{"data": [], "filename": "visits.csv"}], [], {"data": cohort_mapping_rows})


def test_no_mappings_raises(cohort_person_rows):
    with pytest.raises(ValueError, match="No valid mappings"):
        call_component(migrate, {"data": cohort_person_rows, "filename": "patients.csv"}, [], {})


def test_a_mapping_table_missing_its_columns_raises(cohort_person_rows):
    with pytest.raises(ValueError, match="missing required columns"):
        call_component(
            migrate,
            {"data": cohort_person_rows, "filename": "patients.csv"},
            [],
            {"data": [{"sourceCode": "patients.csv"}]},
        )


def test_observations_reference_the_person_ids_assigned_to_people(cohort_person_rows, cohort_mapping_rows):
    observations = [observation_row("P1", "2019-03-04"), observation_row("P2", "2019-05-20")]

    result = call_component(
        migrate,
        {"data": cohort_person_rows, "filename": "patients.csv"},
        [observation_file(observations)],
        {"data": cohort_mapping_rows},
    )

    assert [row["person_id"] for row in result["observation"]] == [0, 1]


def test_observations_carry_their_harmonized_values_across(cohort_person_rows, cohort_mapping_rows):
    observations = [observation_row("P1", "2019-03-04")]

    result = call_component(
        migrate,
        {"data": cohort_person_rows, "filename": "patients.csv"},
        [observation_file(observations)],
        {"data": cohort_mapping_rows},
    )

    row = result["observation"][0]
    assert row["observation_concept_id"] == "2000000488"
    assert row["value_as_number"] == 72.0
    assert row["observation_source_value"] == "Age"
    assert row["qualifier_source_value"] == "72"


def test_counts_visits_in_six_month_steps_from_the_first(cohort_person_rows, cohort_mapping_rows):
    observations = [
        observation_row("P1", "2019-03-04"),
        observation_row("P1", "2019-09-10"),
        observation_row("P1", "2020-03-08"),
    ]

    result = call_component(
        migrate,
        {"data": cohort_person_rows, "filename": "patients.csv"},
        [observation_file(observations)],
        {"data": cohort_mapping_rows},
    )

    assert [row["observation_type_concept_id"] for row in result["observation"]] == [
        "2100000000",
        "2100000001",
        "2100000002",
    ]


def test_an_observation_far_beyond_the_follow_up_range_is_dropped(cohort_person_rows, cohort_mapping_rows):
    observations = [observation_row("P1", "2019-03-04"), observation_row("P1", "2045-01-01")]

    result = call_component(
        migrate,
        {"data": cohort_person_rows, "filename": "patients.csv"},
        [observation_file(observations)],
        {"data": cohort_mapping_rows},
    )

    assert len(result["observation"]) == 1


def test_an_observation_without_a_date_keeps_the_base_visit(cohort_person_rows, cohort_mapping_rows):
    observations = [observation_row("P1", None)]

    result = call_component(
        migrate,
        {"data": cohort_person_rows, "filename": "patients.csv"},
        [observation_file(observations)],
        {"data": cohort_mapping_rows},
    )

    assert result["observation"][0]["observation_type_concept_id"] == "2100000000"


def test_observation_ids_are_unique_across_files(cohort_person_rows, cohort_mapping_rows):
    files = [
        observation_file([observation_row("P1", "2019-03-04")]),
        observation_file([observation_row("P2", "2019-05-20")]),
    ]

    result = call_component(
        migrate,
        {"data": cohort_person_rows, "filename": "patients.csv"},
        files,
        {"data": cohort_mapping_rows},
    )

    ids = [row["observation_id"] for row in result["observation"]]
    assert ids == [0, 1]


def test_no_observation_files_yields_an_empty_observation_table(cohort_person_rows, cohort_mapping_rows):
    result = call_component(
        migrate,
        {"data": cohort_person_rows, "filename": "patients.csv"},
        [],
        {"data": cohort_mapping_rows},
    )

    assert result["observation"] == []


def test_adhoc_migration_drops_people_with_no_recorded_sex(cohort_mapping_rows):
    people = [
        {"Patient ID": "P1", "Sex": "1", "Birth date": "1947-02-11"},
        {"Patient ID": "P2", "Sex": None, "Birth date": "1954-08-30"},
    ]

    result = call_component(
        migrate,
        {"data": people, "filename": "patients.csv"},
        [],
        {"data": cohort_mapping_rows},
        adhoc_migration=True,
    )

    assert len(result["person"]) == 1


def test_adhoc_migration_drops_observations_about_unknown_people(cohort_person_rows, cohort_mapping_rows):
    observations = [observation_row("P1", "2019-03-04"), observation_row("P9", "2019-03-04")]

    result = call_component(
        migrate,
        {"data": cohort_person_rows, "filename": "patients.csv"},
        [observation_file(observations)],
        {"data": cohort_mapping_rows},
        adhoc_migration=True,
    )

    assert [row["person_id"] for row in result["observation"]] == [0]


def test_two_migrations_do_not_share_identifiers(cohort_person_rows, cohort_mapping_rows):
    payload = (
        {"data": cohort_person_rows, "filename": "patients.csv"},
        [observation_file([observation_row("P1", "2019-03-04")])],
        {"data": cohort_mapping_rows},
    )

    first = call_component(migrate, *payload)
    second = call_component(migrate, *payload)

    # Each run numbers its own rows from zero: nothing carries over from the previous one.
    assert first["observation"][0]["observation_id"] == second["observation"][0]["observation_id"] == 0
    assert first["person"] == second["person"]
