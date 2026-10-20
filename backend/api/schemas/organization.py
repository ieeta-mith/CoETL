"""Request shapes for the organization routes."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

from api.utils.organization_roles import GRANTABLE

GrantableRole = Literal["admin", "manager", "member", "viewer"]
assert {role.value for role in GRANTABLE} == set(GrantableRole.__args__)  # the database's list, and ours

MAX_NAME = 100
MAX_DESCRIPTION = 500


def _strip(value: str) -> str:
    return value.strip()


class OrganizationCreate(BaseModel):
    name: str = Field(min_length=1, max_length=MAX_NAME)
    description: str | None = Field(default=None, max_length=MAX_DESCRIPTION)

    @field_validator("name")
    @classmethod
    def named(cls, value: str) -> str:
        value = _strip(value)
        if not value:
            raise ValueError("Name must not be blank")
        return value

    @field_validator("description")
    @classmethod
    def described(cls, value: str | None) -> str | None:
        # No description and a blank one are the same thing.
        return (_strip(value) or None) if value is not None else None


class OrganizationUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=MAX_NAME)
    description: str | None = Field(default=None, max_length=MAX_DESCRIPTION)

    @field_validator("name")
    @classmethod
    def named(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = _strip(value)
        if not value:
            raise ValueError("Name must not be blank")
        return value

    @field_validator("description")
    @classmethod
    def described(cls, value: str | None) -> str | None:
        return (_strip(value) or None) if value is not None else None

    @model_validator(mode="after")
    def require_a_change(self) -> "OrganizationUpdate":
        # A description sent as null is a change (it clears it); one left out is not.
        if self.name is None and "description" not in self.model_fields_set:
            raise ValueError("Nothing to update")
        return self


class Invitation(BaseModel):
    email: EmailStr
    role: GrantableRole

    @field_validator("email")
    @classmethod
    def lowered(cls, value: str) -> str:
        # An address is compared in lower case everywhere, so that is how it is kept.
        return value.lower()


class RoleChange(BaseModel):
    role: GrantableRole


class Offer(BaseModel):
    """The member an organization is offered to, by their entry in it."""

    entry: int = Field(ge=1, le=2**53)
