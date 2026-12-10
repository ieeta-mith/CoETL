"""Behavioural tests for the data pivot transformation component."""

from __future__ import annotations

import pytest

from conftest import call_component

pytest.importorskip("airflow.sdk", reason="Airflow is not installed in this environment")

from components.transformation.data_pivot import data_pivot  # noqa: E402

SALES = {
    "data": [
        {"region": "north", "product": "a", "sales": 10},
        {"region": "north", "product": "b", "sales": 5},
        {"region": "south", "product": "a", "sales": 7},
    ]
}


def test_pivots_rows_into_columns_and_sums_values():
    result = call_component(
        data_pivot, SALES, index_columns="region", pivot_columns="product", value_columns="sales", aggregation_function="sum"
    )

    rows = {row["region"]: row for row in result["data"]}
    assert rows["north"]["a"] == 10
    assert rows["north"]["b"] == 5
    assert rows["south"]["a"] == 7
    assert rows["south"]["b"] == 0  # fill_value=0 for a combination with no rows


def test_missing_columns_raise():
    with pytest.raises(ValueError, match="Columns not found"):
        call_component(
            data_pivot, SALES, index_columns="region", pivot_columns="nope", value_columns="sales", aggregation_function="sum"
        )


def test_no_data_raises():
    with pytest.raises(ValueError, match="No data provided"):
        call_component(
            data_pivot, {"data": []}, index_columns="region", pivot_columns="product", value_columns="sales"
        )
