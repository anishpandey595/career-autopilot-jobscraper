"""Remotive public JSON API connector."""

from __future__ import annotations

import requests

from modules.job_radar.models import JobPosting
from modules.job_radar.sources.base import (
    DEFAULT_TIMEOUT_SEC,
    SourceFetchError,
    default_headers,
    strip_html,
)
from modules.job_radar.store import canonicalize_url, make_job_id

REMOTIVE_API_URL = "https://remotive.com/api/remote-jobs"


def fetch_remotive_jobs(
    limit: int = 50,
    timeout: float = DEFAULT_TIMEOUT_SEC,
) -> list[JobPosting]:
    """Fetch remote jobs from Remotive public JSON API."""
    try:
        resp = requests.get(
            REMOTIVE_API_URL,
            headers=default_headers(),
            timeout=timeout,
        )
        resp.raise_for_status()
        payload = resp.json()
    except (requests.RequestException, ValueError) as exc:
        raise SourceFetchError(f"remotive fetch failed: {exc}") from exc

    if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
        raise SourceFetchError("remotive returned unexpected JSON structure")

    results: list[JobPosting] = []
    for item in payload["jobs"][:limit]:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        company = str(item.get("company_name") or "Unknown").strip()
        url = str(item.get("url") or "").strip()
        if not title or not url:
            continue
        location = str(item.get("candidate_required_location") or "Worldwide").strip()
        salary = str(item.get("salary") or "Not Disclosed").strip() or "Not Disclosed"
        desc = strip_html(str(item.get("description") or ""))
        tags = [str(t).strip() for t in (item.get("tags") or []) if str(t).strip()]
        cat = str(item.get("category") or "").strip()
        if cat:
            tags.append(cat)

        results.append(
            JobPosting(
                job_id=make_job_id(company, title, url),
                title=title,
                company=company,
                source="remotive",
                apply_url=url,
                canonical_url=canonicalize_url(url),
                location=location,
                remote_scope=location,
                description=desc,
                salary_raw=salary,
                salary_normalized=salary,
                published_at=str(item.get("publication_date") or "").strip(),
                tags=tags,
            )
        )
    return results
