"""Cohort-specific harmonization rules.

Everything here encodes how one particular cohort recorded its data: which numeric codes it used
for yes/no and sex, which assay was in use on a given date, which columns hold a value that needs
splitting or discarding. It is deliberately separate from ``standard_ad_hoc``, which holds the
rules that apply to every cohort.

Swapping cohorts means swapping this module. The components call into it only when they are asked
to - ``adhoc_harmonization`` and ``adhoc_migration`` are off by default.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple, Union

import pandas as pd

from components.utils.cohorts.dates import parse_date
from components.utils.cohorts.state import AdHocState

logger = logging.getLogger(__name__)

Row = Dict[str, Any]


# --- Cut-offs -------------------------------------------------------------------------------

def calculate_cut_off_values(row: Row) -> Tuple[Optional[str], Optional[float]]:
    """Return the operator and threshold that applied when this sample was taken.

    The assay used for cerebrospinal fluid changed twice, and each change moved the thresholds,
    so the cut-off is a function of the puncture date rather than a constant:

    - before 2014-12-03: no cut-offs published
    - 2014-12-03 to 2016-12-31: amyloid < 600, t-tau > 300, p-tau > 60
    - 2016-12-31 to 2018-11-28: amyloid < 1000, t-tau > 400, p-tau > 62
    - after 2018-11-28: amyloid < 680, t-tau > 400, p-tau > 62
    """
    date = parse_date(row.get("Date of puncture (Liquor)"))
    if date is None:
        logger.warning("No puncture date on the row, so no cut-off applies to it")
        return None, None

    variable_concept = str(row.get("VariableConcept", ""))

    if date < datetime(2014, 12, 3):
        return None, None
    if date < datetime(2016, 12, 31):
        thresholds = {"2000000070": ("<", 600), "2000000073": (">", 60), "2000000075": (">", 300)}
    elif date < datetime(2018, 11, 28):
        thresholds = {"2000000070": ("<", 1000), "2000000073": (">", 62), "2000000075": (">", 400)}
    else:
        thresholds = {"2000000070": ("<", 680), "2000000073": (">", 62), "2000000075": (">", 400)}

    for concept, threshold in thresholds.items():
        if concept in variable_concept:
            return threshold

    return None, None


CUT_OFFS = {
    "2000000297": {"conditionalMethod": calculate_cut_off_values},  # Amyloid Beta 1-42 Cut-off
    "2000000298": {"conditionalMethod": calculate_cut_off_values},  # Total Tau Cut-off
    "2000000463": {"conditionalMethod": calculate_cut_off_values},  # Phosphorylated Tau Cut-off
}


# --- Harmonizer -----------------------------------------------------------------------------

def harmonizer(row: Row, state: AdHocState) -> Union[Row, List[Row]]:
    """Apply this cohort's rule for ``row``, returning the row, a replacement set, or nothing.

    A rule that returns an empty list drops the row: either because the value is out of any
    plausible range, or because the row is being held back to be combined with others in
    ``add_missing_rows``.
    """
    variable_concept = str(row["VariableConcept"])

    # Held back and combined once the file has been read.
    if "2000000049" in variable_concept:
        state.cerad_wl_rounds.append(row)
        return []
    if "2000000051" in variable_concept:
        state.cerad_wl_recognition.append(row)
        return []
    if "2000000551" in variable_concept:
        _read_diagnosis_and_etiology(row, state)
        return []

    # Recoded in place.
    if "2000000468" in variable_concept:
        return _family_history_of_dementia(row)
    if "2000000434" in variable_concept:
        return _sleep_disorders(row)
    if "2000000609" in variable_concept:
        return _gender(row)
    if "2000000293" in variable_concept:
        return _csf_assay(row)

    # Values this cohort is known to have recorded badly.
    if "2000000462" in variable_concept:
        return _within_range(row, minimum=0, maximum=150)
    if "2000000388" in variable_concept:
        return _within_range(row, minimum=100, maximum=230)
    if "2000000421" in variable_concept:
        return _numeric_only(row)
    if "2000000358" in variable_concept:
        return _numeric_only(row)
    if "2000000532" in variable_concept:
        return _numeric_only(row)
    if "2000000068" in variable_concept:
        return _numeric_only(row)

    return row


def add_missing_rows(state: AdHocState) -> List[Row]:
    """Emit the rows that could only be built once every row had been seen."""
    return (
        _combine_cerad_wl_rounds(state)
        + _combine_cerad_wl_recognition(state)
        + _combine_diagnosis_and_etiology(state)
    )


def _read_diagnosis_and_etiology(row: Row, state: AdHocState) -> None:
    """Hold a diagnosis or etiology row back: neither is interpretable without the other."""
    if row.get("Variable") == "Diagnosis":
        state.diagnosis[row["Patient ID"]] = row
    if row.get("Variable") == "Etiology":
        state.etiology[row["Patient ID"]] = row


def _family_history_of_dementia(row: Row) -> Row:
    """Recode the cohort's 0/1 answer as a yes/no concept."""
    row["MeasureNumber"] = None
    if row.get("Measure") == "0":
        row["MeasureConcept"] = 2000000239
    if row.get("Measure") == "1":
        row["MeasureConcept"] = 2000000238
    return row


def _sleep_disorders(row: Row) -> Row:
    """``n.b.`` is this cohort's "not recorded", not a value."""
    if row.get("Measure") == "n.b.":
        row["MeasureString"] = None
    return row


def _gender(row: Row) -> Row:
    """Recode the cohort's 0/1 sex flag as an OMOP gender concept."""
    row["MeasureNumber"] = None
    if row.get("Measure") == "0":
        row["MeasureConcept"] = 8532
    if row.get("Measure") == "1":
        row["MeasureConcept"] = 8507
    return row


def _csf_assay(row: Row) -> Union[Row, List[Row]]:
    """Record which assay was in use when the sample was taken.

    Innotest before 2014-12-03, MSD until 2016-12-31, Luminex after it.
    """
    date = parse_date(row.get("Date of puncture (Liquor)"))
    if date is None:
        logger.warning("No puncture date on the row, so the CSF assay cannot be determined")
        return []

    if date < datetime(2014, 12, 3):
        row["MeasureString"] = "Innotest"
    elif date < datetime(2016, 12, 31):
        row["MeasureString"] = "MSD"
    else:
        row["MeasureString"] = "Luminex"
    row["MeasureNumber"] = None
    return row


def _is_integral(measure: Any) -> bool:
    """Whether the measure is written as a whole number, which is how this cohort records these."""
    return str(measure).isdigit()


def _numeric_only(row: Row) -> Union[Row, List[Row]]:
    """Keep the row only if its measure is a number; this cohort wrote free text into these."""
    return row if _is_integral(row.get("Measure")) else []


def _within_range(row: Row, minimum: float, maximum: float) -> Union[Row, List[Row]]:
    """Keep the row only if its measure is a number inside a plausible range."""
    if not _is_integral(row.get("Measure")):
        return []
    return row if minimum <= float(row["Measure"]) <= maximum else []


def _combine_cerad_wl_rounds(state: AdHocState) -> List[Row]:
    """Sum the three word-list rounds a patient sat on one day into a single total."""
    results = _sum_by_patient_and_date(
        state.cerad_wl_rounds,
        variable="[Cerad WL round 1, Cerad WL round 2, Cerad WL round 3]",
        variable_concept="2000000049",
    )
    state.cerad_wl_rounds = []
    return results


def _combine_cerad_wl_recognition(state: AdHocState) -> List[Row]:
    """Combine the yes/no recognition counts, which score as their sum less the ten distractors."""
    results = _sum_by_patient_and_date(
        state.cerad_wl_recognition,
        variable="[Cerad WL recognition no, Cerad WL recognition yes]",
        variable_concept="2000000051",
        offset=-10,
    )
    state.cerad_wl_recognition = []
    return results


def _sum_by_patient_and_date(
    rows: List[Row],
    variable: str,
    variable_concept: str,
    offset: int = 0,
) -> List[Row]:
    """Total the measures of ``rows`` per (patient, testing date), keeping the parts on record."""
    totals: Dict[Tuple[Any, Any], int] = {}
    parts: Dict[Tuple[Any, Any], str] = {}

    for row in rows:
        key = (row["Patient ID"], row["Date of neuropsychological testing"])
        try:
            measure = int(row["Measure"])
        except (KeyError, TypeError, ValueError):
            logger.warning(
                "Skipping a %s row for patient %s: its measure is not a whole number",
                variable_concept,
                row.get("Patient ID"),
            )
            continue
        if key in totals:
            totals[key] += measure
            parts[key] += "," + str(row["Measure"])
        else:
            totals[key] = measure
            parts[key] = str(row["Measure"])

    return [
        {
            "Patient ID": patient_id,
            "Date of neuropsychological testing": tested_on,
            "Variable": variable,
            "Measure": parts[(patient_id, tested_on)],
            "MeasureNumber": total + offset,
            "VariableConcept": variable_concept,
            "MeasureConcept": None,
        }
        for (patient_id, tested_on), total in totals.items()
    ]


# How this cohort's numeric diagnosis codes map onto diagnosis concepts. Codes 5 to 7 are not
# specific on their own - the etiology recorded alongside them decides which dementia it is.
_DIAGNOSIS_CONCEPTS = {
    "10": "2000000254",  # MCI
    "1": "2000000256",  # SCI
    "81": "2000000470",  # Depression
    "8": "2000000470",  # Depression
    "2": "2000000700",  # Other
    "3": "2000000700",  # Other
}

_ETIOLOGY_CONCEPTS = {
    "1": "2000000255",  # AD
    "2": "2000000701",  # Mixed dementia
    "3": "2000000685",  # VAD
    "5": "2000000665",  # FTD
    "8": "2000000699",  # Other Dementia
}

_ETIOLOGY_DEPENDENT_DIAGNOSES = ("5", "6", "7")


def _combine_diagnosis_and_etiology(state: AdHocState) -> List[Row]:
    """Resolve each held-back diagnosis against its etiology into a single diagnosis row."""
    results = []

    for patient_id, row in state.diagnosis.items():
        measure = str(row["Measure"])
        concept = _DIAGNOSIS_CONCEPTS.get(measure)

        if concept is None and measure in _ETIOLOGY_DEPENDENT_DIAGNOSES:
            etiology_row = state.etiology.get(patient_id)
            if etiology_row is not None:
                concept = _ETIOLOGY_CONCEPTS.get(str(etiology_row["Measure"]))

        results.append(
            {
                "Patient ID": patient_id,
                "Number of Visit": row.get("Number of Visit"),
                "Date of Diagnosis": row.get("Date of Diagnosis"),
                "Variable": row.get("Variable"),
                "Measure": row.get("Measure"),
                "VariableConcept": "2000000551",
                "MeasureConcept": concept,
                "MeasureNumber": None,
                "MeasureString": None,
            }
        )

    state.diagnosis = {}
    state.etiology = {}
    return results


# --- Person migration -----------------------------------------------------------------------

def filter_person(cohort: pd.DataFrame) -> pd.DataFrame:
    """Drop duplicate people and anyone with no recorded sex."""
    cohort = cohort.drop_duplicates()
    cohort = cohort[pd.notnull(cohort["Sex"])]
    return cohort.reset_index(drop=True)


def set_person_gender_concept_id(value: pd.Series) -> pd.Series:
    """Map this cohort's 0/1 sex flag onto OMOP gender concepts."""
    return value.map({"1": 8507, "0": 8532})


def set_person_year_of_birth(value: pd.Series) -> pd.Series:
    return pd.to_datetime(value, errors="coerce", format="mixed").dt.year


def set_person_month_of_birth(value: pd.Series) -> pd.Series:
    return pd.to_datetime(value, errors="coerce", format="mixed").dt.month


def set_person_day_of_birth(value: pd.Series) -> pd.Series:
    return pd.to_datetime(value, errors="coerce", format="mixed").dt.day


def set_person_person_id(value: pd.Series) -> Tuple[pd.Series, Dict[Any, int]]:
    """Assign each patient a surrogate person id, and return the mapping alongside it.

    Observations are linked to people by this mapping, so it is handed back to the caller rather
    than kept here.
    """
    person_ids = {patient_id: position for position, patient_id in value.to_dict().items()}
    return value.map(person_ids), person_ids
