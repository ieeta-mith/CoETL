"""The DAG folder must parse with no import errors.

Airflow reports a DAG whose module raises on import as a parse error and refuses to load it. That
failure is invisible outside the Airflow UI and the scheduler logs, so it is checked here instead.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from conftest import DAGS_FOLDER

# `airflow.models.dagbag` still resolves but warns that it is going away; this is where DagBag
# actually lives. It parses files in-process and needs no metadata database.
DagBag = pytest.importorskip(
    "airflow.dag_processing.dagbag", reason="Airflow is not installed in this environment"
).DagBag


def build_dagbag(folder: Path | str) -> object:
    """Parse a folder of DAG files.

    ``safe_mode=False`` parses every file rather than only those mentioning Airflow by name, so a
    DAG that builds its module through a helper is not skipped silently. Example DAGs are not a
    concern: Airflow 3 loads those through bundles, not through an explicitly named folder.
    """
    return DagBag(dag_folder=str(folder), safe_mode=False)


@pytest.fixture(scope="module")
def dagbag():
    """Parse the DAG folder once for the whole module."""
    return build_dagbag(DAGS_FOLDER)


def test_dags_folder_exists():
    """Guards the tests below: an absent folder would parse cleanly and prove nothing."""
    assert DAGS_FOLDER.is_dir(), f"DAG folder missing at {DAGS_FOLDER}"


def test_dagbag_has_no_import_errors(dagbag):
    """Every file in the DAG folder imports cleanly."""
    assert dagbag.import_errors == {}, "DAG files failed to import: " + "; ".join(
        f"{path}: {error.splitlines()[-1] if error else 'unknown error'}"
        for path, error in dagbag.import_errors.items()
    )


def test_dag_ids_are_unique(dagbag):
    """Two DAGs sharing an id means one silently replaces the other."""
    assert sorted(dagbag.dag_ids) == sorted(set(dagbag.dag_ids))


def test_a_valid_dag_is_collected(tmp_path):
    """A well-formed DAG is found and given the id it declares.

    Together with the test below, this is what stops the checks above from passing because the
    parser silently did nothing.
    """
    (tmp_path / "valid_dag.py").write_text(
        "from airflow.sdk import DAG\n"
        "with DAG(dag_id='harness_probe', schedule=None):\n"
        "    pass\n",
        encoding="utf-8",
    )
    bag = build_dagbag(tmp_path)
    assert bag.import_errors == {}
    assert "harness_probe" in bag.dag_ids


def test_a_broken_dag_is_reported(tmp_path):
    """A DAG that raises on import is reported as an import error rather than ignored."""
    (tmp_path / "broken_dag.py").write_text(
        "import a_package_that_is_not_installed\n", encoding="utf-8"
    )
    bag = build_dagbag(tmp_path)
    assert len(bag.import_errors) == 1
    assert "a_package_that_is_not_installed" in next(iter(bag.import_errors.values()))
