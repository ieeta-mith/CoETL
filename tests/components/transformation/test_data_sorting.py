"""Behavioural tests for the data sorting transformation component."""

from __future__ import annotations

import pytest

from conftest import call_component

pytest.importorskip("airflow.sdk", reason="Airflow is not installed in this environment")

from components.transformation.data_sorting import data_sorting  # noqa: E402

DATA = {"data": [{"id": 3, "group": "b"}, {"id": 1, "group": "a"}, {"id": 2, "group": "a"}]}


def test_sorts_ascending_by_default():
    result = call_component(data_sorting, DATA, sort_columns="id")

    assert [row["id"] for row in result["data"]] == [1, 2, 3]


def test_sorts_descending():
    result = call_component(data_sorting, DATA, sort_columns="id", sort_order="desc")

    assert [row["id"] for row in result["data"]] == [3, 2, 1]


def test_custom_order_applies_per_column():
    result = call_component(
        data_sorting, DATA, sort_columns="group, id", sort_order="custom", custom_order="asc, desc"
    )

    assert [(row["group"], row["id"]) for row in result["data"]] == [("a", 2), ("a", 1), ("b", 3)]


def test_unknown_sort_column_raises():
    with pytest.raises(ValueError, match="not found"):
        call_component(data_sorting, DATA, sort_columns="nope")


def test_no_data_raises():
    with pytest.raises(ValueError, match="No data provided"):
        call_component(data_sorting, {"data": []}, sort_columns="id")
