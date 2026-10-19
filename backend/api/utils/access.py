"""Which workflow a request is about, and what the caller may do to it.

A workflow is named by its name, and by its owner when it is not the caller's own: `?owner=<id>`. The
database only shows a workflow that is not the caller's if it has been shared with them, so a name
that was not shared is as missing as one that never existed, and the caller's role is read from the
sharing entry the database showed them. Anything a collaborator does to the workflow afterwards is
checked against that role here, and against the policies in the database as well.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from fastapi import HTTPException, Query, status

from api.services.workflows import StoreError, WorkflowNotFound, WorkflowStore
from api.utils.auth import CurrentUser
from api.utils.workflow_roles import Role, can

UUID_PATTERN = r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
_UUID = re.compile(UUID_PATTERN)


def owner_query() -> str | None:
    """The `owner` parameter of a route that a collaborator may use."""
    return Query(None, pattern=UUID_PATTERN, description="The workflow's owner, when it is not the caller's own")


@dataclass(frozen=True)
class Access:
    row: dict
    owner_id: str
    role: Role

    @property
    def is_owner(self) -> bool:
        return self.role is Role.OWNER

    def require(self, capability: str) -> None:
        """Refuse, saying so, a caller whose role does not allow this. They already know it exists."""
        if not can(self.role, capability):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have permission to do that with this workflow")


def role_of(row: dict, user: CurrentUser) -> Role | None:
    """The caller's role on a row the database showed them, or None if the row does not name them."""
    if row.get("user_id") == user.id:
        return Role.OWNER
    mine = user.email.lower()
    for entry in row.get("workflow_collaborators") or []:
        if str(entry.get("email", "")).lower() == mine:
            try:
                return Role(entry.get("role"))
            except ValueError:
                return None
    return None


async def resolve(store: WorkflowStore, user: CurrentUser, slug: str, owner: str | None = None) -> Access:
    """The workflow the caller means, with their role on it; 404 if it is not theirs and not shared with them."""
    if owner is not None and not _UUID.fullmatch(owner):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "owner must be an id")
    try:
        row = await store.get(user, slug, owner.lower() if owner else None)
    except WorkflowNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Workflow not found") from exc
    except StoreError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "The workflow store is unavailable") from exc

    role = role_of(row, user)
    if role is None or not row.get("user_id"):
        # The database showed it to them, so this is not expected; a second line, not the first.
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Workflow not found")
    return Access(row=row, owner_id=row["user_id"], role=role)
