"""Keep a path a workflow supplies inside the directory a component is allowed to use.

A workflow is composed by a user, and the values it carries - including every file name and
destination - reach the components as plain strings. A component that opens one as given will
read any file the worker can read, among them the credentials in its own environment and the
password file the orchestrator keeps, or write wherever the worker can write. So each component
resolves such a value against a directory it is allowed to use, and refuses what lands outside.

`..` and symbolic links are resolved before the check, and an absolute path is allowed only if it
already points inside the directory.
"""

from __future__ import annotations

import os


def resolve_within(root: str, name: str) -> str:
    """Return `name` resolved against `root`, or raise if it ends up anywhere else."""
    if not isinstance(name, str) or not name.strip() or "\x00" in name:
        raise ValueError("A file path is required")

    base = os.path.realpath(root)
    candidate = os.path.realpath(os.path.join(base, name))
    if os.path.commonpath([base, candidate]) != base:
        raise ValueError("File path is outside the directory this component may use")
    return candidate
