"""The ids a user's database connections are stored under."""

from __future__ import annotations

import pytest

from components.utils.connections import scoped_connection_id

USER = "3f0a1c22-9b41-4d0e-8a77-2c1f5b6e0a19"


def test_the_id_is_made_from_the_user_and_the_name():
    assert scoped_connection_id(USER, "warehouse") == "user_3f0a1c22_9b41_4d0e_8a77_2c1f5b6e0a19__warehouse"


def test_two_users_get_different_ids_for_the_same_name():
    assert scoped_connection_id(USER, "w") != scoped_connection_id("11111111-2222-3333-4444-555555555555", "w")


def test_a_name_cannot_carry_another_users_prefix_into_their_namespace():
    """The separator is in the id either way, so a crafted name stays inside the caller's prefix."""
    crafted = scoped_connection_id(USER, "user_11111111_2222_3333_4444_555555555555__w")
    assert crafted.startswith("user_3f0a1c22_9b41_4d0e_8a77_2c1f5b6e0a19__")


@pytest.mark.parametrize("user_id", [None, "", "../x", "a b", "a/b"])
def test_a_missing_or_malformed_user_is_refused(user_id):
    with pytest.raises(ValueError, match="belongs to a user"):
        scoped_connection_id(user_id, "w")


@pytest.mark.parametrize("name", ["", "../x", "a b", "a.b", "x" * 65, None])
def test_a_name_that_is_not_plain_is_refused(name):
    with pytest.raises(ValueError, match="Connection name"):
        scoped_connection_id(USER, name)


def test_the_api_and_the_components_build_the_same_id():
    """The API stores a connection under an id; a task looks it up under one. They must agree."""
    from api.utils.connections import ConnectionRejected, scoped_connection_id as api_scoped_id

    samples = [("warehouse"), ("my_postgres"), ("a-b_c"), ("X" * 64)]
    for name in samples:
        assert api_scoped_id(USER, name) == scoped_connection_id(USER, name)
    for bad in ("", "a b", "../x", "x" * 65):
        with pytest.raises(ConnectionRejected):
            api_scoped_id(USER, bad)
        with pytest.raises(ValueError):
            scoped_connection_id(USER, bad)
