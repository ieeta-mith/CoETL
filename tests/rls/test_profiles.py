"""`profiles` is never reached through the REST API - it mirrors `auth.users` for the foreign keys
that point at it, and nothing in this codebase reads or writes it with a user's own token. These
tests prove the database itself refuses it, not just that the backend never asks.
"""

from __future__ import annotations

import pytest

from conftest import Account, assert_no_grant

pytestmark = pytest.mark.integration


def test_anon_cannot_read_profiles(anon):
    resp = anon.get("/profiles")
    assert_no_grant(resp)


def test_a_signed_in_user_cannot_read_any_profile(make_account):
    me: Account = make_account("profiles-reader")
    other: Account = make_account("profiles-other")

    with me.rest() as client:
        resp = client.get(f"/profiles?id=eq.{other.user_id}")
    assert_no_grant(resp)

    with me.rest() as client:
        resp = client.get(f"/profiles?id=eq.{me.user_id}")
    assert_no_grant(resp)


def test_a_signed_in_user_cannot_write_their_own_profile(make_account):
    me: Account = make_account("profiles-writer")

    with me.rest() as client:
        resp = client.patch(f"/profiles?id=eq.{me.user_id}", json={"full_name": "Someone else"})
    assert_no_grant(resp)
