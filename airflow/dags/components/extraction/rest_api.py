"""Extract data from a REST API endpoint, with optional pagination."""

from __future__ import annotations

import json
import time
from typing import Dict, Optional

import pandas as pd
import requests
from airflow.sdk import task

from components.utils.pandas_io import to_records

MAX_PAGES = 50


def _page_url(endpoint: str, page: int) -> str:
    if page == 1:
        return endpoint
    separator = "&" if "?" in endpoint else "?"
    return f"{endpoint}{separator}page={page}"


def _extract_page_items(data, paginated: bool):
    """Pull the list of records out of one page's response body."""
    if isinstance(data, list):
        return data, False
    if not isinstance(data, dict):
        return [data], False
    if not paginated:
        return data.get("data", data) if isinstance(data.get("data"), list) else [data], False

    items = data.get("data") or data.get("results") or data.get("items") or data
    if not isinstance(items, list):
        return [data], False

    if "has_more" in data:
        has_more = bool(data["has_more"])
    elif data.get("next"):
        has_more = True
    elif "pagination" in data:
        pagination = data["pagination"]
        has_more = pagination.get("has_more", False) or (
            pagination.get("current_page", 0) < pagination.get("total_pages", 0)
        )
    else:
        has_more = False

    return items, has_more


@task
def rest_api(
    endpoint: str,
    method: str = "GET",
    headers: Optional[str] = None,
    auth_token: Optional[str] = None,
    pagination: bool = False,
) -> Dict[str, object]:
    """Extract data from a REST API endpoint.

    Args:
        endpoint: API endpoint URL.
        method: HTTP method to use.
        headers: HTTP headers as a JSON object.
        auth_token: Bearer token, with or without the ``Bearer `` prefix.
        pagination: Whether to follow paginated responses.

    Returns:
        Dictionary containing the API response data and metadata.
    """
    try:
        request_headers = json.loads(headers) if headers else {}
        if auth_token:
            request_headers["Authorization"] = (
                auth_token if auth_token.startswith("Bearer ") else f"Bearer {auth_token}"
            )
        request_headers.setdefault("Accept", "application/json")

        all_data = []
        page = 1
        while page <= MAX_PAGES:
            response = requests.request(
                method=method.upper(),
                url=_page_url(endpoint, page),
                headers=request_headers,
                timeout=30,
            )
            response.raise_for_status()

            try:
                data = response.json()
            except ValueError:
                data = {"response": response.text}

            items, has_more = _extract_page_items(data, pagination)
            all_data.extend(items)

            if not pagination or not has_more:
                break
            page += 1
            time.sleep(0.5)

        if all_data and isinstance(all_data[0], dict):
            frame = pd.json_normalize(all_data)
        elif all_data:
            frame = pd.DataFrame([{"value": item} for item in all_data])
        else:
            frame = pd.DataFrame([{"message": "No data returned from API"}])

        endpoint_name = endpoint.split("/")[-1] or "api_response"

        return {
            "data": to_records(frame),
            "filename": f"{endpoint_name}_{method.lower()}.json",
            "endpoint": endpoint,
            "method": method,
            "pages_fetched": page,
            "total_records": len(frame),
        }

    except requests.RequestException as exc:
        raise ValueError(f"API request failed for '{endpoint}': {exc}") from exc
