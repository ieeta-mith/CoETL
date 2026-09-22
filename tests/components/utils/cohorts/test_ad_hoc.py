"""Tests for the cohort-specific harmonization rules."""

from __future__ import annotations

import pandas as pd
import pytest

from components.utils.cohorts import ad_hoc
from components.utils.cohorts.sah_constants import NO, YES
from components.utils.cohorts.state import AdHocState


@pytest.fixture
def state() -> AdHocState:
    return AdHocState()


def measurement(variable_concept, measure, **extra):
    row = {
        "Patient ID": "P1",
        "Date of neuropsychological testing": "2019-03-04",
        "Variable": "Test",
        "Measure": measure,
        "VariableConcept": variable_concept,
        "MeasureConcept": None,
        "MeasureNumber": None,
        "MeasureString": None,
    }
    row.update(extra)
    return row


# --- Cut-off thresholds by puncture date ------------------------------------------------------

@pytest.mark.parametrize(
    ("puncture_date", "expected"),
    [
        ("2014-01-05", (None, None)),
        ("2015-06-01", ("<", 600)),
        ("2017-04-20", ("<", 1000)),
        ("2019-02-11", ("<", 680)),
    ],
    ids=["before any published cut-off", "first assay", "second assay", "current assay"],
)
def test_the_amyloid_cut_off_follows_the_assay_in_use(puncture_date, expected):
    row = {"VariableConcept": "2000000070", "Date of puncture (Liquor)": puncture_date}

    assert ad_hoc.calculate_cut_off_values(row) == expected


def test_tau_thresholds_read_the_other_way():
    row = {"VariableConcept": "2000000075", "Date of puncture (Liquor)": "2015-06-01"}

    assert ad_hoc.calculate_cut_off_values(row) == (">", 300)


def test_no_puncture_date_means_no_cut_off():
    assert ad_hoc.calculate_cut_off_values({"VariableConcept": "2000000070"}) == (None, None)


def test_an_unrelated_variable_has_no_cut_off():
    row = {"VariableConcept": "2000000999", "Date of puncture (Liquor)": "2019-02-11"}

    assert ad_hoc.calculate_cut_off_values(row) == (None, None)


# --- Recoding ---------------------------------------------------------------------------------

def test_recodes_the_cohorts_sex_flag(state):
    assert ad_hoc.harmonizer(measurement("2000000609", "1"), state)["MeasureConcept"] == 8507
    assert ad_hoc.harmonizer(measurement("2000000609", "0"), state)["MeasureConcept"] == 8532


def test_recodes_family_history_as_yes_or_no(state):
    assert ad_hoc.harmonizer(measurement("2000000468", "1"), state)["MeasureConcept"] == YES
    assert ad_hoc.harmonizer(measurement("2000000468", "0"), state)["MeasureConcept"] == NO


def test_reads_the_cohorts_not_recorded_marker_as_no_value(state):
    row = measurement("2000000434", "n.b.", MeasureString="n.b.")

    assert ad_hoc.harmonizer(row, state)["MeasureString"] is None


def test_names_the_assay_that_was_in_use(state):
    row = measurement("2000000293", "3.2", **{"Date of puncture (Liquor)": "2019-02-11"})

    assert ad_hoc.harmonizer(row, state)["MeasureString"] == "Luminex"


def test_an_assay_row_without_a_date_is_dropped(state):
    assert ad_hoc.harmonizer(measurement("2000000293", "3.2"), state) == []


# --- Values the cohort is known to have recorded badly -----------------------------------------

@pytest.mark.parametrize(
    ("measure", "kept"),
    [("70", True), ("200", False), ("not recorded", False)],
    ids=["a plausible weight", "an implausible weight", "free text"],
)
def test_weights_outside_a_plausible_range_are_dropped(state, measure, kept):
    result = ad_hoc.harmonizer(measurement("2000000462", measure), state)

    assert (result != []) is kept


@pytest.mark.parametrize(
    ("measure", "kept"),
    [("175", True), ("17", False)],
    ids=["a plausible height", "an implausible height"],
)
def test_heights_outside_a_plausible_range_are_dropped(state, measure, kept):
    result = ad_hoc.harmonizer(measurement("2000000388", measure), state)

    assert (result != []) is kept


def test_a_non_numeric_pulse_rate_is_dropped(state):
    assert ad_hoc.harmonizer(measurement("2000000421", "n.a."), state) == []
    assert ad_hoc.harmonizer(measurement("2000000421", "72"), state) != []


def test_a_variable_with_no_rule_passes_through_untouched(state):
    row = measurement("2000000999", "whatever")

    assert ad_hoc.harmonizer(row, state) == row


# --- Rows held back and combined ---------------------------------------------------------------

def test_word_list_rounds_are_summed_per_patient_and_date(state):
    for measure in ("4", "6", "7"):
        assert ad_hoc.harmonizer(measurement("2000000049", measure), state) == []

    combined = ad_hoc.add_missing_rows(state)

    assert len(combined) == 1
    assert combined[0]["MeasureNumber"] == 17
    assert combined[0]["Measure"] == "4,6,7"
    assert combined[0]["VariableConcept"] == "2000000049"


def test_word_list_rounds_on_different_days_stay_apart(state):
    ad_hoc.harmonizer(measurement("2000000049", "4"), state)
    ad_hoc.harmonizer(
        measurement("2000000049", "6", **{"Date of neuropsychological testing": "2020-03-04"}), state
    )

    combined = ad_hoc.add_missing_rows(state)

    assert sorted(row["MeasureNumber"] for row in combined) == [4, 6]


def test_recognition_counts_are_scored_against_the_distractors(state):
    for measure in ("9", "8"):
        ad_hoc.harmonizer(measurement("2000000051", measure), state)

    combined = ad_hoc.add_missing_rows(state)

    # Ten distractors are subtracted from the raw total.
    assert combined[0]["MeasureNumber"] == 7


def test_a_word_list_row_with_an_unusable_measure_is_skipped(state):
    ad_hoc.harmonizer(measurement("2000000049", "4"), state)
    ad_hoc.harmonizer(measurement("2000000049", "n.a."), state)

    combined = ad_hoc.add_missing_rows(state)

    assert combined[0]["MeasureNumber"] == 4


def test_combining_clears_what_it_consumed(state):
    ad_hoc.harmonizer(measurement("2000000049", "4"), state)

    assert len(ad_hoc.add_missing_rows(state)) == 1
    assert ad_hoc.add_missing_rows(state) == []


# --- Diagnosis and etiology --------------------------------------------------------------------

def diagnosis_row(measure, variable="Diagnosis", patient_id="P1"):
    return {
        "Patient ID": patient_id,
        "Variable": variable,
        "Measure": measure,
        "VariableConcept": "2000000551",
        "Number of Visit": "1",
        "Date of Diagnosis": "2019-03-04",
    }


@pytest.mark.parametrize(
    ("measure", "concept"),
    [("10", "2000000254"), ("1", "2000000256"), ("8", "2000000470"), ("2", "2000000700")],
    ids=["MCI", "SCI", "depression", "other"],
)
def test_a_diagnosis_code_that_stands_on_its_own(state, measure, concept):
    ad_hoc.harmonizer(diagnosis_row(measure), state)

    assert ad_hoc.add_missing_rows(state)[0]["MeasureConcept"] == concept


@pytest.mark.parametrize(
    ("etiology", "concept"),
    [("1", "2000000255"), ("2", "2000000701"), ("3", "2000000685"), ("5", "2000000665"), ("8", "2000000699")],
    ids=["AD", "mixed", "vascular", "frontotemporal", "other dementia"],
)
def test_a_dementia_diagnosis_is_resolved_by_its_etiology(state, etiology, concept):
    ad_hoc.harmonizer(diagnosis_row("6"), state)
    ad_hoc.harmonizer(diagnosis_row(etiology, variable="Etiology"), state)

    assert ad_hoc.add_missing_rows(state)[0]["MeasureConcept"] == concept


def test_a_dementia_diagnosis_with_no_etiology_stays_unresolved(state):
    ad_hoc.harmonizer(diagnosis_row("6"), state)

    assert ad_hoc.add_missing_rows(state)[0]["MeasureConcept"] is None


def test_each_patients_etiology_resolves_their_own_diagnosis(state):
    ad_hoc.harmonizer(diagnosis_row("6", patient_id="P1"), state)
    ad_hoc.harmonizer(diagnosis_row("1", variable="Etiology", patient_id="P1"), state)
    ad_hoc.harmonizer(diagnosis_row("6", patient_id="P2"), state)
    ad_hoc.harmonizer(diagnosis_row("3", variable="Etiology", patient_id="P2"), state)

    resolved = {row["Patient ID"]: row["MeasureConcept"] for row in ad_hoc.add_missing_rows(state)}
    assert resolved == {"P1": "2000000255", "P2": "2000000685"}


# --- State is not shared ------------------------------------------------------------------------

def test_two_states_do_not_see_each_others_rows():
    first, second = AdHocState(), AdHocState()

    ad_hoc.harmonizer(measurement("2000000049", "4"), first)

    assert ad_hoc.add_missing_rows(second) == []
    assert len(ad_hoc.add_missing_rows(first)) == 1


# --- Person rules --------------------------------------------------------------------------------

def test_people_with_no_recorded_sex_are_dropped():
    frame = pd.DataFrame([{"Patient ID": "P1", "Sex": "1"}, {"Patient ID": "P2", "Sex": None}])

    assert ad_hoc.filter_person(frame)["Patient ID"].tolist() == ["P1"]


def test_duplicate_people_are_dropped():
    frame = pd.DataFrame(
        [{"Patient ID": "P1", "Sex": "1"}, {"Patient ID": "P1", "Sex": "1"}, {"Patient ID": "P2", "Sex": "0"}]
    )

    assert ad_hoc.filter_person(frame)["Patient ID"].tolist() == ["P1", "P2"]


def test_person_ids_are_assigned_and_handed_back():
    values, person_ids = ad_hoc.set_person_person_id(pd.Series(["P1", "P2"]))

    assert values.tolist() == [0, 1]
    assert person_ids == {"P1": 0, "P2": 1}


def test_a_birth_date_is_split_into_its_parts():
    dates = pd.Series(["1947-02-11", "1954-08-30"])

    assert ad_hoc.set_person_year_of_birth(dates).tolist() == [1947, 1954]
    assert ad_hoc.set_person_month_of_birth(dates).tolist() == [2, 8]
    assert ad_hoc.set_person_day_of_birth(dates).tolist() == [11, 30]


def test_an_unparseable_birth_date_leaves_the_parts_empty():
    parts = ad_hoc.set_person_year_of_birth(pd.Series(["not a date"]))

    assert pd.isna(parts.iloc[0])
