"""Tests for the normative z-score calculators.

The expected values are the published formulas worked through by hand for one set of
demographics, so a change to a coefficient shows up here rather than in a harmonized cohort.
"""

from __future__ import annotations

import pytest

from components.utils.cohorts import zscore_calculator as zc
from components.utils.cohorts.state import CohortState

FEMALE_GRADUATE = {"gender": 8532, "education": 16, "age": 72}
MALE_SCHOOL_LEAVER = {"gender": 8507, "education": 10, "age": 58}


@pytest.fixture
def state() -> CohortState:
    return CohortState(
        gender={"P1": FEMALE_GRADUATE["gender"], "P2": MALE_SCHOOL_LEAVER["gender"]},
        years_of_education={"P1": FEMALE_GRADUATE["education"], "P2": MALE_SCHOOL_LEAVER["education"]},
        age={"P1": FEMALE_GRADUATE["age"], "P2": MALE_SCHOOL_LEAVER["age"]},
    )


def test_trail_making_a(state):
    assert zc.trail_making_a("P1", 48, state) == pytest.approx(0.134529, abs=1e-6)


def test_trail_making_b(state):
    assert zc.trail_making_b("P2", 130, state) == pytest.approx(-0.239686, abs=1e-6)


def test_animals_fluency(state):
    assert zc.animals_fluency("P1", 30, state) == pytest.approx(1.023519, abs=1e-6)


def test_cerad_figures(state):
    assert zc.cerad_figures("P1", 9, state) == pytest.approx(-2.142857, abs=1e-6)


def test_avlt_delayed(state):
    assert zc.avlt_delayed("P1", 8, state) == pytest.approx(-0.523397, abs=1e-6)


def test_avlt_immediate(state):
    assert zc.avlt_immediate("P1", 40, state) == pytest.approx(-0.656376, abs=1e-6)


def test_stroop_part1(state):
    assert zc.stroop_part1("P1", 45, state) == pytest.approx(-0.292346, abs=1e-6)


def test_stroop_part3(state):
    assert zc.stroop_part3("P2", 95, state) == pytest.approx(0.019962, abs=1e-6)


def test_stroop_part2_has_no_published_norm(state):
    assert zc.stroop_part2("P1", 45, state) is None


def test_a_faster_time_scores_higher_on_a_timed_test(state):
    # Trail making is timed, so a lower raw score is a better one.
    assert zc.trail_making_a("P1", 30, state) > zc.trail_making_a("P1", 60, state)


def test_a_higher_count_scores_higher_on_a_counted_test(state):
    assert zc.animals_fluency("P1", 35, state) > zc.animals_fluency("P1", 15, state)


def test_sdst_scores_from_the_highest_threshold_the_measure_clears(state):
    assert zc.sdst("P1", 25, state) == 0.7
    assert zc.sdst("P1", 50, state) == 2.7


def test_sdst_below_every_threshold_has_no_score(state):
    assert zc.sdst("P1", -5, state) is None


def test_sdst_uses_the_band_for_the_patients_age(state):
    # The same raw score means something different at 58 than it does at 72.
    assert zc.sdst("P1", 25, state) != zc.sdst("P2", 25, state)


def test_an_age_below_every_band_has_no_score():
    assert zc.sdst("P1", 25, CohortState(age={"P1": 40})) is None


@pytest.mark.parametrize(
    "missing",
    ["gender", "years_of_education", "age"],
    ids=["no sex on record", "no education on record", "no age on record"],
)
def test_a_missing_demographic_produces_no_score(state, missing):
    getattr(state, missing).clear()

    assert zc.trail_making_a("P1", 48, state) is None


def test_calculate_builds_a_row_for_the_matching_concept(state):
    row = {"Patient ID": "P1", "Variable": "Trail Making Test A", "Measure": "48", "MeasureNumber": 48.0}

    result = zc.calculate(row, "Patient ID", "2000000210", state)

    assert result["Variable"] == "TMT-A Z-score"
    assert result["VariableConcept"] == "2000000211"
    assert result["Measure"] == "Calculated automatically"
    assert result["MeasureNumber"] == pytest.approx(0.134529, abs=1e-6)


def test_calculate_leaves_the_row_it_was_given_alone(state):
    row = {"Patient ID": "P1", "Variable": "Trail Making Test A", "Measure": "48", "MeasureNumber": 48.0}

    zc.calculate(row, "Patient ID", "2000000210", state)

    assert row["MeasureNumber"] == 48.0
    assert row["Variable"] == "Trail Making Test A"


def test_calculate_ignores_a_concept_it_has_no_norm_for(state):
    row = {"Patient ID": "P1", "MeasureNumber": 48.0}

    assert zc.calculate(row, "Patient ID", "2000000999", state) is None


def test_calculate_without_a_number_to_score(state):
    row = {"Patient ID": "P1", "Measure": "n.a.", "MeasureNumber": None}

    assert zc.calculate(row, "Patient ID", "2000000210", state) is None


def test_calculate_without_demographics_on_record():
    row = {"Patient ID": "P1", "MeasureNumber": 48.0}

    assert zc.calculate(row, "Patient ID", "2000000210", CohortState()) is None
