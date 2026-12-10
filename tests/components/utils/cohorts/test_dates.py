"""Tests for the shared cohort date parser."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from components.utils.cohorts import dates


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("04-Mar-19", datetime(2019, 3, 4)),
        ("03/04/2019", datetime(2019, 3, 4)),
        ("2019-03-04", datetime(2019, 3, 4)),
        ("  2019-03-04  ", datetime(2019, 3, 4)),
    ],
    ids=["day-month-year", "US slashes", "ISO", "padded with whitespace"],
)
def test_parses_the_formats_cohorts_arrive_in(value, expected):
    assert dates.parse_date(value) == expected


@pytest.mark.parametrize(
    "value",
    ["", "not a date", "31-02-2019", None, float("nan"), 20190304],
    ids=["empty", "free text", "impossible date", "missing", "NaN", "a number"],
)
def test_anything_unparseable_is_no_date(value):
    assert dates.parse_date(value) is None


def test_a_datetime_is_already_parsed():
    moment = datetime(2019, 3, 4)

    assert dates.parse_date(moment) is moment


def test_normalises_to_one_format():
    assert dates.to_standard_format("2019-03-04") == "04-03-2019"


def test_normalising_something_unparseable_gives_nothing():
    assert dates.to_standard_format("not a date") is None


def test_measures_the_interval_between_two_dates():
    assert dates.difference("2019-03-04", "2018-03-04") == timedelta(days=365)


def test_the_interval_is_signed():
    assert dates.difference("2018-03-04", "2019-03-04") == timedelta(days=-365)


@pytest.mark.parametrize(
    ("initial", "final"),
    [("not a date", "2019-03-04"), ("2019-03-04", None)],
    ids=["unparseable start", "missing end"],
)
def test_an_interval_needs_both_ends(initial, final):
    assert dates.difference(initial, final) is None
