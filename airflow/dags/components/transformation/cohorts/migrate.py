"""Write a harmonized cohort into OMOP person and observation tables.

Harmonization resolves what a cohort's values mean; this decides where they go. Each column of
the source is matched to an OMOP field through the mapping table's ``targetConceptName``, and the
two tables are built column by column: anything the mapping names is copied across, and anything
that has to be derived - a surrogate ``person_id``, a birth date split into year, month and day,
the visit an observation belongs to - goes through a rule in ``ad_hoc``.

People are migrated first, because every observation references the ``person_id`` assigned there.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple, Union

import pandas as pd
from airflow.sdk import task
from dateutil.relativedelta import relativedelta

import components.utils.cohorts.ad_hoc as ad_hoc
from components.utils.cohorts.dates import parse_date
from components.utils.cohorts.sah_constants import PATIENT_ID_LABEL
from components.utils.cohorts.state import MigrationState
from components.utils.pandas_io import to_records

logger = logging.getLogger(__name__)

COLUMNS_PERSON = [
    "person_id",
    "gender_concept_id",
    "year_of_birth",
    "month_of_birth",
    "day_of_birth",
    "birth_datetime",
    "death_datetime",
    "race_concept_id",
    "ethnicity_concept_id",
    "location_id",
    "provider_id",
    "care_site_id",
    "person_source_value",
    "gender_source_value",
    "gender_source_concept_id",
    "race_source_value",
    "race_source_concept_id",
    "ethnicity_source_value",
    "ethnicity_source_concept_id",
]

COLUMNS_OBSERVATION = [
    "observation_id",
    "person_id",
    "observation_concept_id",
    "observation_date",
    "observation_datetime",
    "observation_type_concept_id",
    "value_as_number",
    "value_as_string",
    "value_as_concept_id",
    "unit_concept_id",
    "provider_id",
    "visit_occurrence_id",
    "visit_detail_id",
    "observation_source_value",
    "observation_source_concept_id",
    "unit_source_value",
    "qualifier_source_value",
]

# Columns harmonization adds, which observations are populated from rather than from the mapping.
HARMONIZED_COLUMNS = [
    "Variable",
    "Measure",
    "VariableConcept",
    "MeasureConcept",
    "MeasureString",
    "MeasureNumber",
    "VisitConcept",
]

OBSERVATION_SOURCES = {
    "observation_source_value": "Variable",
    "qualifier_source_value": "Measure",
    "observation_concept_id": "VariableConcept",
    "value_as_concept_id": "MeasureConcept",
    "value_as_string": "MeasureString",
    "value_as_number": "MeasureNumber",
    "observation_type_concept_id": "VisitConcept",
}

MAPPING_COLUMNS = ("sourceCode", "sourceName", "targetConceptName", "targetDomainId")


@task
def migrate(
    person_data: Union[List[Dict[str, Any]], Dict[str, Any]],
    observation_data: Optional[List[Dict[str, Any]]] = None,
    mappings: Optional[Dict[str, Any]] = None,
    adhoc_migration: bool = False,
) -> Dict[str, List[Dict[str, Any]]]:
    """Build the OMOP person and observation tables for a cohort."""
    if not mappings or "data" not in mappings:
        raise ValueError("No valid mappings received for migration.")

    mappings_frame = pd.DataFrame.from_dict(mappings["data"])
    missing = [column for column in MAPPING_COLUMNS if column not in mappings_frame.columns]
    if missing:
        raise ValueError(f"Mapping table is missing required columns: {missing}")

    state = MigrationState()

    person_frame, person_file = select_person_file(person_data)
    person = migrate_person(person_frame, person_file, mappings_frame, state, adhoc_migration)
    logger.info("Migrated %d people from %s", len(person), person_file)

    observations = []
    for file in observation_data or []:
        observations.append(
            migrate_observation(
                pd.DataFrame(file["data"]),
                file["filename"],
                mappings_frame,
                state,
                adhoc_migration,
            )
        )

    observation = (
        pd.concat(observations, ignore_index=True)
        if observations
        else pd.DataFrame(columns=COLUMNS_OBSERVATION)
    )
    logger.info("Migrated %d observations from %d file(s)", len(observation), len(observations))

    return {"person": to_records(person), "observation": to_records(observation)}


def select_person_file(
    person_data: Union[List[Dict[str, Any]], Dict[str, Any]],
) -> Tuple[pd.DataFrame, str]:
    """Pick the file holding the people, which in a list of files is the one naming patients."""
    if isinstance(person_data, dict) and "data" in person_data:
        return pd.DataFrame(person_data["data"]), person_data.get("filename", "unknown")

    if isinstance(person_data, list):
        for file in person_data:
            if "data" in file and "patient" in file.get("filename", "").lower():
                return pd.DataFrame(file["data"]), file["filename"]

    raise ValueError("No person data received for migration: no file names patients.")


def migrate_person(
    frame: pd.DataFrame,
    filename: str,
    mappings: pd.DataFrame,
    state: MigrationState,
    adhoc_migration: bool = False,
) -> pd.DataFrame:
    """Build the person table from a cohort's patient file."""
    columns, columns_mapping = get_columns_mapping(filename, "person", mappings)
    frame = frame.reindex(columns=columns)

    if adhoc_migration:
        frame = cohort_filter(frame, "person", state)

    return populate(frame, "person", columns_mapping, state)


def migrate_observation(
    frame: pd.DataFrame,
    filename: str,
    mappings: pd.DataFrame,
    state: MigrationState,
    adhoc_migration: bool = False,
) -> pd.DataFrame:
    """Build the observation table from a harmonized file, numbering rows as it goes."""
    columns, columns_mapping = get_columns_mapping(filename, "observation", mappings)
    columns = columns + HARMONIZED_COLUMNS
    columns_mapping.update(OBSERVATION_SOURCES)

    frame = calculate_visit_concepts(frame, columns_mapping)
    frame = frame.reindex(columns=columns)

    if adhoc_migration:
        frame = cohort_filter(frame, "observation", state)

    state.observation_ids = list(
        range(state.next_observation_id, state.next_observation_id + len(frame))
    )
    state.next_observation_id += len(frame)

    return populate(frame, "observation", columns_mapping, state)


def calculate_visit_concepts(
    frame: pd.DataFrame,
    columns_mapping: Dict[str, str],
    base_visit_code: str = "2100000000",
    visit_prefix: str = "21000000",
    max_visits: int = 40,
) -> pd.DataFrame:
    """Label each observation with the follow-up visit it belongs to.

    A visit is counted in six-month steps from the patient's earliest observation, so the first
    visit is ``00`` and one a year later is ``02``. An observation with no usable date keeps the
    base code; one further out than ``max_visits`` steps is dropped, since a follow-up that far
    from the rest is a recording error rather than a visit.
    """
    for field in ("person_id", "observation_date"):
        if field not in columns_mapping:
            raise ValueError(f"Mapping table does not say which column holds {field}")

    patient_column = columns_mapping["person_id"].strip()
    date_column = columns_mapping["observation_date"].strip()

    frame = frame.copy()
    frame["VisitConcept"] = base_visit_code

    earliest: Dict[Any, Any] = {}
    for _, row in frame.iterrows():
        observed_on = parse_date(row[date_column])
        if observed_on is None:
            continue
        patient_id = row[patient_column]
        if patient_id not in earliest or observed_on < earliest[patient_id]:
            earliest[patient_id] = observed_on

    kept = []
    for _, row in frame.iterrows():
        observed_on = parse_date(row[date_column])
        if observed_on is None:
            kept.append(row)
            continue

        elapsed = relativedelta(observed_on, earliest[row[patient_column]])
        visit = round((elapsed.years * 12 + elapsed.months) / 6)

        if 0 <= visit <= max_visits:
            row["VisitConcept"] = f"{visit_prefix}{str(visit).zfill(2)}"
            kept.append(row)
        else:
            logger.warning(
                "OUT_OF_RANGE | Patient ID: %s | Variable: Visit Concept | "
                "Message: follow-up further from the first visit than %d visits",
                row[patient_column],
                max_visits,
            )

    return pd.DataFrame(kept, columns=frame.columns)


def get_columns_mapping(
    filename: str,
    domain: str,
    mappings: pd.DataFrame,
    source_name_as_key: bool = False,
) -> Tuple[List[str], Dict[str, str]]:
    """Read which source columns feed which OMOP fields, for one file and one domain."""
    # Both are matched literally: a file name carries dots, and neither is a pattern.
    names_file = mappings["sourceCode"].str.contains(filename, regex=False, na=False)
    in_domain = mappings["targetDomainId"].str.contains(domain, case=False, regex=False, na=False)
    selected = mappings[names_file & in_domain][["sourceName", "targetConceptName"]]

    if source_name_as_key:
        columns_mapping = dict(zip(selected["sourceName"], selected["targetConceptName"]))
    else:
        columns_mapping = dict(zip(selected["targetConceptName"], selected["sourceName"]))

    columns = selected["sourceName"].drop_duplicates().tolist()
    return columns, columns_mapping


def cohort_filter(
    frame: pd.DataFrame,
    domain: str,
    state: MigrationState,
    patient_id_label: str = PATIENT_ID_LABEL,
) -> pd.DataFrame:
    """Apply the cohort's own filter for this domain, then the filters every cohort needs."""
    rule = getattr(ad_hoc, f"filter_{domain}", None)
    filtered = rule(frame.copy()) if rule is not None else frame.copy()

    if domain == "observation":
        if "VariableConcept" in filtered.columns:
            filtered = filtered[pd.notnull(filtered["VariableConcept"])]
        if patient_id_label in filtered.columns:
            # An observation about someone who is not in the person table cannot be written.
            filtered = filtered[pd.notnull(filtered[patient_id_label].map(state.person_ids))]
        filtered = filtered.reset_index(drop=True)

    return filtered


def populate(
    cohort: pd.DataFrame,
    domain: str,
    columns_mapping: Dict[str, str],
    state: MigrationState,
) -> pd.DataFrame:
    """Build one OMOP table, filling each field from the source column mapped to it."""
    columns = COLUMNS_PERSON if domain == "person" else COLUMNS_OBSERVATION
    table = pd.DataFrame(index=cohort.index, columns=columns, dtype=object)

    for column in columns:
        values = _field_values(cohort, domain, column, columns_mapping.get(column), state)
        if values is not None:
            table[column] = values

    return table


def _field_values(
    cohort: pd.DataFrame,
    domain: str,
    column: str,
    source_field: Optional[str],
    state: MigrationState,
) -> Any:
    """The values for one OMOP field, or ``None`` when nothing in the source feeds it."""
    if domain == "observation" and column == "observation_id":
        # Assigned here rather than read from the source: the cohort has no such identifier.
        return state.observation_ids

    source = cohort[source_field] if source_field is not None and source_field in cohort else None

    if domain == "person" and column == "person_id":
        if source is None:
            return None
        values, state.person_ids = ad_hoc.set_person_person_id(source)
        return values

    if domain == "observation" and column == "person_id":
        return None if source is None else source.map(state.person_ids)

    rule = getattr(ad_hoc, f"set_{domain}_{column}", None)
    if rule is not None:
        return None if source is None else rule(source)

    return source
