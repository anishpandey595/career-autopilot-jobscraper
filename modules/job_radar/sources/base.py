"""Shared HTTP/HTML helpers and source protocol for Job Radar."""

from __future__ import annotations

import html
import re
from typing import Protocol

from bs4 import BeautifulSoup

DEFAULT_USER_AGENT = "CareerAutopilot/2.0 (https://github.com/anishpandey595)"
DEFAULT_TIMEOUT_SEC = 10.0

_WHITESPACE_RE = re.compile(r"\s+")


class SourceFetchError(RuntimeError):
    """Raised when a job source fails to fetch or parse."""


def strip_html(raw_html: str) -> str:
    """Strip HTML tags, decode entities, and normalize whitespace."""
    if not raw_html:
        return ""
    soup = BeautifulSoup(raw_html, "html.parser")
    text = html.unescape(soup.get_text(separator=" "))
    return _WHITESPACE_RE.sub(" ", text).strip()


def default_headers() -> dict[str, str]:
    """Polite HTTP headers for public feeds and ATS APIs."""
    return {
        "User-Agent": DEFAULT_USER_AGENT,
        "Accept": "application/json, application/xml, text/xml, */*;q=0.8",
    }


class JobSource(Protocol):
    """Protocol implemented by all Job Radar connectors."""

    name: str

    def fetch(self) -> list: ...
