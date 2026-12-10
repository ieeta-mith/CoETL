"""Saved workflows, read and written as the signed-in user.

Every call is made with the caller's own token, so the policies on the table decide whose rows a
call can see or change; the filter on the owner here is a second line, not the first. This service
holds no database credential of its own, and never the service-role key.

What is stored is the workflow with its database connection details already taken out, so nothing
here can leak a password. Reading it back is not a licence to trust it: the same table can be
written to directly by its owner, so a definition is checked again before it is compiled.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

import httpx
from postgrest import AsyncPostgrestClient
from postgrest.exceptions import APIError

from api.utils.auth import CurrentUser

logger = logging.getLogger(__name__)

TABLE = "workflows"
DEFAULT_TIMEOUT = 15

# Not the definition: a list of workflows does not need every workflow's every task.
SUMMARY_COLUMNS = "id,name,slug,status,created_at,last_edit,last_run,organization_id"
# The organization a workflow belongs to, with the caller's own place in it (the database shows a
# person their own entry and, to those who manage people, everyone's): what the caller may do to an
# organization's workflow depends on it.
ORGANIZATION = "organizations(id,name,owner_id,organization_members!organization_id(email,role))"
# The creator, whose namespace it is in, and the sharing the caller is allowed to see: all of it for
# whoever manages it, their own entry for anyone else. Which of the two it is, is the database's to
# decide, not ours.
DETAIL_COLUMNS = (
    SUMMARY_COLUMNS
    + ",user_id,namespace_id,deletion_requested_at,definition,"
    + "workflow_collaborators(id,email,role,invited_by_email,created_at),"
    + ORGANIZATION
)
SHARED_COLUMNS = (
    SUMMARY_COLUMNS
    + ",user_id,namespace_id,deletion_requested_at,workflow_collaborators(id,email,role,invited_by_email),"
    + ORGANIZATION
)
SHARING_TABLE = "workflow_collaborators"

UNIQUE_VIOLATION = "23505"
CHECK_VIOLATION = "23514"
INSUFFICIENT_PRIVILEGE = "42501"


class WorkflowNotFound(LookupError):
    """The user has no workflow by that name. One they have no way into is indistinguishable from none."""


class WorkflowExists(ValueError):
    """The namespace already has a workflow whose name builds the same DAG id."""


class NotPermitted(PermissionError):
    """The database refused the change to someone whose standing does not allow it."""


class CollaboratorNotAllowed(ValueError):
    """The role cannot be given to that address on this workflow, because of who they are to it."""


class CollaboratorExists(ValueError):
    """That address already has a role on the workflow."""


class CollaboratorNotFound(LookupError):
    """There is no such entry on the workflow, or the caller has no say over it."""


class TooManyCollaborators(ValueError):
    """The workflow is already shared with as many people as it can be."""


class StoreError(RuntimeError):
    """The workflow store could not be reached, or refused the request."""


class WorkflowStore:
    def __init__(
        self,
        base_url: str,
        anon_key: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        self._url = f"{base_url.rstrip('/')}/rest/v1"
        self._anon_key = anon_key
        # One pool for the process; the credentials are set per request, never on the pool.
        self._http = httpx.AsyncClient(transport=transport, timeout=timeout)

    async def aclose(self) -> None:
        await self._http.aclose()

    def _table(self, user: CurrentUser):
        client = AsyncPostgrestClient(
            self._url,
            headers={
                "apikey": self._anon_key,
                "Authorization": f"Bearer {user.token}",
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
            http_client=self._http,
        )
        return client.from_(TABLE)

    @staticmethod
    def _failure(user: CurrentUser, action: str, exc: Exception) -> StoreError:
        # The type and the code, not the message: what the database says can repeat what was sent.
        logger.error(
            "Workflow store failed to %s for user %s: %s %s",
            action,
            user.id,
            type(exc).__name__,
            getattr(exc, "code", ""),
        )
        return StoreError(f"Could not {action}")

    async def list(self, user: CurrentUser) -> list[dict[str, Any]]:
        """The caller's own personal workflows."""
        try:
            response = await (
                self._table(user)
                .select(SUMMARY_COLUMNS)
                .eq("namespace_id", user.id)
                .order("last_edit", desc=True)
                .execute()
            )
        except (APIError, httpx.HTTPError) as exc:
            raise self._failure(user, "list workflows", exc) from exc
        return list(response.data)

    async def get(self, user: CurrentUser, slug: str, owner: str | None = None) -> dict[str, Any]:
        """A workflow of the caller's own, or of the namespace `owner` names: a person's whose workflow
        has been shared with them, or an organization they have a way into.

        The database shows the caller a workflow that is not theirs only if they have a way into it,
        so a name that is not shared is as missing as one that does not exist.
        """
        try:
            response = await (
                self._table(user)
                .select(DETAIL_COLUMNS)
                .eq("namespace_id", owner or user.id)
                .eq("slug", slug)
                .execute()
            )
        except (APIError, httpx.HTTPError) as exc:
            raise self._failure(user, "read a workflow", exc) from exc
        if not response.data:
            raise WorkflowNotFound(slug)
        return response.data[0]

    async def create(
        self,
        user: CurrentUser,
        name: str,
        slug: str,
        definition: dict[str, Any],
        organization_id: str | None = None,
    ) -> dict[str, Any]:
        """Save a workflow as the caller's own, or as an organization's they may make workflows in."""
        row: dict[str, Any] = {"user_id": user.id, "name": name, "slug": slug, "definition": definition}
        if organization_id is not None:
            row["organization_id"] = organization_id
        try:
            response = await self._table(user).insert(row).execute()
        except APIError as exc:
            if exc.code == UNIQUE_VIOLATION:
                raise WorkflowExists(slug) from exc
            if exc.code == INSUFFICIENT_PRIVILEGE:
                raise NotPermitted(slug) from exc
            raise self._failure(user, "save a workflow", exc) from exc
        except httpx.HTTPError as exc:
            raise self._failure(user, "save a workflow", exc) from exc
        return response.data[0]

    async def update(
        self, user: CurrentUser, slug: str, definition: dict[str, Any], owner: str | None = None
    ) -> dict[str, Any]:
        try:
            response = await (
                self._table(user)
                .update({"definition": definition})
                .eq("namespace_id", owner or user.id)
                .eq("slug", slug)
                .execute()
            )
        except (APIError, httpx.HTTPError) as exc:
            raise self._failure(user, "update a workflow", exc) from exc
        if not response.data:
            raise WorkflowNotFound(slug)
        return response.data[0]

    async def record_run(
        self,
        user: CurrentUser,
        slug: str,
        status: str,
        ran_at: datetime | None = None,
        owner: str | None = None,
    ) -> None:
        """Note how the latest run went. A label for the dashboard, never something to decide on."""
        values: dict[str, Any] = {"status": status}
        if ran_at is not None:
            values["last_run"] = ran_at.isoformat()
        try:
            response = await (
                self._table(user).update(values).eq("namespace_id", owner or user.id).eq("slug", slug).execute()
            )
        except (APIError, httpx.HTTPError) as exc:
            raise self._failure(user, "record a run", exc) from exc
        if not response.data:
            raise WorkflowNotFound(slug)

    async def delete(self, user: CurrentUser, slug: str, owner: str | None = None) -> None:
        try:
            response = await (
                self._table(user).delete().eq("namespace_id", owner or user.id).eq("slug", slug).execute()
            )
        except (APIError, httpx.HTTPError) as exc:
            raise self._failure(user, "delete a workflow", exc) from exc
        if not response.data:
            raise WorkflowNotFound(slug)

    async def set_deletion_requested(
        self, user: CurrentUser, slug: str, requested: bool, owner: str | None = None
    ) -> dict[str, Any]:
        """Ask for an organization's workflow to be deleted, or take the request back.

        The time is the database's: it is set to now whatever is sent here.
        """
        value = datetime.now().astimezone().isoformat() if requested else None
        try:
            response = await (
                self._table(user)
                .update({"deletion_requested_at": value})
                .eq("namespace_id", owner or user.id)
                .eq("slug", slug)
                .execute()
            )
        except APIError as exc:
            if exc.code == INSUFFICIENT_PRIVILEGE:
                raise NotPermitted(slug) from exc
            raise self._failure(user, "change a deletion request", exc) from exc
        except httpx.HTTPError as exc:
            raise self._failure(user, "change a deletion request", exc) from exc
        if not response.data:
            raise WorkflowNotFound(slug)
        return response.data[0]

    async def _others(self, user: CurrentUser, action: str, *, organizations: bool) -> list[dict[str, Any]]:
        query = self._table(user).select(SHARED_COLUMNS).neq("namespace_id", user.id)
        # An organization's workflow is named by the organization; everything else is a person's.
        query = query.filter("organization_id", "not.is" if organizations else "is", "null")
        try:
            response = await query.order("last_edit", desc=True).execute()
        except (APIError, httpx.HTTPError) as exc:
            raise self._failure(user, action, exc) from exc
        return list(response.data)

    async def list_shared(self, user: CurrentUser) -> list[dict[str, Any]]:
        """The workflows other people have shared with the caller, each with the caller's own entry."""
        return await self._others(user, "list shared workflows", organizations=False)

    async def list_organization(self, user: CurrentUser) -> list[dict[str, Any]]:
        """The organization workflows the caller has a way into, whichever organization they are in."""
        return await self._others(user, "list organization workflows", organizations=True)

    def _sharing(self, user: CurrentUser):
        client = AsyncPostgrestClient(
            self._url,
            headers={
                "apikey": self._anon_key,
                "Authorization": f"Bearer {user.token}",
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
            http_client=self._http,
        )
        return client.from_(SHARING_TABLE)

    async def add_collaborator(
        self, user: CurrentUser, workflow_id: int, email: str, role: str
    ) -> dict[str, Any]:
        try:
            response = await (
                self._sharing(user)
                .insert(
                    {
                        "workflow_id": workflow_id,
                        "email": email,
                        "role": role,
                        "invited_by_email": user.email.lower(),
                    }
                )
                .execute()
            )
        except APIError as exc:
            if exc.code == UNIQUE_VIOLATION:
                raise CollaboratorExists(email) from exc
            if exc.code == CHECK_VIOLATION and "at most" in (exc.message or ""):
                raise TooManyCollaborators() from exc
            if exc.code == CHECK_VIOLATION:
                raise CollaboratorNotAllowed() from exc
            raise self._failure(user, "share a workflow", exc) from exc
        except httpx.HTTPError as exc:
            raise self._failure(user, "share a workflow", exc) from exc
        return response.data[0]

    async def set_collaborator_role(
        self, user: CurrentUser, workflow_id: int, entry: int, role: str
    ) -> dict[str, Any]:
        try:
            response = await (
                self._sharing(user)
                .update({"role": role})
                .eq("workflow_id", workflow_id)
                .eq("id", entry)
                .execute()
            )
        except APIError as exc:
            if exc.code == CHECK_VIOLATION:
                raise CollaboratorNotAllowed() from exc
            raise self._failure(user, "change a role", exc) from exc
        except httpx.HTTPError as exc:
            raise self._failure(user, "change a role", exc) from exc
        if not response.data:
            raise CollaboratorNotFound(entry)
        return response.data[0]

    async def remove_collaborator(self, user: CurrentUser, workflow_id: int, entry: int) -> None:
        try:
            response = await (
                self._sharing(user).delete().eq("workflow_id", workflow_id).eq("id", entry).execute()
            )
        except (APIError, httpx.HTTPError) as exc:
            raise self._failure(user, "end sharing", exc) from exc
        if not response.data:
            raise CollaboratorNotFound(entry)

