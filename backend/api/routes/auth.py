"""Account routes: sign-up, sign-in, sign-out, password reset and the caller's own profile.

Every failure is answered with a fixed message chosen here. What the auth service said about it is
logged by the client and goes no further, so a response cannot be used to learn which addresses
have accounts, or how the service is configured.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status

from api.schemas.user import (
    EmailRequest,
    TokenResponse,
    UserInfo,
    UserLogin,
    UserRegister,
    UserUpdate,
)
from api.services.gotrue import AuthServiceError, GoTrueClient
from api.utils.auth import CurrentUser, get_current_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/auth", tags=["auth"])

# Where the links in the emails return to, appended to the web application's origin. The auth
# service only redirects to an address on its allow-list, so these have to be ones it permits.
RESET_PASSWORD_PATH = "/auth/reset-password"
CONFIRMATION_PATH = "/auth/login"


def get_gotrue(request: Request) -> GoTrueClient:
    return request.app.state.gotrue


def _failure(exc: AuthServiceError, message: str) -> HTTPException:
    """The response for an auth-service failure: the caller's message, or a fixed one."""
    if exc.status_code == status.HTTP_429_TOO_MANY_REQUESTS:
        return HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts. Try again later.")
    if exc.status_code >= 500:
        return HTTPException(status.HTTP_502_BAD_GATEWAY, "The authentication service is unavailable")
    return HTTPException(status.HTTP_400_BAD_REQUEST, message)


def _user_info(user: dict[str, Any]) -> UserInfo:
    metadata = user.get("user_metadata")
    full_name = metadata.get("full_name") if isinstance(metadata, dict) else None
    return UserInfo(
        id=str(user.get("id", "")),
        email=str(user.get("email", "")),
        full_name=full_name if isinstance(full_name, str) else None,
    )


@router.post("/signup")
async def signup(
    body: UserRegister, request: Request, gotrue: GoTrueClient = Depends(get_gotrue)
) -> dict[str, str]:
    """Register an account.

    The answer is the same whether or not the address is already registered, and says nothing
    about whether confirmation is required: that depends on how the auth service is configured.
    """
    redirect_to = f"{request.app.state.settings.frontend_url}{CONFIRMATION_PATH}"
    try:
        await gotrue.sign_up(body.email, body.password, body.full_name, redirect_to)
    except AuthServiceError as exc:
        raise _failure(exc, "Registration failed") from exc
    return {"message": "Account created. If a confirmation email is required, follow its link, then sign in."}


@router.post("/signin", response_model=TokenResponse)
async def signin(body: UserLogin, gotrue: GoTrueClient = Depends(get_gotrue)) -> TokenResponse:
    try:
        session = await gotrue.sign_in(body.email, body.password)
    except AuthServiceError as exc:
        if exc.code == "email_not_confirmed":
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Email address not confirmed") from exc
        if exc.status_code in (status.HTTP_429_TOO_MANY_REQUESTS,) or exc.status_code >= 500:
            raise _failure(exc, "") from exc
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password") from exc

    token = session.get("access_token")
    user = session.get("user")
    if not isinstance(token, str) or not isinstance(user, dict):
        logger.error("Auth service answered a sign-in without a session")
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "The authentication service is unavailable")

    # The refresh token is deliberately not passed on: the browser holds the access token only.
    return TokenResponse(
        access_token=token,
        expires_in=int(session.get("expires_in") or 0),
        user=_user_info(user),
    )


@router.post("/signout")
async def signout(
    current_user: CurrentUser = Depends(get_current_user),
    gotrue: GoTrueClient = Depends(get_gotrue),
) -> dict[str, str]:
    """End the caller's session. A session that is already gone is not an error."""
    try:
        await gotrue.sign_out(current_user.token)
    except AuthServiceError as exc:
        logger.info("Sign-out for user %s did not reach a live session (%s)", current_user.id, exc.status_code)
    return {"message": "Signed out"}


@router.post("/reset-password")
async def reset_password(
    body: EmailRequest, request: Request, gotrue: GoTrueClient = Depends(get_gotrue)
) -> dict[str, str]:
    """Send a password-reset email. The answer does not depend on whether the address is known."""
    redirect_to = f"{request.app.state.settings.frontend_url}{RESET_PASSWORD_PATH}"
    try:
        await gotrue.recover(body.email, redirect_to)
    except AuthServiceError as exc:
        if exc.status_code == status.HTTP_429_TOO_MANY_REQUESTS or exc.status_code >= 500:
            raise _failure(exc, "") from exc
        # Any other refusal is logged by the client and answered as if it had been sent.
    return {"message": "If that address has an account, a reset link is on its way."}


@router.get("/me", response_model=UserInfo)
async def me(current_user: CurrentUser = Depends(get_current_user)) -> UserInfo:
    return UserInfo(id=current_user.id, email=current_user.email, full_name=current_user.full_name)


@router.put("/update-profile")
async def update_profile(
    body: UserUpdate,
    current_user: CurrentUser = Depends(get_current_user),
    gotrue: GoTrueClient = Depends(get_gotrue),
) -> dict[str, Any]:
    """Change the caller's name, email or password.

    The update is made with the caller's own token, so it can only ever be applied to them. The
    same route finishes a password reset: the link in the email signs the user in with a
    short-lived token, and that token is what authorises the new password.
    """
    attributes: dict[str, Any] = {}
    if body.full_name is not None:
        attributes["data"] = {"full_name": body.full_name}
    if body.email is not None and body.email != current_user.email:
        attributes["email"] = body.email
    if body.password is not None:
        attributes["password"] = body.password
    if not attributes:
        return {"message": "No changes to update"}

    try:
        user = await gotrue.update_user(current_user.token, attributes)
    except AuthServiceError as exc:
        if exc.status_code in (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN):
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED,
                "Could not validate credentials",
                headers={"WWW-Authenticate": "Bearer"},
            ) from exc
        raise _failure(exc, "Profile update failed") from exc

    logger.info("Updated the profile of user %s (%s)", current_user.id, ", ".join(sorted(attributes)))
    return {"message": "Profile updated", "user": _user_info(user).model_dump()}
