"""Who a workflow is shared with, and the workflows shared with the caller.

A person is shared with by email address and a role. Nothing here looks an address up, so nothing
here can say whether it has an account: sharing with an address that has none works, and gives
access the first time someone signs in with it. Whoever may manage who has a role - the owner, and for
an organization's workflow its creator, its owner and admins and its managers - manages the list; an
invitee can see their own entry and give it up. A workflow of an organization is shared only with
people who belong to the organization.
"""

from __future__ import annotations

import logging
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Request, status
from pydantic import BaseModel, EmailStr, field_validator

from api.services.workflows import (
    CollaboratorExists,
    CollaboratorNotAllowed,
    CollaboratorNotFound,
    StoreError,
    TooManyCollaborators,
    WorkflowStore,
)
from api.utils.access import owner_query, resolve, standing_of
from api.utils.auth import CurrentUser, get_current_user
from api.utils.workflow_roles import GRANTABLE

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["sharing"])

SLUG = Path(pattern=r"^[a-z0-9_]{1,100}$", description="The workflow's name as it appears in its DAG id")
ENTRY = Path(ge=1, le=2**53, description="An entry in a workflow's sharing list")

GrantableRole = Literal["editor", "executor", "analyst", "viewer"]
assert {role.value for role in GRANTABLE} == set(GrantableRole.__args__)  # the database's list, and ours


def get_store(request: Request) -> WorkflowStore:
    return request.app.state.workflows


class Invitation(BaseModel):
    email: EmailStr
    role: GrantableRole

    @field_validator("email")
    @classmethod
    def lowered(cls, value: str) -> str:
        # An address is compared in lower case everywhere, so that is how it is kept.
        return value.lower()


class RoleChange(BaseModel):
    role: GrantableRole


NOT_ALLOWED = (
    "That address cannot be given this role on this workflow: it has to belong to the organization, "
    "and a viewer of the organization can only view"
)


def _entry(entry: dict) -> dict:
    return {key: entry.get(key) for key in ("id", "email", "role", "created_at")}


def _unavailable(exc: Exception) -> HTTPException:
    return HTTPException(status.HTTP_502_BAD_GATEWAY, "The workflow store is unavailable")


@router.get("/shared")
async def shared_with_me(
    user: CurrentUser = Depends(get_current_user), store: WorkflowStore = Depends(get_store)
) -> list[dict]:
    """The workflows other people have shared with the caller, with who shared them and the caller's role."""
    try:
        rows = await store.list_shared(user)
    except StoreError as exc:
        raise _unavailable(exc) from exc

    shared = []
    for row in rows:
        held = standing_of(row, user)
        collaborators = row.get("workflow_collaborators") or []
        mine = next(
            (e for e in collaborators if str(e.get("email", "")).lower() == user.email.lower()),
            None,
        )
        if held is None or mine is None:
            continue
        sees_runs = held.can("logs")
        shared.append(
            {
                **{key: row.get(key) for key in ("id", "name", "slug", "last_edit")},
                # How it last ran is part of its execution logs, which not every role may see.
                "status": row.get("status") if sees_runs else None,
                "last_run": row.get("last_run") if sees_runs else None,
                "owner_id": row.get("namespace_id") or row["user_id"],
                "shared_by": mine.get("invited_by_email"),
                "entry_id": mine.get("id"),
                "role": held.role.value,
                "permissions": held.permissions(),
            }
        )
    return shared


@router.get("/workflows/{slug}/collaborators")
async def list_collaborators(
    slug: str = SLUG,
    owner: str | None = owner_query(),
    user: CurrentUser = Depends(get_current_user),
    store: WorkflowStore = Depends(get_store),
) -> dict:
    access = await resolve(store, user, slug, owner)
    access.require("share")
    return {"collaborators": [_entry(e) for e in access.row.get("workflow_collaborators") or []]}


@router.post("/workflows/{slug}/collaborators", status_code=status.HTTP_201_CREATED)
async def add_collaborator(
    invitation: Invitation,
    slug: str = SLUG,
    owner: str | None = owner_query(),
    user: CurrentUser = Depends(get_current_user),
    store: WorkflowStore = Depends(get_store),
) -> dict:
    """Share a workflow with an address. The address is not looked up, and nothing is sent to it."""
    access = await resolve(store, user, slug, owner)
    access.require("share")
    if invitation.email == user.email.lower():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "You cannot give yourself a role on this workflow")
    try:
        entry = await store.add_collaborator(user, access.row["id"], invitation.email, invitation.role)
    except CollaboratorExists as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "This workflow is already shared with that address") from exc
    except CollaboratorNotAllowed as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, NOT_ALLOWED) from exc
    except TooManyCollaborators as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "A workflow can be shared with at most 50 people"
        ) from exc
    except StoreError as exc:
        raise _unavailable(exc) from exc
    logger.info("Shared workflow %s of namespace %s as %s", slug, access.owner_id, invitation.role)
    return _entry(entry)


@router.put("/workflows/{slug}/collaborators/{entry}")
async def change_role(
    change: RoleChange,
    slug: str = SLUG,
    entry: int = ENTRY,
    owner: str | None = owner_query(),
    user: CurrentUser = Depends(get_current_user),
    store: WorkflowStore = Depends(get_store),
) -> dict:
    access = await resolve(store, user, slug, owner)
    access.require("share")
    try:
        updated = await store.set_collaborator_role(user, access.row["id"], entry, change.role)
    except CollaboratorNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such entry") from exc
    except CollaboratorNotAllowed as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, NOT_ALLOWED) from exc
    except StoreError as exc:
        raise _unavailable(exc) from exc
    logger.info("Changed a role on workflow %s of namespace %s to %s", slug, access.owner_id, change.role)
    return _entry(updated)


@router.delete("/workflows/{slug}/collaborators/{entry}")
async def remove_collaborator(
    slug: str = SLUG,
    entry: int = ENTRY,
    owner: str | None = owner_query(),
    user: CurrentUser = Depends(get_current_user),
    store: WorkflowStore = Depends(get_store),
) -> dict[str, str]:
    """Whoever manages the roles takes access back from anyone; a collaborator gives up their own."""
    access = await resolve(store, user, slug, owner)
    if not access.can("share"):
        mine = [e for e in access.row.get("workflow_collaborators") or [] if e.get("id") == entry]
        if not mine:
            # Not their entry, so as far as they can tell there is no such entry.
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No such entry")
    try:
        await store.remove_collaborator(user, access.row["id"], entry)
    except CollaboratorNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such entry") from exc
    except StoreError as exc:
        raise _unavailable(exc) from exc
    logger.info("Ended sharing of workflow %s of namespace %s", slug, access.owner_id)
    return {"status": "success"}
