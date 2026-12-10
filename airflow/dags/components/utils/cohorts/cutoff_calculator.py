"""Derive cut-off and abnormality rows from a measurement.

Several biomarkers are only interpretable against a threshold: an amyloid beta value on its own
says nothing, the same value below the assay's cut-off says "abnormal". For those variables this
emits two extra rows next to the measurement - one recording the cut-off that was applied, one
recording whether the measurement was abnormal under it.

The thresholds themselves are not here. They are cohort-specific, so the caller passes them in;
see ``ad_hoc.CUT_OFFS`` for the set one cohort uses.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from components.utils.cohorts.sah_constants import NO, YES

logger = logging.getLogger(__name__)

# Source concept -> the cut-off and abnormality concepts derived from it.
CUTOFF_RELATIONS: Dict[str, Dict[str, str]] = {
    "2000000070": {
        "cutOff": "2000000297",
        "cutOffName": "Amyloid Beta 1-42 Cut-off",
        "abnormal": "2000000071",
        "abnormalName": "Amyloid Beta 1-42 Abnormal",
    },
    "2000000073": {
        "cutOff": "2000000463",
        "cutOffName": "Phosphorylated Tau Cut-off",
        "abnormal": "2000000074",
        "abnormalName": "Phosphorylated Tau Abnormal",
    },
    "2000000075": {
        "cutOff": "2000000298",
        "cutOffName": "Total Tau Cut-off",
        "abnormal": "2000000076",
        "abnormalName": "Total Tau Abnormal",
    },
    "2000000168": {
        "cutOff": "2000000310",
        "cutOffName": "MTA Bilateral Abnormal Cut-off",
        "abnormal": "2000000169",
        "abnormalName": "MTA Bilateral Abnormal",
    },
    # Abnormality without a cut-off row: the threshold is fixed rather than assay-dependent.
    "2000000121": {
        "cutOff": "",
        "cutOffName": "",
        "abnormal": "2000000122",
        "abnormalName": "HDS Abnormal",
    },
}


def calculate(
    row_data: Dict[str, Any],
    variable_concept: str,
    cut_offs: Dict[str, Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Return the cut-off and abnormality rows derived from ``row_data``, if any apply."""
    relation = CUTOFF_RELATIONS.get(variable_concept)
    if relation is None:
        return []

    row = dict(row_data)

    if relation["cutOff"] in cut_offs:
        rule = cut_offs[relation["cutOff"]]
        if "conditionalMethod" in rule:
            # The threshold depends on the row itself - typically on when the sample was taken.
            operator, value = rule["conditionalMethod"](row)
            if value is None:
                return []
        else:
            operator, value = rule["operator"], rule["value"]

        derived = [
            _cut_off_row(dict(row), relation, operator, value),
            _abnormal_row(dict(row), relation, operator, value),
        ]
        return [derived_row for derived_row in derived if derived_row is not None]

    if relation["abnormal"] in cut_offs:
        # A fixed threshold, so there is no cut-off row to record - only the verdict.
        rule = cut_offs[relation["abnormal"]]
        abnormal = _abnormal_row(dict(row), relation, rule["operator"], rule["value"])
        return [] if abnormal is None else [abnormal]

    return []


def _cut_off_row(
    row: Dict[str, Any],
    relation: Dict[str, str],
    operator: str,
    value: Any,
) -> Dict[str, Any]:
    """Build the row recording which cut-off was applied."""
    row["Variable"] = relation["cutOffName"]
    row["VariableConcept"] = relation["cutOff"]
    row["Measure"] = "Calculated automatically"
    row["MeasureNumber"] = None
    row["MeasureString"] = f"{operator}{value}"
    return row


def _abnormal_row(
    row: Dict[str, Any],
    relation: Dict[str, str],
    operator: str,
    cut_off_value: Any,
) -> Optional[Dict[str, Any]]:
    """Build the row recording whether the measurement is abnormal, or ``None`` if it cannot be decided."""
    if operator not in (">", "<"):
        logger.warning(
            "Abnormality not derived for %s: operator %r is not recognised",
            relation["abnormalName"],
            operator,
        )
        return None

    try:
        measure = float(row["Measure"])
        threshold = float(cut_off_value)
    except (KeyError, TypeError, ValueError):
        logger.warning(
            "Abnormality not derived for %s: the measure is not numeric",
            relation["abnormalName"],
        )
        return None

    row["Variable"] = relation["abnormalName"]
    row["VariableConcept"] = relation["abnormal"]
    row["Measure"] = "Calculated automatically"
    row["MeasureNumber"] = None
    row["MeasureConcept"] = YES if (measure > threshold if operator == ">" else measure < threshold) else NO
    return row
