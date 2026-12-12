"""SQLite persistence and URL/fingerprint deduplication for Job Radar."""

from __future__ import annotations

import hashlib
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from modules.job_radar.models import JobPosting, JobStatus

_TRACKING_PARAM_PREFIXES = ("utm_",)
_TRACKING_PARAM_EXACT = {
    "ref",
    "ref_src",
    "fbclid",
    "gclid",
    "mc_cid",
    "mc_eid",
    "trk",
    "source",
    "s",
}

_CORP_SUFFIX_RE = re.compile(
    r"\b(?:inc\.?|incorporated|llc|ltd\.?|limited|corp\.?|corporation|gmbh|pvt\.?)\b",
    re.IGNORECASE,
)
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")

_PROTECTED_STATUSES = {
    JobStatus.SHORTLISTED.value,
    JobStatus.APPLIED.value,
    JobStatus.SKIPPED.value,
    JobStatus.INTERVIEW.value,
    JobStatus.REJECTED.value,
}

_EXCLUDED_DIGEST_STATUSES = {
    JobStatus.APPLIED.value,
    JobStatus.SKIPPED.value,
    JobStatus.INTERVIEW.value,
    JobStatus.REJECTED.value,
}


def canonicalize_url(url: str) -> str:
    """Normalize URL by stripping tracking query params, fragments, and trailing slashes."""
    raw = (url or "").strip()
    if not raw:
        return ""
    try:
        parts = urlsplit(raw)
    except ValueError:
        return raw

    scheme = (parts.scheme or "https").lower()
    netloc = parts.netloc.lower()
    path = parts.path or "/"
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")

    filtered_qs = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=False)
        if not any(k.lower().startswith(p) for p in _TRACKING_PARAM_PREFIXES)
        and k.lower() not in _TRACKING_PARAM_EXACT
    ]
    filtered_qs.sort(key=lambda kv: (kv[0], kv[1]))
    query = urlencode(filtered_qs)
    return urlunsplit((scheme, netloc, path, query, ""))


def make_fingerprint(company: str, title: str) -> str:
    """Create a deterministic normalized (company, title) deduplication fingerprint."""
    comp_clean = _CORP_SUFFIX_RE.sub(" ", (company or "").lower())
    comp_norm = _NON_ALNUM_RE.sub(" ", comp_clean).strip()
    title_norm = _NON_ALNUM_RE.sub(" ", (title or "").lower()).strip()
    payload = f"{comp_norm}|{title_norm}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def make_job_id(company: str, title: str, url: str = "") -> str:
    """Generate a deterministic short job ID."""
    fp = make_fingerprint(company, title)
    if company.strip() and title.strip():
        return f"job_{fp[:12]}"
    canon = canonicalize_url(url)
    h = hashlib.sha256(canon.encode("utf-8")).hexdigest()[:12]
    return f"job_{h}"


class JobStore:
    """SQLite store for job deduplication and application status tracking."""

    def __init__(self, db_path: str | Path = "data/applied_history.sqlite") -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    job_id TEXT PRIMARY KEY,
                    fingerprint TEXT UNIQUE NOT NULL,
                    canonical_url TEXT NOT NULL,
                    apply_url TEXT NOT NULL,
                    title TEXT NOT NULL,
                    company TEXT NOT NULL,
                    source TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'NEW',
                    remote_scope TEXT DEFAULT 'Unknown',
                    salary_normalized TEXT DEFAULT 'Not Disclosed',
                    composite_score REAL DEFAULT 0.0,
                    match_score INTEGER DEFAULT 0,
                    lane TEXT DEFAULT '',
                    resume_decision TEXT DEFAULT '',
                    resume_pdf_path TEXT DEFAULT '',
                    first_seen_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    raw_json TEXT DEFAULT ''
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_jobs_canonical_url ON jobs(canonical_url)"
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status)")

    def upsert_job(
        self,
        job: JobPosting,
        composite_score: float = 0.0,
        match_score: int = 0,
        lane: str = "",
        resume_decision: str = "",
        resume_pdf_path: str = "",
    ) -> tuple[str, bool]:
        """Idempotently insert or update a job. Preserves user-set statuses."""
        now = datetime.now(timezone.utc).isoformat()
        canon = job.canonical_url or canonicalize_url(job.apply_url)
        fp = make_fingerprint(job.company, job.title)
        raw_json = job.model_dump_json()

        with self._connect() as conn:
            existing = conn.execute(
                "SELECT job_id, status FROM jobs WHERE fingerprint = ? OR (canonical_url != '' AND canonical_url = ?)",
                (fp, canon),
            ).fetchone()

            if existing is not None:
                existing_id = str(existing["job_id"])
                conn.execute(
                    """
                    UPDATE jobs
                    SET apply_url = ?,
                        remote_scope = ?,
                        salary_normalized = ?,
                        composite_score = ?,
                        match_score = ?,
                        lane = ?,
                        resume_decision = ?,
                        resume_pdf_path = COALESCE(NULLIF(?, ''), resume_pdf_path),
                        updated_at = ?,
                        raw_json = ?
                    WHERE job_id = ?
                    """,
                    (
                        job.apply_url,
                        job.remote_scope,
                        job.salary_normalized,
                        composite_score,
                        match_score,
                        lane,
                        resume_decision,
                        resume_pdf_path,
                        now,
                        raw_json,
                        existing_id,
                    ),
                )
                return existing_id, False

            conn.execute(
                """
                INSERT INTO jobs (
                    job_id, fingerprint, canonical_url, apply_url, title, company,
                    source, status, remote_scope, salary_normalized,
                    composite_score, match_score, lane, resume_decision,
                    resume_pdf_path, first_seen_at, updated_at, raw_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job.job_id,
                    fp,
                    canon,
                    job.apply_url,
                    job.title,
                    job.company,
                    job.source,
                    JobStatus.NEW.value,
                    job.remote_scope,
                    job.salary_normalized,
                    composite_score,
                    match_score,
                    lane,
                    resume_decision,
                    resume_pdf_path,
                    now,
                    now,
                    raw_json,
                ),
            )
            return job.job_id, True

    def get_excluded_keys(self) -> tuple[set[str], set[str]]:
        """Return (fingerprints, canonical_urls) for APPLIED/SKIPPED/INTERVIEW/REJECTED jobs."""
        placeholders = ",".join("?" for _ in _EXCLUDED_DIGEST_STATUSES)
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT fingerprint, canonical_url FROM jobs WHERE status IN ({placeholders})",
                tuple(_EXCLUDED_DIGEST_STATUSES),
            ).fetchall()
        fps = {str(r["fingerprint"]) for r in rows if r["fingerprint"]}
        urls = {str(r["canonical_url"]) for r in rows if r["canonical_url"]}
        return fps, urls

    def is_excluded(self, job: JobPosting) -> bool:
        """Check whether a job matches an already-actioned record in SQLite."""
        fps, urls = self.get_excluded_keys()
        fp = make_fingerprint(job.company, job.title)
        canon = job.canonical_url or canonicalize_url(job.apply_url)
        return fp in fps or (bool(canon) and canon in urls)

    def mark_status(self, job_id: str, status: JobStatus) -> bool:
        """Update job status by job_id. Returns True if a row was updated."""
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE jobs SET status = ?, updated_at = ? WHERE job_id = ?",
                (status.value, now, job_id),
            )
            return cur.rowcount > 0

    def update_resume_pdf_path(self, job_id: str, resume_pdf_path: str) -> bool:
        """Update stored resume_pdf_path for a job_id."""
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE jobs SET resume_pdf_path = ?, updated_at = ? WHERE job_id = ?",
                (resume_pdf_path, now, job_id),
            )
            return cur.rowcount > 0

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        """Fetch a single job row as dict."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM jobs WHERE job_id = ?", (job_id,)
            ).fetchone()
        return dict(row) if row is not None else None

    def get_stats(self) -> dict[str, Any]:
        """Return aggregate counts by status."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT status, COUNT(*) AS cnt FROM jobs GROUP BY status"
            ).fetchall()
            total_row = conn.execute("SELECT COUNT(*) AS total FROM jobs").fetchone()
        by_status = {str(r["status"]): int(r["cnt"]) for r in rows}
        return {
            "total": int(total_row["total"]) if total_row else 0,
            "by_status": by_status,
        }
