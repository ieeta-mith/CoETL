"""The application as it is assembled: CORS, error responses and the health probe."""

from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient

from api.config import Settings
from api.main import create_app
from api.utils.airflow_api import AirflowAPIError

ORIGIN = "https://coetl.example"


def settings(**overrides) -> Settings:
    values = {
        "airflow_api_url": "http://airflow-apiserver:8080",
        "airflow_username": "coetl-service",
        "airflow_password": "a-password",
        "supabase_url": "http://supabase-envoy:8000",
        "supabase_anon_key": "an-anon-key",
        "jwt_secret": "j" * 40,
        "frontend_url": ORIGIN,
    }
    values.update(overrides)
    return Settings(**values)


def test_health_answers():
    with TestClient(create_app(settings())) as client:
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_an_allowed_origin_is_permitted():
    app = create_app(settings(cors_allowed_origins=(ORIGIN,)))
    with TestClient(app) as client:
        response = client.get("/health", headers={"Origin": ORIGIN})
    assert response.headers["access-control-allow-origin"] == ORIGIN
    assert response.headers["access-control-allow-credentials"] == "true"


def test_an_origin_that_is_not_on_the_list_is_not_permitted():
    """No reflection: an unlisted origin gets no allow header, whatever it claims to be."""
    app = create_app(settings(cors_allowed_origins=(ORIGIN,)))
    with TestClient(app) as client:
        response = client.get("/health", headers={"Origin": "https://coetl.example.attacker.test"})
    assert "access-control-allow-origin" not in response.headers


def test_a_codespaces_style_origin_is_not_permitted():
    """The origin pattern this service used to trust is now just an unlisted origin."""
    app = create_app(settings(cors_allowed_origins=(ORIGIN,)))
    with TestClient(app) as client:
        response = client.get("/health", headers={"Origin": "https://fuzzy-space.app.github.dev"})
    assert "access-control-allow-origin" not in response.headers


def test_no_allow_list_means_no_cross_origin_access():
    with TestClient(create_app(settings())) as client:
        response = client.get("/health", headers={"Origin": ORIGIN})
    assert "access-control-allow-origin" not in response.headers


def test_the_schema_is_not_published_by_default():
    """Interactive docs describe every endpoint; they are opt-in, not on."""
    with TestClient(create_app(settings())) as client:
        assert client.get("/docs").status_code == 404
        assert client.get("/openapi.json").status_code == 404


def test_the_schema_can_be_turned_on(monkeypatch):
    monkeypatch.setenv("API_DOCS_ENABLED", "true")
    with TestClient(create_app(settings())) as client:
        assert client.get("/openapi.json").status_code == 200


def test_an_airflow_failure_becomes_its_status_and_nothing_more():
    app = create_app(settings())

    @app.get("/boom")
    async def boom():
        raise AirflowAPIError("Airflow is unavailable", status_code=503)

    with TestClient(app) as client:
        response = client.get("/boom")

    assert response.status_code == 503
    assert response.json() == {"detail": "Airflow is unavailable"}


def test_the_airflow_client_lives_for_the_life_of_the_process():
    """One pooled client, opened on startup and closed on shutdown."""
    app = create_app(settings())
    with TestClient(app):
        client = app.state.airflow
        assert isinstance(client._client, httpx.AsyncClient)
    assert client._client.is_closed


def test_a_rejected_field_is_named_but_its_value_is_not_repeated():
    """The default validation response echoes the submitted value, which here is a password."""
    body = {"email": "person@example.com", "full_name": "A Person", "password": "short"}
    with TestClient(create_app(settings())) as client:
        response = client.post("/api/auth/signup", json=body)
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "password"]
    assert "short" not in response.text.replace("Password must be at least", "")
    assert "input" not in response.text
