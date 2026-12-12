"""Optional python-jobspy adapter with strict <=10 cap and circuit-breaker isolation."""

from __future__ import annotations

from typing import Any

from modules.job_radar.models import JobPosting
from modules.job_radar.sources.base import SourceFetchError, strip_html
from modules.job_radar.store import canonicalize_url, make_job_id


def is_jobspy_available() -> bool:
    """Check whether python-jobspy is installed and importable."""
    try:
        import jobspy  # noqa: F401
        return True
    except Exception:
        return False


def fetch_jobspy_jobs(
    search_term: str = "AI Python Automation Remote",
    location: str = "Remote",
    results_wanted: int = 10,
    sites: tuple[str, ...] = ("indeed",),
) -> list[JobPosting]:
    """Fetch up to 10 jobs via optional python-jobspy with circuit-breaker error isolation."""
    capped = max(1, min(10, int(results_wanted)))
    try:
        from jobspy import scrape_jobs
    except Exception as exc:
        raise SourceFetchError(f"jobspy unavailable: {exc}") from exc

    try:
        df = scrape_jobs(
            site_name=list(sites),
            search_term=search_term,
            location=location,
            results_wanted=capped,
            is_remote=True,
            country_indeed="USA",
        )
    except Exception as exc:
        raise SourceFetchError(f"jobspy scrape failed: {exc}") from exc

    if df is None or getattr(df, "empty", True):
        return []

    records: list[dict[str, Any]] = df.to_dict(orient="records")
    results: list[JobPosting] = []
    for row in records[:capped]:
        title = str(row.get("title") or "").strip()
        company = str(row.get("company") or "Unknown").strip()
        url = str(row.get("job_url") or row.get("job_url_direct") or "").strip()
        if not title or not url:
            continue
        loc = str(row.get("location") or "Remote").strip() or "Remote"
        site = str(row.get("site") or "jobspy").strip().lower()
        min_amt = row.get("min_amount")
        max_amt = row.get("max_amount")
        currency = str(row.get("currency") or "USD").strip()
        if min_amt and max_amt and str(min_amt) != "nan" and str(max_amt) != "nan":
            salary = f"{currency} {min_amt}-{max_amt}"
        else:
            salary = "Not Disclosed"

        results.append(
            JobPosting(
                job_id=make_job_id(company, title, url),
                title=title,
                company=company,
                source=f"jobspy:{site}",
                apply_url=url,
                canonical_url=canonicalize_url(url),
                location=loc,
                remote_scope=loc,
                description=strip_html(str(row.get("description") or "")),
                salary_raw=salary,
                salary_normalized=salary,
                published_at=str(row.get("date_posted") or "").strip(),
                tags=[site, "jobspy"],
            )
        )
    return results
