"""Behavioural tests for the data cleaning transformation component."""

from __future__ import annotations

import pytest

from conftest import call_component

pytest.importorskip("airflow.sdk", reason="Airflow is not installed in this environment")

from components.transformation.data_cleaning import data_cleaning  # noqa: E402


def test_removes_duplicates_and_drops_missing_values(sample_rows):
    result = call_component(data_cleaning, {"data": sample_rows})

    # sample_rows has one exact duplicate (carol) and one row with a missing score (bob).
    assert result["cleaning_stats"]["duplicates_removed"] == 1
    assert result["data"] == [
        {"id": 1, "name": "alice", "score": 10.5, "group": "a"},
        {"id": 3, "name": "carol", "score": 7.25, "group": "a"},
    ]


def test_mean_fill_strategy_replaces_missing_numeric_values():
    data = {"data": [{"id": 1, "value": 10.0}, {"id": 2, "value": None}, {"id": 3, "value": 20.0}]}

    result = call_component(data_cleaning, data, remove_duplicates=False, handle_missing_values="mean", outlier_detection="none")

    assert result["data"][1]["value"] == 15.0


def test_forward_fill_strategy_propagates_the_previous_value():
    # pandas 3 removed `fillna(method="ffill")`; this pins the `.ffill()` replacement's behaviour.
    data = {"data": [{"id": 1, "value": "a"}, {"id": 2, "value": None}, {"id": 3, "value": "c"}]}

    result = call_component(
        data_cleaning, data, remove_duplicates=False, handle_missing_values="forward_fill", outlier_detection="none"
    )

    assert [row["value"] for row in result["data"]] == ["a", "a", "c"]


def test_backward_fill_strategy_propagates_the_next_value():
    data = {"data": [{"id": 1, "value": "a"}, {"id": 2, "value": None}, {"id": 3, "value": "c"}]}

    result = call_component(
        data_cleaning, data, remove_duplicates=False, handle_missing_values="backward_fill", outlier_detection="none"
    )

    assert [row["value"] for row in result["data"]] == ["a", "c", "c"]


def test_iqr_outlier_detection_drops_a_far_outlier():
    data = {"data": [{"id": i, "value": 10.0} for i in range(10)] + [{"id": 99, "value": 10_000.0}]}

    result = call_component(
        data_cleaning, data, remove_duplicates=False, handle_missing_values="drop", outlier_detection="iqr", outlier_threshold=1.5
    )

    assert result["cleaning_stats"]["outliers_removed"] == 1
    assert all(row["value"] == 10.0 for row in result["data"])


def test_no_data_raises():
    with pytest.raises(ValueError, match="No data provided"):
        call_component(data_cleaning, {"data": []})
