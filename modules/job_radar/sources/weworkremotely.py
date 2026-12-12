"""WeWorkRemotely RSS feed connector using feedparser."""

from __future__ import annotations

import feedparser
import requests

from modules.job_radar.models import JobPosting
from modules.job_radar.sources.base import (
    DEFAULT_TIMEOUT_SEC,
    SourceFetchError,
    default_headers,
    strip_html,
)
from modules.job_radar.store import canonicalize_url, make_job_id

WWR_RSS_URLS = (
    "https://weworkremotely.com/categories/remote-programming-jobs.rss",
    "https://weworkremotely.com/categories/remote-data-jobs.rss",
)


def _split_wwr_title(raw_title: str) -> tuple[str, str]:
    """Split 'Company: Job Title' format used by WeWorkRemotely RSS."""
    if ":" in raw_title:
        comp, title = raw_title.split(":", 1)
        return comp.strip() or "Unknown", title.strip() or raw_title.strip()
    return "Unknown", raw_title.strip()


def fetch_weworkremotely_jobs(
    feed_urls: tuple[str, ...] = WWR_RSS_URLS,
    limit: int = 40,
    timeout: float = DEFAULT_TIMEOUT_SEC,
) -> list[JobPosting]:
    """Fetch remote jobs from WeWorkRemotely RSS feeds."""
    results: list[JobPosting] = []
    errors: list[str] = []

    for feed_url in feed_urls:
        try:
            resp = requests.get(feed_url, headers=default_headers(), timeout=timeout)
            resp.raise_for_status()
            parsed = feedparser.parse(resp.content)
        except requests.RequestException as exc:
            errors.append(f"{feed_url}: {exc}")
            continue

        if getattr(parsed, "bozo", False) and not getattr(parsed, "entries", None):
            errors.append(f"{feed_url}: malformed RSS/XML")
            continue

        for entry in getattr(parsed, "entries", []):
            if len(results) >= limit:
                break
            raw_title = str(entry.get("title") or "").strip()
            url = str(entry.get("link") or "").strip()
            if not raw_title or not url:
                continue
            company, title = _split_wwr_title(raw_title)
            region = str(entry.get("region") or "Anywhere").strip() or "Anywhere"
            desc = strip_html(
                str(entry.get("summary") or entry.get("description") or "")
            )
            results.append(
                JobPosting(
                    job_id=make_job_id(company, title, url),
                    title=title,
                    company=company,
                    source="weworkremotely",
                    apply_url=url,
                    canonical_url=canonicalize_url(url),
                    location=region,
                    remote_scope=region,
                    description=desc,
                    salary_raw="Not Disclosed",
                    salary_normalized="Not Disclosed",
                    published_at=str(entry.get("published") or "").strip(),
                    tags=[],
                )
            )

    if not results and errors:
        raise SourceFetchError(f"weworkremotely fetch failed: {'; '.join(errors)}")
    return results
