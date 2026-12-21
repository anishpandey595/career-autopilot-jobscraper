"""Remotive public JSON API connector (software-dev and data categories)."""

from __future__ import annotations

import requests

from modules.job_radar.models import JobPosting
from modules.job_radar.sources.base import (
    SourceFetchError,
    default_headers,
    strip_html,
)
from modules.job_radar.store import canonicalize_url, make_job_id

REMOTIVE_API_URL = "https://remotive.com/api/remote-jobs"
DEFAULT_REMOTIVE_CATEGORIES: tuple[str, ...] = ("software-dev", "data")


def fetch_remotive_jobs(
    limit: int = 50,
    timeout: float = 12.0,
    categories: tuple[str, ...] = DEFAULT_REMOTIVE_CATEGORIES,
) -> list[JobPosting]:
    """Fetch remote jobs from Remotive public JSON API across targeted free categories."""
    results: list[JobPosting] = []
    seen_urls: set[str] = set()
    any_succeeded = False
    last_exc: Exception | None = None

    for category in categories:
        try:
            resp = requests.get(
                REMOTIVE_API_URL,
                params={"category": category},
                headers=default_headers(),
                timeout=timeout,
            )
            resp.raise_for_status()
            payload = resp.json()
        except (requests.RequestException, ValueError) as exc:
            last_exc = exc
            continue

        if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
            last_exc = ValueError("remotive returned unexpected JSON structure")
            continue

        any_succeeded = True
        for item in payload["jobs"]:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            company = str(item.get("company_name") or "Unknown").strip()
            url = str(item.get("url") or "").strip()
            if not title or not url:
                continue

            canon = canonicalize_url(url)
            if canon in seen_urls:
                continue
            seen_urls.add(canon)

            location = str(item.get("candidate_required_location") or "Worldwide").strip()
            salary = str(item.get("salary") or "Not Disclosed").strip() or "Not Disclosed"
            desc = strip_html(str(item.get("description") or ""))
            tags = [str(t).strip() for t in (item.get("tags") or []) if str(t).strip()]
            cat = str(item.get("category") or category).strip()
            if cat:
                tags.append(cat)

            results.append(
                JobPosting(
                    job_id=make_job_id(company, title, url),
                    title=title,
                    company=company,
                    source="remotive",
                    apply_url=url,
                    canonical_url=canon,
                    location=location,
                    remote_scope=location,
                    description=desc,
                    salary_raw=salary,
                    salary_normalized=salary,
                    published_at=str(item.get("publication_date") or "").strip(),
                    tags=tags,
                )
            )
            if len(results) >= limit:
                return results

    if not any_succeeded:
        raise SourceFetchError(f"remotive fetch failed: {last_exc}")
    return results
