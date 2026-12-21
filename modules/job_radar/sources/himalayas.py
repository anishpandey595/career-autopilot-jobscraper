"""Himalayas free public JSON API connector (prefers direct applicationLink)."""

from __future__ import annotations

import requests

from modules.job_radar.models import JobPosting
from modules.job_radar.sources.base import (
    SourceFetchError,
    default_headers,
    strip_html,
)
from modules.job_radar.store import canonicalize_url, make_job_id

HIMALAYAS_SEARCH_URL = "https://himalayas.app/jobs/api/search"
DEFAULT_HIMALAYAS_QUERIES: tuple[str, ...] = (
    "python",
    "ai",
    "automation",
    "video",
)


def _format_location(item: dict) -> str:
    restrictions = item.get("locationRestrictions")
    if isinstance(restrictions, list) and restrictions:
        cleaned = [str(x).strip() for x in restrictions if str(x).strip()]
        if cleaned:
            return ", ".join(cleaned)
    return "Worldwide"


def fetch_himalayas_jobs(
    queries: tuple[str, ...] = DEFAULT_HIMALAYAS_QUERIES,
    limit: int = 50,
    timeout: float = 12.0,
) -> list[JobPosting]:
    """Fetch free-to-apply remote jobs from Himalayas search API, preferring direct applicationLink."""
    results: list[JobPosting] = []
    seen_urls: set[str] = set()
    any_succeeded = False
    last_exc: Exception | None = None

    for q in queries:
        try:
            resp = requests.get(
                HIMALAYAS_SEARCH_URL,
                params={"q": q, "worldwide": "true"},
                headers=default_headers(),
                timeout=timeout,
            )
            resp.raise_for_status()
            payload = resp.json()
        except (requests.RequestException, ValueError) as exc:
            last_exc = exc
            continue

        if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
            last_exc = ValueError("himalayas returned unexpected JSON structure")
            continue

        any_succeeded = True
        for item in payload["jobs"]:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            company = str(item.get("companyName") or item.get("company") or "Unknown").strip()
            # ALWAYS prefer direct employer applicationLink over aggregator wrapper
            direct_link = str(item.get("applicationLink") or "").strip()
            fallback_link = str(item.get("guid") or item.get("url") or "").strip()
            apply_url = direct_link if direct_link.startswith(("http://", "https://")) else fallback_link
            if not title or not apply_url:
                continue

            canon = canonicalize_url(apply_url)
            if canon in seen_urls:
                continue
            seen_urls.add(canon)

            location = _format_location(item)
            min_sal = item.get("minSalary")
            max_sal = item.get("maxSalary")
            currency = str(item.get("currency") or "USD").strip()
            if min_sal and max_sal:
                salary = f"{currency} {min_sal}-{max_sal}"
            elif min_sal:
                salary = f"{currency} {min_sal}+"
            else:
                salary = "Not Disclosed"

            desc = strip_html(str(item.get("description") or item.get("excerpt") or ""))
            categories = item.get("categories")
            tags = (
                [str(c).strip() for c in categories if str(c).strip()]
                if isinstance(categories, list)
                else []
            )
            tags.append("himalayas")

            results.append(
                JobPosting(
                    job_id=make_job_id(company, title, apply_url),
                    title=title,
                    company=company,
                    source="himalayas",
                    apply_url=apply_url,
                    canonical_url=canon,
                    location=location,
                    remote_scope=location,
                    description=desc,
                    salary_raw=salary,
                    salary_normalized=salary,
                    published_at=str(item.get("pubDate") or "").strip(),
                    tags=tags,
                )
            )
            if len(results) >= limit:
                return results

    if not any_succeeded:
        raise SourceFetchError(f"himalayas fetch failed: {last_exc}")
    return results
