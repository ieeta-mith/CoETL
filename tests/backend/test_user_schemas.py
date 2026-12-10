"""What the auth routes accept as input."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from api.schemas.user import UserLogin, UserRegister, UserUpdate

GOOD = "Str0ng!Passw0rd"


def register(**overrides):
    values = {"email": "person@example.com", "full_name": "A Person", "password": GOOD}
    values.update(overrides)
    return UserRegister(**values)


def test_a_well_formed_registration_is_accepted():
    assert register().email == "person@example.com"


@pytest.mark.parametrize(
    "password, reason",
    [
        ("Sh0rt!pw", "at least 12"),
        ("alllowercase1!x", "uppercase"),
        ("ALLUPPERCASE1!X", "lowercase"),
        ("NoDigitsHere!!x", "number"),
        ("NoSpecialChars12", "special"),
        ("Aa1!" + "x" * 80, "at most 72"),
    ],
)
def test_a_weak_password_is_refused_with_the_rule_it_breaks(password, reason):
    with pytest.raises(ValidationError, match=reason):
        register(password=password)


def test_the_length_limit_counts_bytes_not_characters():
    """bcrypt reads bytes: 40 two-byte characters is already past its 72."""
    with pytest.raises(ValidationError, match="at most 72"):
        register(password="Aa1!" + "é" * 40)


@pytest.mark.parametrize("email", ["not-an-address", "a@", "@example.com", "a b@example.com"])
def test_a_malformed_email_is_refused(email):
    with pytest.raises(ValidationError):
        register(email=email)


@pytest.mark.parametrize("name", ["", "   ", "x" * 101])
def test_a_blank_or_oversized_name_is_refused(name):
    with pytest.raises(ValidationError):
        register(full_name=name)


def test_the_name_is_trimmed():
    assert register(full_name="  A Person  ").full_name == "A Person"


def test_signing_in_is_not_held_to_the_strength_policy():
    """An account made under an older policy must still be able to sign in."""
    assert UserLogin(email="person@example.com", password="old").password == "old"


def test_an_update_must_change_something():
    with pytest.raises(ValidationError, match="Nothing to update"):
        UserUpdate()


def test_a_new_password_is_held_to_the_policy():
    with pytest.raises(ValidationError, match="at least 12"):
        UserUpdate(password="short")
    assert UserUpdate(password=GOOD).password == GOOD


def test_an_update_can_change_one_field():
    assert UserUpdate(full_name="New Name").email is None
