"""When a workflow is to run: now, once at a chosen time, or repeatedly.

The schedule of a workflow is two fields of its definition, `schedule` and `start_date`, and the
editor only ever produces three combinations of them. Naming the three keeps the rest of the code
from re-reading the fields, and refuses the combinations that do not mean anything.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from api.utils.dag_factory import DagValidationError, parse_start_date

Mode = Literal["now", "later", "recurring"]

ONCE = "@once"


class ScheduleRejected(ValueError):
    """The schedule asked for cannot be honoured, and why, in words for the person who asked."""


def execution_mode(schedule: str | None, start_date: str | None, *, now: datetime | None = None) -> Mode:
    """No schedule is a run now; `@once` is one run at the start date; anything else repeats."""
    schedule = (schedule or "").strip()
    if not schedule:
        return "now"
    if schedule != ONCE:
        return "recurring"

    if not start_date:
        raise ScheduleRejected("Choose the date and time the workflow should run")
    try:
        moment = parse_start_date(start_date)
    except DagValidationError as exc:
        raise ScheduleRejected(str(exc)) from exc
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    if moment <= (now or datetime.now(timezone.utc)):
        raise ScheduleRejected("That time has already passed")
    return "later"
