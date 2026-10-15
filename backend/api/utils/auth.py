"""Authentication of requests.

The auth service issues the access token: it is an HS256 JWT signed with the Supabase JWT secret,
audience `authenticated`. A request carries it as a bearer token and it is verified here, locally,
against that same secret - this service never mints a token of its own. Minting a second token
with the Supabase secret would put two kinds of credential on one key, let a token outlive the
session it was issued for, and give nothing that cannot be had by verifying the one that exists.

Verification is deliberately narrow:

- the algorithm is fixed, so a token cannot choose how it is checked (`none`, or an asymmetric
  algorithm verified against the shared secret);
- `exp`, `sub` and `aud` are required, which also turns away the anon and service-role keys: they
  are signed with the same secret but carry no audience;
- the role must be `authenticated`, and the token must name an email, which an anonymous
  sign-in does not.

Every failure is the same 401. Why a token was refused is logged, never returned: the caller has
no use for it and an attacker could use it.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

logger = logging.getLogger(__name__)

ALGORITHMS = ["HS256"]
AUDIENCE = "authenticated"
ROLE = "authenticated"

_bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class CurrentUser:
    """The authenticated caller, as the token describes them."""

    id: str
    email: str
    full_name: str | None = None
    # Kept so a route can act on the caller's behalf against the auth service. Excluded from the
    # repr so that logging the user cannot log the credential.
    token: str = field(default="", repr=False)


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )


def verify_token(token: str, secret: str) -> CurrentUser:
    """Verify an access token and return who it belongs to, or raise a 401."""
    try:
        claims = jwt.decode(
            token,
            secret,
            algorithms=ALGORITHMS,
            audience=AUDIENCE,
            options={"require": ["exp", "sub", "aud"]},
        )
    except jwt.PyJWTError as exc:
        logger.info("Rejected an access token: %s", type(exc).__name__)
        raise _unauthorized() from exc

    subject = claims.get("sub")
    email = claims.get("email")
    if (
        claims.get("role") != ROLE
        or claims.get("is_anonymous") is True
        or not isinstance(subject, str)
        or not subject
        or not isinstance(email, str)
        or not email
    ):
        logger.info("Rejected an access token: not an authenticated user")
        raise _unauthorized()

    metadata = claims.get("user_metadata")
    full_name = metadata.get("full_name") if isinstance(metadata, dict) else None
    return CurrentUser(
        id=subject,
        email=email,
        full_name=full_name if isinstance(full_name, str) else None,
        token=token,
    )


async def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> CurrentUser:
    """Dependency: the authenticated caller. A missing or invalid token is a 401."""
    if credentials is None:
        raise _unauthorized()
    return verify_token(credentials.credentials, request.app.state.settings.jwt_secret)
