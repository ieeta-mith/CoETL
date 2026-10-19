"""Saved workflows, read and written as the user who owns them.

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
SUMMARY_COLUMNS = "id,name,slug,status,created_at,last_edit,last_run"
DETAIL_COLUMNS = SUMMARY_COLUMNS + ",definition"

UNIQUE_VIOLATION = "23505"


class WorkflowNotFound(LookupError):
    """The user has no workflow by that name. Another user's is indistinguishable from none."""


class WorkflowExists(ValueError):
    """The user already has a workflow whose name builds the same DAG id."""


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
        try:
            response = await (
                self._table(user)
                .select(SUMMARY_COLUMNS)
                .eq("user_id", user.id)
                .order("last_edit", desc=True)
                .execute()
            )
        except (APIError, httpx.HTTPError) as exc:
            raise self._failure(user, "list workflows", exc) from exc
        return list(response.data)

    async def get(self, user: CurrentUser, slug: str) -> dict[str, Any]:
        try:
            response = await (
                self._table(user)
                .select(DETAIL_COLUMNS)
                .eq("user_id", user.id)
                .eq("slug", slug)
                .execute()
            )
        except (APIError, httpx.HTTPError) as exc:
            raise self._failure(user, "read a workflow", exc) from exc
        if not response.data:
            raise WorkflowNotFound(slug)
        return response.data[0]

    async def create(
        self, user: CurrentUser, name: str, slug: str, definition: dict[str, Any]
    ) -> dict[str, Any]:
        try:
            response = await (
                self._table(user)
                .insert({"user_id": user.id, "name": name, "slug": slug, "definition": definition})
                .execute()
            )
        except APIError as exc:
            if exc.code == UNIQUE_VIOLATION:
                raise WorkflowExists(slug) from exc
            raise self._failure(user, "save a workflow", exc) from exc
        except httpx.HTTPError as exc:
            raise self._failure(user, "save a workflow", exc) from exc
        return response.data[0]

    async def update(self, user: CurrentUser, slug: str, definition: dict[str, Any]) -> dict[str, Any]:
        try:
            response = await (
                self._table(user)
                .update({"definition": definition})
                .eq("user_id", user.id)
                .eq("slug", slug)
                .execute()
            )
        except (APIError, httpx.HTTPError) as exc:
            raise self._failure(user, "update a workflow", exc) from exc
        if not response.data:
            raise WorkflowNotFound(slug)
        return response.data[0]

    async def record_run(
        self, user: CurrentUser, slug: str, status: str, ran_at: datetime | None = None
    ) -> None:
        """Note how the latest run went. A label for the dashboard, never something to decide on."""
        values: dict[str, Any] = {"status": status}
        if ran_at is not None:
            values["last_run"] = ran_at.isoformat()
        try:
            response = await (
                self._table(user).update(values).eq("user_id", user.id).eq("slug", slug).execute()
            )
        except (APIError, httpx.HTTPError) as exc:
            raise self._failure(user, "record a run", exc) from exc
        if not response.data:
            raise WorkflowNotFound(slug)

    async def delete(self, user: CurrentUser, slug: str) -> None:
        try:
            response = await (
                self._table(user).delete().eq("user_id", user.id).eq("slug", slug).execute()
            )
        except (APIError, httpx.HTTPError) as exc:
            raise self._failure(user, "delete a workflow", exc) from exc
        if not response.data:
            raise WorkflowNotFound(slug)
