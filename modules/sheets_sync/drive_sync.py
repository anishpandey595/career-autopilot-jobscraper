"""Upload tailored PDFs to Google Drive via rclone and sync Daily Radar / Sheet decisions."""

from __future__ import annotations

import json
import sqlite3
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from modules.job_radar.models import JobStatus
from modules.job_radar.store import JobStore

_DECISION_STATUS_MAP: dict[str, JobStatus] = {
    "APPLIED": JobStatus.APPLIED,
    "REJECTED": JobStatus.REJECTED,
    "IGNORED": JobStatus.REJECTED,
    "SKIP": JobStatus.SKIPPED,
    "SKIPPED": JobStatus.SKIPPED,
    "INTERVIEW": JobStatus.INTERVIEW,
    "ASSESSMENT": JobStatus.ASSESSMENT,
    "OFFER": JobStatus.OFFER,
}


def _run_rclone(args: list[str], timeout_sec: int = 120) -> subprocess.CompletedProcess[str]:
    """Run an rclone command and raise RuntimeError on non-zero exit."""
    proc = subprocess.run(
        ["rclone", *args],
        capture_output=True,
        text=True,
        timeout=timeout_sec,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"rclone {' '.join(args[:2])} failed (rc={proc.returncode}): {proc.stderr.strip()}"
        )
    return proc


def _extract_key_specs(raw_json_str: str) -> str:
    """Extract concise matched stack/key specs from raw_json."""
    if not raw_json_str:
        return "N/A"
    try:
        raw = json.loads(raw_json_str)
    except json.JSONDecodeError:
        return "N/A"
    specs = raw.get("matched_keywords") or raw.get("matched_skills") or raw.get("tags") or []
    if isinstance(specs, list) and specs:
        return ", ".join(str(x) for x in specs[:6])
    return str(raw.get("location") or "N/A")


def sync_radar_to_drive(
    *,
    db_path: str | Path = "data/applied_history.sqlite",
    resumes_dir: str | Path = "outputs/resumes",
    feed_out_path: str | Path = "outputs/sheets_sync/daily_jobs_feed.json",
    remote_name: str = "gdrive",
    remote_root: str = "Career_Autopilot_Resumes",
    date_str: str | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    """Upload PDFs to Google Drive, fetch share links, and upload daily_jobs_feed.json."""
    resolved_date = date_str or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    resumes_path = Path(resumes_dir)
    if not resumes_path.is_dir():
        raise FileNotFoundError(f"Resumes directory not found: {resumes_path}")

    pdf_files = sorted(resumes_path.glob("*.pdf"))
    if not pdf_files:
        raise FileNotFoundError(f"No PDF files found in {resumes_path}")

    remote_date_dir = f"{remote_name}:{remote_root}/{resolved_date}"
    _run_rclone(["copy", str(resumes_path), remote_date_dir, "--include", "*.pdf"])

    drive_links: dict[str, str] = {}
    for pdf_file in pdf_files:
        remote_file = f"{remote_date_dir}/{pdf_file.name}"
        proc = _run_rclone(["link", remote_file], timeout_sec=45)
        link = proc.stdout.strip().splitlines()[-1].strip() if proc.stdout.strip() else ""
        drive_links[pdf_file.name] = link

    db_file = Path(db_path)
    if not db_file.is_file():
        raise FileNotFoundError(f"SQLite database not found: {db_file}")

    conn = sqlite3.connect(str(db_file))
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            """
            SELECT job_id, status, composite_score, lane, title, company,
                   remote_scope, salary_normalized, apply_url, resume_pdf_path,
                   first_seen_at, updated_at, raw_json
            FROM jobs
            ORDER BY composite_score DESC, updated_at DESC
            LIMIT ?
            """,
            (max(1, limit),),
        ).fetchall()
    finally:
        conn.close()

    jobs_payload: list[dict[str, Any]] = []
    for row in rows:
        date_found = str(row["updated_at"] or row["first_seen_at"] or resolved_date)[:10]
        raw_pdf_path = str(row["resume_pdf_path"] or "").strip()
        pdf_name = Path(raw_pdf_path).name if raw_pdf_path else "Anish_Universal_Resume.pdf"
        if pdf_name not in drive_links and "Anish_Universal_Resume.pdf" in drive_links:
            pdf_name = "Anish_Universal_Resume.pdf"

        remote_scope = str(row["remote_scope"] or "Unknown")
        salary = str(row["salary_normalized"] or "Not Disclosed")
        scope_display = f"{remote_scope} / {salary}" if salary and salary != "Not Disclosed" else remote_scope

        jobs_payload.append(
            {
                "date_found": date_found,
                "status": str(row["status"] or "NEW"),
                "score": round(float(row["composite_score"] or 0.0), 1),
                "lane": str(row["lane"] or ""),
                "role_title": str(row["title"] or ""),
                "company": str(row["company"] or ""),
                "remote_scope": scope_display,
                "key_specs": _extract_key_specs(str(row["raw_json"] or "")),
                "apply_url": str(row["apply_url"] or ""),
                "readable_resume_file": pdf_name,
                "drive_resume_url": drive_links.get(pdf_name, ""),
                "job_id": str(row["job_id"]),
            }
        )

    feed_path = Path(feed_out_path)
    feed_path.parent.mkdir(parents=True, exist_ok=True)
    feed_doc = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "date": resolved_date,
        "remote_folder": remote_date_dir,
        "jobs": jobs_payload,
    }
    feed_path.write_text(json.dumps(feed_doc, indent=2), encoding="utf-8")

    remote_feed_path = f"{remote_name}:{remote_root}/Sync/daily_jobs_feed.json"
    _run_rclone(["copyto", str(feed_path), remote_feed_path], timeout_sec=60)

    return {
        "date": resolved_date,
        "remote_folder": remote_date_dir,
        "remote_feed_path": remote_feed_path,
        "feed_json_path": str(feed_path),
        "uploaded_pdfs_count": len(pdf_files),
        "jobs_exported": len(jobs_payload),
        "drive_links": drive_links,
    }


def _parse_sheet_decisions(raw_data: Any) -> list[tuple[str, str]]:
    """Normalize sheet_decisions.json payload into (job_id, status) pairs."""
    pairs: list[tuple[str, str]] = []
    if isinstance(raw_data, dict) and isinstance(raw_data.get("decisions"), list):
        items = raw_data["decisions"]
    elif isinstance(raw_data, list):
        items = raw_data
    elif isinstance(raw_data, dict):
        for k, v in raw_data.items():
            if isinstance(v, str) and k.strip():
                pairs.append((k.strip(), v.strip()))
        return pairs
    else:
        return pairs

    for item in items:
        if not isinstance(item, dict):
            continue
        job_id = str(item.get("job_id") or "").strip()
        status = str(item.get("status") or "").strip()
        if job_id and status:
            pairs.append((job_id, status))
    return pairs


def pull_sheet_decisions_from_drive(
    *,
    db_path: str | Path = "data/applied_history.sqlite",
    decisions_out_path: str | Path = "outputs/sheets_sync/sheet_decisions.json",
    remote_name: str = "gdrive",
    remote_root: str = "Career_Autopilot_Resumes",
) -> dict[str, Any]:
    """Pull sheet_decisions.json from Google Drive via rclone and update SQLite statuses."""
    local_path = Path(decisions_out_path)
    local_path.parent.mkdir(parents=True, exist_ok=True)
    remote_decisions_path = f"{remote_name}:{remote_root}/Sync/sheet_decisions.json"

    try:
        _run_rclone(["copyto", remote_decisions_path, str(local_path)], timeout_sec=60)
    except RuntimeError as exc:
        err_lower = str(exc).lower()
        if "not found" in err_lower or "doesn't exist" in err_lower:
            return {
                "found": False,
                "remote_path": remote_decisions_path,
                "processed": 0,
                "updated": 0,
                "unchanged": 0,
                "not_found": 0,
                "by_status": {},
            }
        raise

    if not local_path.is_file():
        return {
            "found": False,
            "remote_path": remote_decisions_path,
            "processed": 0,
            "updated": 0,
            "unchanged": 0,
            "not_found": 0,
            "by_status": {},
        }

    raw_data = json.loads(local_path.read_text(encoding="utf-8"))
    pairs = _parse_sheet_decisions(raw_data)

    store = JobStore(db_path=db_path)
    processed = 0
    updated = 0
    unchanged = 0
    not_found = 0
    by_status: dict[str, int] = {}

    for job_id, raw_status in pairs:
        target_status = _DECISION_STATUS_MAP.get(raw_status.strip().upper())
        if target_status is None:
            continue
        processed += 1
        existing = store.get_job(job_id)
        if existing is None:
            not_found += 1
            continue
        if str(existing.get("status") or "") == target_status.value:
            unchanged += 1
            continue
        if store.mark_status(job_id, target_status):
            updated += 1
            by_status[target_status.value] = by_status.get(target_status.value, 0) + 1

    return {
        "found": True,
        "remote_path": remote_decisions_path,
        "local_path": str(local_path),
        "processed": processed,
        "updated": updated,
        "unchanged": unchanged,
        "not_found": not_found,
        "by_status": by_status,
    }
