"""Behavioural tests for the data filtering transformation component."""

from __future__ import annotations

import pytest

from conftest import call_component

pytest.importorskip("airflow.sdk", reason="Airflow is not installed in this environment")

from components.transformation.data_filtering import data_filtering  # noqa: E402


def test_filters_rows_by_a_numeric_condition(sample_rows):
    result = call_component(data_filtering, {"data": sample_rows}, filter_conditions="id > 1")

    assert [row["id"] for row in result["data"]] == [2, 3, 3]


def test_combines_conditions_with_and(sample_rows):
    result = call_component(data_filtering, {"data": sample_rows}, filter_conditions="id > 1 AND group == 'a'")

    assert [row["id"] for row in result["data"]] == [3, 3]


def test_keeps_only_the_requested_columns(sample_rows):
    result = call_component(data_filtering, {"data": sample_rows}, filter_conditions="", columns_to_keep="id, name")

    assert list(result["data"][0].keys()) == ["id", "name"]


def test_limits_the_number_of_rows(sample_rows):
    result = call_component(data_filtering, {"data": sample_rows}, filter_conditions="", limit_rows=2)

    assert len(result["data"]) == 2


def test_no_data_raises():
    with pytest.raises(ValueError, match="No data provided"):
        call_component(data_filtering, {"data": []}, filter_conditions="")


def test_an_unparseable_condition_falls_back_without_crashing(sample_rows):
    # A syntax error sends `query()` to the manual fallback, which doesn't recognise the mangled
    # column name either - the clause is dropped and every row passes through rather than the
    # component raising.
    result = call_component(data_filtering, {"data": sample_rows}, filter_conditions="(id > 1")

    assert len(result["data"]) == len(sample_rows)
