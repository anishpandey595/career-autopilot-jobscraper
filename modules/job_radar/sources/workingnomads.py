"""Working Nomads free public JSON API connector."""

from __future__ import annotations

import requests

from modules.job_radar.models import JobPosting
from modules.job_radar.sources.base import (
    SourceFetchError,
    default_headers,
    strip_html,
)
from modules.job_radar.store import canonicalize_url, make_job_id

WORKING_NOMADS_API_URL = "https://www.workingnomads.com/api/exposed_jobs/"


def fetch_workingnomads_jobs(
    limit: int = 50,
    timeout: float = 12.0,
) -> list[JobPosting]:
    """Fetch remote jobs from Working Nomads free public JSON API."""
    try:
        resp = requests.get(
            WORKING_NOMADS_API_URL,
            headers=default_headers(),
            timeout=timeout,
        )
        resp.raise_for_status()
        payload = resp.json()
    except (requests.RequestException, ValueError) as exc:
        raise SourceFetchError(f"workingnomads fetch failed: {exc}") from exc

    if not isinstance(payload, list):
        raise SourceFetchError("workingnomads returned unexpected JSON structure")

    results: list[JobPosting] = []
    for item in payload[:limit]:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        company = str(item.get("company_name") or item.get("company") or "Unknown").strip()
        url = str(item.get("url") or "").strip()
        if not title or not url:
            continue

        location = str(item.get("location") or "Worldwide").strip() or "Worldwide"
        desc = strip_html(str(item.get("description") or ""))
        raw_tags = item.get("tags")
        if isinstance(raw_tags, str):
            tags = [t.strip() for t in raw_tags.split(",") if t.strip()]
        elif isinstance(raw_tags, list):
            tags = [str(t).strip() for t in raw_tags if str(t).strip()]
        else:
            tags = []
        cat = str(item.get("category_name") or "").strip()
        if cat:
            tags.append(cat)

        results.append(
            JobPosting(
                job_id=make_job_id(company, title, url),
                title=title,
                company=company,
                source="workingnomads",
                apply_url=url,
                canonical_url=canonicalize_url(url),
                location=location,
                remote_scope=location,
                description=desc,
                salary_raw="Not Disclosed",
                salary_normalized="Not Disclosed",
                published_at=str(item.get("pub_date") or "").strip(),
                tags=tags,
            )
        )
    return results
