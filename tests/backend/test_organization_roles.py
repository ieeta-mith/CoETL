"""What each role may do in an organization, checked against the specification's organization table.

`SPEC` is that table, row for row: the columns are Owner, Admin, Manager, Member, Viewer, and a 1 is a
tick. Each row is named as the specification names it, with the capability that implements it.

One row differs from the table as first drawn, by decision of its author: *Download Results* was ticked
for the viewer, who cannot execute a workflow. It follows the execution rights instead, as it does for
a single workflow - owner, admin, manager and member.
"""

from __future__ import annotations

import pytest

from api.utils.organization_roles import (
    CAPABILITIES,
    GRANTABLE,
    Role,
    can,
    can_change,
    can_manage,
    grantable_by,
    permissions,
    sees_members,
)

ORDER = (Role.OWNER, Role.ADMIN, Role.MANAGER, Role.MEMBER, Role.VIEWER)

#            specification row        capability              O  A  M  Me V
SPEC = [
    ("Delete Organization",      "delete",                (1, 0, 0, 0, 0)),
    ("Transfer Ownership",       "transfer",              (1, 0, 0, 0, 0)),
    ("Manage Org Settings",      "settings",              (1, 1, 0, 0, 0)),
    ("Assign Admin Role",        "assign_admin",          (1, 1, 0, 0, 0)),
    ("Invite/Remove Admins",     "manage_admins",         (1, 1, 0, 0, 0)),
    ("Invite/Remove Managers",   "manage_managers",       (1, 1, 0, 0, 0)),
    ("Invite/Remove Members",    "manage_members",        (1, 1, 1, 0, 0)),
    ("Invite/Remove Viewers",    "manage_viewers",        (1, 1, 1, 0, 0)),
    ("Manage Workflow Perms",    "workflow_permissions",  (1, 1, 1, 0, 0)),
    ("View Org Analytics",       "analytics",             (1, 1, 1, 0, 0)),
    ("Create Workflows",         "create_workflows",      (1, 1, 1, 1, 0)),
    ("Edit Workflows",           "edit_workflows",        (1, 1, 1, 1, 0)),
    ("Execute Workflows",        "execute_workflows",     (1, 1, 1, 1, 0)),
    ("View Workflows",           "view_workflows",        (1, 1, 1, 1, 1)),
    ("Download Results",         "download_results",      (1, 1, 1, 1, 0)),
]


@pytest.mark.parametrize(("row", "capability", "ticks"), SPEC, ids=[row for row, _, _ in SPEC])
def test_each_row_of_the_specification_is_ticked_for_exactly_the_roles_it_names(row, capability, ticks):
    assert tuple(int(can(role, capability)) for role in ORDER) == ticks


def test_the_table_has_no_capability_the_specification_does_not_and_misses_none():
    assert sorted(capability for _, capability, _ in SPEC) == sorted(CAPABILITIES)
    assert len({row for row, _, _ in SPEC}) == len(SPEC) == 15


def test_someone_in_no_organization_may_do_nothing():
    assert not any(permissions(None).values())
    assert not any(can(None, capability) for capability in CAPABILITIES)
    assert not any(can_manage(None, target) for target in Role)
    assert grantable_by(None) == []


def test_an_unknown_capability_is_an_error_not_a_refusal():
    with pytest.raises(ValueError):
        can(Role.OWNER, "fly")


def test_permissions_lists_every_capability_for_a_role():
    assert permissions(Role.MANAGER) == {
        "delete": False, "transfer": False, "settings": False, "assign_admin": False,
        "manage_admins": False, "manage_managers": False, "manage_members": True, "manage_viewers": True,
        "workflow_permissions": True, "analytics": True, "create_workflows": True, "edit_workflows": True,
        "execute_workflows": True, "view_workflows": True, "download_results": True,
    }


def test_downloading_results_goes_with_the_right_to_execute_workflows():
    """Taking data away is using it: no role may download what it may not run."""
    assert [role for role in Role if can(role, "download_results")] == [role for role in Role if can(role, "execute_workflows")]
    assert not can(Role.VIEWER, "download_results")


def test_every_role_in_an_organization_can_see_its_workflows():
    assert all(can(role, "view_workflows") for role in Role)


def test_the_owner_is_not_a_role_that_can_be_given():
    assert Role.OWNER not in GRANTABLE and set(GRANTABLE) == set(Role) - {Role.OWNER}


# --- whom a role manages ------------------------------------------------------------------------


def test_the_owner_and_an_admin_manage_everyone_who_is_not_an_owner():
    for role in (Role.OWNER, Role.ADMIN):
        assert [target for target in Role if can_manage(role, target)] == list(GRANTABLE)


def test_a_manager_manages_members_and_viewers_alone():
    assert [target for target in Role if can_manage(Role.MANAGER, target)] == [Role.MEMBER, Role.VIEWER]


def test_a_member_and_a_viewer_manage_no_one():
    for role in (Role.MEMBER, Role.VIEWER):
        assert not any(can_manage(role, target) for target in Role)


def test_no_one_manages_an_owner():
    """An owner cannot be invited, changed or removed: only handed over."""
    assert not any(can_manage(role, Role.OWNER) for role in Role)


def test_the_roles_a_page_may_offer_are_the_roles_the_person_may_give():
    assert grantable_by(Role.OWNER) == grantable_by(Role.ADMIN) == ["admin", "manager", "member", "viewer"]
    assert grantable_by(Role.MANAGER) == ["member", "viewer"]
    assert grantable_by(Role.MEMBER) == grantable_by(Role.VIEWER) == []


@pytest.mark.parametrize(
    ("role", "current", "new", "allowed"),
    [
        (Role.OWNER, Role.VIEWER, Role.ADMIN, True),
        (Role.ADMIN, Role.MANAGER, Role.ADMIN, True),
        (Role.ADMIN, Role.ADMIN, Role.MEMBER, True),
        (Role.MANAGER, Role.VIEWER, Role.MEMBER, True),
        (Role.MANAGER, Role.MEMBER, Role.VIEWER, True),
        (Role.MANAGER, Role.VIEWER, Role.MANAGER, False),
        (Role.MANAGER, Role.MANAGER, Role.MEMBER, False),
        (Role.MANAGER, Role.MEMBER, Role.ADMIN, False),
        (Role.MEMBER, Role.VIEWER, Role.MEMBER, False),
        (Role.VIEWER, Role.VIEWER, Role.VIEWER, False),
        (Role.OWNER, Role.OWNER, Role.ADMIN, False),
        (Role.ADMIN, Role.MEMBER, Role.OWNER, False),
        (None, Role.VIEWER, Role.MEMBER, False),
    ],
)
def test_a_role_moves_someone_only_between_roles_it_manages(role, current, new, allowed):
    assert can_change(role, current, new) is allowed


def test_only_those_who_manage_members_see_everyone():
    assert [role for role in Role if sees_members(role)] == [Role.OWNER, Role.ADMIN, Role.MANAGER]
    assert not sees_members(None)
