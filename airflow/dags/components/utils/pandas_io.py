"""Shared helper for turning a pandas frame into JSON-safe records."""

from __future__ import annotations

from typing import Any, Dict, List

import pandas as pd


def to_records(frame: pd.DataFrame) -> List[Dict[str, Any]]:
    """Convert a frame to row dictionaries, with every missing value as ``None``.

    pandas 3 no longer upcasts a column's dtype to hold a literal ``None`` passed to ``where`` or
    ``mask`` - a missing value in a numeric or string-backed column keeps its internal NaN
    sentinel instead. Casting to plain ``object`` first is what makes the substitution stick.
    """
    frame = frame.astype(object)
    frame = frame.where(frame.notna(), None)
    return frame.to_dict(orient="records")
