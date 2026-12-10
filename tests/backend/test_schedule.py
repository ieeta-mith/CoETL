"""Reading a workflow's schedule as one of the three ways it can run."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from api.utils.schedule import ScheduleRejected, execution_mode

NOW = datetime(2026, 10, 19, 12, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize("schedule", [None, "", "   "])
def test_no_schedule_is_a_run_now(schedule):
    assert execution_mode(schedule, None, now=NOW) == "now"


@pytest.mark.parametrize("schedule", ["0 9 * * 1-5", "*/15 * * * *", "@daily", "@hourly"])
def test_anything_else_repeats(schedule):
    assert execution_mode(schedule, None, now=NOW) == "recurring"


def test_a_repeating_schedule_may_begin_later():
    assert execution_mode("0 9 * * *", "2027-01-01", now=NOW) == "recurring"


@pytest.mark.parametrize("start", ["2026-10-19T12:01", "2026-10-19T15:00:00+02:00", "2026-10-20", "2026-10-19T12:01:00Z"])
def test_once_with_a_time_to_come_is_later(start):
    assert execution_mode("@once", start, now=NOW) == "later"


@pytest.mark.parametrize("start", ["2026-10-19T12:00", "2026-10-19T13:00:00+02:00", "2026-10-18", "2020-01-01T00:00"])
def test_once_at_a_time_that_has_passed_is_refused(start):
    with pytest.raises(ScheduleRejected, match="already passed"):
        execution_mode("@once", start, now=NOW)


def test_once_without_a_time_is_refused():
    with pytest.raises(ScheduleRejected, match="Choose"):
        execution_mode("@once", None, now=NOW)


def test_once_at_something_that_is_not_a_time_is_refused():
    with pytest.raises(ScheduleRejected):
        execution_mode("@once", "next tuesday", now=NOW)
