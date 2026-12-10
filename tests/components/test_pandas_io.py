"""Pins the pandas 3 behaviour ``to_records`` exists to work around.

``DataFrame.where(df.notna(), None)`` alone no longer upcasts a numeric or string-backed column to
hold a literal ``None`` in pandas 3 - a missing value keeps its NaN sentinel instead of becoming
``None``. If a future pandas upgrade changes that back, these tests catch it either way: they
assert on the outcome (``None``), not on the mechanism.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from components.utils.pandas_io import to_records


def test_missing_numeric_value_becomes_none():
    frame = pd.DataFrame({"n": [1.0, np.nan, 3.0]})
    assert to_records(frame) == [{"n": 1.0}, {"n": None}, {"n": 3.0}]


def test_missing_string_value_becomes_none():
    frame = pd.DataFrame({"s": ["a", None, "c"]})
    assert to_records(frame) == [{"s": "a"}, {"s": None}, {"s": "c"}]


def test_a_frame_with_no_missing_values_is_unchanged():
    frame = pd.DataFrame({"a": [1, 2], "b": ["x", "y"]})
    assert to_records(frame) == [{"a": 1, "b": "x"}, {"a": 2, "b": "y"}]
