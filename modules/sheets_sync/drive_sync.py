"""Upload active tailored/base PDFs to a flat Google Drive folder via rclone and sync Daily Radar / Sheet decisions."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from modules.job_radar.models import JobStatus
from modules.job_radar.store import JobStore
from modules.resume_engine.naming import BASE_RESUME_FILENAMES, recommend_resume_for_job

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

_HISTORY_STATUSES: frozenset[str] = frozenset(
    {"APPLIED", "REJECTED", "IGNORED", "SKIP", "SKIPPED", "INTERVIEW", "ASSESSMENT", "OFFER"}
)

DEFAULT_RESUMES_SUBFOLDER = "Resumes"
DEFAULT_LINK_CACHE_PATH = Path("outputs/sheets_sync/drive_link_cache.json")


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


def _run_rclone_with_retry(
    args: list[str],
    *,
    timeout_sec: int = 60,
    retries: int = 1,
    backoff_sec: float = 2.0,
) -> subprocess.CompletedProcess[str]:
    """Execute an rclone call with bounded retry for transient timeouts or errors."""
    last_exc: Exception | None = None
    for attempt in range(max(1, retries + 1)):
        try:
            return _run_rclone(args, timeout_sec=timeout_sec)
        except (subprocess.TimeoutExpired, RuntimeError, OSError) as exc:
            last_exc = exc
            if isinstance(exc, RuntimeError):
                err_lower = str(exc).lower()
                if "not found" in err_lower or "doesn't exist" in err_lower:
                    raise
            if attempt < retries:
                time.sleep(backoff_sec * (attempt + 1))
    assert last_exc is not None
    raise last_exc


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


MIN_MATCH_SCORE = 65


def _compute_priority(match_score: float, status: str = "") -> str:
    """Map 0-100 match_score cleanly to Priority tier; SKIPPED rows are always 'Filtered'."""
    if str(status or "").strip().upper() in {"SKIP", "SKIPPED"}:
        return "Filtered"
    if match_score >= 80:
        return "TOP PICK"
    if match_score >= 70:
        return "HIGH"
    if match_score >= MIN_MATCH_SCORE:
        return "NORMAL"
    return "LOW"


def _load_link_cache(cache_path: Path, remote_folder: str) -> dict[str, str]:
    """Load cached filename -> Drive share URL mapping for the active remote folder."""
    if not cache_path.is_file():
        return {}
    try:
        data = json.loads(cache_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    cached_folder = str(data.get("remote_folder") or "").strip()
    if cached_folder and cached_folder != remote_folder:
        return {}
    links = data.get("links")
    if not isinstance(links, dict):
        return {}
    return {
        str(k): str(v).strip()
        for k, v in links.items()
        if str(k).strip() and str(v).strip()
    }


def _save_link_cache(cache_path: Path, remote_folder: str, links: dict[str, str]) -> None:
    """Persist filename -> Drive share URL cache safely."""
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "remote_folder": remote_folder,
        "count": len(links),
        "links": dict(sorted(links.items())),
    }
    cache_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _resolve_active_pdf_names(
    resumes_path: Path,
    rows: list[sqlite3.Row],
    *,
    suggestion_mode: bool = True,
) -> list[str]:
    """Return sorted unique PDF filenames to upload.

    In Suggestion Mode (default), uploads ONLY the 4 base resumes (zero per-job PDF uploads).
    """
    selected: set[str] = set()

    for base_name in BASE_RESUME_FILENAMES:
        if (resumes_path / base_name).is_file():
            selected.add(base_name)

    if not suggestion_mode:
        for row in rows:
            status = str(row["status"] or "NEW").strip().upper()
            if status in {"SKIP", "SKIPPED"}:
                continue
            raw_pdf_path = str(row["resume_pdf_path"] or "").strip()
            if not raw_pdf_path:
                continue
            pdf_name = Path(raw_pdf_path).name
            if (resumes_path / pdf_name).is_file():
                selected.add(pdf_name)

    if not selected:
        selected.update(p.name for p in sorted(resumes_path.glob("*.pdf")))

    return sorted(selected)


def sync_radar_to_drive(
    *,
    db_path: str | Path = "data/applied_history.sqlite",
    resumes_dir: str | Path = "outputs/resumes",
    feed_out_path: str | Path = "outputs/sheets_sync/daily_jobs_feed.json",
    link_cache_path: str | Path = DEFAULT_LINK_CACHE_PATH,
    remote_name: str = "gdrive",
    remote_root: str = "Career_Autopilot_Resumes",
    remote_resumes_folder: str = DEFAULT_RESUMES_SUBFOLDER,
    date_str: str | None = None,
    limit: int = 100,
    suggestion_mode: bool = True,
    link_timeout_sec: int = 35,
    upload_timeout_sec: int = 90,
    link_retries: int = 1,
) -> dict[str, Any]:
    """Upload active PDFs to flat Resumes/ folder, cache Drive links, and ALWAYS write/upload daily_jobs_feed.json."""
    resolved_date = date_str or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    resumes_path = Path(resumes_dir)
    if not resumes_path.is_dir():
        raise FileNotFoundError(f"Resumes directory not found: {resumes_path}")

    db_file = Path(db_path)
    if not db_file.is_file():
        raise FileNotFoundError(f"SQLite database not found: {db_file}")

    conn = sqlite3.connect(str(db_file))
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            """
            SELECT job_id, status, composite_score, match_score, lane, title, company,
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

    active_pdf_names = _resolve_active_pdf_names(
        resumes_path, rows, suggestion_mode=suggestion_mode
    )
    if not active_pdf_names:
        raise FileNotFoundError(f"No PDF files found in {resumes_path}")

    remote_folder = f"{remote_name}:{remote_root}/{remote_resumes_folder}"
    cache_file = Path(link_cache_path)
    cached_links = _load_link_cache(cache_file, remote_folder)
    drive_links: dict[str, str] = {}
    link_errors: dict[str, str] = {}
    cache_hits = 0
    fresh_links_fetched = 0
    upload_error: str | None = None

    # 1. Deduplicated flat upload using --ignore-existing and --files-from (only active PDFs + base resumes)
    tmp_list_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".txt", delete=False) as tf:
            for pdf_name in active_pdf_names:
                tf.write(f"{pdf_name}\n")
            tmp_list_path = Path(tf.name)

        _run_rclone_with_retry(
            [
                "copy",
                str(resumes_path),
                remote_folder,
                "--ignore-existing",
                "--files-from",
                str(tmp_list_path),
            ],
            timeout_sec=upload_timeout_sec,
            retries=1,
            backoff_sec=2.0,
        )
    except (subprocess.TimeoutExpired, RuntimeError, OSError) as exc:
        upload_error = str(exc)
    finally:
        if tmp_list_path is not None and tmp_list_path.exists():
            try:
                tmp_list_path.unlink()
            except OSError:
                pass

    # 2. Fetch share links ONLY for PDFs not already cached; NEVER abort on a single link failure
    for pdf_name in active_pdf_names:
        cached_url = cached_links.get(pdf_name, "")
        if cached_url:
            drive_links[pdf_name] = cached_url
            cache_hits += 1
            continue

        remote_file = f"{remote_folder}/{pdf_name}"
        try:
            proc = _run_rclone_with_retry(
                ["link", remote_file],
                timeout_sec=link_timeout_sec,
                retries=link_retries,
                backoff_sec=1.5,
            )
            link = proc.stdout.strip().splitlines()[-1].strip() if proc.stdout.strip() else ""
            if link:
                drive_links[pdf_name] = link
                cached_links[pdf_name] = link
                fresh_links_fetched += 1
            else:
                drive_links[pdf_name] = ""
                link_errors[pdf_name] = "empty rclone link output"
        except (subprocess.TimeoutExpired, RuntimeError, OSError) as exc:
            drive_links[pdf_name] = ""
            link_errors[pdf_name] = str(exc)

    _save_link_cache(cache_file, remote_folder, cached_links)

    # 3. ALWAYS build & write daily_jobs_feed.json and upload to Sync/ independently of PDF link errors
    jobs_payload: list[dict[str, Any]] = []
    for row in rows:
        date_found = str(row["first_seen_at"] or row["updated_at"] or resolved_date)[:10]
        raw_status = str(row["status"] or "NEW").strip().upper()
        if raw_status == "SKIP":
            raw_status = "SKIPPED"
        raw_json_str = str(row["raw_json"] or "")
        desc_text = ""
        if raw_json_str:
            try:
                desc_text = str(json.loads(raw_json_str).get("description") or "")
            except json.JSONDecodeError:
                desc_text = ""

        rec_label, rec_pdf = recommend_resume_for_job(
            title=str(row["title"] or ""),
            description=desc_text,
            lane=str(row["lane"] or ""),
        )
        raw_pdf_path = str(row["resume_pdf_path"] or "").strip()
        if suggestion_mode:
            pdf_name = rec_pdf
        else:
            pdf_name = Path(raw_pdf_path).name if raw_pdf_path else rec_pdf
            if pdf_name not in drive_links and rec_pdf in drive_links:
                pdf_name = rec_pdf
            elif pdf_name not in drive_links and "Anish_Universal_Resume.pdf" in drive_links:
                pdf_name = "Anish_Universal_Resume.pdf"

        score = round(float(row["composite_score"] or 0.0), 1)
        raw_match = row["match_score"]
        match_score = int(raw_match) if raw_match is not None else int(min(100, max(0, score)))
        remote_scope = str(row["remote_scope"] or "Unknown")
        salary = str(row["salary_normalized"] or "Not Disclosed")
        scope_display = (
            f"{remote_scope} / {salary}"
            if salary and salary != "Not Disclosed"
            else remote_scope
        )

        jobs_payload.append(
            {
                "date_found": date_found,
                "status": raw_status,
                "priority": _compute_priority(match_score, raw_status),
                "score": score,
                "match_score": match_score,
                "lane": str(row["lane"] or ""),
                "role_title": str(row["title"] or ""),
                "company": str(row["company"] or ""),
                "remote_scope": scope_display,
                "key_specs": _extract_key_specs(raw_json_str),
                "apply_url": str(row["apply_url"] or ""),
                "recommended_resume": rec_label,
                "readable_resume_file": pdf_name,
                "drive_resume_url": drive_links.get(pdf_name, drive_links.get(rec_pdf, "")),
                "job_id": str(row["job_id"]),
            }
        )

    feed_path = Path(feed_out_path)
    feed_path.parent.mkdir(parents=True, exist_ok=True)
    feed_doc = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "date": resolved_date,
        "remote_folder": remote_folder,
        "jobs": jobs_payload,
    }
    feed_path.write_text(json.dumps(feed_doc, indent=2), encoding="utf-8")

    remote_feed_path = f"{remote_name}:{remote_root}/Sync/daily_jobs_feed.json"
    feed_upload_error: str | None = None
    try:
        _run_rclone_with_retry(
            ["copyto", str(feed_path), remote_feed_path],
            timeout_sec=60,
            retries=2,
            backoff_sec=2.0,
        )
    except (subprocess.TimeoutExpired, RuntimeError, OSError) as exc:
        feed_upload_error = str(exc)

    return {
        "date": resolved_date,
        "remote_folder": remote_folder,
        "remote_feed_path": remote_feed_path,
        "feed_json_path": str(feed_path),
        "link_cache_path": str(cache_file),
        "uploaded_pdfs_count": len(active_pdf_names),
        "cache_hits": cache_hits,
        "fresh_links_fetched": fresh_links_fetched,
        "link_errors_count": len(link_errors),
        "link_errors": link_errors,
        "upload_error": upload_error,
        "feed_uploaded": feed_upload_error is None,
        "feed_upload_error": feed_upload_error,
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
        _run_rclone_with_retry(
            ["copyto", remote_decisions_path, str(local_path)],
            timeout_sec=45,
            retries=1,
            backoff_sec=2.0,
        )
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
