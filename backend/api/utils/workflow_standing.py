"""What a person may do to one workflow, once the organization it may belong to is taken into account.

A personal workflow is its owner's, and everyone else has the role they were given on it
(`workflow_roles.py`, the specification's workflow table). An organization's workflow adds the
caller's place in the organization, which does not replace that role - the same person can be a viewer
of one workflow of the organization and an analyst of another - but decides the rest:

* the organization's **owner and admins** open every one of its workflows and may do anything to it,
  deleting it included;
* the **person who made** a workflow is its owner as far as editing, running and sharing it go, but
  cannot delete it: they ask for it to be deleted, and an owner or admin of the organization agrees;
* a **manager** manages who has which role on every workflow of the organization, and can read them,
  with or without a role of their own;
* everyone else has the role they were given, and a **viewer of the organization** is never more than
  a viewer of a workflow.

The policies in the database hold to the same rules for anyone who reaches the tables without this
code (`workflow_standing` in the migration for organization workflows); this is the copy the API
checks first and the one a page asks.
"""

from __future__ import annotations

from dataclasses import dataclass

from api.utils.organization_roles import Role as OrganizationRole
from api.utils.workflow_roles import CAPABILITIES, Role, can


@dataclass(frozen=True)
class Standing:
    # The role to call this person's by. A manager with no role of their own is shown as a viewer.
    role: Role
    capabilities: frozenset[str]
    # May ask for the workflow to be deleted, and take the request back. Not the same as deleting it.
    request_deletion: bool = False
    # May write the database connections a workflow uses; those of an organization are for its owner
    # and admins, since every workflow of the organization runs with them.
    set_connections: bool = False

    def can(self, capability: str) -> bool:
        if capability not in CAPABILITIES:
            raise ValueError(f"Unknown capability {capability!r}")
        return capability in self.capabilities

    def permissions(self) -> dict[str, bool]:
        """Every capability and whether the caller has it, for a page to show or hide what it offers."""
        return {
            **{capability: self.can(capability) for capability in CAPABILITIES},
            "request_deletion": self.request_deletion,
            "set_connections": self.set_connections,
        }


def _of(role: Role, *, add: tuple[str, ...] = (), remove: tuple[str, ...] = ()) -> frozenset[str]:
    return (frozenset(c for c in CAPABILITIES if can(role, c)) - set(remove)) | set(add)


def standing(
    *,
    creator: bool,
    organization_role: OrganizationRole | None,
    given: Role | None,
    in_organization: bool,
) -> Standing | None:
    """The caller's standing on a workflow, or None if they have no way in.

    `creator` is whether they made it, `given` the role they were given on it (None for none), and
    `organization_role` their place in the organization it belongs to, when `in_organization`.
    """
    if not in_organization:
        if creator:
            return Standing(Role.OWNER, _of(Role.OWNER), set_connections=True)
        return Standing(given, _of(given)) if given is not None else None

    if organization_role is None:
        return None
    if organization_role in (OrganizationRole.OWNER, OrganizationRole.ADMIN):
        return Standing(Role.OWNER, _of(Role.OWNER), set_connections=True)
    if creator and organization_role in (OrganizationRole.MANAGER, OrganizationRole.MEMBER):
        return Standing(Role.OWNER, _of(Role.OWNER, remove=("delete",)), request_deletion=True)

    manager = organization_role is OrganizationRole.MANAGER
    if given is not None:
        if organization_role is OrganizationRole.VIEWER:
            given = Role.VIEWER
        return Standing(given, _of(given, add=("share",) if manager else ()))
    if manager:
        return Standing(Role.VIEWER, _of(Role.VIEWER, add=("share",)))
    return None
