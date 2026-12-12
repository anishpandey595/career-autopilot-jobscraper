"""Direct startup ATS board connectors (Greenhouse, Lever, Ashby)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import requests

from modules.job_radar.models import JobPosting
from modules.job_radar.sources.base import (
    DEFAULT_TIMEOUT_SEC,
    default_headers,
    strip_html,
)
from modules.job_radar.store import canonicalize_url, make_job_id


def load_company_boards(path: str | Path = "data/company_boards.json") -> dict[str, list[str]]:
    """Load ATS board slugs from data/company_boards.json."""
    board_path = Path(path)
    if not board_path.is_file():
        return {"greenhouse": [], "lever": [], "ashby": []}
    raw = json.loads(board_path.read_text(encoding="utf-8"))
    return {
        "greenhouse": [str(s).strip() for s in raw.get("greenhouse", []) if str(s).strip()],
        "lever": [str(s).strip() for s in raw.get("lever", []) if str(s).strip()],
        "ashby": [str(s).strip() for s in raw.get("ashby", []) if str(s).strip()],
    }


def fetch_greenhouse_board(slug: str, timeout: float = DEFAULT_TIMEOUT_SEC) -> list[JobPosting]:
    """Fetch jobs from Greenhouse public boards API."""
    url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"
    resp = requests.get(url, headers=default_headers(), timeout=timeout)
    resp.raise_for_status()
    payload = resp.json()
    jobs_raw = payload.get("jobs", []) if isinstance(payload, dict) else []

    results: list[JobPosting] = []
    for item in jobs_raw:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        apply_url = str(item.get("absolute_url") or "").strip()
        if not title or not apply_url:
            continue
        loc_obj = item.get("location") or {}
        location = (
            str(loc_obj.get("name") or "Remote").strip()
            if isinstance(loc_obj, dict)
            else "Remote"
        )
        desc = strip_html(str(item.get("content") or ""))
        results.append(
            JobPosting(
                job_id=make_job_id(slug, title, apply_url),
                title=title,
                company=slug.replace("-", " ").title(),
                source=f"greenhouse:{slug}",
                apply_url=apply_url,
                canonical_url=canonicalize_url(apply_url),
                location=location,
                remote_scope=location,
                description=desc,
                salary_raw="Not Disclosed",
                salary_normalized="Not Disclosed",
                published_at=str(item.get("updated_at") or "").strip(),
                tags=["greenhouse"],
            )
        )
    return results


def fetch_lever_board(slug: str, timeout: float = DEFAULT_TIMEOUT_SEC) -> list[JobPosting]:
    """Fetch jobs from Lever public postings API."""
    url = f"https://api.lever.co/v0/postings/{slug}?mode=json"
    resp = requests.get(url, headers=default_headers(), timeout=timeout)
    resp.raise_for_status()
    payload = resp.json()
    if not isinstance(payload, list):
        return []

    results: list[JobPosting] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        title = str(item.get("text") or "").strip()
        apply_url = str(item.get("hostedUrl") or item.get("applyUrl") or "").strip()
        if not title or not apply_url:
            continue
        cats = item.get("categories") or {}
        location = (
            str(cats.get("location") or "Remote").strip()
            if isinstance(cats, dict)
            else "Remote"
        )
        desc_parts = [
            str(item.get("descriptionPlain") or item.get("description") or ""),
            str(item.get("additionalPlain") or item.get("additional") or ""),
        ]
        desc = strip_html(" ".join(p for p in desc_parts if p))
        results.append(
            JobPosting(
                job_id=make_job_id(slug, title, apply_url),
                title=title,
                company=slug.replace("-", " ").title(),
                source=f"lever:{slug}",
                apply_url=apply_url,
                canonical_url=canonicalize_url(apply_url),
                location=location,
                remote_scope=location,
                description=desc,
                salary_raw="Not Disclosed",
                salary_normalized="Not Disclosed",
                published_at=str(item.get("createdAt") or "").strip(),
                tags=["lever"],
            )
        )
    return results


def fetch_ashby_board(slug: str, timeout: float = DEFAULT_TIMEOUT_SEC) -> list[JobPosting]:
    """Fetch jobs from Ashby public posting API."""
    url = f"https://api.ashbyhq.com/posting-api/job-board/{slug}"
    resp = requests.get(url, headers=default_headers(), timeout=timeout)
    resp.raise_for_status()
    payload = resp.json()
    jobs_raw = payload.get("jobs", []) if isinstance(payload, dict) else []

    results: list[JobPosting] = []
    for item in jobs_raw:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        apply_url = str(item.get("jobUrl") or item.get("applyUrl") or "").strip()
        if not title or not apply_url:
            continue
        location = str(item.get("location") or "Remote").strip()
        is_remote = item.get("isRemote")
        remote_scope = f"{location} (Remote)" if is_remote and "remote" not in location.lower() else location
        desc = strip_html(str(item.get("descriptionPlain") or item.get("descriptionHtml") or ""))
        results.append(
            JobPosting(
                job_id=make_job_id(slug, title, apply_url),
                title=title,
                company=slug.replace("-", " ").title(),
                source=f"ashby:{slug}",
                apply_url=apply_url,
                canonical_url=canonicalize_url(apply_url),
                location=location,
                remote_scope=remote_scope,
                description=desc,
                salary_raw="Not Disclosed",
                salary_normalized="Not Disclosed",
                published_at=str(item.get("publishedAt") or "").strip(),
                tags=["ashby"],
            )
        )
    return results


def fetch_all_ats_boards(
    boards_path: str | Path = "data/company_boards.json",
    per_board_limit: int = 25,
    timeout: float = DEFAULT_TIMEOUT_SEC,
) -> tuple[list[JobPosting], dict[str, str]]:
    """Fetch jobs across all configured Greenhouse, Lever, and Ashby boards with per-board error isolation."""
    boards = load_company_boards(boards_path)
    all_jobs: list[JobPosting] = []
    errors: dict[str, str] = {}

    fetchers: list[tuple[str, Any, list[str]]] = [
        ("greenhouse", fetch_greenhouse_board, boards["greenhouse"]),
        ("lever", fetch_lever_board, boards["lever"]),
        ("ashby", fetch_ashby_board, boards["ashby"]),
    ]

    for provider, fn, slugs in fetchers:
        for slug in slugs:
            key = f"{provider}:{slug}"
            try:
                jobs = fn(slug, timeout=timeout)
                all_jobs.extend(jobs[:per_board_limit])
            except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
                errors[key] = f"{type(exc).__name__}: {exc}"

    return all_jobs, errors
