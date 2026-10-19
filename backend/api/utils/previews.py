"""A bounded look at what a task returned.

A task hands its result to the next one as JSON, and what it returns is a user's data, with no size
of its own: a CSV of a few megabytes is a list of thousands of rows. The history page wants to show
that a task produced something, and what it looks like, not to carry the whole of it to a browser.
So the result is cut down here, on the server, to a few rows of a few columns of cells that fit on a
line, together with how much was left out.

Nothing in this module logs: a preview is a piece of the data, and data does not go in a log.
"""

from __future__ import annotations

import json
from typing import Any

MAX_ROWS = 50
MAX_COLUMNS = 40
MAX_CELL = 200
MAX_TEXT = 2000
MAX_ENTRIES = 20
MAX_DEPTH = 3


def _cell(value: Any) -> Any:
    """A cell as a person can read it on one line: scalars as they are, anything else as JSON."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    text = value if isinstance(value, str) else json.dumps(value, default=str, ensure_ascii=False)
    return text if len(text) <= MAX_CELL else text[:MAX_CELL] + "…"


def _is_table(value: Any) -> bool:
    return isinstance(value, list) and bool(value) and all(isinstance(row, dict) for row in value[:MAX_ROWS])


def _table(rows: list[dict]) -> dict:
    columns: list[str] = []
    for row in rows[:MAX_ROWS]:
        for key in row:
            if key not in columns:
                columns.append(str(key))
    shown = columns[:MAX_COLUMNS]
    return {
        "kind": "table",
        "columns": shown,
        "rows": [[_cell(row.get(column)) for column in shown] for row in rows[:MAX_ROWS]],
        "total_rows": len(rows),
        "hidden_columns": len(columns) - len(shown),
    }


def _text(value: Any) -> dict:
    text = value if isinstance(value, str) else json.dumps(value, default=str, ensure_ascii=False, indent=2)
    return {"kind": "text", "text": text[:MAX_TEXT], "truncated": len(text) > MAX_TEXT}


def preview(value: Any, *, depth: int = 0) -> dict:
    """What `value` looks like, in a size that does not depend on how large it is.

    A list of records is a table, a mapping is its entries each previewed (a loader's `{"person":
    [...], "observation": [...]}` is two tables), and anything else is its text, cut short.
    """
    if value is None:
        return {"kind": "empty"}
    if _is_table(value):
        return _table(value)
    if isinstance(value, dict) and value and depth < MAX_DEPTH:
        keys = list(value)
        return {
            "kind": "mapping",
            "entries": {str(key): preview(value[key], depth=depth + 1) for key in keys[:MAX_ENTRIES]},
            "hidden_entries": max(0, len(keys) - MAX_ENTRIES),
        }
    return _text(value)
