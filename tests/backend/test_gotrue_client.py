"""The auth-service client, against a mock transport.

What matters here is what goes on the wire - which credential accompanies which call - and what
does not come back out: the service's own error text.
"""

from __future__ import annotations

import asyncio
import json
import logging

import httpx
import pytest

from api.services.gotrue import AuthServiceError, GoTrueClient

BASE = "http://supabase-envoy:8000/auth/v1"
ANON = "anon-key-value"
UPSTREAM_TEXT = "User person@example.com is banned for reasons-only-upstream-knows"


def client_with(handler) -> GoTrueClient:
    return GoTrueClient(BASE, ANON, transport=httpx.MockTransport(handler))


def recorder(response: httpx.Response | None = None):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return response or httpx.Response(200, json={"ok": True})

    return seen, handler


def test_sign_up_sends_the_name_as_user_metadata():
    async def scenario():
        seen, handler = recorder()
        await client_with(handler).sign_up(
            "person@example.com", "pw", "A Person", "https://coetl.example/auth/login"
        )

        request = seen[0]
        assert (request.method, request.url.path) == ("POST", "/auth/v1/signup")
        assert request.url.params["redirect_to"] == "https://coetl.example/auth/login"
        assert json.loads(request.content) == {
            "email": "person@example.com",
            "password": "pw",
            "data": {"full_name": "A Person"},
        }

    asyncio.run(scenario())

def test_sign_in_uses_the_password_grant():
    async def scenario():
        seen, handler = recorder()
        await client_with(handler).sign_in("person@example.com", "pw")

        request = seen[0]
        assert request.url.path == "/auth/v1/token"
        assert request.url.params["grant_type"] == "password"

    asyncio.run(scenario())

def test_the_public_key_goes_on_every_call_and_no_user_token_on_the_open_ones():
    async def scenario():
        seen, handler = recorder()
        client = client_with(handler)
        await client.sign_up("a@example.com", "pw", "A", "https://coetl.example/auth/login")
        await client.sign_in("a@example.com", "pw")
        await client.recover("a@example.com", "https://coetl.example/auth/reset-password")

        assert [request.headers["apikey"] for request in seen] == [ANON] * 3
        assert all("authorization" not in request.headers for request in seen)

    asyncio.run(scenario())

def test_a_call_on_a_users_behalf_carries_that_users_token():
    async def scenario():
        seen, handler = recorder()
        client = client_with(handler)
        await client.sign_out("token-of-the-caller")
        await client.update_user("token-of-the-caller", {"password": "pw"})

        assert [request.headers["authorization"] for request in seen] == ["Bearer token-of-the-caller"] * 2
        assert seen[0].url.params["scope"] == "local"
        assert (seen[1].method, seen[1].url.path) == ("PUT", "/auth/v1/user")

    asyncio.run(scenario())

def test_recover_names_where_the_link_should_return():
    async def scenario():
        seen, handler = recorder()
        await client_with(handler).recover("a@example.com", "https://coetl.example/auth/reset-password")
        assert seen[0].url.params["redirect_to"] == "https://coetl.example/auth/reset-password"

    asyncio.run(scenario())

def test_the_error_code_and_status_are_kept_and_the_text_is_not(caplog):
    async def scenario():
        response = httpx.Response(
            400, json={"error_code": "invalid_credentials", "msg": UPSTREAM_TEXT}
        )
        _, handler = recorder(response)

        with caplog.at_level(logging.DEBUG):
            with pytest.raises(AuthServiceError) as caught:
                await client_with(handler).sign_in("person@example.com", "pw")

        assert caught.value.status_code == 400
        assert caught.value.code == "invalid_credentials"
        assert "reasons-only-upstream-knows" not in str(caught.value)
        assert "reasons-only-upstream-knows" not in caplog.text
        assert "person@example.com" not in caplog.text

    asyncio.run(scenario())

def test_an_older_error_shape_is_read_too():
    async def scenario():
        _, handler = recorder(httpx.Response(422, json={"code": 422, "msg": UPSTREAM_TEXT}))
        with pytest.raises(AuthServiceError) as caught:
            await client_with(handler).sign_up("a@example.com", "pw", "A", "https://x.example/")
        assert caught.value.status_code == 422
        assert caught.value.code == "422"

    asyncio.run(scenario())

def test_an_error_without_a_json_body_is_still_an_error():
    async def scenario():
        _, handler = recorder(httpx.Response(503, text="<html>upstream down</html>"))
        with pytest.raises(AuthServiceError) as caught:
            await client_with(handler).sign_in("a@example.com", "pw")
        assert caught.value.status_code == 503
        assert caught.value.code is None

    asyncio.run(scenario())

def test_an_unreachable_service_is_a_502(caplog):
    async def scenario():
        def handler(request):
            raise httpx.ConnectError("connection refused to http://supabase-envoy:8000")

        with caplog.at_level(logging.DEBUG):
            with pytest.raises(AuthServiceError) as caught:
                await client_with(handler).sign_in("a@example.com", "pw")

        assert caught.value.status_code == 502
        assert "supabase-envoy" not in str(caught.value)
        assert "supabase-envoy" not in caplog.text

    asyncio.run(scenario())

def test_a_success_that_is_not_json_is_refused():
    async def scenario():
        _, handler = recorder(httpx.Response(200, text="not json"))
        with pytest.raises(AuthServiceError) as caught:
            await client_with(handler).sign_in("a@example.com", "pw")
        assert caught.value.status_code == 502

    asyncio.run(scenario())

def test_an_empty_success_is_an_empty_result():
    async def scenario():
        _, handler = recorder(httpx.Response(204))
        assert await client_with(handler).sign_out("t") is None

    asyncio.run(scenario())
