"""Behavioural tests for the harmonization rules that apply to every cohort."""

from __future__ import annotations

import pytest

from conftest import call_component

pytest.importorskip("airflow.sdk", reason="Airflow is not installed in this environment")

from components.utils.cohorts.sah_constants import NO, YES  # noqa: E402
from components.utils.cohorts.standard_ad_hoc import (  # noqa: E402
    clean_empty_measure,
    create_new_measures,
)

DATE_OF_DIAGNOSIS = "2000000540"
AGE = "2000000488"
EDUCATION = "2000000554"
SEX = "2000000609"
BODY_LENGTH = "2000000388"
WEIGHT = "2000000462"
APO_E = "2000000013"
TRAIL_MAKING_A = "2000000210"
HDS = "2000000121"


def row(concept, measure, variable="Test", patient="P1", **extra):
    """A harmonized row, which by default carries its measure as text."""
    record = {
        "Patient ID": patient,
        "Variable": variable,
        "Measure": measure,
        "VariableConcept": concept,
        "MeasureConcept": None,
        "MeasureNumber": None,
        "MeasureString": measure,
    }
    record.update(extra)
    return record


def run(rows, filename="cohort.csv", **kwargs):
    return call_component(create_new_measures, [{"data": rows, "filename": filename}], **kwargs)


def measures_for(result, concept, file_index=0):
    return [r for r in result[file_index]["data"] if r["VariableConcept"] == concept]


def demographics(patient="P1", age="72", sex=8532, education="16"):
    return [
        row(AGE, age, variable="Age", patient=patient),
        row(SEX, "f", variable="Sex", patient=patient, MeasureConcept=sex, MeasureString=None),
        row(EDUCATION, education, variable="Years of education", patient=patient),
    ]


# --- Derived age -------------------------------------------------------------------------------

def test_derives_an_age_from_a_birth_date_and_a_diagnosis_date():
    rows = [
        row(DATE_OF_DIAGNOSIS, "2019-03-04", variable="Date of Diagnosis"),
        row(AGE, "1947-02-11", variable="Birth date"),
    ]

    derived = measures_for(run(rows), AGE)

    assert len(derived) == 1
    assert derived[0]["Variable"] == "Calculated age"
    assert derived[0]["MeasureNumber"] == 72


def test_an_age_recorded_directly_is_taken_as_it_stands():
    # A numeric measure reaches this stage already read as a number, so the row is kept as it is
    # rather than a second "calculated age" being derived next to it.
    rows = [row(AGE, "68", variable="Age", MeasureNumber=68.0, MeasureString=None)]

    derived = measures_for(run(rows), AGE)

    assert len(derived) == 1
    assert derived[0]["MeasureNumber"] == 68.0
    assert derived[0]["Variable"] == "Age"


def test_a_birth_date_with_no_diagnosis_date_derives_no_age():
    assert measures_for(run([row(AGE, "1947-02-11", variable="Birth date")]), AGE) == []


# --- Body mass ---------------------------------------------------------------------------------

def test_derives_a_body_mass_index_from_a_weight_and_a_length():
    rows = [
        row(WEIGHT, "70", variable="Weight", MeasureNumber=70.0),
        row(BODY_LENGTH, "175", variable="Length", MeasureNumber=175.0),
    ]

    derived = measures_for(run(rows), "2000000339")

    assert derived[0]["Variable"] == "Calculated bmi"
    assert derived[0]["MeasureNumber"] == pytest.approx(22.857, abs=1e-3)


def test_flags_obesity_above_a_body_mass_index_of_thirty():
    heavy = [
        row(WEIGHT, "105", variable="Weight", MeasureNumber=105.0),
        row(BODY_LENGTH, "170", variable="Length", MeasureNumber=170.0),
    ]
    light = [
        row(WEIGHT, "70", variable="Weight", MeasureNumber=70.0),
        row(BODY_LENGTH, "175", variable="Length", MeasureNumber=175.0),
    ]

    assert measures_for(run(heavy), "2000000396")[0]["MeasureConcept"] == YES
    assert measures_for(run(light), "2000000396")[0]["MeasureConcept"] == NO


def test_a_weight_without_a_length_derives_nothing():
    rows = [row(WEIGHT, "70", variable="Weight", MeasureNumber=70.0)]

    assert measures_for(run(rows), "2000000339") == []


# --- ApoE ---------------------------------------------------------------------------------------

def test_splits_an_apoe_genotype_into_its_alleles():
    rows = [row(APO_E, "3/4", variable="ApoE", MeasureString="3/4")]

    result = run(rows)

    assert measures_for(result, "2000000320")[0]["MeasureString"] == "3"
    assert measures_for(result, "2000000321")[0]["MeasureString"] == "4"


def test_flags_an_apoe4_carrier():
    carrier = run([row(APO_E, "3/4", MeasureString="3/4")])
    non_carrier = run([row(APO_E, "2/3", MeasureString="2/3")])

    assert measures_for(carrier, "2000000014")[0]["MeasureConcept"] == YES
    assert measures_for(non_carrier, "2000000014")[0]["MeasureConcept"] == NO


def test_a_genotype_that_is_not_two_alleles_derives_nothing():
    result = run([row(APO_E, "3", MeasureString="3")])

    assert measures_for(result, "2000000320") == []


# --- Comorbidities ---------------------------------------------------------------------------------

def test_a_yes_rolls_up_into_its_comorbidity_group():
    rows = [row("2000000326", "yes", variable="Heart failure", MeasureConcept=YES, MeasureString=None)]

    result = run(rows)

    group = measures_for(result, "2000000637")
    assert group[0]["Variable"] == "Ontology rule Cardiovascular Disorders"
    assert group[0]["MeasureConcept"] == YES


def test_a_yes_also_records_that_the_patient_has_a_comorbidity_at_all():
    rows = [row("2000000326", "yes", MeasureConcept=YES, MeasureString=None)]

    assert measures_for(run(rows), "2000000525")[0]["MeasureConcept"] == YES


def test_a_group_is_recorded_once_however_many_of_its_members_say_yes():
    rows = [
        row("2000000326", "yes", MeasureConcept=YES, MeasureString=None),
        row("2000000341", "yes", MeasureConcept=YES, MeasureString=None),
    ]

    assert len(measures_for(run(rows), "2000000637")) == 1


def test_a_no_rolls_up_into_nothing():
    rows = [row("2000000326", "no", MeasureConcept=NO, MeasureString=None)]

    assert measures_for(run(rows), "2000000637") == []


# --- Priority domains -------------------------------------------------------------------------

def test_a_cognitive_domain_takes_a_value_from_its_best_available_test():
    rows = demographics() + [
        row(TRAIL_MAKING_A, "48", variable="Trail Making Test A", MeasureNumber=48.0)
    ]

    result = run(rows)

    assert measures_for(result, "2000000180")[0]["MeasureNumber"] == 48.0


def test_a_cognitive_domain_records_which_test_it_came_from():
    rows = demographics() + [row(TRAIL_MAKING_A, "48", MeasureNumber=48.0)]

    domain_type = measures_for(run(rows), "2000000282")

    assert domain_type[0]["MeasureString"] == "Trail Making Test A"


def test_a_cognitive_domain_carries_a_z_score_when_demographics_allow_one():
    rows = demographics() + [row(TRAIL_MAKING_A, "48", MeasureNumber=48.0)]

    zscore = measures_for(run(rows), "2000000181")

    assert zscore[0]["MeasureNumber"] == pytest.approx(0.134529, abs=1e-6)


def test_a_cognitive_domain_without_demographics_has_no_z_score():
    rows = [row(TRAIL_MAKING_A, "48", MeasureNumber=48.0)]

    assert measures_for(run(rows), "2000000181") == []


def test_a_test_with_a_normative_formula_is_also_scored_in_its_own_right():
    rows = demographics() + [row(TRAIL_MAKING_A, "48", MeasureNumber=48.0)]

    assert measures_for(run(rows), "2000000211")[0]["Variable"] == "TMT-A Z-score"


# --- Validation ---------------------------------------------------------------------------------

def test_a_measure_outside_its_defined_range_is_dropped():
    rows = [row(HDS, "99", variable="HDS", MeasureNumber=99.0)]

    assert measures_for(run(rows), HDS) == []


def test_a_measure_inside_its_defined_range_is_kept():
    rows = [row(HDS, "40", variable="HDS", MeasureNumber=40.0)]

    assert len(measures_for(run(rows), HDS)) == 1


def test_a_measure_that_should_be_a_number_but_is_not_is_dropped():
    rows = [row(HDS, "n.b.", variable="HDS")]

    assert measures_for(run(rows), HDS) == []


# --- Dates as intervals ----------------------------------------------------------------------

def test_a_date_measure_is_stored_as_an_interval_from_the_diagnosis():
    rows = [
        row(DATE_OF_DIAGNOSIS, "2019-03-04", variable="Date of Diagnosis"),
        row("2000000480", "2018-03-04", variable="Date of MRI"),
    ]

    interval = measures_for(run(rows), "2000000480")

    assert interval[0]["MeasureNumber"] == pytest.approx(1.0, abs=0.01)
    assert interval[0]["MeasureString"] is None


def test_a_date_measure_decades_from_the_diagnosis_is_dropped():
    rows = [
        row(DATE_OF_DIAGNOSIS, "2019-03-04", variable="Date of Diagnosis"),
        row("2000000480", "1990-03-04", variable="Date of MRI"),
    ]

    assert measures_for(run(rows), "2000000480") == []


def test_a_date_measure_with_no_diagnosis_to_compare_against_is_dropped():
    rows = [row("2000000480", "2018-03-04", variable="Date of MRI")]

    assert measures_for(run(rows), "2000000480") == []


# --- Empty measures ----------------------------------------------------------------------------

def test_clean_empty_measure_drops_rows_with_nothing_recorded():
    rows = [
        {"Patient ID": "P1", "MeasureConcept": None, "MeasureNumber": None, "MeasureString": None},
        {"Patient ID": "P2", "MeasureConcept": None, "MeasureNumber": 4.0, "MeasureString": None},
    ]

    assert [r["Patient ID"] for r in clean_empty_measure(rows)] == ["P2"]


def test_clean_empty_measure_drops_the_cohorts_not_applicable_marker():
    rows = [
        {"Patient ID": "P1", "MeasureConcept": None, "MeasureNumber": None, "MeasureString": "n.a."},
        {"Patient ID": "P2", "MeasureConcept": None, "MeasureNumber": None, "MeasureString": "4"},
    ]

    assert [r["Patient ID"] for r in clean_empty_measure(rows)] == ["P2"]


def test_clean_empty_measure_on_nothing():
    assert clean_empty_measure([]) == []


# --- One call, one set of state ----------------------------------------------------------------

def test_demographics_are_read_across_every_file_in_one_call():
    # The demographics live in one file and the test score in another, which is how a cohort is
    # usually exported. The z-score is only possible if the first file's facts reach the second.
    files = [
        {"data": demographics(), "filename": "demographics.csv"},
        {"data": [row(TRAIL_MAKING_A, "48", MeasureNumber=48.0)], "filename": "cognition.csv"},
    ]

    result = call_component(create_new_measures, files)

    assert measures_for(result, "2000000211", file_index=1)[0]["MeasureNumber"] == pytest.approx(
        0.134529, abs=1e-6
    )


def test_demographics_do_not_survive_into_the_next_call():
    # An Airflow worker reuses its process, so a second run has to start from nothing: scoring
    # one cohort against another cohort's demographics would be silently wrong.
    call_component(create_new_measures, [{"data": demographics(), "filename": "demographics.csv"}])

    second = run([row(TRAIL_MAKING_A, "48", MeasureNumber=48.0)])

    assert measures_for(second, "2000000211") == []


def test_derived_measurements_do_not_survive_into_the_next_call():
    rows = [
        row(WEIGHT, "70", variable="Weight", MeasureNumber=70.0),
        row(BODY_LENGTH, "175", variable="Length", MeasureNumber=175.0),
    ]

    assert len(measures_for(run(rows), "2000000339")) == 1
    assert len(measures_for(run(rows), "2000000339")) == 1


def test_derived_measurements_are_emitted_once_across_the_files_of_one_call():
    files = [
        {
            "data": [
                row(WEIGHT, "70", variable="Weight", MeasureNumber=70.0),
                row(BODY_LENGTH, "175", variable="Length", MeasureNumber=175.0),
            ],
            "filename": "body.csv",
        },
        {"data": [row(HDS, "40", variable="HDS", MeasureNumber=40.0)], "filename": "scores.csv"},
    ]

    result = call_component(create_new_measures, files)

    assert len(measures_for(result, "2000000339", file_index=0)) == 1
    assert measures_for(result, "2000000339", file_index=1) == []


# --- Nothing health-bearing reaches the log ------------------------------------------------------

def test_a_rejected_measure_is_not_written_to_the_log(caplog):
    with caplog.at_level("WARNING"):
        run([row(HDS, "9999", variable="HDS", MeasureNumber=9999.0)])

    assert "OUT_OF_RANGE" in caplog.text
    assert "9999" not in caplog.text


def test_an_unusable_genotype_is_not_written_to_the_log(caplog):
    with caplog.at_level("WARNING"):
        run([row(APO_E, "3", variable="ApoE", MeasureString="3")])

    assert "WRONG_VALUE" in caplog.text
    assert "3" not in caplog.text.split("Message:")[0].split("Variable:")[-1]
