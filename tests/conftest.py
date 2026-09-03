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
def xml_file(tmp_path: Path, sample_rows) -> Path:
    """``sample_rows`` written to a real XML file."""
    rows = "".join(
        "<row>" + "".join(f"<{k}>{'' if v is None else v}</{k}>" for k, v in row.items()) + "</row>"
        for row in sample_rows
    )
    path = tmp_path / "sample.xml"
    path.write_text(f"<?xml version='1.0' encoding='utf-8'?><rows>{rows}</rows>", encoding="utf-8")
    return path
