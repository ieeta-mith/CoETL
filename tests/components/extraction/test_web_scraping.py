"""Behavioural tests for the web scraping component, against a mocked transport."""

from __future__ import annotations

import pytest
import requests

from conftest import call_component

pytest.importorskip("airflow.sdk", reason="Airflow is not installed in this environment")

from components.extraction.web_scraping import web_scraping  # noqa: E402


class FakeResponse:
    def __init__(self, html: str):
        self.content = html.encode("utf-8")

    def raise_for_status(self):
        pass


@pytest.fixture(autouse=True)
def no_wait(monkeypatch):
    monkeypatch.setattr("components.extraction.web_scraping.time.sleep", lambda seconds: None)


def test_css_selector_extracts_matching_elements(monkeypatch):
    html = "<html><body><p class='item'>one</p><p class='item'>two</p></body></html>"
    monkeypatch.setattr(
        "components.extraction.web_scraping.requests.get", lambda url, headers, timeout: FakeResponse(html)
    )

    result = call_component(web_scraping, "https://example.com", css_selector="p.item")

    assert result["elements_found"] == 2
    assert [row["text"] for row in result["data"]] == ["one", "two"]
    assert all(row["source_url"] == "https://example.com" for row in result["data"])


def test_no_selector_extracts_common_content(monkeypatch):
    html = "<html><head><title>My Page</title></head><body><h1>Heading</h1><p>A longer paragraph.</p></body></html>"
    monkeypatch.setattr(
        "components.extraction.web_scraping.requests.get", lambda url, headers, timeout: FakeResponse(html)
    )

    result = call_component(web_scraping, "https://example.com")

    content_types = {row["content_type"] for row in result["data"]}
    assert {"title", "heading", "paragraph"} <= content_types


def test_no_matches_reports_a_placeholder_row(monkeypatch):
    monkeypatch.setattr(
        "components.extraction.web_scraping.requests.get",
        lambda url, headers, timeout: FakeResponse("<html><body></body></html>"),
    )

    result = call_component(web_scraping, "https://example.com", css_selector=".missing")

    assert result["elements_found"] == 0
    assert result["data"] == [{"content": None, "url": "https://example.com", "message": "No matching elements found", "source_url": "https://example.com"}]


def test_request_failure_raises_a_value_error(monkeypatch):
    def boom(url, headers, timeout):
        raise requests.ConnectionError("refused")

    monkeypatch.setattr("components.extraction.web_scraping.requests.get", boom)

    with pytest.raises(ValueError, match="Failed to fetch webpage"):
        call_component(web_scraping, "https://example.com")
