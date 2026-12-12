"""Tests for Stage 2 SQLite JobStore, URL canonicalization, and fingerprint dedup."""

from __future__ import annotations

from pathlib import Path

import pytest

from modules.job_radar.models import JobPosting, JobStatus
from modules.job_radar.store import (
    JobStore,
    canonicalize_url,
    make_fingerprint,
    make_job_id,
)


@pytest.fixture
def store(tmp_path: Path) -> JobStore:
    return JobStore(tmp_path / "test_history.sqlite")


def _sample_job(
    company: str = "Acme AI, Inc.",
    title: str = "Junior Python AI Engineer",
    url: str = "https://example.com/jobs/123?utm_source=remotive&ref=abc#apply",
    source: str = "remotive",
) -> JobPosting:
    return JobPosting(
        job_id=make_job_id(company, title, url),
        title=title,
        company=company,
        source=source,
        apply_url=url,
        canonical_url=canonicalize_url(url),
    )


@pytest.mark.parametrize(
    "raw_url,expected",
    [
        (
            "https://Example.COM/jobs/123/?utm_source=x&utm_medium=y&ref=z#top",
            "https://example.com/jobs/123",
        ),
        (
            "https://example.com/jobs/123?fbclid=12345&gclid=999&gh_jid=42",
            "https://example.com/jobs/123?gh_jid=42",
        ),
        (
            "http://example.com/apply/?trk=abc&source=feed",
            "http://example.com/apply",
        ),
        ("https://example.com/", "https://example.com/"),
        ("", ""),
    ],
)
def test_canonicalize_url_strips_tracking_and_fragments(
    raw_url: str, expected: str
) -> None:
    assert canonicalize_url(raw_url) == expected


@pytest.mark.parametrize(
    "comp_a,title_a,comp_b,title_b",
    [
        ("Acme AI, Inc.", "Python AI Engineer", "acme ai", "Python AI Engineer!"),
        ("GlobalStack LLC", "Data & LLM Analyst", "GlobalStack", "data llm analyst"),
        ("ClipForge Ltd.", "AI Video Engineer", "ClipForge Limited", "AI  Video   Engineer"),
    ],
)
def test_make_fingerprint_normalizes_cross_source_variants(
    comp_a: str, title_a: str, comp_b: str, title_b: str
) -> None:
    assert make_fingerprint(comp_a, title_a) == make_fingerprint(comp_b, title_b)


def test_different_jobs_produce_different_fingerprints() -> None:
    assert make_fingerprint("Acme", "Python Engineer") != make_fingerprint("Acme", "Video Editor")
    assert make_fingerprint("Acme", "Python Engineer") != make_fingerprint("Beta", "Python Engineer")


def test_upsert_job_is_idempotent(store: JobStore) -> None:
    job1 = _sample_job()
    jid1, is_new1 = store.upsert_job(job1, composite_score=95.0, match_score=85, lane="ai-dev")
    assert is_new1 is True

    job2 = _sample_job(
        company="Acme AI",
        url="https://example.com/jobs/123?utm_campaign=dup",
        source="remoteok",
    )
    jid2, is_new2 = store.upsert_job(job2, composite_score=98.0, match_score=88, lane="ai-dev")
    assert is_new2 is False
    assert jid1 == jid2
    assert store.get_stats()["total"] == 1


@pytest.mark.parametrize(
    "terminal_status",
    [
        JobStatus.APPLIED,
        JobStatus.SKIPPED,
        JobStatus.INTERVIEW,
        JobStatus.REJECTED,
    ],
)
def test_terminal_statuses_excluded_from_future_digests_and_preserved_on_upsert(
    store: JobStore, terminal_status: JobStatus
) -> None:
    job = _sample_job()
    jid, _ = store.upsert_job(job)
    assert store.is_excluded(job) is False

    assert store.mark_status(jid, terminal_status) is True
    assert store.is_excluded(job) is True

    # Re-upserting same job must NOT reset status back to NEW
    store.upsert_job(job, composite_score=100.0)
    row = store.get_job(jid)
    assert row is not None
    assert row["status"] == terminal_status.value


def test_shortlisted_status_preserved_but_not_excluded(store: JobStore) -> None:
    job = _sample_job()
    jid, _ = store.upsert_job(job)
    assert store.mark_status(jid, JobStatus.SHORTLISTED) is True
    assert store.is_excluded(job) is False
    row = store.get_job(jid)
    assert row is not None and row["status"] == "SHORTLISTED"


def test_mark_status_unknown_job_returns_false(store: JobStore) -> None:
    assert store.mark_status("job_does_not_exist", JobStatus.APPLIED) is False


def test_get_stats_counts_by_status(store: JobStore) -> None:
    j1 = _sample_job(company="Alpha", title="AI Dev", url="https://ex.com/1")
    j2 = _sample_job(company="Beta", title="Data Dev", url="https://ex.com/2")
    j3 = _sample_job(company="Gamma", title="Video Dev", url="https://ex.com/3")
    id1, _ = store.upsert_job(j1)
    id2, _ = store.upsert_job(j2)
    store.upsert_job(j3)
    store.mark_status(id1, JobStatus.APPLIED)
    store.mark_status(id2, JobStatus.SKIPPED)

    stats = store.get_stats()
    assert stats["total"] == 3
    assert stats["by_status"]["APPLIED"] == 1
    assert stats["by_status"]["SKIPPED"] == 1
    assert stats["by_status"]["NEW"] == 1


@pytest.mark.parametrize(
    "company,title,url",
    [
        ("", "", "https://example.com/empty"),
        ("   ", "Untitled", ""),
        ("Corp © ™", "AI Engineer 🚀", "not-a-valid-url"),
    ],
)
def test_store_resilient_to_empty_or_weird_fields(
    store: JobStore, company: str, title: str, url: str
) -> None:
    job = JobPosting(
        job_id=make_job_id(company, title, url or "fallback"),
        title=title or "Untitled",
        company=company or "Unknown",
        source="test",
        apply_url=url or "https://example.com/fallback",
        canonical_url=canonicalize_url(url),
    )
    jid, is_new = store.upsert_job(job)
    assert is_new is True
    assert store.get_job(jid) is not None
