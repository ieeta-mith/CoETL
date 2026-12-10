"""What each role may do to a workflow, as one table.

This is the workflow-level permission table of the platform's specification, row for row (with one
correction to it, made by its author: downloading results is not open to every role): a role's
capabilities are exactly the rows it is ticked on. Everything a collaborator can do to a workflow they
do not own is decided here, so it can be read, and tested against the specification, as one.

* **view** - view the workflow's structure: its tasks and how they connect.
* **logs** - access execution logs: the history of its runs and how each task went.
* **results** - view sensitive data: what a task returned, which is the data the workflow worked on.
* **run** - execute the workflow, now or on a schedule, and pause or resume that schedule.
* **parameters** - modify the values the tasks run with. Not their number, kind or order.
* **structure** - edit the structure: add, remove and reorder tasks.
* **copy** - copy or fork it under their own name. A copy is theirs alone and runs with their
  connections and their files.
* **download_results** - download a workflow's results. That is the same data as viewing it, so it goes
  with the right to execute the workflow and to see what it returned, not with the right to see its
  structure.
* **delete**, **share** - delete the workflow, manage who it is shared with: the owner's alone.

The owner is not a grantable role: it is whoever made the workflow.
"""

from __future__ import annotations

from enum import Enum


class Role(str, Enum):
    OWNER = "owner"
    EDITOR = "editor"
    EXECUTOR = "executor"
    ANALYST = "analyst"
    VIEWER = "viewer"


# The roles an owner can give. The database refuses any other.
GRANTABLE = (Role.EDITOR, Role.EXECUTOR, Role.ANALYST, Role.VIEWER)

CAPABILITIES = (
    "view", "logs", "results", "run", "parameters", "structure", "copy", "download_results", "delete", "share",
)

_GRANTS: dict[Role, frozenset[str]] = {
    Role.OWNER: frozenset(CAPABILITIES),
    Role.EDITOR: frozenset({"view", "logs", "results", "run", "parameters", "structure", "copy", "download_results"}),
    Role.EXECUTOR: frozenset({"view", "logs", "results", "run", "parameters", "download_results"}),
    Role.ANALYST: frozenset({"view", "copy"}),
    Role.VIEWER: frozenset({"view"}),
}


def can(role: Role | None, capability: str) -> bool:
    """Whether a role may do something. No role - not a collaborator - may do nothing."""
    if capability not in CAPABILITIES:
        raise ValueError(f"Unknown capability {capability!r}")
    return role is not None and capability in _GRANTS[role]


def permissions(role: Role | None) -> dict[str, bool]:
    """Every capability and whether the role has it, for a page to show or hide what it offers."""
    return {capability: can(role, capability) for capability in CAPABILITIES}
