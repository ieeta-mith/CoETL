"""Compiling a workflow into DAG source.

A workflow definition is user input that becomes Python source, so these tests are as much about
what the compiler refuses as about what it emits.
"""

from __future__ import annotations

import pytest

from api.utils.dag_factory import (
    DagValidationError,
    build_dag_id,
    dag_file_path,
    generate_dag,
    remove_dag,
    render_dag,
)

USER = "3f0a1c22-9b41-4d0e-8a77-2c1f5b6e0a19"


def workflow(**overrides) -> dict:
    """A small two-task workflow, with the shape the editor produces."""
    config = {
        "dag_id": "Grades Processor",
        "schedule": "0 3 * * *",
        "start_date": "2026-01-15",
        "tasks": [
            {
                "id": "read_input",
                "type": "extraction",
                "subtype": None,
                "content": "csv",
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
    config.update(overrides)
    return config


def test_rendered_source_is_valid_python():
    compile(render_dag(workflow(), USER), "<generated>", "exec")


def test_rendered_source_has_the_expected_shape():
    source = render_dag(workflow(), USER)
    assert "from components.extraction.csv import csv" in source
    assert "from components.transformation.cleaning.data_cleaning import data_cleaning" in source
    assert (
        "read_input = csv.override(task_id='read_input')(file_path='input.csv', user_id=USER_ID)"
        in source
    )
    assert "clean = data_cleaning.override(task_id='clean')(data=read_input)" in source
    assert "read_input >> clean" in source
    assert "dag_id='user_3f0a1c22_9b41_4d0e_8a77_2c1f5b6e0a19_grades_processor'" in source
    assert "schedule='0 3 * * *'" in source
    assert "start_date=datetime(2026, 1, 15)" in source


def test_the_dag_id_is_namespaced_per_user():
    """Two users may name a workflow the same thing without colliding."""
    assert build_dag_id("Grades Processor") == "grades_processor"
    mine = build_dag_id("Grades Processor", USER)
    theirs = build_dag_id("Grades Processor", "11111111-2222-3333-4444-555555555555")
    assert mine != theirs
    assert mine.endswith("_grades_processor")


def test_only_extraction_components_are_given_the_user_id():
    """The user id is injected where a component resolves a file, and nowhere else."""
    source = render_dag(workflow(), USER)
    assert source.count("user_id=USER_ID") == 1


def test_the_json_task_is_given_the_user_id():
    config = workflow()
    config["tasks"] = [
        {
            "id": "read_json",
            "type": "Extraction",
            "subtype": None,
            "content": "JSON",
            "config": [{"name": "source", "value": "input.json"}],
            "dependencies": [],
        }
    ]
    source = render_dag(config, USER)
    assert "from components.extraction.json import json" in source
    assert "json.override(task_id='read_json')(source='input.json', user_id=USER_ID)" in source


def test_no_user_means_no_injected_user_id():
    source = render_dag(workflow(), None)
    assert "user_id=USER_ID" not in source
    assert "USER_ID = ''" in source


def test_tasks_run_in_the_order_they_were_arranged():
    """The editor composes an ordered list, so consecutive tasks are chained."""
    config = workflow()
    config["tasks"].append(
        {
            "id": "store",
            "type": "loading",
            "subtype": None,
            "content": "batch_load",
            "config": [],
            "dependencies": [],
        }
    )
    source = render_dag(config, USER)
    assert "read_input >> clean" in source
    assert "clean >> store" in source


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("name", "data); import os; os.system('id'); ("),
        ("name", "data=1, other"),
        ("name", ""),
        ("name", "class"),
    ],
)
def test_a_parameter_name_that_is_not_an_identifier_is_refused(field, value):
    """The one place user input becomes code, closed off by construction."""
    config = workflow()
    config["tasks"][0]["config"][0][field] = value
    with pytest.raises(DagValidationError):
        render_dag(config, USER)


@pytest.mark.parametrize("key", ["type", "subtype", "content"])
@pytest.mark.parametrize("value", ["cleaning; import os", "cleaning.evil", "cleaning()"])
def test_a_component_name_that_is_not_an_identifier_is_refused(key, value):
    config = workflow()
    config["tasks"][1][key] = value
    with pytest.raises(DagValidationError):
        render_dag(config, USER)


def test_a_component_name_cannot_traverse_the_package():
    """A dotted or relative name would import from somewhere other than the component package."""
    config = workflow()
    config["tasks"][0]["type"] = "../../../etc"
    with pytest.raises(DagValidationError):
        render_dag(config, USER)


def test_a_label_with_spaces_becomes_an_identifier():
    """Names come from editor labels, so spaces are normalised rather than refused."""
    config = workflow()
    config["tasks"][1]["subtype"] = "Data Cleaning"
    assert "from components.transformation.data_cleaning." in render_dag(config, USER)


def test_a_workflow_name_with_quotes_is_refused():
    with pytest.raises(DagValidationError):
        render_dag(workflow(dag_id='evil", schedule="@once'), USER)


def test_a_schedule_with_quotes_stays_a_string_literal():
    """A value that is not an identifier is still emitted as a literal, never interpolated."""
    schedule = "' ; import os ; '"
    source = render_dag(workflow(schedule=schedule), USER)
    compile(source, "<generated>", "exec")
    assert f"schedule={schedule!r}" in source


def test_a_value_that_is_not_json_is_refused():
    config = workflow()
    config["tasks"][0]["config"][0]["value"] = object()
    with pytest.raises(DagValidationError):
        render_dag(config, USER)


def test_nested_values_are_allowed():
    config = workflow()
    config["tasks"][0]["config"][0]["value"] = {"columns": ["a", "b"], "strict": True, "n": 2}
    source = render_dag(config, USER)
    compile(source, "<generated>", "exec")
    assert "file_path={'columns': ['a', 'b'], 'strict': True, 'n': 2}" in source


def test_a_workflow_may_use_one_component_twice():
    """Both tasks keep the id the workflow gave them rather than sharing the component's name."""
    config = workflow()
    config["tasks"][1] = {
        "id": "read_reference",
        "type": "extraction",
        "subtype": None,
        "content": "csv",
        "config": [{"name": "file path", "value": "reference.csv"}],
        "dependencies": [],
    }
    source = render_dag(config, USER)
    assert "task_id='read_input'" in source
    assert "task_id='read_reference'" in source


def test_an_empty_value_becomes_none():
    config = workflow()
    config["tasks"][0]["config"][0]["value"] = ""
    assert "file_path=None" in render_dag(config, USER)


def test_a_reference_to_an_unknown_task_is_refused():
    config = workflow()
    config["tasks"][1]["config"][0]["value"] = "$ref:not_a_task"
    with pytest.raises(DagValidationError):
        render_dag(config, USER)


def test_a_dependency_on_an_unknown_task_is_refused():
    config = workflow()
    config["tasks"][1]["dependencies"] = ["not_a_task"]
    with pytest.raises(DagValidationError):
        render_dag(config, USER)


def test_duplicate_task_ids_are_refused():
    """Two tasks sharing an id would silently overwrite one another's variable."""
    config = workflow()
    config["tasks"][1]["id"] = "read_input"
    with pytest.raises(DagValidationError):
        render_dag(config, USER)


def _flag(value, type_="boolean") -> dict:
    task = {
        "id": "h",
        "type": "transformation",
        "subtype": "cohorts",
        "content": "harmonize",
        "config": [{"name": "adhoc harmonization", "value": value, "type": type_}],
    }
    return workflow(tasks=[task])


@pytest.mark.parametrize(
    ("value", "expected"),
    [("False", False), ("false", False), ("True", True), (" true ", True), (True, True), (False, False), (None, None)],
)
def test_a_yes_no_parameter_reaches_the_component_as_a_boolean(value, expected):
    # The string "False" is truthy: left as text it would switch the option on.
    assert f"adhoc_harmonization={expected!r})" in render_dag(_flag(value), USER)


@pytest.mark.parametrize("value", ["yes", "0", 1, ["True"]])
def test_a_yes_no_parameter_that_is_neither_is_refused(value):
    with pytest.raises(DagValidationError):
        render_dag(_flag(value), USER)


def test_only_a_field_marked_boolean_is_read_as_one():
    assert "adhoc_harmonization='False'" in render_dag(_flag("False", type_="string"), USER)


def test_a_workflow_with_no_tasks_is_refused():
    with pytest.raises(DagValidationError):
        render_dag(workflow(tasks=[]), USER)


@pytest.mark.parametrize("user_id", ["../../etc", "a/b", "user id", ""])
def test_a_user_id_that_could_escape_the_folder_is_refused(user_id):
    with pytest.raises(DagValidationError):
        build_dag_id("Grades Processor", user_id)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2026-01-15", "datetime(2026, 1, 15)"),
        ({"year": 2026, "month": 1, "day": 15}, "datetime(2026, 1, 15)"),
        (None, "start_date=None"),
    ],
)
def test_start_date_accepts_both_shapes(value, expected):
    assert expected in render_dag(workflow(start_date=value), USER)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2026-03-04T09:30", "datetime(2026, 3, 4, 9, 30, tzinfo=timezone.utc)"),
        ("2026-03-04T09:30:45Z", "datetime(2026, 3, 4, 9, 30, tzinfo=timezone.utc)"),
        # An offset is converted, not dropped: 23:30 at +02:00 is 21:30 UTC.
        ("2026-03-04T23:30:00+02:00", "datetime(2026, 3, 4, 21, 30, tzinfo=timezone.utc)"),
        ("2026-03-04T23:30:00-03:00", "datetime(2026, 3, 5, 2, 30, tzinfo=timezone.utc)"),
    ],
)
def test_a_start_date_with_a_time_is_rendered_in_utc(value, expected):
    source = render_dag(workflow(start_date=value), USER)
    assert f"start_date={expected}" in source
    namespace: dict = {}
    # The generated header must be able to evaluate what it renders.
    exec("from datetime import datetime, timezone\nresult = " + expected, namespace)
    assert namespace["result"].tzinfo is not None


@pytest.mark.parametrize("value", ["15/01/2026", {"year": 2026, "month": 13, "day": 40}, 20260115])
def test_an_unusable_start_date_is_refused(value):
    with pytest.raises(DagValidationError):
        render_dag(workflow(start_date=value), USER)


def test_generate_writes_the_file_where_the_dag_is_looked_for(tmp_path):
    dag_id = generate_dag(workflow(), USER, output_dir=str(tmp_path))
    path = dag_file_path(dag_id, USER, output_dir=str(tmp_path))
    assert path.is_file()
    assert path.parent == tmp_path / "users" / f"user_{USER.replace('-', '_')}"
    assert path.read_text(encoding="utf-8") == render_dag(
        workflow(), USER, dags_folder=str(tmp_path)
    )


def test_generate_without_a_user_writes_to_the_root(tmp_path):
    dag_id = generate_dag(workflow(), None, output_dir=str(tmp_path))
    assert (tmp_path / f"{dag_id}.py").is_file()


def test_remove_deletes_the_file_and_the_emptied_user_folder(tmp_path):
    generate_dag(workflow(), USER, output_dir=str(tmp_path))
    assert remove_dag("Grades Processor", USER, output_dir=str(tmp_path)) is True
    assert not (tmp_path / "users" / f"user_{USER.replace('-', '_')}").exists()


def test_removing_a_workflow_that_is_not_there_is_not_an_error(tmp_path):
    assert remove_dag("Grades Processor", USER, output_dir=str(tmp_path)) is False


def test_removing_one_workflow_leaves_the_others(tmp_path):
    generate_dag(workflow(), USER, output_dir=str(tmp_path))
    generate_dag(workflow(dag_id="Second Workflow"), USER, output_dir=str(tmp_path))
    remove_dag("Grades Processor", USER, output_dir=str(tmp_path))
    remaining = dag_file_path(build_dag_id("Second Workflow", USER), USER, output_dir=str(tmp_path))
    assert remaining.is_file()


def test_a_file_that_would_not_change_is_not_rewritten(tmp_path):
    import os

    dag_id = generate_dag(workflow(), USER, output_dir=str(tmp_path))
    path = dag_file_path(dag_id, USER, output_dir=str(tmp_path))
    os.utime(path, (1_000_000, 1_000_000))

    generate_dag(workflow(), USER, output_dir=str(tmp_path))
    assert path.stat().st_mtime == 1_000_000

    generate_dag(workflow(schedule="@daily"), USER, output_dir=str(tmp_path))
    assert path.stat().st_mtime > 1_000_000
    assert "schedule='@daily'" in path.read_text(encoding="utf-8")
