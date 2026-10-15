"""Request and response shapes for the auth routes."""

from __future__ import annotations

import re

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

# bcrypt, which the auth service hashes with, reads at most 72 bytes; the auth service refuses
# anything longer rather than silently ignoring the tail.
MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 72
SPECIAL_CHARACTERS = r"!@#$%^&*()_+\-=\[\]{};:,.<>?"


def check_password_strength(password: str) -> str:
    """Return the password if it meets the policy, or raise with the rule it breaks."""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters long")
    if len(password.encode("utf-8")) > MAX_PASSWORD_LENGTH:
        raise ValueError(f"Password must be at most {MAX_PASSWORD_LENGTH} bytes long")
    if not re.search(r"[A-Z]", password):
        raise ValueError("Password must contain at least one uppercase letter")
    if not re.search(r"[a-z]", password):
        raise ValueError("Password must contain at least one lowercase letter")
    if not re.search(r"\d", password):
        raise ValueError("Password must contain at least one number")
    if not re.search(f"[{SPECIAL_CHARACTERS}]", password):
        raise ValueError("Password must contain at least one special character")
    return password


class EmailRequest(BaseModel):
    email: EmailStr


class UserRegister(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=100)
    password: str

    @field_validator("full_name")
    @classmethod
    def strip_full_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Full name must not be blank")
        return value

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: str) -> str:
        return check_password_strength(value)


class UserLogin(BaseModel):
    email: EmailStr
    # Not held to the strength policy: it is checked against what exists, and an account made
    # before a policy change must still be able to sign in.
    password: str = Field(min_length=1)


class UserUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=100)
    email: EmailStr | None = None
    password: str | None = None

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: str | None) -> str | None:
        return None if value is None else check_password_strength(value)

    @model_validator(mode="after")
    def require_a_change(self) -> "UserUpdate":
        if self.full_name is None and self.email is None and self.password is None:
            raise ValueError("Nothing to update")
        return self


class UserInfo(BaseModel):
    id: str
    email: str
    full_name: str | None = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserInfo
