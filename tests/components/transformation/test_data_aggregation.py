"""Behavioural tests for the data aggregation transformation component."""

from __future__ import annotations

import pytest

from conftest import call_component

pytest.importorskip("airflow.sdk", reason="Airflow is not installed in this environment")

from components.transformation.data_aggregation import data_aggregation  # noqa: E402


def test_groups_and_sums_numeric_strings():
    # Extraction components read everything as a string; aggregation has to convert the
    # numeric-looking ones back before summing. `pd.to_numeric(..., errors="ignore")`, the idiom
    # this replaces, was removed in pandas 3.
    data = {
        "data": [
            {"region": "north", "sales": "10", "label": "x"},
            {"region": "north", "sales": "5", "label": "y"},
            {"region": "south", "sales": "7", "label": "z"},
        ]
    }

    result = call_component(data_aggregation, data, group_by_columns="region", aggregation_functions="sum(sales)")

    rows = {row["region"]: row for row in result["data"]}
    assert rows["north"]["sales"] == 15
    assert rows["south"]["sales"] == 7


def test_non_numeric_column_is_left_alone():
    data = {"data": [{"group": "a", "note": "n/a"}, {"group": "a", "note": "also n/a"}]}

    # Nothing should raise even though "note" never converts to numeric. With no explicit alias
    # in the aggregation string, the aggregated column keeps its original name.
    result = call_component(data_aggregation, data, group_by_columns="group", aggregation_functions="count(note)")

    assert result["data"][0]["note"] == 2


def test_alias_is_applied_to_the_output_column():
    data = {"data": [{"region": "north", "sales": "10"}, {"region": "north", "sales": "5"}]}

    result = call_component(
        data_aggregation, data, group_by_columns="region", aggregation_functions="sum(sales) as total_sales"
    )

    assert result["data"][0]["total_sales"] == 15


def test_having_clause_filters_aggregated_groups():
    data = {
        "data": [
            {"region": "north", "sales": "10"},
            {"region": "north", "sales": "5"},
            {"region": "south", "sales": "1"},
        ]
    }

    result = call_component(
        data_aggregation,
        data,
        group_by_columns="region",
        aggregation_functions="sum(sales) as total_sales",
        having_conditions="total_sales > 10",
    )

    assert [row["region"] for row in result["data"]] == ["north"]


def test_missing_group_by_column_raises():
    with pytest.raises(ValueError, match="not found"):
        call_component(data_aggregation, {"data": [{"a": 1}]}, group_by_columns="nope", aggregation_functions="count(a)")


def test_no_data_raises():
    with pytest.raises(ValueError, match="No data provided"):
        call_component(data_aggregation, {"data": []}, group_by_columns="a", aggregation_functions="count(a)")
