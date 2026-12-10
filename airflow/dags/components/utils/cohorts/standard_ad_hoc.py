"""Harmonization rules that apply to every cohort, and the component that runs them.

``create_new_measures`` takes harmonized files and appends the measurements that are implied by
what they contain rather than written down in them: a patient's age from a birth date and a
diagnosis date, a BMI and an obesity flag from a weight and a body length, an ApoE genotype split
into its two alleles and a carrier flag, comorbidity roll-ups, normative z-scores, and one
representative value per cognitive domain.

It runs in two passes over the files in one call. The first reads per-patient facts, because a
demographic needed to score a test often lives in a different file from the test itself. The
second derives the new measurements and appends them. Both passes share one ``CohortState``,
created here and discarded when the component returns.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Union

import pandas as pd
from airflow.sdk import task

import components.utils.cohorts.ad_hoc as ad_hoc
import components.utils.cohorts.cutoff_calculator as cutoff_calculator
import components.utils.cohorts.sah_constants as sahc
import components.utils.cohorts.zscore_calculator as zscore_calculator
from components.utils.cohorts.dates import difference
from components.utils.cohorts.state import CohortState
from components.utils.pandas_io import to_records

logger = logging.getLogger(__name__)

Row = Dict[str, Any]

# Measures outside these ranges are recording errors rather than findings, so the row is dropped
# instead of being carried into the derived measurements.
VALID_MEASURE_RANGES = {
    "2000000173": {"min": 0, "max": 144},
    "2000000170": {"min": 0, "max": 4},
    "2000000171": {"min": 0, "max": 4},
    "2000000168": {"min": 0, "max": 8},
    "2000000121": {"min": 0, "max": 52},
}

# Dates recorded as a measure, which are stored as an interval from the diagnosis date instead.
DATE_DIFFERENCE_CONCEPTS = ("2000000480", "2000000479", "2000000482", "2000000477")

# Read during the loading pass and not carried through as measurements of their own.
CONSUMED_CONCEPTS = ("2000000488", "2000000540")


@task
def create_new_measures(data: List[Dict[str, Any]], adhoc_harmonization: bool = False) -> List[Dict[str, Any]]:
    """Return each harmonized file with the measurements its rows imply worked out and added."""
    state = CohortState()

    cleaned: List[Dict[str, Any]] = []
    for file in data:
        rows = file["data"]
        process_loading_stage(rows, state)
        cleaned.append({"data": clean_empty_measure(rows), "filename": file["filename"]})

    result = []
    for file in cleaned:
        rows = process_calculation_and_appending_stage(file["data"], state, adhoc_harmonization)
        result.append({"data": to_records(pd.DataFrame(rows)), "filename": file["filename"]})

    logger.info(
        "Derived measurements for %d file(s); %d patient(s) had demographics on record",
        len(cleaned),
        len(set(state.gender) | set(state.age) | set(state.years_of_education)),
    )
    return result


def clean_empty_measure(rows: List[Row]) -> List[Row]:
    """Drop rows that carry no measurement at all, and this cohort's ``n.a.`` placeholder."""
    frame = pd.DataFrame(rows)
    if frame.empty:
        return []

    measure_columns = [
        column
        for column in ("MeasureConcept", "MeasureNumber", "MeasureString")
        if column in frame.columns
    ]
    if "MeasureString" in frame.columns:
        frame = frame[frame["MeasureString"] != "n.a."]
    if measure_columns:
        frame = frame.dropna(how="all", subset=measure_columns)
    return to_records(frame)


# --- Loading pass ---------------------------------------------------------------------------

def process_loading_stage(rows: List[Row], state: CohortState) -> None:
    """Read the per-patient facts and held-back rows that the second pass needs."""
    for row in rows:
        variable_concept = str(row["VariableConcept"])
        patient_id = str(row[sahc.PATIENT_ID_LABEL])

        if "2000000540" in variable_concept:
            _load_date_of_diagnosis(row, patient_id, state)
        if "2000000554" in variable_concept:
            _load_years_of_education(row, patient_id, state)
        if "2000000488" in variable_concept:
            _load_age(row, patient_id, state)
        if "2000000609" in variable_concept:
            _load_gender(row, patient_id, state)
        if "2000000388" in variable_concept:
            _load_body_length(row, patient_id, state)
        if "2000000462" in variable_concept:
            _load_weight(row, patient_id, state)
        if "2000000013" in variable_concept:
            _load_apo_e(row, patient_id, state)

        for domain in sahc.PRIORITY_DOMAINS_IDS.values():
            for concept in domain["source"]:
                if concept in variable_concept:
                    state.priority_domains.setdefault(variable_concept, []).append(row)

        for comorbidity, definition in sahc.AAL_COMORBIDITIES.items():
            for concept in definition["concepts"]:
                if concept in variable_concept:
                    _add_comorbidity_group(row, patient_id, definition["name"], comorbidity, state)


def _has_value(value: Any) -> bool:
    """Whether a cell holds something, as opposed to being blank, null or NaN."""
    if value is None or value == "":
        return False
    return not (isinstance(value, float) and pd.isna(value))


def _is_integral(value: Any) -> bool:
    """Whether a measure is written as a whole number."""
    return str(value).isdigit()


def _load_date_of_diagnosis(row: Row, patient_id: str, state: CohortState) -> None:
    if _has_value(row.get("Measure")):
        state.date_of_diagnosis[patient_id] = row["Measure"]
    if patient_id in state.birthday_date:
        _calculate_age(row, patient_id, state)


def _load_years_of_education(row: Row, patient_id: str, state: CohortState) -> None:
    if not _has_value(row.get("Measure")):
        return
    try:
        state.years_of_education[patient_id] = int(float(row["Measure"]))
    except (TypeError, ValueError):
        logger.warning(
            "WRONG_TYPE | Patient ID: %s | Variable: %s | Message: years of education is not a number",
            patient_id,
            row.get("Variable"),
        )


def _load_gender(row: Row, patient_id: str, state: CohortState) -> None:
    if _has_value(row.get("MeasureConcept")):
        state.gender[patient_id] = row["MeasureConcept"]


def _load_body_length(row: Row, patient_id: str, state: CohortState) -> None:
    if _has_value(row.get("Measure")):
        state.body_length[patient_id] = row["MeasureNumber"]
    if patient_id in state.weight:
        _calculate_body_mass_index(row, patient_id, state)


def _load_weight(row: Row, patient_id: str, state: CohortState) -> None:
    if _has_value(row.get("Measure")):
        state.weight[patient_id] = row["MeasureNumber"]
    if patient_id in state.body_length:
        _calculate_body_mass_index(row, patient_id, state)


def _load_age(row: Row, patient_id: str, state: CohortState) -> None:
    """An age recorded directly is taken as-is; anything else is read as a birth date."""
    if _is_integral(row.get("Measure")):
        state.age_measurement.append(row)
        state.age[patient_id] = int(row["Measure"])
        return

    if _has_value(row.get("Measure")):
        state.birthday_date[patient_id] = row["Measure"]
    if patient_id in state.date_of_diagnosis:
        _calculate_age(row, patient_id, state)


def _load_apo_e(row: Row, patient_id: str, state: CohortState) -> None:
    """Split an ApoE genotype into its two alleles and a carrier flag."""
    genotype = row.get("MeasureString")
    if not _has_value(genotype):
        logger.warning(
            "MISSING_VALUE | Patient ID: %s | Variable: %s | Message: no genotype recorded to split",
            patient_id,
            row.get("Variable"),
        )
        return

    alleles = str(genotype).split("/")
    if len(alleles) != 2:
        logger.warning(
            "WRONG_VALUE | Patient ID: %s | Variable: %s | Message: genotype is not two alleles separated by /",
            patient_id,
            row.get("Variable"),
        )
        return

    carrier = sahc.YES if "4" in alleles else sahc.NO
    for concept, measure_string, measure_concept in (
        ("2000000320", alleles[0], None),  # ApoE Allele 1
        ("2000000321", alleles[1], None),  # ApoE Allele 2
        ("2000000014", None, carrier),  # ApoE4 Carrier
    ):
        state.apo_e.append(
            _with_row_defaults(
                row,
                {
                    sahc.PATIENT_ID_LABEL: patient_id,
                    "Variable": row.get("Variable"),
                    "Measure": row.get("Measure"),
                    "VariableConcept": concept,
                    "MeasureConcept": measure_concept,
                    "MeasureNumber": None,
                    "MeasureString": measure_string,
                },
            )
        )


def _calculate_age(row: Row, patient_id: str, state: CohortState) -> None:
    """Derive an age from the diagnosis date and the birth date, once both are known."""
    if patient_id not in state.date_of_diagnosis:
        _log_missing(patient_id, "Date of Diagnosis", "age not calculated, date of diagnosis missing")
        return
    if patient_id not in state.birthday_date:
        _log_missing(patient_id, "Birthday Date", "age not calculated, birth date missing")
        return

    delta = difference(state.date_of_diagnosis[patient_id], state.birthday_date[patient_id])
    if delta is None:
        _log_missing(patient_id, "Calculated age", "age not calculated, a date could not be parsed")
        return

    patient_age = int(delta.days / 365)
    state.age[patient_id] = patient_age
    state.age_measurement.append(
        _with_row_defaults(
            row,
            {
                sahc.PATIENT_ID_LABEL: patient_id,
                "Age": patient_age,
                "Variable": "Calculated age",
                "Measure": "",
                "MeasureNumber": patient_age,
                "VariableConcept": "2000000488",
                "MeasureConcept": None,
            },
        )
    )


def _calculate_body_mass_index(row: Row, patient_id: str, state: CohortState) -> None:
    """Derive a BMI and an obesity flag, once both a weight and a body length are known."""
    weight = state.weight.get(patient_id)
    body_length = state.body_length.get(patient_id)

    try:
        bmi = weight / ((body_length / 100) ** 2)
    except (TypeError, ZeroDivisionError):
        missing = "Weight" if not weight else "Length"
        _log_missing(patient_id, missing, "body mass index not calculated")
        return

    state.body_mass.append(
        _with_row_defaults(
            row,
            {
                sahc.PATIENT_ID_LABEL: patient_id,
                "Body Mass Index": bmi,
                "Variable": "Calculated bmi",
                "Measure": "",
                "MeasureNumber": bmi,
                "VariableConcept": "2000000339",
                "MeasureConcept": None,
            },
        )
    )
    state.body_mass.append(
        _with_row_defaults(
            row,
            {
                sahc.PATIENT_ID_LABEL: patient_id,
                "Variable": "Calculated obesity",
                "Measure": "",
                "MeasureNumber": None,
                "VariableConcept": "2000000396",
                "MeasureConcept": sahc.YES if bmi > 30 else sahc.NO,
            },
        )
    )


def _add_comorbidity_group(
    row: Row,
    patient_id: str,
    variable: str,
    concept_id: str,
    state: CohortState,
) -> None:
    """Record that a patient has a comorbidity group, and that they have a comorbidity at all."""
    if row.get("MeasureConcept") != sahc.YES:
        return

    group = state.comorbidities.setdefault(variable, [])
    if any(existing[sahc.PATIENT_ID_LABEL] == patient_id for existing in group):
        return

    group.append(
        _with_row_defaults(
            row,
            {
                sahc.PATIENT_ID_LABEL: patient_id,
                "Variable": "Ontology rule " + variable,
                "Measure": "",
                "MeasureNumber": None,
                "VariableConcept": concept_id,
                "MeasureConcept": sahc.YES,
            },
        )
    )

    if not any(existing[sahc.PATIENT_ID_LABEL] == patient_id for existing in state.comorbidity_yes):
        state.comorbidity_yes.append(
            _with_row_defaults(
                row,
                {
                    sahc.PATIENT_ID_LABEL: patient_id,
                    "Variable": "Ontology rule (Comorbidity - Yes)",
                    "Measure": "",
                    "MeasureNumber": None,
                    "VariableConcept": "2000000525",
                    "MeasureConcept": sahc.YES,
                },
            )
        )


def _with_row_defaults(row: Row, new_data: Row) -> Row:
    """Fill ``new_data`` out with the columns of ``row`` it does not set itself."""
    merged = dict(new_data)
    for key, value in row.items():
        merged.setdefault(key, value)
    return merged


def _log_missing(patient_id: str, variable: str, message: str) -> None:
    logger.warning("MISSING_VALUE | Patient ID: %s | Variable: %s | Message: %s", patient_id, variable, message)


# --- Calculation pass -----------------------------------------------------------------------

def process_calculation_and_appending_stage(
    rows: List[Row],
    state: CohortState,
    adhoc_harmonization: bool = False,
) -> List[Row]:
    """Return the file's rows as they should be stored, plus every measurement they imply.

    A row can come back changed - a date measure is stored as an interval from the diagnosis
    date - or not at all, when it was only ever read to derive something else.
    """
    derived: List[Row] = []

    for row in rows:
        variable_concept = str(row["VariableConcept"])
        patient_id = str(row[sahc.PATIENT_ID_LABEL])

        if not _validate_measure_content(row, patient_id, variable_concept):
            continue

        processed = _process_row(row, patient_id, variable_concept, state)
        if isinstance(processed, list):
            derived += processed
        else:
            derived.append(processed)

        zscore = zscore_calculator.calculate(row, sahc.PATIENT_ID_LABEL, variable_concept, state)
        if zscore is not None:
            derived.append(zscore)

        if adhoc_harmonization:
            derived += cutoff_calculator.calculate(row, variable_concept, ad_hoc.CUT_OFFS)

    derived += _add_new_measurements(state)
    return derived


def _validate_measure_content(row: Row, patient_id: str, variable_concept: str) -> bool:
    """Whether the measure is usable. Everything is valid until a rule says otherwise."""
    for variable, limits in VALID_MEASURE_RANGES.items():
        if variable in variable_concept:
            return _is_in_numeric_range(
                variable_concept, patient_id, row["Measure"], limits["min"], limits["max"]
            )
    return True


def _is_in_numeric_range(
    variable_concept: str,
    patient_id: str,
    measure: Any,
    minimum: float,
    maximum: float,
) -> bool:
    if not _is_integral(measure):
        logger.warning(
            "WRONG_TYPE | Patient ID: %s | Variable: %s | Message: measure is not a whole number",
            patient_id,
            variable_concept,
        )
        return False

    if minimum <= float(measure) <= maximum:
        return True

    logger.warning(
        "OUT_OF_RANGE | Patient ID: %s | Variable: %s | Message: outside the defined range %s-%s",
        patient_id,
        variable_concept,
        minimum,
        maximum,
    )
    return False


def _process_row(row: Row, patient_id: str, variable_concept: str, state: CohortState) -> Union[Row, List[Row]]:
    for concept in DATE_DIFFERENCE_CONCEPTS:
        if concept in variable_concept:
            return _as_interval_from_diagnosis(row, patient_id, state)

    for concept in CONSUMED_CONCEPTS:
        if concept in variable_concept:
            return []
    return row


def _as_interval_from_diagnosis(row: Row, patient_id: str, state: CohortState) -> Union[Row, List[Row]]:
    """Replace a date measure with how many years it sits from the patient's diagnosis."""
    if patient_id not in state.date_of_diagnosis:
        _log_missing(patient_id, "Date Of Diagnosis", "no date to measure the interval against")
        return []

    delta = difference(state.date_of_diagnosis[patient_id], row.get("Measure"))
    if delta is None:
        _log_missing(patient_id, row.get("Variable"), "a date could not be parsed")
        return []

    years = round(delta.days / 365, 5)
    if -15 < years < 15:
        row["MeasureNumber"] = years
        row["MeasureString"] = None
        return row

    logger.warning(
        "INVALID_DATE | Patient ID: %s | Variable: %s | Message: more than 15 years from the diagnosis date",
        patient_id,
        row.get("Variable"),
    )
    return []


# --- Final pass, once per file --------------------------------------------------------------

def _add_new_measurements(state: CohortState) -> List[Row]:
    """Emit everything collected during loading, clearing it as it goes."""
    new_measurements: List[Row] = []
    new_measurements += _drain(state.age_measurement)
    new_measurements += _drain(state.body_mass)
    for comorbidity in state.comorbidities.values():
        new_measurements += _drain(comorbidity)
    new_measurements += _drain(state.comorbidity_yes)
    new_measurements += _drain(state.apo_e)
    new_measurements += _add_priority_domains(state)
    return new_measurements


def _drain(measurements: List[Row]) -> List[Row]:
    """Take everything collected so far, leaving the list empty."""
    taken = list(measurements)
    measurements.clear()
    return taken


def _add_priority_domains(state: CohortState) -> List[Row]:
    """Emit one value, type and z-score row per cognitive domain, from its best available test."""
    results: List[Row] = []

    for domain in sahc.PRIORITY_DOMAINS_IDS.values():
        for concept_id in domain["source"]:
            rows = state.priority_domains.get(concept_id)
            if not rows:
                continue

            domain_results: List[Row] = []
            for row in rows:
                if concept_id not in str(row["VariableConcept"]):
                    continue

                value_row = dict(row)
                value_row["VariableConcept"] = domain["targetValue"]
                domain_results.append(value_row)

                if "targetType" in domain:
                    type_row = dict(row)
                    type_row["VariableConcept"] = domain["targetType"]
                    type_row["Measure"] = sahc.CONCEPT_NAMES[concept_id]
                    type_row["MeasureConcept"] = None
                    type_row["MeasureNumber"] = None
                    type_row["MeasureString"] = sahc.CONCEPT_NAMES[concept_id]
                    domain_results.append(type_row)

                zscore = zscore_calculator.calculate(
                    row, sahc.PATIENT_ID_LABEL, concept_id, state
                )
                if zscore is not None:
                    zscore["VariableConcept"] = domain["zscore"]
                    domain_results.append(zscore)

            if domain_results:
                # The domain is represented by the first source test that has data for it.
                results += domain_results
                break

    state.priority_domains = {}
    return results
