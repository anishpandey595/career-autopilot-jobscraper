"""Idempotent local Sync Bridge connecting Gmail Sheet exports to SQLite & Stage 1/2."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from modules.gmail_apps_script.models import AlertJobItem, EmailStatusEvent, SyncSummary
from modules.gmail_apps_script.parser import load_alert_items, load_status_events
from modules.job_radar.filters import evaluate_job
from modules.job_radar.models import JobPosting, JobStatus
from modules.job_radar.store import JobStore, canonicalize_url, make_job_id
from modules.resume_engine.matcher import match_jd
from modules.resume_engine.schema import RoutingDecision, load_career_profile

STATUS_PRECEDENCE: dict[str, int] = {
    JobStatus.NEW.value: 1,
    JobStatus.SHORTLISTED.value: 2,
    JobStatus.APPLIED.value: 3,
    JobStatus.ASSESSMENT.value: 4,
    JobStatus.INTERVIEW.value: 5,
    JobStatus.OFFER.value: 6,
    JobStatus.REJECTED.value: 6,
    JobStatus.SKIPPED.value: 6,
}


def _ensure_sync_tables(db_path: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS gmail_sync_events (
                thread_id TEXT PRIMARY KEY,
                message_id TEXT DEFAULT '',
                detected_status TEXT NOT NULL,
                sender TEXT DEFAULT '',
                subject TEXT DEFAULT '',
                synced_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS sync_metadata (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """
        )


def get_last_gmail_sync(db_path: str | Path = "data/applied_history.sqlite") -> str | None:
    """Return ISO timestamp of last Gmail sync, or None."""
    p = Path(db_path)
    if not p.is_file():
        return None
    _ensure_sync_tables(p)
    with sqlite3.connect(str(p)) as conn:
        row = conn.execute(
            "SELECT value FROM sync_metadata WHERE key = 'last_gmail_sync_at'"
        ).fetchone()
    return str(row[0]) if row else None


def _extract_company_hint(sender: str, subject: str) -> str:
    if "@" in sender:
        domain = sender.split("@", 1)[1].split(">", 1)[0].strip().lower()
        root = domain.split(".")[0]
        if root and root not in {"gmail", "yahoo", "outlook", "greenhouse", "lever", "ashbyhq", "notifications"}:
            return root.title()
    m = None
    for pat in (r"\bat\s+([A-Z][A-Za-z0-9 &.-]{1,30})", r"\bfrom\s+([A-Z][A-Za-z0-9 &.-]{1,30})"):
        import re

        m = re.search(pat, subject or "")
        if m:
            return m.group(1).strip()
    return "EmailTracker"


def sync_gmail_exports(
    *,
    statuses_path: str | Path | None = None,
    alerts_path: str | Path | None = None,
    db_path: str | Path = "data/applied_history.sqlite",
    profile_path: str | Path = "data/career_profile.json",
) -> SyncSummary:
    """Sync exported Applications_Tracker & Job_Alerts_Inbox CSV/JSON into SQLite and Stage 1/2."""
    store = JobStore(db_path=db_path)
    db_file = Path(db_path)
    _ensure_sync_tables(db_file)
    now = datetime.now(timezone.utc).isoformat()

    statuses_processed = 0
    statuses_updated = 0
    statuses_skipped_precedence = 0
    statuses_deduped = 0

    if statuses_path:
        events: list[EmailStatusEvent] = load_status_events(statuses_path)
        for ev in events:
            statuses_processed += 1
            new_status = ev.detected_status.upper()
            if new_status not in STATUS_PRECEDENCE:
                continue

            with sqlite3.connect(str(db_file)) as conn:
                conn.row_factory = sqlite3.Row
                seen = conn.execute(
                    "SELECT thread_id, detected_status FROM gmail_sync_events WHERE thread_id = ?",
                    (ev.thread_id,),
                ).fetchone()
                if seen is not None and str(seen["detected_status"]) == new_status:
                    statuses_deduped += 1
                    continue

                conn.execute(
                    """
                    INSERT OR REPLACE INTO gmail_sync_events (
                        thread_id, message_id, detected_status, sender, subject, synced_at
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (ev.thread_id, ev.message_id, new_status, ev.sender, ev.subject, now),
                )

                # Match existing job by company hint or thread_id
                company_hint = _extract_company_hint(ev.sender, ev.subject)
                row = conn.execute(
                    "SELECT job_id, status FROM jobs WHERE LOWER(company) LIKE ? OR job_id = ? LIMIT 1",
                    (f"%{company_hint.lower()}%", f"gmail_{ev.thread_id[:12]}"),
                ).fetchone()

                if row is not None:
                    cur_status = str(row["status"])
                    cur_rank = STATUS_PRECEDENCE.get(cur_status, 0)
                    new_rank = STATUS_PRECEDENCE.get(new_status, 0)
                    if new_rank > cur_rank:
                        conn.execute(
                            "UPDATE jobs SET status = ?, updated_at = ? WHERE job_id = ?",
                            (new_status, now, str(row["job_id"])),
                        )
                        statuses_updated += 1
                    else:
                        statuses_skipped_precedence += 1

            if row is None:
                # Insert new tracked application row outside the previous sqlite transaction
                title = ev.subject[:120] or f"Application ({company_hint})"
                jid = f"gmail_{ev.thread_id[:12]}"
                posting = JobPosting(
                    job_id=jid,
                    title=title,
                    company=company_hint,
                    source="gmail_apps_script",
                    apply_url=f"https://mail.google.com/mail/u/0/#inbox/{ev.thread_id}",
                    canonical_url=f"gmail://{ev.thread_id}",
                    description=ev.snippet,
                )
                store.upsert_job(posting)
                with sqlite3.connect(str(db_file)) as conn2:
                    conn2.execute(
                        "UPDATE jobs SET status = ?, updated_at = ? WHERE job_id = ?",
                        (new_status, now, jid),
                    )
                statuses_updated += 1

    alerts_processed = 0
    alerts_passed_filter = 0
    alerts_routed_specific = 0

    if alerts_path:
        alerts: list[AlertJobItem] = load_alert_items(alerts_path)
        profile = load_career_profile(profile_path)
        for al in alerts:
            alerts_processed += 1
            canon = al.canonical_url or canonicalize_url(al.apply_url)
            jid = make_job_id(al.company, al.title, canon)
            posting = JobPosting(
                job_id=jid,
                title=al.title,
                company=al.company,
                source=f"gmail:{al.portal}",
                apply_url=al.apply_url,
                canonical_url=canon,
                location="Remote",
                remote_scope="Remote",
                description=al.snippet,
                published_at=al.received_at,
                tags=[al.portal],
            )
            if store.is_excluded(posting):
                continue
            fd = evaluate_job(posting)
            if not fd.passed:
                continue
            alerts_passed_filter += 1
            mr = match_jd(f"{posting.title}\n{posting.company}\n{posting.description}", profile)
            if mr.decision == RoutingDecision.GENERATE_SPECIFIC:
                alerts_routed_specific += 1
            store.upsert_job(
                posting,
                composite_score=float(mr.score + fd.foreign_remote_boost + fd.ai_boost),
                match_score=mr.score,
                lane=mr.target_lane,
                resume_decision=mr.decision.value,
            )

    with sqlite3.connect(str(db_file)) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO sync_metadata (key, value) VALUES ('last_gmail_sync_at', ?)",
            (now,),
        )

    return SyncSummary(
        statuses_processed=statuses_processed,
        statuses_updated=statuses_updated,
        statuses_skipped_precedence=statuses_skipped_precedence,
        statuses_deduped=statuses_deduped,
        alerts_processed=alerts_processed,
        alerts_passed_filter=alerts_passed_filter,
        alerts_routed_specific=alerts_routed_specific,
        synced_at=now,
    )
