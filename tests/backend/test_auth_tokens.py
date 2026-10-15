"""Verifying the access token a request carries.

The token is whatever the caller sends, so the interesting cases are the ones that must be
refused: a token with the wrong signature, algorithm, audience or role, and the public keys that
share the signing secret but were never meant to identify a user.
"""

from __future__ import annotations

import logging
import time

import jwt
import pytest
from fastapi.testclient import TestClient

from api.config import Settings
from api.main import create_app
from api.utils.auth import CurrentUser, verify_token
from fastapi import HTTPException

SECRET = "s" * 64
USER_ID = "3f0a1c22-9b41-4d0e-8a77-2c1f5b6e0a19"


def claims(**overrides) -> dict:
    now = int(time.time())
    values = {
        "iss": "http://localhost/auth/v1",
        "sub": USER_ID,
        "aud": "authenticated",
        "role": "authenticated",
        "email": "person@example.com",
        "iat": now,
        "exp": now + 3600,
        "user_metadata": {"full_name": "A Person"},
    }
    values.update(overrides)
    return {k: v for k, v in values.items() if v is not None}


def encode(payload: dict, secret: str = SECRET, algorithm: str = "HS256") -> str:
    return jwt.encode(payload, secret, algorithm=algorithm)


def test_a_valid_token_identifies_the_user():
    user = verify_token(encode(claims()), SECRET)
    assert user.id == USER_ID
    assert user.email == "person@example.com"
    assert user.full_name == "A Person"


def test_the_credential_is_not_in_the_repr():
    token = encode(claims())
    assert token not in repr(verify_token(token, SECRET))
    assert isinstance(verify_token(token, SECRET), CurrentUser)


def refused(token: str):
    with pytest.raises(HTTPException) as caught:
        verify_token(token, SECRET)
    assert caught.value.status_code == 401
    assert caught.value.headers["WWW-Authenticate"] == "Bearer"
    return caught.value


def test_an_expired_token_is_refused():
    refused(encode(claims(exp=int(time.time()) - 10)))


def test_a_token_signed_with_another_secret_is_refused():
    refused(encode(claims(), secret="x" * 64))


def test_an_unsigned_token_is_refused():
    """`alg: none` is the classic way to claim to be anyone."""
    unsigned = jwt.encode(claims(), key=None, algorithm="none")
    refused(unsigned)


def test_a_token_that_names_another_algorithm_is_refused():
    """The algorithm is ours to choose, not the token's: this is signed correctly, with HS512."""
    refused(encode(claims(), algorithm="HS512"))


@pytest.mark.parametrize("missing", ["exp", "sub", "aud"])
def test_a_token_without_a_required_claim_is_refused(missing):
    refused(encode(claims(**{missing: None})))


def test_the_wrong_audience_is_refused():
    refused(encode(claims(aud="somebody-else")))


@pytest.mark.parametrize("role", ["service_role", "anon", "supabase_admin", "", None])
def test_only_the_authenticated_role_is_accepted(role):
    refused(encode(claims(role=role)))


def test_the_public_anon_key_is_not_a_user():
    """It is signed with the same secret and ships in every browser; it must not authenticate."""
    anon = encode({"role": "anon", "iss": "supabase", "iat": 1, "exp": int(time.time()) + 3600})
    refused(anon)


def test_the_service_role_key_is_not_a_user():
    service = encode({"role": "service_role", "iss": "supabase", "iat": 1, "exp": int(time.time()) + 3600})
    refused(service)


def test_a_token_without_an_email_is_refused():
    refused(encode(claims(email=None)))


def test_an_anonymous_sign_in_is_refused():
    refused(encode(claims(is_anonymous=True)))


@pytest.mark.parametrize("garbage", ["", "not-a-token", "a.b.c", "Bearer abc"])
def test_garbage_is_refused(garbage):
    refused(garbage)


def test_every_refusal_reads_the_same():
    """What was wrong with the token is for the log, not for whoever sent it."""
    details = {
        refused(encode(claims(exp=1))).detail,
        refused(encode(claims(), secret="x" * 64)).detail,
        refused(encode(claims(role="anon"))).detail,
        refused("garbage").detail,
    }
    assert details == {"Could not validate credentials"}


def test_a_refused_token_is_not_logged(caplog):
    token = encode(claims(exp=1))
    with caplog.at_level(logging.DEBUG):
        refused(token)
    assert token not in caplog.text
    assert any("ExpiredSignatureError" in record.getMessage() for record in caplog.records)


# --- the dependency, as a request meets it ---------------------------------------------------


def app_client() -> TestClient:
    settings = Settings(
        airflow_api_url="http://airflow:8080",
        airflow_username="u",
        airflow_password="p",
        supabase_url="http://supabase-envoy:8000",
        supabase_anon_key="anon",
        jwt_secret=SECRET,
        frontend_url="https://coetl.example",
    )
    return TestClient(create_app(settings))


def test_a_request_without_a_token_is_a_401_not_a_403():
    with app_client() as client:
        response = client.get("/api/auth/me")
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_a_request_with_another_scheme_is_a_401():
    with app_client() as client:
        response = client.get("/api/auth/me", headers={"Authorization": "Basic dXNlcjpwYXNz"})
    assert response.status_code == 401


def test_a_request_with_a_valid_token_is_identified():
    with app_client() as client:
        response = client.get("/api/auth/me", headers={"Authorization": f"Bearer {encode(claims())}"})
    assert response.status_code == 200
    assert response.json() == {"id": USER_ID, "email": "person@example.com", "full_name": "A Person"}
