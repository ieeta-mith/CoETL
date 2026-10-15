"""The auth routes, end to end against a stand-in auth service.

The stand-in records every call it receives, so a test can assert both what the route answered
and what it asked of the service on the caller's behalf.
"""

from __future__ import annotations

import logging
import time

import httpx
import jwt
import pytest
from fastapi.testclient import TestClient

from api.config import Settings
from api.main import create_app
from api.services.gotrue import GoTrueClient

SECRET = "s" * 64
FRONTEND = "https://coetl.example"
PASSWORD = "Str0ng!Passw0rd"
UPSTREAM_TEXT = "upstream-only-detail about person@example.com"


def token_for(user_id: str, email: str, name: str = "A Person") -> str:
    now = int(time.time())
    return jwt.encode(
        {
            "sub": user_id,
            "aud": "authenticated",
            "role": "authenticated",
            "email": email,
            "exp": now + 3600,
            "user_metadata": {"full_name": name},
        },
        SECRET,
        algorithm="HS256",
    )


ALICE = token_for("11111111-1111-1111-1111-111111111111", "alice@example.com", "Alice")
BOB = token_for("22222222-2222-2222-2222-222222222222", "bob@example.com", "Bob")


class FakeAuthService:
    """Answers the calls the routes make, and remembers them."""

    def __init__(self):
        self.calls: list[httpx.Request] = []
        self.responses: dict[str, httpx.Response] = {}

    def respond(self, path: str, response: httpx.Response) -> None:
        self.responses[path] = response

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        path = request.url.path.removeprefix("/auth/v1")
        if path in self.responses:
            return self.responses[path]
        defaults = {
            "/signup": httpx.Response(200, json={"id": "new-user"}),
            "/token": httpx.Response(
                200,
                json={
                    "access_token": ALICE,
                    "refresh_token": "refresh-token-that-must-not-leak",
                    "expires_in": 3600,
                    "user": {"id": "11111111-1111-1111-1111-111111111111", "email": "alice@example.com",
                             "user_metadata": {"full_name": "Alice"}},
                },
            ),
            "/logout": httpx.Response(204),
            "/recover": httpx.Response(200, json={}),
            "/user": httpx.Response(
                200,
                json={"id": "11111111-1111-1111-1111-111111111111", "email": "alice@example.com",
                      "user_metadata": {"full_name": "Alice Renamed"}},
            ),
        }
        return defaults[path]


@pytest.fixture
def service():
    return FakeAuthService()


@pytest.fixture
def client(service, monkeypatch):
    settings = Settings(
        airflow_api_url="http://airflow:8080",
        airflow_username="u",
        airflow_password="p",
        supabase_url="http://supabase-envoy:8000",
        supabase_anon_key="anon",
        jwt_secret=SECRET,
        frontend_url=FRONTEND,
    )
    monkeypatch.setattr(
        "api.main.GoTrueClient",
        lambda base, key: GoTrueClient(base, key, transport=httpx.MockTransport(service)),
    )
    with TestClient(create_app(settings)) as test_client:
        yield test_client


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# --- sign-up ---------------------------------------------------------------------------------


def test_sign_up_registers_and_answers_with_a_message_only(client, service):
    response = client.post(
        "/api/auth/signup",
        json={"email": "new@example.com", "full_name": "New Person", "password": PASSWORD},
    )

    assert response.status_code == 200
    assert set(response.json()) == {"message"}
    assert "new@example.com" not in response.text and "new-user" not in response.text
    assert service.calls[0].url.path == "/auth/v1/signup"


def test_the_confirmation_link_returns_to_the_sign_in_page(client, service):
    client.post(
        "/api/auth/signup",
        json={"email": "new@example.com", "full_name": "New Person", "password": PASSWORD},
    )
    assert service.calls[0].url.params["redirect_to"] == f"{FRONTEND}/auth/login"


def test_a_weak_password_never_reaches_the_service(client, service):
    response = client.post(
        "/api/auth/signup",
        json={"email": "new@example.com", "full_name": "New Person", "password": "weak"},
    )
    assert response.status_code == 422
    assert service.calls == []


def test_a_refused_sign_up_does_not_repeat_what_the_service_said(client, service):
    service.respond(
        "/signup", httpx.Response(422, json={"error_code": "user_already_exists", "msg": UPSTREAM_TEXT})
    )
    response = client.post(
        "/api/auth/signup",
        json={"email": "new@example.com", "full_name": "New Person", "password": PASSWORD},
    )
    assert response.status_code == 400
    assert response.json() == {"detail": "Registration failed"}


@pytest.mark.parametrize("upstream, expected", [(429, 429), (500, 502), (503, 502)])
def test_sign_up_passes_on_throttling_and_hides_outages(client, service, upstream, expected):
    service.respond("/signup", httpx.Response(upstream, json={"msg": UPSTREAM_TEXT}))
    response = client.post(
        "/api/auth/signup",
        json={"email": "new@example.com", "full_name": "New Person", "password": PASSWORD},
    )
    assert response.status_code == expected
    assert "upstream-only-detail" not in response.text


# --- sign-in ---------------------------------------------------------------------------------


def test_sign_in_returns_the_access_token_and_not_the_refresh_token(client):
    response = client.post(
        "/api/auth/signin", json={"email": "alice@example.com", "password": "whatever"}
    )

    body = response.json()
    assert response.status_code == 200
    assert body["access_token"] == ALICE
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 3600
    assert body["user"] == {
        "id": "11111111-1111-1111-1111-111111111111",
        "email": "alice@example.com",
        "full_name": "Alice",
    }
    assert "refresh" not in response.text


def test_bad_credentials_are_a_401_with_a_fixed_message(client, service):
    service.respond(
        "/token", httpx.Response(400, json={"error_code": "invalid_credentials", "msg": UPSTREAM_TEXT})
    )
    response = client.post("/api/auth/signin", json={"email": "a@example.com", "password": "x"})
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid email or password"}


def test_an_unconfirmed_address_is_told_so(client, service):
    service.respond("/token", httpx.Response(400, json={"error_code": "email_not_confirmed"}))
    response = client.post("/api/auth/signin", json={"email": "a@example.com", "password": "x"})
    assert response.status_code == 403
    assert response.json() == {"detail": "Email address not confirmed"}


@pytest.mark.parametrize("upstream, expected", [(429, 429), (500, 502)])
def test_sign_in_passes_on_throttling_and_hides_outages(client, service, upstream, expected):
    service.respond("/token", httpx.Response(upstream, json={"msg": UPSTREAM_TEXT}))
    response = client.post("/api/auth/signin", json={"email": "a@example.com", "password": "x"})
    assert response.status_code == expected
    assert "upstream-only-detail" not in response.text


def test_a_session_without_a_token_is_not_passed_on(client, service):
    service.respond("/token", httpx.Response(200, json={"user": {}}))
    response = client.post("/api/auth/signin", json={"email": "a@example.com", "password": "x"})
    assert response.status_code == 502


# --- sign-out --------------------------------------------------------------------------------


def test_sign_out_ends_the_callers_own_session(client, service):
    response = client.post("/api/auth/signout", headers=bearer(ALICE))
    assert response.status_code == 200
    assert service.calls[0].headers["authorization"] == f"Bearer {ALICE}"


def test_signing_out_needs_a_token(client, service):
    assert client.post("/api/auth/signout").status_code == 401
    assert service.calls == []


def test_a_session_that_is_already_gone_still_signs_out(client, service):
    service.respond("/logout", httpx.Response(403, json={"error_code": "session_not_found"}))
    assert client.post("/api/auth/signout", headers=bearer(ALICE)).status_code == 200


# --- password reset --------------------------------------------------------------------------


def test_a_reset_link_returns_to_the_web_application(client, service):
    response = client.post("/api/auth/reset-password", json={"email": "alice@example.com"})
    assert response.status_code == 200
    assert service.calls[0].url.params["redirect_to"] == f"{FRONTEND}/auth/reset-password"


def test_the_answer_does_not_depend_on_whether_the_address_is_known(client, service):
    known = client.post("/api/auth/reset-password", json={"email": "alice@example.com"})
    service.respond("/recover", httpx.Response(400, json={"error_code": "user_not_found"}))
    unknown = client.post("/api/auth/reset-password", json={"email": "nobody@example.com"})
    assert known.status_code == unknown.status_code == 200
    assert known.json() == unknown.json()


@pytest.mark.parametrize("upstream, expected", [(429, 429), (500, 502)])
def test_reset_passes_on_throttling_and_outages(client, service, upstream, expected):
    service.respond("/recover", httpx.Response(upstream))
    response = client.post("/api/auth/reset-password", json={"email": "alice@example.com"})
    assert response.status_code == expected


# --- the caller's own profile ----------------------------------------------------------------


def test_me_needs_a_token(client):
    assert client.get("/api/auth/me").status_code == 401


def test_a_rename_is_sent_as_user_metadata_with_the_callers_token(client, service):
    response = client.put(
        "/api/auth/update-profile", json={"full_name": "Alice Renamed"}, headers=bearer(ALICE)
    )
    assert response.status_code == 200
    assert response.json()["user"]["full_name"] == "Alice Renamed"
    request = service.calls[0]
    assert (request.method, request.url.path) == ("PUT", "/auth/v1/user")
    assert request.headers["authorization"] == f"Bearer {ALICE}"
    assert b'"data"' in request.content and b"Alice Renamed" in request.content


def test_an_unchanged_email_is_not_resent(client, service):
    client.put(
        "/api/auth/update-profile",
        json={"full_name": "Alice", "email": "alice@example.com"},
        headers=bearer(ALICE),
    )
    assert b'"email"' not in service.calls[0].content


def test_two_users_updating_at_once_each_act_only_on_themselves(client, service):
    """A shared, stateful client would send both updates as whoever signed in last."""
    client.put("/api/auth/update-profile", json={"full_name": "Alice 2"}, headers=bearer(ALICE))
    client.put("/api/auth/update-profile", json={"full_name": "Bob 2"}, headers=bearer(BOB))
    client.put("/api/auth/update-profile", json={"full_name": "Alice 3"}, headers=bearer(ALICE))

    assert [call.headers["authorization"] for call in service.calls] == [
        f"Bearer {ALICE}",
        f"Bearer {BOB}",
        f"Bearer {ALICE}",
    ]


def test_a_session_the_service_no_longer_knows_is_a_401(client, service):
    service.respond("/user", httpx.Response(401, json={"error_code": "bad_jwt"}))
    response = client.put(
        "/api/auth/update-profile", json={"full_name": "Alice"}, headers=bearer(ALICE)
    )
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_a_refused_update_does_not_repeat_what_the_service_said(client, service):
    service.respond("/user", httpx.Response(422, json={"error_code": "weak_password", "msg": UPSTREAM_TEXT}))
    response = client.put(
        "/api/auth/update-profile", json={"password": PASSWORD}, headers=bearer(ALICE)
    )
    assert response.status_code == 400
    assert response.json() == {"detail": "Profile update failed"}


def test_an_update_needs_a_token(client, service):
    assert client.put("/api/auth/update-profile", json={"full_name": "x"}).status_code == 401
    assert service.calls == []


# --- what is never logged --------------------------------------------------------------------


def test_no_password_or_token_reaches_the_log(client, service, caplog):
    service.respond("/user", httpx.Response(422, json={"error_code": "weak_password", "msg": UPSTREAM_TEXT}))
    with caplog.at_level(logging.DEBUG):
        client.post(
            "/api/auth/signup",
            json={"email": "new@example.com", "full_name": "New Person", "password": PASSWORD},
        )
        client.post("/api/auth/signin", json={"email": "alice@example.com", "password": PASSWORD})
        client.put("/api/auth/update-profile", json={"password": PASSWORD}, headers=bearer(ALICE))
        client.get("/api/auth/me", headers=bearer("garbage"))

    for secret in (PASSWORD, ALICE, "refresh-token-that-must-not-leak", "upstream-only-detail"):
        assert secret not in caplog.text
