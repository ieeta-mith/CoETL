"""Behavioural tests for the batch load component."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
import sqlalchemy

from conftest import call_component

pytest.importorskip("airflow.sdk", reason="Airflow is not installed in this environment")

from components.loading import batch_load as batch_load_module  # noqa: E402
from components.loading.batch_load import batch_load  # noqa: E402

DATA = {"data": [{"id": i, "value": i * 10} for i in range(5)], "filename": "records.csv"}


def test_loads_to_a_new_sqlite_table(tmp_path: Path):
    dsn = f"sqlite:///{tmp_path / 'test.db'}"

    result = call_component(batch_load, DATA, destination=dsn, load_mode="overwrite", batch_size=2)

    assert result["rows_loaded"] == 5
    assert result["batches_processed"] == 3

    engine = sqlalchemy.create_engine(dsn)
    with engine.connect() as conn:
        rows = conn.execute(sqlalchemy.text("SELECT COUNT(*) FROM records")).scalar()
    engine.dispose()
    assert rows == 5


def test_loads_in_parallel_without_losing_rows(tmp_path: Path):
    dsn = f"sqlite:///{tmp_path / 'test.db'}"

    result = call_component(batch_load, DATA, destination=dsn, load_mode="overwrite", batch_size=2, parallel_workers=3)

    assert result["rows_loaded"] == 5


def test_loads_to_a_csv_file(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(batch_load_module, "SHARED_DATA_DIR", str(tmp_path))

    result = call_component(batch_load, DATA, destination="out.csv")

    written = pd.read_csv(tmp_path / "out.csv")
    assert len(written) == 5
    assert result["file_format"] == ".csv"


def test_appends_to_an_existing_csv_file(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(batch_load_module, "SHARED_DATA_DIR", str(tmp_path))

    call_component(batch_load, DATA, destination="out.csv", load_mode="overwrite")
    call_component(batch_load, DATA, destination="out.csv", load_mode="append")

    written = pd.read_csv(tmp_path / "out.csv")
    assert len(written) == 10


def test_loads_to_a_directory_as_batch_files(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(batch_load_module, "SHARED_DATA_DIR", str(tmp_path))

    result = call_component(batch_load, DATA, destination=str(tmp_path / "batches"), batch_size=2)

    assert result["files_created"] == 3
    assert len(list((tmp_path / "batches").glob("*.csv"))) == 3


def test_no_data_raises():
    with pytest.raises(ValueError, match="No data provided"):
        call_component(batch_load, {"data": []}, destination="out.csv")


def test_unsupported_destination_raises():
    with pytest.raises(ValueError, match="Unsupported destination"):
        call_component(batch_load, DATA, destination="not-a-real-destination")


@pytest.mark.parametrize(
    "destination",
    ["../escape.csv", "sub/../../escape.json", "/tmp/escape.parquet", "/opt/airflow/dags/escape.csv"],
)
def test_a_file_destination_outside_the_shared_directory_is_refused(monkeypatch, tmp_path: Path, destination):
    root = tmp_path / "shared"
    root.mkdir()
    monkeypatch.setattr(batch_load_module, "SHARED_DATA_DIR", str(root))

    with pytest.raises(ValueError, match="outside the directory"):
        call_component(batch_load, DATA, destination=destination)

    assert not (tmp_path / "escape.csv").exists() and not (tmp_path / "escape.json").exists()


@pytest.mark.parametrize("destination", ["/etc", "/opt/airflow/dags", "/tmp/batches"])
def test_a_directory_destination_outside_the_shared_directory_is_refused(monkeypatch, tmp_path: Path, destination):
    root = tmp_path / "shared"
    root.mkdir()
    monkeypatch.setattr(batch_load_module, "SHARED_DATA_DIR", str(root))

    with pytest.raises(ValueError, match="outside the directory"):
        call_component(batch_load, DATA, destination=destination)
