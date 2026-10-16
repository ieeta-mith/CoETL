"""Behavioural tests for the JSON extraction component."""

from __future__ import annotations

import importlib
import json

import pytest

from conftest import call_component

pytest.importorskip("airflow.sdk", reason="Airflow is not installed in this environment")

pytestmark = pytest.mark.usefixtures("local_inputs")

from components.extraction.json import json as json_task  # noqa: E402


class FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload


def test_reads_a_list_of_records_from_a_file(json_file, sample_rows):
    result = call_component(json_task, str(json_file))

    assert result["source_type"] == "file"
    assert result["filename"] == json_file.name
    assert len(result["data"]) == len(sample_rows)
    # JSON keeps native types, unlike the CSV component which reads everything as text.
    assert result["data"][0]["id"] == 1


def test_a_single_object_becomes_one_record(tmp_path):
    path = tmp_path / "single.json"
    path.write_text(json.dumps({"a": 1, "b": 2}), encoding="utf-8")

    result = call_component(json_task, str(path))

    assert result["data"] == [{"a": 1, "b": 2}]


def test_json_path_narrows_to_a_nested_field(tmp_path):
    path = tmp_path / "nested.json"
    path.write_text(json.dumps({"data": {"rows": [{"x": 1}, {"x": 2}]}}), encoding="utf-8")

    result = call_component(json_task, str(path), json_path="$.data.rows[*]")

    assert result["data"] == [{"x": 1}, {"x": 2}]


def test_fetches_from_an_http_source(monkeypatch):
    monkeypatch.setattr(
        "components.extraction.json.requests.get",
        lambda url, timeout: FakeResponse([{"id": 1}, {"id": 2}]),
    )

    result = call_component(json_task, "https://example.com/api/items")

    assert result["source_type"] == "api"
    assert result["data"] == [{"id": 1}, {"id": 2}]


def test_missing_file_is_reported_as_a_value_error(tmp_path):
    with pytest.raises(ValueError, match="not found"):
        call_component(json_task, str(tmp_path / "missing.json"))


def test_the_task_is_importable_under_the_name_the_compiler_emits():
    """The editor's label slugs to `json`, and the generated DAG imports exactly that name."""
    module = importlib.import_module("components.extraction.json")

    assert hasattr(module.json, "function")


@pytest.mark.parametrize("source", ["/etc/passwd", "/proc/self/environ", "../../etc/passwd"])
def test_a_file_outside_the_allowed_directories_is_not_read(source):
    with pytest.raises(ValueError, match="JSON file not found"):
        call_component(json_task, source)
