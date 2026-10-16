"""The components a workflow may name.

A workflow names its tasks by `type`, `subtype` and label, and the compiler turns those into an
import and a call in a file the scheduler runs. Left to the compiler alone, any importable name
under the components package would do - including the helper functions and private functions that
sit next to the tasks, which would then run with the caller's arguments every time the scheduler
parses the file. So a workflow is only accepted if every task names one of the components the
editor offers. Components that exist but are not on this list are not reachable from a workflow.

This list is the editor's registry as the API sees it, and it has to move with it: a test reads the
registry file and fails when the two differ.
"""

from __future__ import annotations

from typing import Optional

# (type, subtype, label), each in the form the compiler derives from the editor's text: lower case,
# with spaces and hyphens as underscores.
COMPONENTS: frozenset[tuple[str, Optional[str], str]] = frozenset(
    {
        ("extraction", None, "csv"),
        ("transformation", "cohorts", "to_key_value"),
        ("transformation", "cohorts", "harmonize"),
        ("transformation", "cohorts", "migrate"),
        ("loading", "postgres", "create_connection"),
        ("loading", "postgres", "create_table"),
        ("loading", "postgres", "write_to_db"),
    }
)


def normalise(value: str | None) -> str | None:
    """The form the compiler gives a name: what the editor shows, as a module name."""
    if value is None or not value.strip():
        return None
    return value.strip().replace(" ", "_").replace("-", "_").lower()


def is_known(task_type: str, subtype: str | None, label: str) -> bool:
    return (normalise(task_type), normalise(subtype), normalise(label)) in COMPONENTS
