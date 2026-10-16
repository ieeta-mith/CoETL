"""Shared test fixtures and helpers.

Layout: tests mirror the package they cover. A component at
``airflow/dags/components/extraction/csv.py`` is tested by
``tests/components/extraction/test_csv.py``.

Components are Airflow ``@task``-decorated callables. Tests call the plain Python function behind
the decorator rather than running a task through Airflow, which keeps them fast and independent of
a scheduler or a database. Use the ``call_component`` helper below rather than reaching for
``.function`` directly, so tests keep working if the decorator's internals change.
"""

from __future__ import annotations

import csv as csv_module
import json
from pathlib import Path

import pytest

COMPONENTS_ROOT = Path(__file__).resolve().parents[1] / "airflow" / "dags" / "components"
DAGS_FOLDER = Path(__file__).resolve().parents[1] / "airflow" / "dags"


def call_component(component, /, *args, **kwargs):
    """Call an Airflow ``@task``-decorated component as an ordinary function.

    The decorator keeps the original callable on ``.function``; plain functions are called as-is,
    so the helper works whether or not a component is decorated.
    """
    target = getattr(component, "function", None)
    if target is None:
        target = getattr(component, "__wrapped__", None)
    if target is None:
        target = component
    if not callable(target):
        raise TypeError(f"{component!r} does not expose a callable to test")
    return target(*args, **kwargs)


@pytest.fixture
def components_root() -> Path:
    """Filesystem root of the component package."""
    return COMPONENTS_ROOT


@pytest.fixture
def dags_folder() -> Path:
    """Folder Airflow parses DAGs from."""
    return DAGS_FOLDER


@pytest.fixture
def sample_rows() -> list[dict[str, object]]:
    """A small tabular record set.

    Deliberately mixed: an integer column, a float column with a gap, a text column with
    surrounding whitespace, and a duplicate row. Transformation components are supposed to cope
    with all four, so tests get something with edges rather than a clean table.
    """
    return [
        {"id": 1, "name": "alice", "score": 10.5, "group": "a"},
        {"id": 2, "name": " bob ", "score": None, "group": "b"},
        {"id": 3, "name": "carol", "score": 7.25, "group": "a"},
        {"id": 3, "name": "carol", "score": 7.25, "group": "a"},
    ]


@pytest.fixture
def csv_file(tmp_path: Path, sample_rows) -> Path:
    """``sample_rows`` written to a real CSV file."""
    path = tmp_path / "sample.csv"
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv_module.DictWriter(handle, fieldnames=list(sample_rows[0]))
        writer.writeheader()
        writer.writerows(sample_rows)
    return path


@pytest.fixture
def json_file(tmp_path: Path, sample_rows) -> Path:
    """``sample_rows`` written to a real JSON file."""
    path = tmp_path / "sample.json"
    path.write_text(json.dumps(sample_rows), encoding="utf-8")
    return path


@pytest.fixture
def local_inputs(tmp_path: Path, monkeypatch):
    """Let components read the files a test writes into `tmp_path`, as they would from the data directory.

    Components only read from the directories they are configured with, so a test that writes a
    file and passes its path has to say that this is one of them.
    """
    from components.utils import resolve_file

    monkeypatch.setattr(resolve_file, "LOCAL_DIRS", [str(tmp_path)])


# --- Cohort fixtures ---------------------------------------------------------------------------
#
# Shaped the way the harmonization components expect: a wide export with a column per measurement,
# the same data in key-value form, and a mapping table that resolves both the variable names and
# the coded values. The concept ids are the real ones from `sah_constants`, because several rules
# key off them - an invented id would take a rule down a path it would never take in production.


@pytest.fixture
def cohort_wide_rows() -> list[dict[str, object]]:
    """A small wide-form cohort export: one row per patient visit."""
    return [
        {
            "Patient ID": "P1",
            "Date of neuropsychological testing": "2019-03-04",
            "Age": "72",
            "Sex": "1",
            "Trail Making Test A": "48",
        },
        {
            "Patient ID": "P2",
            "Date of neuropsychological testing": "2019-05-20",
            "Age": "65",
            "Sex": "0",
            "Trail Making Test A": "39",
        },
    ]


@pytest.fixture
def cohort_key_value_rows() -> list[dict[str, object]]:
    """A cohort in key-value form, as `to_key_value` leaves it and `harmonize` expects it."""
    return [
        {"Patient ID": "P1", "Date of neuropsychological testing": "2019-03-04", "Variable": "Age", "Measure": "72"},
        {"Patient ID": "P1", "Date of neuropsychological testing": "2019-03-04", "Variable": "Sex", "Measure": "1"},
        {"Patient ID": "P1", "Date of neuropsychological testing": "2019-03-04", "Variable": "Years of education", "Measure": "16"},
        {"Patient ID": "P1", "Date of neuropsychological testing": "2019-03-04", "Variable": "Trail Making Test A", "Measure": "48"},
        {"Patient ID": "P1", "Date of neuropsychological testing": "2019-03-04", "Variable": "Notes", "Measure": "seen in clinic"},
        {"Patient ID": "P2", "Date of neuropsychological testing": "2019-05-20", "Variable": "Age", "Measure": "65"},
        {"Patient ID": "P2", "Date of neuropsychological testing": "2019-05-20", "Variable": "Sex", "Measure": "0"},
    ]


@pytest.fixture
def cohort_mapping_rows() -> list[dict[str, object]]:
    """A mapping table covering both files below, in the four columns the components read.

    Rows whose ``sourceCode`` names a file map that file's variable names onto concepts. Rows
    whose ``sourceCode`` names a variable instead map that variable's coded values - which is how
    ``Sex = 1`` becomes a gender concept rather than the number one.
    """
    return [
        # Variable names in the key-value cohort file.
        {"sourceCode": "cohort.csv", "sourceName": "Age", "targetConceptId": "2000000488", "targetConceptName": "age", "targetDomainId": "Observation"},
        {"sourceCode": "cohort.csv", "sourceName": "Sex", "targetConceptId": "2000000609", "targetConceptName": "sex", "targetDomainId": "Observation"},
        {"sourceCode": "cohort.csv", "sourceName": "Years of education", "targetConceptId": "2000000554", "targetConceptName": "education", "targetDomainId": "Observation"},
        {"sourceCode": "cohort.csv", "sourceName": "Trail Making Test A", "targetConceptId": "2000000210", "targetConceptName": "tmta", "targetDomainId": "Observation"},
        # Deliberately not mapped: rows carrying it are dropped rather than passed through.
        {"sourceCode": "cohort.csv", "sourceName": "Notes", "targetConceptId": "0", "targetConceptName": "notes", "targetDomainId": "Observation"},
        # Coded values.
        {"sourceCode": "Sex", "sourceName": "1", "targetConceptId": "8507", "targetConceptName": "male", "targetDomainId": "Observation"},
        {"sourceCode": "Sex", "sourceName": "0", "targetConceptId": "8532", "targetConceptName": "female", "targetDomainId": "Observation"},
        # Where each column of the patient file goes in the person table.
        {"sourceCode": "patients.csv", "sourceName": "Patient ID", "targetConceptId": "", "targetConceptName": "person_id", "targetDomainId": "Person"},
        {"sourceCode": "patients.csv", "sourceName": "Patient ID", "targetConceptId": "", "targetConceptName": "person_source_value", "targetDomainId": "Person"},
        {"sourceCode": "patients.csv", "sourceName": "Sex", "targetConceptId": "", "targetConceptName": "gender_concept_id", "targetDomainId": "Person"},
        {"sourceCode": "patients.csv", "sourceName": "Birth date", "targetConceptId": "", "targetConceptName": "birth_datetime", "targetDomainId": "Person"},
        {"sourceCode": "patients.csv", "sourceName": "Birth date", "targetConceptId": "", "targetConceptName": "year_of_birth", "targetDomainId": "Person"},
        {"sourceCode": "patients.csv", "sourceName": "Birth date", "targetConceptId": "", "targetConceptName": "month_of_birth", "targetDomainId": "Person"},
        {"sourceCode": "patients.csv", "sourceName": "Birth date", "targetConceptId": "", "targetConceptName": "day_of_birth", "targetDomainId": "Person"},
        # And which columns of a harmonized file identify an observation.
        {"sourceCode": "observations.csv", "sourceName": "Patient ID", "targetConceptId": "", "targetConceptName": "person_id", "targetDomainId": "Observation"},
        {"sourceCode": "observations.csv", "sourceName": "Date", "targetConceptId": "", "targetConceptName": "observation_date", "targetDomainId": "Observation"},
    ]


@pytest.fixture
def cohort_person_rows() -> list[dict[str, object]]:
    """A patient file, as the person half of a migration reads it."""
    return [
        {"Patient ID": "P1", "Sex": "1", "Birth date": "1947-02-11"},
        {"Patient ID": "P2", "Sex": "0", "Birth date": "1954-08-30"},
    ]
