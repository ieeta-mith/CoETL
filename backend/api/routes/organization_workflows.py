"""The workflows that belong to organizations the caller has a way into.

An organization's workflow is shown to its owner and admins, to the person who made it, to the managers
of the organization, and to anyone given a role on it. The list is whatever the database shows the
caller, and what the caller may do with each is worked out from the role the database showed them and
their place in the organization.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status

from api.services.workflows import StoreError, WorkflowStore
from api.utils.access import standing_of
from api.utils.auth import CurrentUser, get_current_user

router = APIRouter(prefix="/api", tags=["workflows"])


def get_store(request: Request) -> WorkflowStore:
    return request.app.state.workflows


@router.get("/organization-workflows")
async def organization_workflows(
    user: CurrentUser = Depends(get_current_user), store: WorkflowStore = Depends(get_store)
) -> list[dict]:
    """Each workflow with the organization it belongs to, the caller's role on it and what that allows."""
    try:
        rows = await store.list_organization(user)
    except StoreError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "The workflow store is unavailable") from exc

    listed = []
    for row in rows:
        held = standing_of(row, user)
        organization = row.get("organizations")
        if held is None or not organization:
            continue
        sees_runs = held.can("logs")
        listed.append(
            {
                **{key: row.get(key) for key in ("id", "name", "slug", "last_edit")},
                # How it last ran is part of its execution logs, which not every role may access.
                "status": row.get("status") if sees_runs else None,
                "last_run": row.get("last_run") if sees_runs else None,
                "owner_id": row.get("namespace_id") or organization.get("id"),
                "created_by": row.get("user_id"),
                "organization": {"id": organization.get("id"), "name": organization.get("name")},
                "deletion_requested_at": row.get("deletion_requested_at"),
                "role": held.role.value,
                "permissions": held.permissions(),
            }
        )
    return listed
