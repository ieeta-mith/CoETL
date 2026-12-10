"""`organizations`: membership-gated reads, owner/admin-only settings, owner-only delete, and the
two-step ownership transfer that no one but the offered member can complete.
"""

from __future__ import annotations

import pytest

from conftest import (
    Account,
    add_member,
    assert_no_grant,
    assert_no_rows,
    create_organization,
    delete_organization,
)

pytestmark = pytest.mark.integration


def test_anon_cannot_read_or_write_organizations(anon, make_account):
    owner: Account = make_account("org-owner")
    org_id = create_organization(owner)

    assert_no_grant(anon.get(f"/organizations?id=eq.{org_id}"))
    assert_no_grant(anon.post("/organizations", json={"name": "x", "owner_id": owner.user_id}))

    delete_organization(owner, org_id)


def test_a_non_member_cannot_see_the_organization(make_account):
    owner: Account = make_account("org-owner")
    outsider: Account = make_account("org-outsider")
    org_id = create_organization(owner)

    with outsider.rest() as client:
        assert_no_rows(client.get(f"/organizations?id=eq.{org_id}"))

    delete_organization(owner, org_id)


def test_a_member_cannot_change_settings_but_an_admin_can(make_account):
    owner: Account = make_account("org-owner")
    member: Account = make_account("org-member")
    admin: Account = make_account("org-admin")
    org_id = create_organization(owner)
    add_member(owner, org_id, member.email, "member")
    add_member(owner, org_id, admin.email, "admin")

    with member.rest() as client:
        assert_no_rows(client.patch(f"/organizations?id=eq.{org_id}", json={"description": "member tried this"}))

    with admin.rest() as client:
        resp = client.patch(f"/organizations?id=eq.{org_id}", json={"description": "set by admin"})
        assert resp.status_code == 204

    with owner.rest() as client:
        assert (
            client.get(f"/organizations?id=eq.{org_id}&select=description").json()[0]["description"]
            == "set by admin"
        )

    delete_organization(owner, org_id)


def test_only_the_owner_can_delete_the_organization(make_account):
    owner: Account = make_account("org-owner")
    admin: Account = make_account("org-admin")
    org_id = create_organization(owner)
    add_member(owner, org_id, admin.email, "admin")

    with admin.rest() as client:
        assert_no_rows(client.delete(f"/organizations?id=eq.{org_id}"))

    with owner.rest() as client:
        resp = client.delete(f"/organizations?id=eq.{org_id}")
        assert resp.status_code == 204


def test_ownership_can_only_be_taken_by_the_member_it_was_offered_to(make_account):
    owner: Account = make_account("org-owner")
    offered: Account = make_account("org-offered")
    bystander: Account = make_account("org-bystander")
    org_id = create_organization(owner)
    add_member(owner, org_id, offered.email, "member")
    add_member(owner, org_id, bystander.email, "member")

    with owner.rest() as client:
        offered_id = client.get(
            f"/organization_members?organization_id=eq.{org_id}&email=eq.{offered.email}&select=id"
        ).json()[0]["id"]
        resp = client.patch(f"/organizations?id=eq.{org_id}", json={"transfer_to_member": offered_id})
        assert resp.status_code == 204

    with bystander.rest() as client:
        assert_no_rows(client.patch(f"/organizations?id=eq.{org_id}", json={"owner_id": bystander.user_id}))

    with owner.rest() as client:
        assert client.get(f"/organizations?id=eq.{org_id}&select=owner_id").json()[0]["owner_id"] == owner.user_id

    with offered.rest() as client:
        resp = client.patch(f"/organizations?id=eq.{org_id}", json={"owner_id": offered.user_id})
        assert resp.status_code == 204, resp.text

    with offered.rest() as client:
        row = client.get(f"/organizations?id=eq.{org_id}&select=owner_id,owner_email").json()[0]
        assert row["owner_id"] == offered.user_id
        assert row["owner_email"] == offered.email

    delete_organization(offered, org_id)
