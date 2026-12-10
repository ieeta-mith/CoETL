"""Behavioural tests for the incremental load component."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
import sqlalchemy

from conftest import call_component

pytest.importorskip("airflow.sdk", reason="Airflow is not installed in this environment")

from components.loading import incremental_load as incremental_load_module  # noqa: E402
from components.loading.incremental_load import incremental_load  # noqa: E402


def test_first_load_inserts_every_row(tmp_path: Path):
    dsn = f"sqlite:///{tmp_path / 'test.db'}"
    data = {"data": [{"id": 1, "name": "alice"}, {"id": 2, "name": "bob"}], "table_name": "people"}

    result = call_component(incremental_load, data, destination=dsn, key_columns="id")

    assert result["inserts"] == 2
    assert result["updates"] == 0


def test_second_load_inserts_new_and_updates_existing(tmp_path: Path):
    dsn = f"sqlite:///{tmp_path / 'test.db'}"
    first = {"data": [{"id": 1, "name": "alice"}, {"id": 2, "name": "bob"}], "table_name": "people"}
    second = {"data": [{"id": 2, "name": "bobby"}, {"id": 3, "name": "carol"}], "table_name": "people"}

    call_component(incremental_load, first, destination=dsn, key_columns="id")
    result = call_component(incremental_load, second, destination=dsn, key_columns="id")

    assert result["inserts"] == 1
    assert result["updates"] == 1

    engine = sqlalchemy.create_engine(dsn)
    with engine.connect() as conn:
        rows = conn.execute(sqlalchemy.text("SELECT id, name FROM people ORDER BY id")).fetchall()
    engine.dispose()

    assert [tuple(row) for row in rows] == [(1, "alice"), (2, "bobby"), (3, "carol")]


def test_a_key_value_containing_a_quote_does_not_break_the_delete(tmp_path: Path):
    # The key column drives the generated DELETE's WHERE clause. A value bound as a parameter is
    # safe here; a value interpolated directly into the SQL string would either break the
    # statement or, worse, change what it matches.
    dsn = f"sqlite:///{tmp_path / 'test.db'}"
    first = {"data": [{"id": "o'brien", "score": 1}], "table_name": "people"}
    second = {"data": [{"id": "o'brien", "score": 2}], "table_name": "people"}

    call_component(incremental_load, first, destination=dsn, key_columns="id")
    result = call_component(incremental_load, second, destination=dsn, key_columns="id")

    assert result["updates"] == 1

    engine = sqlalchemy.create_engine(dsn)
    with engine.connect() as conn:
        rows = conn.execute(sqlalchemy.text("SELECT id, score FROM people")).fetchall()
    engine.dispose()
    assert rows == [("o'brien", 2)]


def test_file_destination_merges_by_key(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(incremental_load_module, "SHARED_DATA_DIR", str(tmp_path))

    first = {"data": [{"id": 1, "name": "alice"}, {"id": 2, "name": "bob"}]}
    second = {"data": [{"id": 2, "name": "bobby"}, {"id": 3, "name": "carol"}]}

    call_component(incremental_load, first, destination="people.csv", key_columns="id")
    result = call_component(incremental_load, second, destination="people.csv", key_columns="id")

    assert result["inserts"] == 1
    assert result["updates"] == 1

    written = pd.read_csv(tmp_path / "people.csv")
    assert sorted(written["name"]) == ["alice", "bobby", "carol"]


def test_missing_key_column_raises():
    with pytest.raises(ValueError, match="Key columns not found"):
        call_component(incremental_load, {"data": [{"id": 1}]}, destination="x.csv", key_columns="nope")


def test_no_data_raises():
    with pytest.raises(ValueError, match="No data provided"):
        call_component(incremental_load, {"data": []}, destination="x.csv", key_columns="id")


@pytest.mark.parametrize("destination", ["../escape.csv", "/tmp/escape.csv", "a/../../escape.json"])
def test_a_file_destination_outside_the_shared_directory_is_refused(monkeypatch, tmp_path: Path, destination):
    root = tmp_path / "shared"
    root.mkdir()
    monkeypatch.setattr(incremental_load_module, "SHARED_DATA_DIR", str(root))

    with pytest.raises(ValueError, match="outside the directory"):
        call_component(
            incremental_load, {"data": [{"id": 1, "name": "alice"}]}, destination=destination, key_columns="id"
        )

    assert not (tmp_path / "escape.csv").exists()
