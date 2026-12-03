"""`organization_members`: who may add, change and remove people, bounded by the role ceiling in
`coetl_access.may_manage_organization_member`.
"""

from __future__ import annotations

import pytest

from conftest import Account, add_member, assert_no_rows, create_organization, delete_organization

pytestmark = pytest.mark.integration


def test_a_member_cannot_add_anyone(make_account):
    owner: Account = make_account("om-owner")
    member: Account = make_account("om-member")
    target: Account = make_account("om-target")
    org_id = create_organization(owner)
    add_member(owner, org_id, member.email, "member")

    with member.rest() as client:
        resp = client.post(
            "/organization_members",
            json={"organization_id": org_id, "email": target.email, "role": "viewer"},
        )
        assert resp.status_code == 403, resp.text

    delete_organization(owner, org_id)


def test_a_manager_can_add_a_member_but_not_an_admin(make_account):
    owner: Account = make_account("om-owner")
    manager: Account = make_account("om-manager")
    target: Account = make_account("om-target")
    org_id = create_organization(owner)
    add_member(owner, org_id, manager.email, "manager")

    with manager.rest() as client:
        ok = client.post(
            "/organization_members",
            json={"organization_id": org_id, "email": target.email, "role": "member"},
        )
        assert ok.status_code == 201, ok.text

        other: Account = make_account("om-target2")
        rejected = client.post(
            "/organization_members",
            json={"organization_id": org_id, "email": other.email, "role": "admin"},
        )
        assert rejected.status_code == 403, rejected.text

    delete_organization(owner, org_id)


def test_a_manager_cannot_remove_an_admin_but_can_remove_a_member(make_account):
    owner: Account = make_account("om-owner")
    manager: Account = make_account("om-manager")
    admin: Account = make_account("om-admin")
    member: Account = make_account("om-member")
    org_id = create_organization(owner)
    add_member(owner, org_id, manager.email, "manager")
    add_member(owner, org_id, admin.email, "admin")
    add_member(owner, org_id, member.email, "member")

    with manager.rest() as client:
        assert_no_rows(client.delete(f"/organization_members?organization_id=eq.{org_id}&email=eq.{admin.email}"))
        resp = client.delete(f"/organization_members?organization_id=eq.{org_id}&email=eq.{member.email}")
        assert resp.status_code == 204

    with owner.rest() as client:
        remaining = {
            r["email"] for r in client.get(f"/organization_members?organization_id=eq.{org_id}&select=email").json()
        }
        assert admin.email in remaining
        assert member.email not in remaining

    delete_organization(owner, org_id)


def test_anyone_can_give_up_their_own_membership(make_account):
    owner: Account = make_account("om-owner")
    viewer: Account = make_account("om-viewer")
    org_id = create_organization(owner)
    add_member(owner, org_id, viewer.email, "viewer")

    with viewer.rest() as client:
        resp = client.delete(f"/organization_members?organization_id=eq.{org_id}&email=eq.{viewer.email}")
        assert resp.status_code == 204

    with viewer.rest() as client:
        assert_no_rows(client.get(f"/organizations?id=eq.{org_id}"))

    delete_organization(owner, org_id)


def test_a_non_member_cannot_see_the_membership_list(make_account):
    owner: Account = make_account("om-owner")
    member: Account = make_account("om-member")
    outsider: Account = make_account("om-outsider")
    org_id = create_organization(owner)
    add_member(owner, org_id, member.email, "member")

    with outsider.rest() as client:
        assert_no_rows(client.get(f"/organization_members?organization_id=eq.{org_id}"))

    delete_organization(owner, org_id)
