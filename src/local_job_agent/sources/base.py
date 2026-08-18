"""Shared source helpers."""

import re
from html import unescape

from bs4 import BeautifulSoup


def clean_html(value: str | None) -> str:
    if not value:
        return ""
    return unescape(BeautifulSoup(value, "html.parser").get_text("\n", strip=True))


def workplace(text: str) -> str:
    lowered = text.lower()
    if "remote" in lowered:
        return "remote"
    if "hybrid" in lowered:
        return "hybrid"
    if text:
        return "onsite"
    return "unknown"


def minimum_years(text: str) -> int | None:
    match = re.search(r"\b(\d{1,2})\+?\s+years?\b", text, re.IGNORECASE)
    return int(match.group(1)) if match else None
