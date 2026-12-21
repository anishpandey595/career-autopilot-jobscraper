"""Arbeitnow free public JSON API connector (filtered strictly to remote=True)."""

from __future__ import annotations

import requests

from modules.job_radar.models import JobPosting
from modules.job_radar.sources.base import (
    SourceFetchError,
    default_headers,
    strip_html,
)
from modules.job_radar.store import canonicalize_url, make_job_id

ARBEITNOW_API_URL = "https://www.arbeitnow.com/api/job-board-api"


def fetch_arbeitnow_jobs(
    limit: int = 50,
    timeout: float = 12.0,
) -> list[JobPosting]:
    """Fetch remote=True jobs from Arbeitnow free public JSON API."""
    try:
        resp = requests.get(
            ARBEITNOW_API_URL,
            headers=default_headers(),
            timeout=timeout,
        )
        resp.raise_for_status()
        payload = resp.json()
    except (requests.RequestException, ValueError) as exc:
        raise SourceFetchError(f"arbeitnow fetch failed: {exc}") from exc

    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise SourceFetchError("arbeitnow returned unexpected JSON structure")

    results: list[JobPosting] = []
    for item in payload["data"]:
        if not isinstance(item, dict):
            continue
        if item.get("remote") is not True:
            continue
        title = str(item.get("title") or "").strip()
        company = str(item.get("company_name") or "Unknown").strip()
        url = str(item.get("url") or "").strip()
        if not title or not url:
            continue

        location = str(item.get("location") or "Remote").strip() or "Remote"
        desc = strip_html(str(item.get("description") or ""))
        tags = (
            [str(t).strip() for t in item.get("tags") if str(t).strip()]
            if isinstance(item.get("tags"), list)
            else []
        )

        results.append(
            JobPosting(
                job_id=make_job_id(company, title, url),
                title=title,
                company=company,
                source="arbeitnow",
                apply_url=url,
                canonical_url=canonicalize_url(url),
                location=location,
                remote_scope=f"{location} (Remote)" if "remote" not in location.lower() else location,
                description=desc,
                salary_raw="Not Disclosed",
                salary_normalized="Not Disclosed",
                published_at=str(item.get("created_at") or "").strip(),
                tags=tags,
            )
        )
        if len(results) >= limit:
            break
    return results
