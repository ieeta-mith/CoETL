"""Behavioural tests for the XML extraction component."""

from __future__ import annotations

import pytest

from conftest import call_component

pytest.importorskip("airflow.sdk", reason="Airflow is not installed in this environment")

from components.extraction.xml import xml_extract  # noqa: E402


class FakeResponse:
    def __init__(self, content: bytes):
        self.content = content

    def raise_for_status(self):
        pass


def test_reads_leaf_elements_from_a_file(xml_file, sample_rows):
    result = call_component(xml_extract, str(xml_file))

    assert result["source_type"] == "file"
    assert result["filename"] == xml_file.name
    # Every leaf field of every <row> becomes one record.
    assert len(result["data"]) == len(sample_rows) * len(sample_rows[0])


def test_xpath_selects_specific_elements(tmp_path):
    path = tmp_path / "doc.xml"
    path.write_text(
        "<?xml version='1.0'?><root><item id='1'>a</item><item id='2'>b</item></root>",
        encoding="utf-8",
    )

    result = call_component(xml_extract, str(path), xpath="//item")

    assert result["data"] == [
        {"tag": "item", "text": "a", "@id": "1"},
        {"tag": "item", "text": "b", "@id": "2"},
    ]


def test_fetches_from_a_url(monkeypatch):
    monkeypatch.setattr(
        "components.extraction.xml.requests.get",
        lambda url, timeout: FakeResponse(b"<root><item>a</item></root>"),
    )

    result = call_component(xml_extract, "https://example.com/data.xml", xpath="//item")

    assert result["source_type"] == "url"
    assert result["data"] == [{"tag": "item", "text": "a"}]


def test_missing_file_is_reported_as_a_value_error(tmp_path):
    with pytest.raises(ValueError, match="not found"):
        call_component(xml_extract, str(tmp_path / "missing.xml"))
