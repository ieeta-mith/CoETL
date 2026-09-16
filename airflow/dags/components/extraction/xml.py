"""Extract data from an XML file or URL."""

from __future__ import annotations

import json
import os
import xml.etree.ElementTree as ElementTree
from typing import Dict, Optional

import pandas as pd
import requests
from airflow.sdk import task
from lxml import etree

from components.utils.pandas_io import to_records
from components.utils.resolve_file import resolve_input_file


def _element_to_dict(element, use_lxml: bool) -> Dict[str, object]:
    """Flatten one XML element into a single-level record."""
    if use_lxml:
        tag = etree.QName(element).localname if element.tag else "element"
    else:
        tag = element.tag.split("}")[-1] if "}" in element.tag else element.tag
    text = element.text.strip() if element.text else None

    record: Dict[str, object] = {"tag": tag}
    if text:
        record["text"] = text

    for key, value in element.attrib.items():
        attr_key = key.split("}")[-1] if "}" in key else key
        record[f"@{attr_key}"] = value

    for child in element:
        if use_lxml:
            child_tag = etree.QName(child).localname if child.tag else "child"
        else:
            child_tag = child.tag.split("}")[-1] if "}" in child.tag else child.tag
        child_text = child.text.strip() if child.text else None
        if child_text:
            record[child_tag] = child_text

    return record


@task
def xml_extract(
    source: str,
    xpath: Optional[str] = None,
    namespaces: Optional[str] = None,
    user_id: Optional[str] = None,
) -> Dict[str, object]:
    """Extract data from an XML file or URL.

    Args:
        source: XML file path or URL.
        xpath: XPath expression selecting the elements to extract.
        namespaces: XML namespaces as a JSON object (e.g. ``{"ns": "http://example.com"}``).
        user_id: Owning user id, used to resolve a relative file path.

    Returns:
        Dictionary containing extracted data and metadata.
    """
    try:
        ns_dict = json.loads(namespaces) if namespaces else {}

        if source.startswith(("http://", "https://")):
            response = requests.get(source, timeout=30)
            response.raise_for_status()
            xml_content = response.content
            source_type = "url"
            source_name = source.split("/")[-1] or "xml_response"
        else:
            file_path = source if source.startswith("/") else resolve_input_file(source, user_id)
            with open(file_path, "rb") as handle:
                xml_content = handle.read()
            source_type = "file"
            source_name = os.path.basename(source)

        try:
            root = etree.fromstring(xml_content)
            use_lxml = True
        except etree.XMLSyntaxError:
            root = ElementTree.fromstring(xml_content.decode("utf-8"))
            use_lxml = False

        if xpath:
            elements = root.xpath(xpath, namespaces=ns_dict) if use_lxml else root.findall(xpath, ns_dict)
        elif use_lxml:
            elements = root.xpath(".//*[not(*)]")  # leaf elements
        else:
            elements = list(root.iter())

        if not isinstance(elements, list):
            elements = [elements]

        records = [
            record
            for element in elements
            if hasattr(element, "tag")
            for record in [_element_to_dict(element, use_lxml)]
            if any(record.values())
        ]

        frame = pd.DataFrame(records) if records else pd.DataFrame([{"tag": "root", "text": None}])

        return {
            "data": to_records(frame),
            "filename": source_name,
            "source_type": source_type,
        }

    except requests.RequestException as exc:
        raise ValueError(f"Failed to fetch XML from URL '{source}': {exc}") from exc
    except FileNotFoundError as exc:
        raise ValueError(f"XML file not found: {source}") from exc
    except ElementTree.ParseError as exc:
        raise ValueError(f"Invalid XML format in '{source}': {exc}") from exc
