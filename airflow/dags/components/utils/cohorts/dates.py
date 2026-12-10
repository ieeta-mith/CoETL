"""Date parsing shared by the cohort rules.

Cohort exports carry dates as text in whichever format the source system used, so every rule that
compares two dates first has to normalise them. One parser, tried against a known list of
formats, keeps that behaviour identical everywhere instead of drifting between rule sets.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Optional

from components.utils.cohorts.sah_constants import DATE_FORMAT

# Tried in order. Extend when a cohort turns up carrying something else.
KNOWN_FORMATS = ("%d-%b-%y", "%m/%d/%Y", "%Y-%m-%d")


def parse_date(value: object) -> Optional[datetime]:
    """Parse a cohort date, or return ``None`` if it is missing or in an unknown format."""
    if isinstance(value, datetime):
        return value
    if not isinstance(value, str):
        return None
    for date_format in KNOWN_FORMATS:
        try:
            return datetime.strptime(value.strip(), date_format)
        except ValueError:
            continue
    return None


def to_standard_format(value: object) -> Optional[str]:
    """Normalise a cohort date to ``DATE_FORMAT``, or return ``None`` if it cannot be parsed."""
    parsed = parse_date(value)
    return None if parsed is None else parsed.strftime(DATE_FORMAT)


def difference(initial_date: object, final_date: object) -> Optional[timedelta]:
    """Return ``initial_date - final_date``, or ``None`` if either cannot be parsed."""
    initial = parse_date(initial_date)
    final = parse_date(final_date)
    if initial is None or final is None:
        return None
    return initial - final
