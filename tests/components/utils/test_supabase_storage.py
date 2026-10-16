"""The workers' storage client, against a mock transport."""

from __future__ import annotations

import httpx
import pytest

pytest.importorskip("storage3", reason="storage3 is not installed in this environment")

from components.utils.supabase_storage import StorageNotConfigured, download_from_bucket  # noqa: E402

URL = "http://supabase-envoy:8000"
ANON = "public-anon-key"
TOKEN = "worker-token-value"


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", URL + "/")
    monkeypatch.setenv("SUPABASE_ANON_KEY", ANON)
    monkeypatch.setenv("STORAGE_WORKER_TOKEN", TOKEN)


def client_returning(response: httpx.Response):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return response

    return seen, httpx.Client(transport=httpx.MockTransport(handler))


def test_it_fetches_an_object_with_the_workers_token(configured):
    seen, http_client = client_returning(httpx.Response(200, content=b"a,b\n1,2\n"))

    data = download_from_bucket("uploads/user-1/data.csv", "user-uploads", http_client=http_client)

    assert data == b"a,b\n1,2\n"
    request = seen[0]
    assert request.method == "GET"
    assert request.url.path == "/storage/v1/object/user-uploads/uploads/user-1/data.csv"
    assert request.headers["apikey"] == ANON
    assert request.headers["authorization"] == f"Bearer {TOKEN}"


@pytest.mark.parametrize("missing", ["SUPABASE_URL", "SUPABASE_ANON_KEY", "STORAGE_WORKER_TOKEN"])
def test_it_refuses_to_run_without_its_configuration(configured, monkeypatch, missing):
    monkeypatch.delenv(missing)
    with pytest.raises(StorageNotConfigured, match=missing):
        download_from_bucket("uploads/u/x.csv", "user-uploads")


def test_the_service_role_key_is_not_something_it_reads(configured, monkeypatch):
    """A worker given only its own token has nothing broader to fall back on."""
    monkeypatch.setenv("SERVICE_ROLE_KEY", "the-all-powerful-key")
    seen, http_client = client_returning(httpx.Response(200, content=b"x"))

    download_from_bucket("uploads/u/x.csv", "user-uploads", http_client=http_client)

    assert "the-all-powerful-key" not in str(seen[0].headers)


def test_a_missing_object_is_an_error(configured):
    _, http_client = client_returning(
        httpx.Response(400, json={"statusCode": "404", "error": "not_found", "message": "Object not found"})
    )
    with pytest.raises(Exception):
        download_from_bucket("uploads/u/missing.csv", "user-uploads", http_client=http_client)
