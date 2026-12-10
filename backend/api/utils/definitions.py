"""Whether a submitted workflow changes the structure of the stored one, or only its values.

Someone who may modify a workflow's parameters but not its structure submits the whole workflow, as
the editor does, so what they submitted has to be checked against what is stored: the same tasks, of
the same kind, in the same order, wired the same way, with the same fields. Only the values in those
fields may differ. The schedule is not part of the structure.
"""

from __future__ import annotations

from typing import Any

from api.utils.task_catalog import normalise


def _shape(tasks: Any) -> list[tuple] | None:
    """What identifies each task apart from the values in its fields, or None if it is not a task list."""
    if not isinstance(tasks, list):
        return None
    shape = []
    for task in tasks:
        if not isinstance(task, dict):
            return None
        fields = tuple(
            item.get("name") for item in (task.get("config") or []) if isinstance(item, dict)
        )
        shape.append(
            (
                task.get("id"),
                normalise(task.get("type")),
                normalise(task.get("subtype")),
                normalise(task.get("content")),
                tuple(task.get("dependencies") or []),
                fields,
            )
        )
    return shape


def same_structure(stored: dict, submitted: dict) -> bool:
    """True if `submitted` has the tasks `stored` has, and differs from it in values and schedule at most.

    Both are compared as they are stored, with a database connection's details already taken out.
    """
    before, after = _shape(stored.get("tasks")), _shape(submitted.get("tasks"))
    return before is not None and before == after
