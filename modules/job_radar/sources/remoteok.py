"""RemoteOK public JSON API connector."""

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

REMOTEOK_API_URL = "https://remoteok.com/api"


def fetch_remoteok_jobs(
    limit: int = 50,
    timeout: float = DEFAULT_TIMEOUT_SEC,
) -> list[JobPosting]:
    """Fetch remote jobs from RemoteOK public JSON feed."""
    try:
        resp = requests.get(
            REMOTEOK_API_URL,
            headers=default_headers(),
            timeout=timeout,
        )
        resp.raise_for_status()
        payload = resp.json()
    except (requests.RequestException, ValueError) as exc:
        raise SourceFetchError(f"remoteok fetch failed: {exc}") from exc

    if not isinstance(payload, list):
        raise SourceFetchError("remoteok returned unexpected JSON structure")

    results: list[JobPosting] = []
    for item in payload:
        if len(results) >= limit:
            break
        if not isinstance(item, dict) or not item.get("position"):
            # RemoteOK first element is legal/metadata notice without 'position'
            continue
        title = str(item.get("position") or "").strip()
        company = str(item.get("company") or "Unknown").strip()
        url = str(item.get("apply_url") or item.get("url") or "").strip()
        if url.startswith("/"):
            url = f"https://remoteok.com{url}"
        if not title or not url:
            continue

        location = str(item.get("location") or "Worldwide").strip() or "Worldwide"
        sal_min = item.get("salary_min")
        sal_max = item.get("salary_max")
        if sal_min and sal_max:
            salary = f"${sal_min}-${sal_max}"
        elif sal_min:
            salary = f"${sal_min}+"
        else:
            salary = "Not Disclosed"

        desc = strip_html(str(item.get("description") or ""))
        tags = [str(t).strip() for t in (item.get("tags") or []) if str(t).strip()]

        results.append(
            JobPosting(
                job_id=make_job_id(company, title, url),
                title=title,
                company=company,
                source="remoteok",
                apply_url=url,
                canonical_url=canonicalize_url(url),
                location=location,
                remote_scope=location,
                description=desc,
                salary_raw=salary,
                salary_normalized=salary,
                published_at=str(item.get("date") or "").strip(),
                tags=tags,
            )
        )
    return results
