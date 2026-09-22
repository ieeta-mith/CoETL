"""Normative z-scores for the cognitive tests a cohort may carry.

A raw test score means little on its own: what matters is how far it sits from what is expected
of someone that age, sex and education level. Each function below applies the published normative
formula for one test and returns that distance in standard deviations.

The demographics come from ``CohortState``, populated by the loading stage in ``standard_ad_hoc``.
When a patient's sex, age or years of education are missing, no z-score is produced - a normative
score computed against a guessed demographic is worse than no score at all.
"""

from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

from components.utils.cohorts.state import CohortState

MALE = 8507
FEMALE = 8532

# Source concept -> the function that scores it, the name of the derived row, and its concept.
ZSCORE_VARIABLES = {
    "2000000210": ("trail_making_a", "TMT-A Z-score", "2000000211"),
    "2000000212": ("trail_making_b", "TMT-B Z-score", "2000000213"),
    "2000000009": ("animals_fluency", "Animals Fluency 1 min Z-score", "2000000010"),
    "2000000045": ("cerad_figures", "CERAD Figures Z-score", "2000000046"),
    "2000000015": ("avlt_delayed", "AVLT Delayed Z-score", "2000000016"),
    "2000000017": ("avlt_immediate", "AVLT Immediate Z-score", "2000000018"),
    "2000000276": ("stroop_part1", "Stroop Part 1 Z-score", "2000000277"),
    "2000000278": ("stroop_part2", "Stroop Part 2 Z-score", "2000000279"),
    "2000000280": ("stroop_part3", "Stroop Part 3 Z-score", "2000000281"),
    "2000000424": ("sdst", "SDST Z-score", "2000000425"),
}


def calculate(
    row_data: Dict[str, Any],
    patient_id_label: str,
    variable_concept: str,
    state: CohortState,
) -> Optional[Dict[str, Any]]:
    """Return a z-score row derived from ``row_data``, or ``None`` if none can be computed."""
    row = dict(row_data)
    patient_id = str(row[patient_id_label])
    measure = row.get("MeasureNumber")

    if measure is None:
        return None

    for concept, (scorer, variable, target_concept) in ZSCORE_VARIABLES.items():
        if concept not in variable_concept:
            continue
        score = _SCORERS[scorer](patient_id, measure, state)
        if score is None:
            continue
        row.update(
            {
                "Variable": variable,
                "VariableConcept": target_concept,
                "Measure": "Calculated automatically",
                "MeasureNumber": score,
            }
        )
        return row

    return None


def _demographics(patient_id: str, state: CohortState) -> Tuple[Any, Any, Any]:
    """The sex, years of education and age a normative formula needs, any of which may be missing."""
    return (
        state.gender.get(patient_id),
        state.years_of_education.get(patient_id),
        state.age.get(patient_id),
    )


def trail_making_a(patient_id: str, measure: float, state: CohortState) -> Optional[float]:
    gender, education_years, age = _demographics(patient_id, state)
    if gender and education_years and age:
        if gender == FEMALE:
            if education_years < 13:
                if age > 79.99:
                    return (53.6 - measure) / 20.4
                if age > 69.99:
                    return (48.1 - measure) / 15.3
                if age > 50.99:
                    return (44.4 - measure) / 13.7
            else:
                if age > 79.99:
                    return (61 - measure) / 20.4
                if age > 69.99:
                    return (51 - measure) / 22.3
                if age > 50:
                    return (39.7 - measure) / 11
        elif gender == MALE:
            if education_years < 13:
                if age > 79.99:
                    return (62 - measure) / 22.1
                if age > 69.99:
                    return (50.1 - measure) / 16.2
                if age > 50:
                    return (44.6 - measure) / 13.7
            else:
                if age > 79.99:
                    return (59.6 - measure) / 12.2
                if age > 69.99:
                    return (45.8 - measure) / 15.1
                if age > 50:
                    return (43.8 - measure) / 17.2
    return None


def trail_making_b(patient_id: str, measure: float, state: CohortState) -> Optional[float]:
    gender, education_years, age = _demographics(patient_id, state)
    if gender and education_years and age:
        if gender == FEMALE:
            if education_years < 13:
                if age > 79.99:
                    return (141.6 - measure) / 42.5
                if age > 69.99:
                    return (138.3 - measure) / 58.9
                if age > 50.99:
                    return (106.6 - measure) / 37.9
            else:
                if age > 79.99:
                    return (145 - measure) / 42.5
                if age > 69.99:
                    return (107.6 - measure) / 40
                if age > 50:
                    return (95.1 - measure) / 35.9
        elif gender == MALE:
            if education_years < 13:
                if age > 79.99:
                    return (190.7 - measure) / 69.9
                if age > 69.99:
                    return (141 - measure) / 65.6
                if age > 50:
                    return (117.8 - measure) / 50.9
            else:
                if age > 79.99:
                    return (124.6 - measure) / 34.2
                if age > 69.99:
                    return (104.7 - measure) / 31.7
                if age > 50:
                    return (96.9 - measure) / 34.2
    return None


def animals_fluency(patient_id: str, measure: float, state: CohortState) -> Optional[float]:
    _, education_years, age = _demographics(patient_id, state)
    if education_years and age:
        education_low = 1 if education_years < 7 else 0
        education_high = 1 if education_years > 12 else 0
        expected = (
            30.24
            + (-0.124 * age)
            + (-11.42 * education_low)
            + (5.861 * education_high)
            + (0.135 * age * education_low)
            - (0.0404 * age * education_high)
        )
        return (measure - expected) / 5.604
    return None


def cerad_figures(patient_id: str, measure: float, state: CohortState) -> Optional[float]:
    gender, education_years, age = _demographics(patient_id, state)
    if gender and education_years and age:
        if gender == FEMALE:
            if education_years < 13:
                if age > 79.99:
                    return (measure - 9.5) / 1.2
                if age > 69.99:
                    return (measure - 10) / 1
                if age > 50.99:
                    return (measure - 10.1) / 0.9
            else:
                if age > 79.99:
                    return (measure - 10.4) / 0.5
                if age > 69.99:
                    return (measure - 10.5) / 0.7
                if age > 50:
                    return (measure - 10.5) / 0.7
        elif gender == MALE:
            if education_years < 13:
                if age > 79.99:
                    return (measure - 9.8) / 1.2
                if age > 69.99:
                    return (measure - 10.4) / 0.8
                if age > 50:
                    return (measure - 10.4) / 0.8
            else:
                if age > 79.99:
                    return (measure - 10.5) / 0.8
                if age > 69.99:
                    return (measure - 10.6) / 0.6
                if age > 50:
                    return (measure - 10.6) / 0.6
    return None


def avlt_delayed(patient_id: str, measure: float, state: CohortState) -> Optional[float]:
    gender, education_years, age = _demographics(patient_id, state)
    if gender and education_years and age:
        education_low = 1 if education_years < 7 else 0
        education_high = 1 if education_years > 12 else 0
        sex = 1 if gender == MALE else 0
        expected = (
            10.924
            + (-0.073 * (age - 50))
            + (-0.0009 * (age - 50) ** 2)
            + (-1.197 * sex)
            + (-0.844 * education_low)
            + (0.424 * education_high)
        )
        return (measure - expected) / 2.496
    return None


def avlt_immediate(patient_id: str, measure: float, state: CohortState) -> Optional[float]:
    gender, education_years, age = _demographics(patient_id, state)
    if gender and education_years and age:
        education_low = 1 if education_years < 7 else 0
        education_high = 1 if education_years > 12 else 0
        sex = 1 if gender == MALE else 0
        expected = (
            49.672
            + (-0.247 * (age - 50))
            + (-0.0033 * (age - 50) ** 2)
            + (-4.227 * sex)
            + (-3.055 * education_low)
            + (2.496 * education_high)
        )
        return (measure - expected) / 7.826
    return None


def stroop_part1(patient_id: str, measure: float, state: CohortState) -> Optional[float]:
    _, education_years, age = _demographics(patient_id, state)
    if education_years and age and measure:
        education_low = 1 if education_years < 7 else 0
        education_high = 1 if education_years > 12 else 0
        expected = (
            0.01566
            + 0.000315 * age
            - 0.00112 * education_low
            + 0.001465 * education_high
            - 0.0000032 * age**2
        )
        return ((1 / measure) - expected) / 0.0034
    return None


def stroop_part2(patient_id: str, measure: float, state: CohortState) -> Optional[float]:
    """No normative formula is published for this part, so no z-score is derived from it."""
    return None


def stroop_part3(patient_id: str, measure: float, state: CohortState) -> Optional[float]:
    gender, education_years, age = _demographics(patient_id, state)
    if gender and education_years and age and measure:
        education_low = 1 if education_years < 7 else 0
        education_high = 1 if education_years > 12 else 0
        sex = 1 if gender == MALE else 0
        expected = (
            0.001926
            + 0.000348 * age
            + 0.0002244 * sex
            - 0.0006982 * education_low
            + 0.001015 * education_high
            - 0.000003522 * age**2
        )
        return ((1 / measure) - expected) / 0.002
    return None


# Scored against age-banded lookup tables rather than a formula. Each band lists
# (raw score, z-score) pairs in ascending order of raw score, and a raw score is scored by the
# highest threshold it clears.
_SDST_BANDS = (
    (
        75,
        (
            (-1, -3), (0, -2.7), (1, -2.3), (2, -2), (4, -1.3), (6, -1), (8, -0.7),
            (11, -0.3), (15, 0), (18, 0.3), (20, 0.7), (24, 1), (28, 1.3), (32, 1.7),
            (41, 2), (45, 2.3), (47, 2.7), (50, 3),
        ),
    ),
    (
        69,
        (
            # The +2 at a raw score of 6 breaks this band's ordering, and is carried as
            # recorded rather than corrected.
            (-1, -3), (2, -2.7), (3, -2.3), (6, 2), (7, -1.7), (8, -1.3), (9, -1),
            (11, -0.7), (14, -0.3), (18, 0), (20, 0.3), (24, 0.7), (27, 1), (30, 1.3),
            (35, 1.7), (41, 2), (46, 2.3), (48, 2.7), (51, 3),
        ),
    ),
    (
        51,
        (
            (-1, -3), (3, -2.7), (4, -2.3), (6, -2), (7, -1.7), (8, -1.3), (12, -1),
            (16, -0.7), (21, -0.3), (25, 0), (28, 0.3), (32, 0.7), (35, 1), (38, 1.3),
            (41, 1.7), (42, 2), (46, 2.3), (54, 2.7), (56, 3),
        ),
    ),
)


def sdst(patient_id: str, measure: float, state: CohortState) -> Optional[float]:
    _, _, age = _demographics(patient_id, state)
    if not age:
        return None

    for age_threshold, scores in _SDST_BANDS:
        if age <= age_threshold:
            continue
        matched = None
        for threshold, score in scores:
            if measure > threshold:
                matched = score
        return matched

    return None


_SCORERS = {
    "trail_making_a": trail_making_a,
    "trail_making_b": trail_making_b,
    "animals_fluency": animals_fluency,
    "cerad_figures": cerad_figures,
    "avlt_delayed": avlt_delayed,
    "avlt_immediate": avlt_immediate,
    "stroop_part1": stroop_part1,
    "stroop_part2": stroop_part2,
    "stroop_part3": stroop_part3,
    "sdst": sdst,
}
