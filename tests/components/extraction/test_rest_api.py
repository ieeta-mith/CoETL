"""Behavioural tests for the REST API extraction component, against a mocked transport."""

from __future__ import annotations

import pytest
import requests

from conftest import call_component

pytest.importorskip("airflow.sdk", reason="Airflow is not installed in this environment")

from components.extraction.rest_api import rest_api  # noqa: E402


class FakeResponse:
    def __init__(self, payload, status: int = 200):
        self._payload = payload
        self.status_code = status
        self.text = str(payload)

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"status {self.status_code}")

    def json(self):
        return self._payload


def test_a_single_page_json_list(monkeypatch):
    monkeypatch.setattr(
        "components.extraction.rest_api.requests.request",
        lambda method, url, headers, timeout: FakeResponse([{"id": 1}, {"id": 2}]),
    )

    result = call_component(rest_api, "https://example.com/items")

    assert result["data"] == [{"id": 1}, {"id": 2}]
    assert result["pages_fetched"] == 1
    assert result["total_records"] == 2


def test_bearer_token_is_normalised(monkeypatch):
    seen = {}

    def fake_request(method, url, headers, timeout):
        seen["headers"] = headers
        return FakeResponse([])

    monkeypatch.setattr("components.extraction.rest_api.requests.request", fake_request)

    call_component(rest_api, "https://example.com/items", auth_token="abc123")

    assert seen["headers"]["Authorization"] == "Bearer abc123"


def test_pagination_follows_a_next_cursor(monkeypatch):
    pages = [
        {"data": [{"id": 1}], "next": True},
        {"data": [{"id": 2}], "next": False},
    ]
    calls = {"count": 0}

    def fake_request(method, url, headers, timeout):
        response = FakeResponse(pages[calls["count"]])
        calls["count"] += 1
        return response

    monkeypatch.setattr("components.extraction.rest_api.requests.request", fake_request)
    monkeypatch.setattr("components.extraction.rest_api.time.sleep", lambda seconds: None)

    result = call_component(rest_api, "https://example.com/items", pagination=True)

    assert result["data"] == [{"id": 1}, {"id": 2}]
    assert result["pages_fetched"] == 2
    assert calls["count"] == 2


def test_an_error_response_raises_a_value_error(monkeypatch):
    monkeypatch.setattr(
        "components.extraction.rest_api.requests.request",
        lambda method, url, headers, timeout: FakeResponse({}, status=500),
    )

    with pytest.raises(ValueError, match="API request failed"):
        call_component(rest_api, "https://example.com/items")
