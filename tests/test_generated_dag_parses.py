"""Generated DAG source is parsed by Airflow itself.

The compiler's own suite asserts what it emits. This one closes the loop: Airflow parses the
generated file, registers a DAG under the expected id and builds the tasks the workflow declared.
Nothing else in the project checks that the emitted source is not merely valid Python but a DAG
Airflow will actually run.

Components are stubbed here rather than imported. The point under test is the compiler, and a
stub keeps this from failing for reasons that belong to a component.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from api.utils.dag_factory import build_dag_id, generate_dag

DagBag = pytest.importorskip(
    "airflow.dag_processing.dagbag", reason="Airflow is not installed in this environment"
).DagBag

USER = "3f0a1c22-9b41-4d0e-8a77-2c1f5b6e0a19"

STUB = """from airflow.sdk import task


@task
def {name}(**kwargs):
    return kwargs
"""

WORKFLOW = {
    "dag_id": "Grades Processor",
    "schedule": "0 3 * * *",
    "start_date": "2026-01-15",
    "tasks": [
        {
            "id": "read_input",
            "type": "extraction",
            "subtype": None,
            "content": "read_csv",
            "config": [{"name": "file path", "value": "input.csv"}],
            "dependencies": [],
        },
        {
            "id": "clean",
            "type": "transformation",
            "subtype": "cleaning",
            "content": "data_cleaning",
            "config": [{"name": "data", "value": "$ref:read_input"}],
            "dependencies": ["read_input"],
        },
    ],
}


@pytest.fixture
def dags_folder(tmp_path: Path) -> Path:
    """A DAGs folder holding stub components at the paths the compiler imports from.

    A generated DAG puts its own folder at the front of `sys.path` and imports `components` from
    there. The real component package is already imported by the rest of the suite, though, and a
    cached module wins over `sys.path` order -- so it is dropped for the duration of this test and
    restored afterwards.
    """
    for module, name in (
        ("components/extraction/read_csv.py", "read_csv"),
        ("components/transformation/cleaning/data_cleaning.py", "data_cleaning"),
    ):
        path = tmp_path / module
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(STUB.format(name=name), encoding="utf-8")

    for package in ("components", "components/extraction", "components/transformation",
                    "components/transformation/cleaning"):
        (tmp_path / package / "__init__.py").write_text("", encoding="utf-8")

    cached = {
        name: module
        for name, module in sys.modules.items()
        if name == "components" or name.startswith("components.")
    }
    for name in cached:
        del sys.modules[name]
    try:
        yield tmp_path
    finally:
        for name in [
            name
            for name in sys.modules
            if name == "components" or name.startswith("components.")
        ]:
            del sys.modules[name]
        sys.modules.update(cached)
        if str(tmp_path) in sys.path:
            sys.path.remove(str(tmp_path))


def test_a_generated_workflow_parses_and_registers(dags_folder):
    dag_id = generate_dag(WORKFLOW, USER, output_dir=str(dags_folder))
    bag = DagBag(dag_folder=str(dags_folder), safe_mode=False)

    assert bag.import_errors == {}, "; ".join(
        f"{path}: {error.splitlines()[-1]}" for path, error in bag.import_errors.items()
    )
    assert dag_id in bag.dag_ids

    dag = bag.dags[dag_id]
    # The ids are the workflow's own, not the component function names they were built from.
    assert set(dag.task_ids) == {"read_input", "clean"}
    # A parsed DAG carries the Task SDK timetable, which exposes the cron expression
    # directly rather than the scheduler-side serialisation.
    assert dag.timetable.expression == "0 3 * * *"


def test_the_declared_order_becomes_the_dependency(dags_folder):
    dag_id = generate_dag(WORKFLOW, USER, output_dir=str(dags_folder))
    dag = DagBag(dag_folder=str(dags_folder), safe_mode=False).dags[dag_id]

    assert dag.get_task("clean").upstream_task_ids == {"read_input"}
    assert dag.get_task("read_input").upstream_task_ids == set()


def test_a_workflow_without_a_schedule_parses(dags_folder):
    config = {**WORKFLOW, "schedule": None, "start_date": None}
    dag_id = generate_dag(config, USER, output_dir=str(dags_folder))
    bag = DagBag(dag_folder=str(dags_folder), safe_mode=False)

    assert bag.import_errors == {}
    assert dag_id in bag.dag_ids


def test_two_users_get_two_dags_from_the_same_workflow_name(dags_folder):
    """The per-user prefix is what keeps one user's workflow from replacing another's."""
    other = "11111111-2222-3333-4444-555555555555"
    generate_dag(WORKFLOW, USER, output_dir=str(dags_folder))
    generate_dag(WORKFLOW, other, output_dir=str(dags_folder))

    bag = DagBag(dag_folder=str(dags_folder), safe_mode=False)
    assert bag.import_errors == {}
    assert build_dag_id("Grades Processor", USER) in bag.dag_ids
    assert build_dag_id("Grades Processor", other) in bag.dag_ids


def test_one_component_used_twice_becomes_two_distinct_tasks(dags_folder):
    """Without explicit ids Airflow would name both after the component and suffix the second."""
    config = {
        **WORKFLOW,
        "tasks": [
            {
                "id": "read_input",
                "type": "extraction",
                "subtype": None,
                "content": "read_csv",
                "config": [{"name": "file path", "value": "input.csv"}],
                "dependencies": [],
            },
            {
                "id": "read_reference",
                "type": "extraction",
                "subtype": None,
                "content": "read_csv",
                "config": [{"name": "file path", "value": "reference.csv"}],
                "dependencies": [],
            },
        ],
    }
    dag_id = generate_dag(config, USER, output_dir=str(dags_folder))
    bag = DagBag(dag_folder=str(dags_folder), safe_mode=False)

    assert bag.import_errors == {}
    assert set(bag.dags[dag_id].task_ids) == {"read_input", "read_reference"}
