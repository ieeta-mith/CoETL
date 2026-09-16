"""Scrape structured data out of a web page."""

from __future__ import annotations

import re
import time
from typing import Dict, Optional

import pandas as pd
import requests
from airflow.sdk import task
from bs4 import BeautifulSoup

from components.utils.pandas_io import to_records

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"
)


def _element_record(element, index: int, selector_type: str) -> Dict[str, object]:
    """Extract text, notable attributes, links and images from one matched element."""
    record: Dict[str, object] = {
        "element_index": index,
        "selector_type": selector_type,
        "tag": element.name,
        "text": element.get_text(strip=True) or None,
    }

    for attr, value in element.attrs.items():
        if attr in ("href", "src", "alt", "title", "class", "id"):
            record[f"attr_{attr}"] = " ".join(value) if isinstance(value, list) else value

    links = element.find_all("a", href=True)
    if links:
        record["links"] = "; ".join(link["href"] for link in links[:5])

    images = element.find_all("img", src=True)
    if images:
        record["images"] = "; ".join(img["src"] for img in images[:3])

    return record


def _common_content(soup: BeautifulSoup) -> list:
    """Extract title, headings, paragraphs, list items and table rows when no selector is given."""
    extracted: list = []

    title = soup.find("title")
    if title:
        extracted.append({"content_type": "title", "text": title.get_text(strip=True), "tag": "title", "element_index": 0})

    for i, heading in enumerate(soup.find_all(["h1", "h2", "h3", "h4", "h5", "h6"])):
        extracted.append({"content_type": "heading", "text": heading.get_text(strip=True), "tag": heading.name, "element_index": i})

    for i, paragraph in enumerate(soup.find_all("p")):
        text = paragraph.get_text(strip=True)
        if len(text) > 10:
            extracted.append({"content_type": "paragraph", "text": text, "tag": "p", "element_index": i})

    for i, item in enumerate(soup.find_all("li")):
        text = item.get_text(strip=True)
        if text:
            extracted.append({"content_type": "list_item", "text": text, "tag": "li", "element_index": i})

    for i, table in enumerate(soup.find_all("table")):
        for j, row in enumerate(table.find_all("tr")):
            cells = row.find_all(["td", "th"])
            if cells:
                extracted.append(
                    {
                        "content_type": "table_row",
                        "text": " | ".join(cell.get_text(strip=True) for cell in cells),
                        "tag": "tr",
                        "element_index": f"{i}_{j}",
                        "table_index": i,
                        "row_index": j,
                    }
                )

    return extracted


def _xpath_to_css(xpath: str) -> Optional[str]:
    """Convert a handful of common XPath shapes to an equivalent CSS selector."""
    xpath = xpath.strip()

    if xpath.startswith("//") and "[" not in xpath and "@" not in xpath:
        return xpath[2:]

    match = re.match(r'//(\w+)\[@(\w+)="([^"]+)"\]', xpath)
    if match:
        tag, attr, value = match.groups()
        if attr == "class":
            return f"{tag}.{value.replace(' ', '.')}"
        if attr == "id":
            return f"{tag}#{value}"
        return f"{tag}[{attr}='{value}']"

    return None


@task
def web_scraping(
    url: str,
    css_selector: Optional[str] = None,
    xpath: Optional[str] = None,
    wait_time: int = 3,
) -> Dict[str, object]:
    """Scrape data from a web page.

    Args:
        url: Website URL to scrape.
        css_selector: CSS selector for the target elements.
        xpath: XPath expression for the target elements (a limited subset is supported).
        wait_time: Seconds to wait before making the request.

    Returns:
        Dictionary containing scraped data and metadata.
    """
    try:
        time.sleep(wait_time)

        response = requests.get(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.5",
            },
            timeout=30,
        )
        response.raise_for_status()
        soup = BeautifulSoup(response.content, "html.parser")

        if css_selector:
            extracted = [_element_record(el, i, "css_selector") for i, el in enumerate(soup.select(css_selector))]
        elif xpath:
            css_equivalent = _xpath_to_css(xpath)
            if css_equivalent:
                extracted = [_element_record(el, i, "xpath_converted") for i, el in enumerate(soup.select(css_equivalent))]
            else:
                extracted = [{"content": soup.get_text(strip=True), "selector_type": "xpath_fallback", "element_index": 0}]
        else:
            extracted = _common_content(soup)

        frame = pd.DataFrame(extracted) if extracted else pd.DataFrame(
            [{"content": None, "url": url, "message": "No matching elements found"}]
        )
        frame["source_url"] = url

        url_name = url.rstrip("/").split("/")[-1] or url.split("://")[-1].split("/")[0]

        return {
            "data": to_records(frame),
            "filename": f"scraped_{url_name}.csv",
            "source_url": url,
            "elements_found": len(extracted),
            "selector_used": css_selector or xpath or "auto",
        }

    except requests.RequestException as exc:
        raise ValueError(f"Failed to fetch webpage '{url}': {exc}") from exc
