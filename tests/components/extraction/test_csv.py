"""Behavioural tests for the CSV extraction component."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from conftest import call_component

pytest.importorskip("airflow.sdk", reason="Airflow is not installed in this environment")

from components.extraction import csv as csv_component  # noqa: E402


def _read(monkeypatch, path: Path, **kwargs):
    monkeypatch.setattr(csv_component, "resolve_input_file", lambda filename, user_id=None: str(path))
    return call_component(csv_component.csv, path.name, **kwargs)


def test_reads_rows_from_a_real_file(monkeypatch, csv_file, sample_rows):
    result = _read(monkeypatch, csv_file)

    assert result["filename"] == csv_file.name
    assert len(result["data"]) == len(sample_rows)
    assert result["data"][0]["name"] == "alice"
    # dtype=str keeps every field a string; numeric-looking values are not coerced back.
    assert result["data"][0]["id"] == "1"


def test_null_values_become_none(monkeypatch, tmp_path):
    path = tmp_path / "nulls.csv"
    path.write_text("id,value\n1,null\n2,5\n", encoding="utf-8")

    result = _read(monkeypatch, path)

    assert result["data"][0]["value"] is None
    assert result["data"][1]["value"] == "5"


def test_respects_a_custom_separator(monkeypatch, tmp_path):
    path = tmp_path / "semi.csv"
    path.write_text("id;value\n1;a\n2;b\n", encoding="utf-8")

    result = _read(monkeypatch, path, file_separation=";")

    assert result["data"] == [{"id": "1", "value": "a"}, {"id": "2", "value": "b"}]


def test_non_utf8_encoding_is_recovered(monkeypatch, tmp_path):
    path = tmp_path / "latin1.csv"
    path.write_bytes("id,name\n1,Fols\xe4ure\n".encode("latin1"))

    result = _read(monkeypatch, path)

    assert result["data"][0]["name"] == "Folsäure"


def test_a_file_with_no_columns_raises(monkeypatch, tmp_path):
    path = tmp_path / "empty.csv"
    path.write_bytes(b"")

    with pytest.raises(pd.errors.EmptyDataError):
        _read(monkeypatch, path)


@pytest.mark.parametrize("name", ["/etc/passwd", "/proc/self/environ", "../../etc/passwd"])
def test_a_file_outside_the_allowed_directories_is_not_read(local_inputs, name):
    """The file name is a value the workflow carries, so it cannot be a way to read the worker."""
    with pytest.raises(FileNotFoundError):
        call_component(csv_component.csv, name)
