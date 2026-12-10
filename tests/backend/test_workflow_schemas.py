"""What a submitted workflow may contain."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from api.schemas.workflow import MAX_TASKS, MAX_VALUE_LENGTH, WorkflowAirflow


def task(**overrides):
    values = {
        "id": "csv_1",
        "content": "CSV",
        "type": "Extraction",
        "subtype": "",
        "config": [{"name": "filename", "value": "in.csv", "type": "file"}],
        "dependencies": [],
    }
    values.update(overrides)
    return values


def workflow(**overrides):
    values = {"dag_id": "My Workflow", "tasks": [task()]}
    values.update(overrides)
    return values


def test_the_editors_payload_is_accepted():
    parsed = WorkflowAirflow(**workflow())
    assert parsed.dag_id == "My Workflow" and parsed.tasks[0].content == "CSV"


def test_a_task_that_is_not_a_component_the_editor_offers_is_refused():
    with pytest.raises(ValidationError, match="Unknown component"):
        WorkflowAirflow(**workflow(tasks=[task(content="resolve_file", type="Utils")]))


def test_a_private_function_is_not_a_component():
    with pytest.raises(ValidationError, match="Unknown component"):
        WorkflowAirflow(**workflow(tasks=[task(content="_load_to_database", type="Loading")]))


def test_every_task_is_checked_not_just_the_first():
    with pytest.raises(ValidationError, match="Unknown component"):
        WorkflowAirflow(**workflow(tasks=[task(), task(id="x_2", content="pandas_io", type="Utils")]))


def test_a_workflow_needs_a_task_and_has_a_ceiling():
    with pytest.raises(ValidationError):
        WorkflowAirflow(**workflow(tasks=[]))
    with pytest.raises(ValidationError):
        WorkflowAirflow(**workflow(tasks=[task(id=f"t{i}") for i in range(MAX_TASKS + 1)]))


@pytest.mark.parametrize("schedule", ["0 3 * * *", "*/5 * * * *", "@daily", "@once", "0 0 1 1 *", None])
def test_a_cron_expression_or_preset_is_a_schedule(schedule):
    assert WorkflowAirflow(**workflow(schedule=schedule)).schedule == schedule


@pytest.mark.parametrize(
    "schedule",
    ["", "every minute", "* * *", "@reboot", "0 3 * * * *", "__import__('os')", "0 3 * * *; x", "0 3 * * *\nimport os"],
)
def test_anything_else_is_not_a_schedule(schedule):
    with pytest.raises(ValidationError, match="Schedule"):
        WorkflowAirflow(**workflow(schedule=schedule))


def test_a_value_has_a_ceiling():
    with pytest.raises(ValidationError, match="at most"):
        WorkflowAirflow(**workflow(tasks=[task(config=[{"name": "q", "value": "x" * (MAX_VALUE_LENGTH + 1)}])]))


def test_a_value_may_be_a_json_scalar():
    parsed = WorkflowAirflow(
        **workflow(tasks=[task(config=[{"name": "a", "value": 3}, {"name": "b", "value": True}, {"name": "c", "value": None}])])
    )
    assert [field.value for field in parsed.tasks[0].config] == [3, True, None]
