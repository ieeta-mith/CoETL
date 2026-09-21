"""Behavioural tests for the data join transformation component."""

from __future__ import annotations

import pytest

from conftest import call_component

pytest.importorskip("airflow.sdk", reason="Airflow is not installed in this environment")

from components.transformation.data_join import data_join  # noqa: E402

LEFT = {"data": [{"id": 1, "name": "alice"}, {"id": 2, "name": "bob"}, {"id": 3, "name": "carol"}]}
RIGHT = {"data": [{"id": 1, "score": 10}, {"id": 3, "score": 30}]}


def test_inner_join_keeps_only_matching_keys():
    result = call_component(data_join, LEFT, RIGHT, join_type="inner", join_keys="id")

    assert result["data"] == [{"id": 1, "name": "alice", "score": 10}, {"id": 3, "name": "carol", "score": 30}]


def test_left_join_keeps_every_left_row():
    result = call_component(data_join, LEFT, RIGHT, join_type="left", join_keys="id")

    assert [row["name"] for row in result["data"]] == ["alice", "bob", "carol"]
    assert result["data"][1]["score"] is None


def test_join_auto_detects_a_common_column_when_no_key_is_given():
    result = call_component(data_join, LEFT, RIGHT, join_type="inner", join_keys="")

    assert len(result["data"]) == 2


def test_qualified_join_keys_are_parsed():
    left = {"data": [{"customer_id": 1, "name": "alice"}]}
    right = {"data": [{"id": 1, "score": 10}]}

    result = call_component(data_join, left, right, join_type="inner", join_keys="left.customer_id = right.id")

    assert result["join_stats"]["left_key"] == "customer_id"
    assert result["join_stats"]["right_key"] == "id"


def test_cross_join_produces_the_cartesian_product():
    result = call_component(data_join, LEFT, RIGHT, join_type="cross", join_keys="")

    assert len(result["data"]) == len(LEFT["data"]) * len(RIGHT["data"])


def test_unknown_join_key_raises():
    with pytest.raises(ValueError, match="not found"):
        call_component(data_join, LEFT, RIGHT, join_type="inner", join_keys="nope")


def test_missing_dataset_raises():
    with pytest.raises(ValueError, match="Both datasets"):
        call_component(data_join, {"data": []}, RIGHT, join_type="inner", join_keys="id")
