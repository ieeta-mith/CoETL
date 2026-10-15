"""Client for the auth service (GoTrue), reached through the Supabase gateway.

Plain HTTP calls, one per operation, each carrying exactly the credentials it needs: the public
key the gateway requires on every request, and - where the operation acts on a user - that user's
own access token. There is deliberately no client object holding a session. A shared client that
remembers whoever signed in last will, on the next request from anyone else, act as that user.

Failures are raised as `AuthServiceError`, which carries the status and GoTrue's error code and
nothing else. The message GoTrue sent is not propagated or logged: it can name the address that
was tried, and the caller has no use for it.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT = 10.0


class AuthServiceError(RuntimeError):
    """The auth service could not be reached, or refused the request."""

    def __init__(self, status_code: int, code: str | None = None) -> None:
        super().__init__(f"auth service answered {status_code} ({code or 'no code'})")
        self.status_code = status_code
        self.code = code


class GoTrueClient:
    """The auth operations CoETL uses."""

    def __init__(
        self,
        base_url: str,
        anon_key: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._anon_key = anon_key
        self._client = httpx.AsyncClient(transport=transport, timeout=timeout)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json: dict[str, Any] | None = None,
        params: dict[str, str] | None = None,
        access_token: str | None = None,
    ) -> dict[str, Any]:
        headers = {"apikey": self._anon_key}
        if access_token:
            headers["Authorization"] = f"Bearer {access_token}"

        try:
            response = await self._client.request(
                method, f"{self._base_url}{path}", json=json, params=params, headers=headers
            )
        except httpx.RequestError as exc:
            logger.error("Auth service unreachable on %s %s: %s", method, path, type(exc).__name__)
            raise AuthServiceError(502) from exc

        if response.status_code >= 400:
            code = None
            try:
                body = response.json()
                code = body.get("error_code") or body.get("code")
            except ValueError:
                pass
            logger.warning(
                "Auth service refused %s %s: %s %s", method, path, response.status_code, code
            )
            raise AuthServiceError(response.status_code, str(code) if code else None)

        try:
            payload = response.json() if response.content else {}
        except ValueError as exc:
            logger.error("Auth service answered %s %s with a body that is not JSON", method, path)
            raise AuthServiceError(502) from exc
        return payload if isinstance(payload, dict) else {}

    async def sign_up(
        self, email: str, password: str, full_name: str, redirect_to: str
    ) -> dict[str, Any]:
        return await self._request(
            "POST",
            "/signup",
            params={"redirect_to": redirect_to},
            json={"email": email, "password": password, "data": {"full_name": full_name}},
        )

    async def sign_in(self, email: str, password: str) -> dict[str, Any]:
        return await self._request(
            "POST",
            "/token",
            params={"grant_type": "password"},
            json={"email": email, "password": password},
        )

    async def sign_out(self, access_token: str) -> None:
        # Local scope: this session only, not every session the user has open elsewhere.
        await self._request(
            "POST", "/logout", params={"scope": "local"}, access_token=access_token
        )

    async def recover(self, email: str, redirect_to: str) -> None:
        await self._request(
            "POST", "/recover", params={"redirect_to": redirect_to}, json={"email": email}
        )

    async def update_user(self, access_token: str, attributes: dict[str, Any]) -> dict[str, Any]:
        return await self._request("PUT", "/user", json=attributes, access_token=access_token)
