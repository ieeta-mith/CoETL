"""Whether a submission changes a workflow's structure or only its values."""

from __future__ import annotations

import copy

import pytest

from api.utils.definitions import same_structure


def definition(**overrides):
    stored = {
        "schedule": None,
        "start_date": None,
        "tasks": [
            {
                "id": "read", "type": "Extraction", "subtype": None, "content": "CSV", "dependencies": [],
                "config": [{"name": "filename", "value": "a.csv", "type": "file"}, {"name": "file separation", "value": ",", "type": "select"}],
            },
            {
                "id": "keys", "type": "Transformation", "subtype": "Cohorts", "content": "To key value", "dependencies": ["read"],
                "config": [{"name": "data", "value": "$ref:read", "type": "string"}],
            },
        ],
    }
    stored.update(overrides)
    return stored


def changed(edit):
    other = copy.deepcopy(definition())
    edit(other)
    return other


def test_the_same_workflow_has_the_same_structure():
    assert same_structure(definition(), definition())


@pytest.mark.parametrize(
    "edit",
    [
        lambda d: d["tasks"][0]["config"][0].update(value="other.csv"),
        lambda d: d["tasks"][0]["config"][1].update(value=";"),
        lambda d: d["tasks"][1]["config"][0].update(value="$ref:read"),
        lambda d: d["tasks"][1]["config"][0].update(value=""),
        lambda d: d.update(schedule="0 9 * * *", start_date=None),
        lambda d: d["tasks"][0]["config"][0].update(type="string"),
    ],
    ids=["value", "select value", "reference", "emptied", "schedule", "field type"],
)
def test_changing_values_and_the_schedule_is_not_changing_the_structure(edit):
    assert same_structure(definition(), changed(edit))


@pytest.mark.parametrize(
    "edit",
    [
        lambda d: d["tasks"].pop(),
        lambda d: d["tasks"].append({"id": "extra", "type": "Extraction", "content": "CSV", "config": [], "dependencies": []}),
        lambda d: d["tasks"].reverse(),
        lambda d: d["tasks"][0].update(content="JSON"),
        lambda d: d["tasks"][0].update(type="Loading"),
        lambda d: d["tasks"][1].update(subtype="Other"),
        lambda d: d["tasks"][0].update(id="renamed"),
        lambda d: d["tasks"][1].update(dependencies=[]),
        lambda d: d["tasks"][0]["config"].append({"name": "extra", "value": "x"}),
        lambda d: d["tasks"][0]["config"].pop(),
        lambda d: d["tasks"][0]["config"].reverse(),
        lambda d: d["tasks"][0]["config"][0].update(name="renamed"),
        lambda d: d.update(tasks=[]),
        lambda d: d.update(tasks="nope"),
        lambda d: d.update(tasks=[1, 2]),
    ],
    ids=["removed", "added", "reordered", "content", "type", "subtype", "id", "dependencies", "field added", "field removed", "fields reordered", "field renamed", "emptied", "not a list", "not tasks"],
)
def test_changing_what_a_task_is_or_where_it_sits_is_changing_the_structure(edit):
    assert not same_structure(definition(), changed(edit))


def test_a_name_is_read_the_way_the_compiler_reads_it():
    """"To key value" and "to_key_value" are one component, so neither is a change."""
    assert same_structure(definition(), changed(lambda d: d["tasks"][1].update(content="to_key_value", subtype="cohorts")))


def test_a_stored_workflow_that_is_not_a_task_list_is_never_the_same():
    assert not same_structure({"tasks": "nope"}, {"tasks": "nope"})
    assert not same_structure({}, {})
