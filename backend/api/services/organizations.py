"""Organizations and who belongs to them, read and written as the signed-in user.

Every call is made with the caller's own token, so the policies on the two tables decide what a call
can see or change; the checks the routes make first are a second line, not the first. This service
holds no database credential of its own, and never the service-role key.

A person belongs by email address and a role. Nothing here looks an address up, so nothing here can
say whether it has an account.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx
from postgrest import AsyncPostgrestClient
from postgrest.exceptions import APIError

from api.utils.auth import CurrentUser

logger = logging.getLogger(__name__)

TABLE = "organizations"
MEMBERS_TABLE = "organization_members"
DEFAULT_TIMEOUT = 15

# The organization and the membership the caller is allowed to see: everyone for those who manage
# people, their own entry for anyone else. Which of the two it is, is the database's to decide. The
# organization names the member it is offered to, as well as being named by every member, so the
# relationship to embed has to be said.
MEMBER_COLUMNS = "id,email,role,invited_by_email,created_at"
COLUMNS = (
    "id,name,description,owner_id,owner_email,transfer_to_member,created_at,updated_at,"
    f"organization_members!organization_id({MEMBER_COLUMNS})"
)

UNIQUE_VIOLATION = "23505"
CHECK_VIOLATION = "23514"
INSUFFICIENT_PRIVILEGE = "42501"


class OrganizationNotFound(LookupError):
    """The caller is in no such organization. One they are not in is indistinguishable from none."""


class MemberExists(ValueError):
    """That address already has a place in the organization."""


class MemberNotFound(LookupError):
    """There is no such entry in the organization, or the caller has no say over it."""


class TooManyMembers(ValueError):
    """The organization already has as many people as it can."""


class NotPermitted(PermissionError):
    """The database refused the change to someone whose role does not allow it."""


class InvalidChange(ValueError):
    """The database refused the change because of what it says, not who made it."""


class StoreError(RuntimeError):
    """The store could not be reached, or refused the request."""


class OrganizationStore:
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

    def _table(self, user: CurrentUser, name: str = TABLE):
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
        return client.from_(name)

    @staticmethod
    def _failure(user: CurrentUser, action: str, exc: Exception) -> StoreError:
        # The type and the code, not the message: what the database says can repeat what was sent.
        logger.error(
            "Organization store failed to %s for user %s: %s %s",
            action,
            user.id,
            type(exc).__name__,
            getattr(exc, "code", ""),
        )
        return StoreError(f"Could not {action}")

    @classmethod
    def _refusal(cls, user: CurrentUser, action: str, exc: APIError) -> Exception:
        """What a refusal by the database's policies, guards and checks means for the caller."""
        if exc.code == INSUFFICIENT_PRIVILEGE:
            return NotPermitted(action)
        if exc.code == CHECK_VIOLATION:
            if "at most" in (exc.message or ""):
                return TooManyMembers()
            return InvalidChange(action)
        return cls._failure(user, action, exc)

    async def list(self, user: CurrentUser) -> list[dict[str, Any]]:
        """Every organization the caller is in."""
        try:
            response = await self._table(user).select(COLUMNS).order("name").execute()
        except (APIError, httpx.HTTPError) as exc:
            raise self._failure(user, "list organizations", exc) from exc
        return list(response.data)

    async def get(self, user: CurrentUser, org_id: str) -> dict[str, Any]:
        try:
            response = await self._table(user).select(COLUMNS).eq("id", org_id).execute()
        except (APIError, httpx.HTTPError) as exc:
            raise self._failure(user, "read an organization", exc) from exc
        if not response.data:
            raise OrganizationNotFound(org_id)
        return response.data[0]

    async def create(self, user: CurrentUser, name: str, description: str | None) -> dict[str, Any]:
        try:
            response = await (
                self._table(user)
                .insert({"owner_id": user.id, "name": name, "description": description})
                .execute()
            )
        except APIError as exc:
            raise self._failure(user, "create an organization", exc) from exc
        except httpx.HTTPError as exc:
            raise self._failure(user, "create an organization", exc) from exc
        return response.data[0]

    async def update(self, user: CurrentUser, org_id: str, values: dict[str, Any]) -> dict[str, Any]:
        try:
            response = await self._table(user).update(values).eq("id", org_id).execute()
        except APIError as exc:
            raise self._refusal(user, "update an organization", exc) from exc
        except httpx.HTTPError as exc:
            raise self._failure(user, "update an organization", exc) from exc
        if not response.data:
            raise OrganizationNotFound(org_id)
        return response.data[0]

    async def delete(self, user: CurrentUser, org_id: str) -> None:
        try:
            response = await self._table(user).delete().eq("id", org_id).execute()
        except APIError as exc:
            raise self._refusal(user, "delete an organization", exc) from exc
        except httpx.HTTPError as exc:
            raise self._failure(user, "delete an organization", exc) from exc
        if not response.data:
            raise OrganizationNotFound(org_id)

    async def offer(self, user: CurrentUser, org_id: str, entry: int | None) -> None:
        """Offer the organization to the member with this entry, or take the offer back with None."""
        await self.update(user, org_id, {"transfer_to_member": entry})

    async def take(self, user: CurrentUser, org_id: str) -> None:
        """Become the owner of an organization that has been offered to the caller."""
        await self.update(user, org_id, {"owner_id": user.id})

    async def add_member(self, user: CurrentUser, org_id: str, email: str, role: str) -> dict[str, Any]:
        try:
            response = await (
                self._table(user, MEMBERS_TABLE)
                .insert(
                    {
                        "organization_id": org_id,
                        "email": email,
                        "role": role,
                        "invited_by_email": user.email.lower(),
                    }
                )
                .execute()
            )
        except APIError as exc:
            if exc.code == UNIQUE_VIOLATION:
                raise MemberExists(email) from exc
            raise self._refusal(user, "add a member", exc) from exc
        except httpx.HTTPError as exc:
            raise self._failure(user, "add a member", exc) from exc
        return response.data[0]

    async def set_member_role(self, user: CurrentUser, org_id: str, entry: int, role: str) -> dict[str, Any]:
        try:
            response = await (
                self._table(user, MEMBERS_TABLE)
                .update({"role": role})
                .eq("organization_id", org_id)
                .eq("id", entry)
                .execute()
            )
        except APIError as exc:
            raise self._refusal(user, "change a role", exc) from exc
        except httpx.HTTPError as exc:
            raise self._failure(user, "change a role", exc) from exc
        if not response.data:
            raise MemberNotFound(entry)
        return response.data[0]

    async def remove_member(self, user: CurrentUser, org_id: str, entry: int) -> None:
        try:
            response = await (
                self._table(user, MEMBERS_TABLE).delete().eq("organization_id", org_id).eq("id", entry).execute()
            )
        except APIError as exc:
            raise self._refusal(user, "remove a member", exc) from exc
        except httpx.HTTPError as exc:
            raise self._failure(user, "remove a member", exc) from exc
        if not response.data:
            raise MemberNotFound(entry)
