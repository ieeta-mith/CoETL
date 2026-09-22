"""Per-invocation state for the cohort harmonization and migration rules.

The rules in this package read a cohort row by row and build up knowledge as they go: a patient's
years of education arrive in one row and are needed to compute a z-score from another, a weight
and a body length combine into a BMI measurement, comorbidity rows roll up into an ontology
rule. Rows derived this way are collected and emitted once the file has been read.

That accumulated knowledge belongs to one call. An Airflow worker reuses its process across task
runs, so anything held at module level outlives the run that produced it - the next cohort would
inherit the previous one's genders, ages and education years, and those feed the z-score
formulas directly. A component therefore creates the state it needs, passes it down, and drops it
when it returns.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List

Row = Dict[str, Any]


@dataclass
class CohortState:
    """What the standard harmonization rules learn while reading a cohort.

    The first group is per-patient facts, keyed by patient identifier. The second is rows the
    rules have derived and will append once every file in the call has been read.
    """

    date_of_diagnosis: Dict[str, Any] = field(default_factory=dict)
    years_of_education: Dict[str, int] = field(default_factory=dict)
    birthday_date: Dict[str, Any] = field(default_factory=dict)
    gender: Dict[str, Any] = field(default_factory=dict)
    age: Dict[str, int] = field(default_factory=dict)
    body_length: Dict[str, float] = field(default_factory=dict)
    weight: Dict[str, float] = field(default_factory=dict)

    age_measurement: List[Row] = field(default_factory=list)
    body_mass: List[Row] = field(default_factory=list)
    comorbidities: Dict[str, List[Row]] = field(default_factory=dict)
    comorbidity_yes: List[Row] = field(default_factory=list)
    apo_e: List[Row] = field(default_factory=list)
    priority_domains: Dict[str, List[Row]] = field(default_factory=dict)


@dataclass
class AdHocState:
    """Rows the cohort-specific harmonizer sets aside to combine once the file has been read.

    Word-list rounds are summed across the rows that carry them, and a diagnosis is only
    interpretable next to its etiology, so both are held until every row has been seen.
    """

    cerad_wl_rounds: List[Row] = field(default_factory=list)
    cerad_wl_recognition: List[Row] = field(default_factory=list)
    diagnosis: Dict[Any, Row] = field(default_factory=dict)
    etiology: Dict[Any, Row] = field(default_factory=dict)


@dataclass
class MigrationState:
    """Identifier bookkeeping shared by the person and observation passes of one migration.

    Observations reference people by the surrogate ``person_id`` assigned during the person pass,
    so the person pass has to run first and hand its mapping on.
    """

    person_ids: Dict[Any, int] = field(default_factory=dict)
    next_observation_id: int = 0
    observation_ids: List[int] = field(default_factory=list)
