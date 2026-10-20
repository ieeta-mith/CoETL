"""What each role may do in an organization, as one table.

This is the organization-level permission table of the platform's specification, row for row (with one
correction to it, made by its author: downloading results follows the right to execute workflows, as it
does for a single workflow): a role's capabilities are exactly the rows it is ticked on. Everything a
person can do to an organization, or to who belongs to it, is decided here, so it can be read, and
tested against the specification, as one.

* **delete**, **transfer** - delete the organization, hand it to another member: the owner's alone.
* **settings** - change its name and description.
* **assign_admin** - make someone an admin.
* **manage_admins**, **manage_managers**, **manage_members**, **manage_viewers** - invite, change the
  role of and remove people who hold that role.
* **workflow_permissions**, **analytics**, **create_workflows**, **edit_workflows**,
  **execute_workflows**, **view_workflows**, **download_results** - what a role may do with the
  organization's workflows and with what they produce.

The owner is not a grantable role: it is whoever made the organization, or was given it.
"""

from __future__ import annotations

from enum import Enum


class Role(str, Enum):
    OWNER = "owner"
    ADMIN = "admin"
    MANAGER = "manager"
    MEMBER = "member"
    VIEWER = "viewer"


# The roles a person can be given. The database refuses any other.
GRANTABLE = (Role.ADMIN, Role.MANAGER, Role.MEMBER, Role.VIEWER)

CAPABILITIES = (
    "delete",
    "transfer",
    "settings",
    "assign_admin",
    "manage_admins",
    "manage_managers",
    "manage_members",
    "manage_viewers",
    "workflow_permissions",
    "analytics",
    "create_workflows",
    "edit_workflows",
    "execute_workflows",
    "view_workflows",
    "download_results",
)

_GRANTS: dict[Role, frozenset[str]] = {
    Role.OWNER: frozenset(CAPABILITIES),
    Role.ADMIN: frozenset(CAPABILITIES) - {"delete", "transfer"},
    Role.MANAGER: frozenset(
        {
            "manage_members",
            "manage_viewers",
            "workflow_permissions",
            "analytics",
            "create_workflows",
            "edit_workflows",
            "execute_workflows",
            "view_workflows",
            "download_results",
        }
    ),
    Role.MEMBER: frozenset(
        {"create_workflows", "edit_workflows", "execute_workflows", "view_workflows", "download_results"}
    ),
    Role.VIEWER: frozenset({"view_workflows"}),
}

# Inviting or removing someone is one row for each role they hold.
_MANAGES = {
    Role.ADMIN: "manage_admins",
    Role.MANAGER: "manage_managers",
    Role.MEMBER: "manage_members",
    Role.VIEWER: "manage_viewers",
}


def can(role: Role | None, capability: str) -> bool:
    """Whether a role may do something. No role - not in the organization - may do nothing."""
    if capability not in CAPABILITIES:
        raise ValueError(f"Unknown capability {capability!r}")
    return role is not None and capability in _GRANTS[role]


def can_manage(role: Role | None, target: Role) -> bool:
    """Whether a role may invite, change or remove someone who holds `target`. Nobody manages an owner."""
    capability = _MANAGES.get(target)
    return capability is not None and can(role, capability)


def can_change(role: Role | None, current: Role, new: Role) -> bool:
    """Whether a role may move someone from one role to another.

    That is taking them out of the one and putting them in the other, so it takes the right over both -
    and, for an admin, the right to assign the admin role.
    """
    return can_manage(role, current) and can_manage(role, new) and (new is not Role.ADMIN or can(role, "assign_admin"))


def grantable_by(role: Role | None) -> list[str]:
    """The roles a person with this role may give, for a page to offer and no more."""
    return [target.value for target in GRANTABLE if can_manage(role, target)]


def permissions(role: Role | None) -> dict[str, bool]:
    """Every capability and whether the role has it, for a page to show or hide what it offers."""
    return {capability: can(role, capability) for capability in CAPABILITIES}


def sees_members(role: Role | None) -> bool:
    """Whether a role may see everyone in the organization. Anyone else sees only their own place in it."""
    return can(role, "manage_members")
