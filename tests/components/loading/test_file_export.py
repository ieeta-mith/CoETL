"""Behavioural tests for the file export component."""

from __future__ import annotations

import gzip
import json
from pathlib import Path

import pandas as pd
import pytest

from conftest import call_component

pytest.importorskip("airflow.sdk", reason="Airflow is not installed in this environment")

from components.loading import file_export as file_export_module  # noqa: E402
from components.loading.file_export import file_export  # noqa: E402

DATA = {"data": [{"id": 1, "name": "alice"}, {"id": 2, "name": "bob"}]}


def test_exports_to_csv(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(file_export_module, "EXPORT_DIR", str(tmp_path))

    result = call_component(file_export, DATA, file_path="out.csv", file_format="csv")

    written = pd.read_csv(tmp_path / "out.csv")
    assert list(written["name"]) == ["alice", "bob"]
    assert result["rows_exported"] == 2


def test_exports_to_json(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(file_export_module, "EXPORT_DIR", str(tmp_path))

    call_component(file_export, DATA, file_path="out.json", file_format="json")

    written = json.loads((tmp_path / "out.json").read_text())
    assert written == DATA["data"]


def test_exports_to_xlsx(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(file_export_module, "EXPORT_DIR", str(tmp_path))

    call_component(file_export, DATA, file_path="out.xlsx", file_format="xlsx")

    written = pd.read_excel(tmp_path / "out.xlsx")
    assert list(written["name"]) == ["alice", "bob"]


def test_applies_gzip_compression(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(file_export_module, "EXPORT_DIR", str(tmp_path))

    result = call_component(file_export, DATA, file_path="out.csv", file_format="csv", compression="gzip")

    assert result["export_path"].endswith(".csv.gz")
    with gzip.open(result["export_path"], "rt") as handle:
        assert "alice" in handle.read()


def test_an_absolute_path_is_reduced_to_its_basename(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(file_export_module, "EXPORT_DIR", str(tmp_path))

    result = call_component(file_export, DATA, file_path="/etc/passwd-lookalike.csv", file_format="csv")

    assert result["user_specified_path"] == "passwd-lookalike.csv"
    assert Path(result["export_path"]).parent == tmp_path


def test_no_data_raises():
    with pytest.raises(ValueError, match="No data provided"):
        call_component(file_export, {"data": []}, file_path="out.csv")


@pytest.mark.parametrize("file_path", ["../escape.csv", "a/../../escape.csv", "sub/../../../etc/escape"])
def test_a_relative_path_cannot_leave_the_export_directory(monkeypatch, tmp_path: Path, file_path):
    root = tmp_path / "exports"
    root.mkdir()
    monkeypatch.setattr(file_export_module, "EXPORT_DIR", str(root))

    with pytest.raises(ValueError, match="outside the directory"):
        call_component(file_export, DATA, file_path=file_path, file_format="csv")

    assert not (tmp_path / "escape.csv").exists()
