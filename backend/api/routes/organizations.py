"""Organizations, the people in them, and handing one over.

A person belongs by email address and a role. Nothing here looks an address up, so nothing here can
say whether it has an account: adding an address that has none works, and gives it its place the first
time someone signs in with it. What each role may do is `utils/organization_roles.py`, and the
policies in the database hold to the same table for anyone who reaches it without this service.

An organization is only ever shown to someone in it, so one the caller is not in is as missing as one
that does not exist. Whoever may manage people sees everyone; everyone else sees their own place.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Path, Request, status

from api.schemas.organization import (
    Invitation,
    Offer,
    OrganizationCreate,
    OrganizationUpdate,
    RoleChange,
)
from api.services.organizations import (
    InvalidChange,
    MemberExists,
    MemberNotFound,
    NotPermitted,
    OrganizationNotFound,
    OrganizationStore,
    StoreError,
    TooManyMembers,
)
from api.utils.auth import CurrentUser, get_current_user
from api.utils.organization_roles import (
    Role,
    can,
    can_change,
    can_manage,
    grantable_by,
    permissions,
    sees_members,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/organizations", tags=["organizations"])

UUID_PATTERN = r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
ORG = Path(pattern=UUID_PATTERN, description="The organization's id")
ENTRY = Path(ge=1, le=2**53, description="A person's place in an organization")

FORBIDDEN = "You do not have permission to do that in this organization"


def get_store(request: Request) -> OrganizationStore:
    return request.app.state.organizations


def _unavailable() -> HTTPException:
    return HTTPException(status.HTTP_502_BAD_GATEWAY, "The organization store is unavailable")


def _forbidden() -> HTTPException:
    return HTTPException(status.HTTP_403_FORBIDDEN, FORBIDDEN)


def _not_found() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, "Organization not found")


def _member(entry: dict) -> dict:
    return {key: entry.get(key) for key in ("id", "email", "role", "invited_by_email", "created_at")}


def _entries(row: dict) -> list[dict]:
    return list(row.get("organization_members") or [])


def role_of(row: dict, user: CurrentUser) -> Role | None:
    """The caller's role in an organization the database showed them, or None if the row does not name them."""
    if row.get("owner_id") == user.id:
        return Role.OWNER
    entry = own_entry(row, user)
    if entry is None:
        return None
    try:
        return Role(entry.get("role"))
    except ValueError:
        return None


def own_entry(row: dict, user: CurrentUser) -> dict | None:
    mine = user.email.lower()
    return next((e for e in _entries(row) if str(e.get("email", "")).lower() == mine), None)


class Access:
    """An organization and what the caller may do in it."""

    def __init__(self, row: dict, role: Role) -> None:
        self.row = row
        self.role = role

    @property
    def id(self) -> str:
        return self.row["id"]

    def require(self, capability: str) -> None:
        """Refuse, saying so, a caller whose role does not allow this. They already know it exists."""
        if not can(self.role, capability):
            raise _forbidden()


async def resolve(store: OrganizationStore, user: CurrentUser, org_id: str) -> Access:
    """The organization the caller means, with their role in it; 404 if they are not in it."""
    try:
        row = await store.get(user, org_id.lower())
    except OrganizationNotFound as exc:
        raise _not_found() from exc
    except StoreError as exc:
        raise _unavailable() from exc

    role = role_of(row, user)
    if role is None:
        # The database showed it to them, so this is not expected; a second line, not the first.
        raise _not_found()
    return Access(row, role)


def _summary(row: dict, role: Role, user: CurrentUser) -> dict[str, Any]:
    entries = _entries(row)
    mine = own_entry(row, user)
    offered_to = next((e for e in entries if e.get("id") == row.get("transfer_to_member")), None)
    return {
        **{key: row.get(key) for key in ("id", "name", "description", "owner_email", "created_at")},
        "role": role.value,
        "permissions": permissions(role),
        "can_grant": grantable_by(role),
        # How many people are in it is something only those who manage people can count.
        "member_count": len(entries) + 1 if sees_members(role) else None,
        "entry_id": mine.get("id") if mine else None,
        "transfer": {
            "pending": row.get("transfer_to_member") is not None,
            "to": offered_to.get("email") if offered_to else None,
            "to_me": mine is not None and mine.get("id") == row.get("transfer_to_member"),
        },
    }


def _detail(row: dict, role: Role, user: CurrentUser) -> dict[str, Any]:
    detail = _summary(row, role, user)
    if sees_members(role):
        owner = {
            "id": None,
            "email": row.get("owner_email"),
            "role": Role.OWNER.value,
            "invited_by_email": None,
            "created_at": row.get("created_at"),
        }
        detail["members"] = [owner, *(_member(e) for e in _entries(row))]
    else:
        detail["members"] = None
    return detail


@router.get("")
async def my_organizations(
    user: CurrentUser = Depends(get_current_user), store: OrganizationStore = Depends(get_store)
) -> list[dict]:
    """Every organization the caller is in, with their role in each."""
    try:
        rows = await store.list(user)
    except StoreError as exc:
        raise _unavailable() from exc
    return [_summary(row, role, user) for row in rows if (role := role_of(row, user)) is not None]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_organization(
    body: OrganizationCreate,
    user: CurrentUser = Depends(get_current_user),
    store: OrganizationStore = Depends(get_store),
) -> dict:
    """Make an organization. Whoever makes it owns it."""
    try:
        row = await store.create(user, body.name, body.description)
    except StoreError as exc:
        raise _unavailable() from exc
    logger.info("User %s created organization %s", user.id, row.get("id"))
    return _summary(row, Role.OWNER, user)


@router.get("/{org_id}")
async def get_organization(
    org_id: str = ORG, user: CurrentUser = Depends(get_current_user), store: OrganizationStore = Depends(get_store)
) -> dict:
    access = await resolve(store, user, org_id)
    return _detail(access.row, access.role, user)


@router.put("/{org_id}")
async def update_organization(
    body: OrganizationUpdate,
    org_id: str = ORG,
    user: CurrentUser = Depends(get_current_user),
    store: OrganizationStore = Depends(get_store),
) -> dict:
    access = await resolve(store, user, org_id)
    access.require("settings")
    values = {key: getattr(body, key) for key in body.model_fields_set if key in ("name", "description")}
    try:
        await store.update(user, access.id, values)
        row = await store.get(user, access.id)
    except NotPermitted as exc:
        raise _forbidden() from exc
    except OrganizationNotFound as exc:
        raise _not_found() from exc
    except StoreError as exc:
        raise _unavailable() from exc
    logger.info("User %s changed the settings of organization %s", user.id, access.id)
    return _detail(row, access.role, user)


@router.delete("/{org_id}")
async def delete_organization(
    org_id: str = ORG, user: CurrentUser = Depends(get_current_user), store: OrganizationStore = Depends(get_store)
) -> dict[str, str]:
    access = await resolve(store, user, org_id)
    access.require("delete")
    try:
        await store.delete(user, access.id)
    except NotPermitted as exc:
        raise _forbidden() from exc
    except OrganizationNotFound as exc:
        raise _not_found() from exc
    except StoreError as exc:
        raise _unavailable() from exc
    logger.info("User %s deleted organization %s", user.id, access.id)
    return {"status": "success"}


# --- the people in it ---------------------------------------------------------------------------


@router.post("/{org_id}/members", status_code=status.HTTP_201_CREATED)
async def add_member(
    invitation: Invitation,
    org_id: str = ORG,
    user: CurrentUser = Depends(get_current_user),
    store: OrganizationStore = Depends(get_store),
) -> dict:
    """Add an address to the organization. The address is not looked up, and nothing is sent to it."""
    access = await resolve(store, user, org_id)
    role = Role(invitation.role)
    if not can_manage(access.role, role):
        raise _forbidden()
    if invitation.email in (user.email.lower(), str(access.row.get("owner_email", "")).lower()):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "The owner already belongs to this organization")
    try:
        entry = await store.add_member(user, access.id, invitation.email, invitation.role)
    except MemberExists as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "That address already belongs to this organization") from exc
    except TooManyMembers as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "An organization can have at most 200 members"
        ) from exc
    except NotPermitted as exc:
        raise _forbidden() from exc
    except InvalidChange as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "That address cannot be added") from exc
    except StoreError as exc:
        raise _unavailable() from exc
    logger.info("User %s added a %s to organization %s", user.id, invitation.role, access.id)
    return _member(entry)


def _entry_in(access: Access, entry: int) -> dict:
    found = next((e for e in _entries(access.row) if e.get("id") == entry), None)
    if found is None:
        # Not one they can see, so as far as they can tell there is no such entry.
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such entry")
    return found


@router.put("/{org_id}/members/{entry}")
async def change_role(
    change: RoleChange,
    org_id: str = ORG,
    entry: int = ENTRY,
    user: CurrentUser = Depends(get_current_user),
    store: OrganizationStore = Depends(get_store),
) -> dict:
    access = await resolve(store, user, org_id)
    found = _entry_in(access, entry)
    if not can_change(access.role, Role(found["role"]), Role(change.role)):
        raise _forbidden()
    try:
        updated = await store.set_member_role(user, access.id, entry, change.role)
    except MemberNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such entry") from exc
    except NotPermitted as exc:
        raise _forbidden() from exc
    except StoreError as exc:
        raise _unavailable() from exc
    logger.info("User %s changed a role in organization %s to %s", user.id, access.id, change.role)
    return _member(updated)


@router.delete("/{org_id}/members/{entry}")
async def remove_member(
    org_id: str = ORG,
    entry: int = ENTRY,
    user: CurrentUser = Depends(get_current_user),
    store: OrganizationStore = Depends(get_store),
) -> dict[str, str]:
    """Take someone out of the organization, or leave it: anyone may give up their own place."""
    access = await resolve(store, user, org_id)
    found = _entry_in(access, entry)
    mine = own_entry(access.row, user)
    if not (mine is not None and mine.get("id") == entry) and not can_manage(access.role, Role(found["role"])):
        raise _forbidden()
    try:
        await store.remove_member(user, access.id, entry)
    except MemberNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such entry") from exc
    except NotPermitted as exc:
        raise _forbidden() from exc
    except StoreError as exc:
        raise _unavailable() from exc
    logger.info("Ended a place in organization %s (by user %s)", access.id, user.id)
    return {"status": "success"}


# --- handing it over ----------------------------------------------------------------------------


@router.post("/{org_id}/transfer")
async def offer_ownership(
    offer: Offer,
    org_id: str = ORG,
    user: CurrentUser = Depends(get_current_user),
    store: OrganizationStore = Depends(get_store),
) -> dict:
    """Offer the organization to a member. They become its owner when they accept."""
    access = await resolve(store, user, org_id)
    access.require("transfer")
    _entry_in(access, offer.entry)
    try:
        await store.offer(user, access.id, offer.entry)
        row = await store.get(user, access.id)
    except NotPermitted as exc:
        raise _forbidden() from exc
    except InvalidChange as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "The new owner has to be a member") from exc
    except OrganizationNotFound as exc:
        raise _not_found() from exc
    except StoreError as exc:
        raise _unavailable() from exc
    logger.info("User %s offered organization %s to a member", user.id, access.id)
    return _detail(row, access.role, user)


@router.delete("/{org_id}/transfer")
async def withdraw_offer(
    org_id: str = ORG, user: CurrentUser = Depends(get_current_user), store: OrganizationStore = Depends(get_store)
) -> dict:
    access = await resolve(store, user, org_id)
    access.require("transfer")
    try:
        await store.offer(user, access.id, None)
        row = await store.get(user, access.id)
    except NotPermitted as exc:
        raise _forbidden() from exc
    except OrganizationNotFound as exc:
        raise _not_found() from exc
    except StoreError as exc:
        raise _unavailable() from exc
    return _detail(row, access.role, user)


@router.post("/{org_id}/transfer/accept")
async def accept_ownership(
    org_id: str = ORG, user: CurrentUser = Depends(get_current_user), store: OrganizationStore = Depends(get_store)
) -> dict:
    """Become the owner of an organization that was offered to the caller. The old owner becomes an admin."""
    access = await resolve(store, user, org_id)
    mine = own_entry(access.row, user)
    if mine is None or mine.get("id") != access.row.get("transfer_to_member"):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nothing has been offered to you")
    try:
        await store.take(user, access.id)
        row = await store.get(user, access.id)
    except NotPermitted as exc:
        raise _forbidden() from exc
    except OrganizationNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nothing has been offered to you") from exc
    except StoreError as exc:
        raise _unavailable() from exc
    logger.info("User %s took organization %s", user.id, access.id)
    new_role = role_of(row, user) or Role.OWNER
    return _detail(row, new_role, user)
