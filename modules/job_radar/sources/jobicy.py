"""Jobicy public JSON API connector."""

from __future__ import annotations

import html
import requests

from modules.job_radar.models import JobPosting
from modules.job_radar.sources.base import (
    DEFAULT_TIMEOUT_SEC,
    SourceFetchError,
    default_headers,
    strip_html,
)
from modules.job_radar.store import canonicalize_url, make_job_id

JOBICY_API_URL = "https://jobicy.com/api/v2/remote-jobs"


def fetch_jobicy_jobs(
    count: int = 40,
    timeout: float = DEFAULT_TIMEOUT_SEC,
) -> list[JobPosting]:
    """Fetch remote jobs from Jobicy public v2 JSON API."""
    try:
        resp = requests.get(
            JOBICY_API_URL,
            params={"count": count},
            headers=default_headers(),
            timeout=timeout,
        )
        resp.raise_for_status()
        payload = resp.json()
    except (requests.RequestException, ValueError) as exc:
        raise SourceFetchError(f"jobicy fetch failed: {exc}") from exc

    if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
        raise SourceFetchError("jobicy returned unexpected JSON structure")

    results: list[JobPosting] = []
    for item in payload["jobs"][:count]:
        if not isinstance(item, dict):
            continue
        title = html.unescape(str(item.get("jobTitle") or "").strip())
        company = html.unescape(str(item.get("companyName") or "Unknown").strip())
        url = str(item.get("url") or "").strip()
        if not title or not url:
            continue

        geo = str(item.get("jobGeo") or "Anywhere").strip() or "Anywhere"
        sal_min = item.get("annualSalaryMin")
        sal_max = item.get("annualSalaryMax")
        currency = str(item.get("salaryCurrency") or "USD").strip()
        if sal_min and sal_max:
            salary = f"{currency} {sal_min}-{sal_max}"
        elif sal_min:
            salary = f"{currency} {sal_min}+"
        else:
            salary = "Not Disclosed"

        desc = strip_html(
            str(item.get("jobDescription") or item.get("jobExcerpt") or "")
        )
        tags = [
            str(x).strip()
            for x in (item.get("jobIndustry") or [])
            if str(x).strip()
        ] if isinstance(item.get("jobIndustry"), list) else []

        results.append(
            JobPosting(
                job_id=make_job_id(company, title, url),
                title=title,
                company=company,
                source="jobicy",
                apply_url=url,
                canonical_url=canonicalize_url(url),
                location=geo,
                remote_scope=geo,
                description=desc,
                salary_raw=salary,
                salary_normalized=salary,
                published_at=str(item.get("pubDate") or "").strip(),
                tags=tags,
            )
        )
    return results
