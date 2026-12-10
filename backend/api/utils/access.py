"""Which workflow a request is about, and what the caller may do to it.

A workflow is named by its name, and by whose namespace it is in when that is not the caller's own:
`?owner=<id>`, a person's for one shared with the caller or an organization's for one of its workflows.
The database only shows a workflow that is not the caller's if they have a way into it, so a name
they have no way into is as missing as one that never existed. What the caller may do with it is read
from what the database showed them - the role they were given on it, and their place in the
organization it belongs to - and anything they do afterwards is checked against that here, and
against the policies in the database as well.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from fastapi import HTTPException, Query, Request, status

from api.services.organizations import OrganizationNotFound
from api.services.organizations import StoreError as OrganizationStoreError
from api.services.workflows import StoreError, WorkflowNotFound, WorkflowStore
from api.utils.auth import CurrentUser
from api.utils.organization_roles import Role as OrganizationRole
from api.utils.organization_roles import can as organization_can
from api.utils.workflow_roles import Role
from api.utils.workflow_standing import Standing, standing

UUID_PATTERN = r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
_UUID = re.compile(UUID_PATTERN)


OWNER_CONNECTIONS = "Only the owner can change a database connection"
ORGANIZATION_CONNECTIONS = "Only the organization's owner and admins can change a database connection"


def owner_query() -> str | None:
    """The `owner` parameter of a route that a collaborator may use."""
    return Query(
        None,
        pattern=UUID_PATTERN,
        description=(
            "Whose namespace the workflow is in, when it is not the caller's own: a person's or an organization's"
        ),
    )


def organization_query() -> str | None:
    """The `organization` parameter of a route that makes something for an organization instead of the caller."""
    return Query(None, pattern=UUID_PATTERN, description="Make it the organization's rather than the caller's own")


@dataclass(frozen=True)
class Access:
    row: dict
    # Whose namespace the workflow is in: its DAG, its connections and its files are named from this.
    owner_id: str
    standing: Standing

    @property
    def role(self) -> Role:
        return self.standing.role

    @property
    def organization(self) -> dict | None:
        return self.row.get("organizations") or None

    def can(self, capability: str) -> bool:
        return self.standing.can(capability)

    @property
    def connections_refusal(self) -> str | None:
        """Why the caller may not set up a database connection for this workflow, or None if they may."""
        if self.standing.set_connections:
            return None
        return ORGANIZATION_CONNECTIONS if self.organization else OWNER_CONNECTIONS

    def require(self, capability: str) -> None:
        """Refuse, saying so, a caller whose role does not allow this. They already know it exists."""
        if not self.can(capability):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have permission to do that with this workflow")


def organization_role_of(organization: dict | None, user: CurrentUser) -> OrganizationRole | None:
    """The caller's place in an organization the database showed them, or None if it does not name them."""
    if not organization:
        return None
    if organization.get("owner_id") == user.id:
        return OrganizationRole.OWNER
    mine = user.email.lower()
    for entry in organization.get("organization_members") or []:
        if str(entry.get("email", "")).lower() == mine:
            try:
                return OrganizationRole(entry.get("role"))
            except ValueError:
                return None
    return None


def standing_of(row: dict, user: CurrentUser) -> Standing | None:
    """The caller's standing on a row the database showed them, or None if the row gives them none."""
    given = None
    mine = user.email.lower()
    for entry in row.get("workflow_collaborators") or []:
        if str(entry.get("email", "")).lower() == mine:
            try:
                given = Role(entry.get("role"))
            except ValueError:
                given = None
            break
    organization = row.get("organizations") or None
    return standing(
        creator=row.get("user_id") == user.id,
        organization_role=organization_role_of(organization, user),
        given=given,
        in_organization=row.get("organization_id") is not None,
    )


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

    held = standing_of(row, user)
    namespace = row.get("namespace_id") or row.get("user_id")
    if held is None or not namespace:
        # The database showed it to them, so this is not expected; a second line, not the first.
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Workflow not found")
    return Access(row=row, owner_id=namespace, standing=held)


async def organization_for_new(
    request: Request, user: CurrentUser, organization_id: str, capability: str = "create_workflows"
) -> OrganizationRole:
    """The caller's role in an organization they mean to make something for, if it lets them.

    404 if they are not in it - one they are not in is as missing as one that does not exist - and 403 if
    their role does not allow it. The database says the same when the write is made.
    """
    try:
        row = await request.app.state.organizations.get(user, organization_id.lower())
    except OrganizationNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Organization not found") from exc
    except OrganizationStoreError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "The organization store is unavailable") from exc

    role = organization_role_of(row, user)
    if role is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Organization not found")
    if not organization_can(role, capability):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have permission to do that in this organization")
    return role
