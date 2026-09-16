"""Extract data from a JSON file or API endpoint."""

from __future__ import annotations

import json
import os
from typing import Dict, Optional

import jsonpath_ng
import pandas as pd
import requests
from airflow.sdk import task

from components.utils.pandas_io import to_records
from components.utils.resolve_file import resolve_input_file


@task
def json_extract(
    source: str,
    json_path: Optional[str] = None,
    flatten_nested: bool = True,
    user_id: Optional[str] = None,
) -> Dict[str, object]:
    """Extract data from a JSON file or API endpoint.

    Args:
        source: JSON file path or API endpoint URL.
        json_path: JSONPath expression to extract specific data (e.g. ``$.data[*]``).
        flatten_nested: Whether to flatten nested JSON objects into dotted columns.
        user_id: Owning user id, used to resolve a relative file path.

    Returns:
        Dictionary containing extracted data and metadata.
    """
    try:
        if source.startswith(("http://", "https://")):
            response = requests.get(source, timeout=30)
            response.raise_for_status()
            data = response.json()
            source_type = "api"
            source_name = source.split("/")[-1] or "api_response"
        else:
            file_path = source if source.startswith("/") else resolve_input_file(source, user_id)
            with open(file_path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
            source_type = "file"
            source_name = os.path.basename(source)

        if json_path:
            try:
                matches = [match.value for match in jsonpath_ng.parse(json_path).find(data)]
                if matches:
                    data = matches if len(matches) > 1 else matches[0]
            except Exception:
                pass

        if isinstance(data, list):
            frame = pd.json_normalize(data, max_level=None if flatten_nested else 1)
        elif isinstance(data, dict):
            frame = pd.json_normalize([data], max_level=None if flatten_nested else 1)
        else:
            frame = pd.DataFrame([{"value": data}])

        return {
            "data": to_records(frame),
            "filename": source_name,
            "source_type": source_type,
        }

    except requests.RequestException as exc:
        raise ValueError(f"Failed to fetch data from API endpoint '{source}': {exc}") from exc
    except FileNotFoundError as exc:
        raise ValueError(f"JSON file not found: {source}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON format in '{source}': {exc}") from exc
