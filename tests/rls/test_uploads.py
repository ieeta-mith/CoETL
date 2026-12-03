"""`storage.objects`, the `user-uploads` bucket: per-user folders, per-organization folders, and
the ceiling that keeps a viewer of an organization from using its uploads at all.

The read-only `coetl_worker` role workers use is a service-level token the Storage API issues to
Airflow, not something reachable by signing up as a user - it is not exercised here.
"""

from __future__ import annotations

import httpx
import pytest

from conftest import ANON_KEY, GATEWAY_URL, Account, add_member, create_organization, delete_organization

pytestmark = pytest.mark.integration


def _upload(account: Account, path: str, content: bytes = b"a,b\n1,2\n") -> httpx.Response:
    return httpx.post(
        f"{GATEWAY_URL}/storage/v1/object/user-uploads/{path}",
        headers={"apikey": ANON_KEY, "Authorization": f"Bearer {account.token}"},
        content=content,
        timeout=10.0,
    )


def _read(account: Account, path: str) -> httpx.Response:
    return httpx.get(
        f"{GATEWAY_URL}/storage/v1/object/user-uploads/{path}",
        headers={"apikey": ANON_KEY, "Authorization": f"Bearer {account.token}"},
        timeout=10.0,
    )


def test_a_user_can_use_their_own_folder_but_not_someone_elses(make_account):
    me: Account = make_account("up-me")
    other: Account = make_account("up-other")

    mine = _upload(me, f"uploads/{me.user_id}/sanity.csv")
    assert mine.status_code in (200, 201), mine.text

    into_other = _upload(me, f"uploads/{other.user_id}/sanity.csv")
    assert into_other.status_code in (400, 403), into_other.text

    cannot_read = _read(other, f"uploads/{me.user_id}/sanity.csv")
    assert cannot_read.status_code in (400, 403, 404), cannot_read.text

    can_read = _read(me, f"uploads/{me.user_id}/sanity.csv")
    assert can_read.status_code == 200


def test_anon_cannot_use_the_bucket_at_all(anon, make_account):
    me: Account = make_account("up-anon-target")

    resp = httpx.get(
        f"{GATEWAY_URL}/storage/v1/object/user-uploads/uploads/{me.user_id}/sanity.csv",
        headers={"apikey": ANON_KEY},
        timeout=10.0,
    )
    assert resp.status_code in (400, 401, 403), resp.text


def test_org_members_share_a_folder_but_a_viewer_is_shut_out(make_account):
    owner: Account = make_account("up-org-owner")
    member: Account = make_account("up-org-member")
    viewer: Account = make_account("up-org-viewer")
    outsider: Account = make_account("up-org-outsider")
    org_id = create_organization(owner)
    add_member(owner, org_id, member.email, "member")
    add_member(owner, org_id, viewer.email, "viewer")

    put_by_member = _upload(member, f"uploads/{org_id}/shared.csv")
    assert put_by_member.status_code in (200, 201), put_by_member.text

    read_by_owner = _read(owner, f"uploads/{org_id}/shared.csv")
    assert read_by_owner.status_code == 200

    read_by_viewer = _read(viewer, f"uploads/{org_id}/shared.csv")
    assert read_by_viewer.status_code in (400, 403, 404), read_by_viewer.text

    upload_by_viewer = _upload(viewer, f"uploads/{org_id}/from_viewer.csv")
    assert upload_by_viewer.status_code in (400, 403), upload_by_viewer.text

    read_by_outsider = _read(outsider, f"uploads/{org_id}/shared.csv")
    assert read_by_outsider.status_code in (400, 403, 404), read_by_outsider.text

    delete_organization(owner, org_id)
