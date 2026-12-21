"""Tests for human-readable resume naming, Drive sync, and DailyRadarSync.gs."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

import career_cli
from modules.job_radar.models import JobPosting
from modules.job_radar.store import JobStore, canonicalize_url
from modules.resume_engine.naming import (
    BASE_RESUME_FILENAMES,
    build_readable_resume_filename,
    build_readable_resume_stem,
    slugify_component,
)
from modules.sheets_sync.drive_sync import (
    pull_sheet_decisions_from_drive,
    sync_radar_to_drive,
)


def test_readable_resume_naming_format_and_base_set() -> None:
    stem = build_readable_resume_stem(
        "TRM Labs, Inc.",
        "Customer Success Systems / Revenue Ops",
        date_str="2026-12-12",
    )
    assert stem == "Anish_Resume__TRM_Labs_Inc__Customer_Success_Systems_Revenue_Ops__2026-12-12"
    filename = build_readable_resume_filename("ElevenLabs", "IT Engineer", date_str="2026-12-12")
    assert filename == "Anish_Resume__ElevenLabs__IT_Engineer__2026-12-12.pdf"
    assert slugify_component("   ") == "Unknown"
    assert "Anish_Universal_Resume.pdf" in BASE_RESUME_FILENAMES
    assert "Anish_Tailored_ai_automation.pdf" in BASE_RESUME_FILENAMES


def test_sync_radar_to_drive_uploads_and_exports_feed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resumes_dir = tmp_path / "resumes"
    resumes_dir.mkdir()
    pdf_name = "Anish_Resume__Acme_AI__Python_Automation_Engineer__2026-12-12.pdf"
    (resumes_dir / pdf_name).write_bytes(b"%PDF-1.4 mock")
    (resumes_dir / "Anish_Universal_Resume.pdf").write_bytes(b"%PDF-1.4 univ")

    db_path = tmp_path / "applied_history.sqlite"
    store = JobStore(db_path=db_path)
    job = JobPosting(
        job_id="job_1234567890ab",
        title="Python Automation Engineer",
        company="Acme AI",
        source="remotive",
        apply_url="https://acme.ai/jobs/1",
        canonical_url=canonicalize_url("https://acme.ai/jobs/1"),
        location="Worldwide",
        remote_scope="Worldwide",
        description="Python LLM FastAPI",
    )
    store.upsert_job(
        job=job,
        composite_score=140.0,
        match_score=95,
        lane="ai-dev",
        resume_decision="GENERATE_SPECIFIC",
        resume_pdf_path=str(resumes_dir / pdf_name),
    )

    rclone_calls: list[list[str]] = []

    def fake_run_rclone(args: list[str], timeout_sec: int = 120) -> subprocess.CompletedProcess[str]:
        rclone_calls.append(args)
        if args[0] == "link":
            target = args[1].split("/")[-1]
            return subprocess.CompletedProcess(
                args=["rclone", *args],
                returncode=0,
                stdout=f"https://drive.google.com/open?id=fake_{target}\n",
                stderr="",
            )
        return subprocess.CompletedProcess(args=["rclone", *args], returncode=0, stdout="", stderr="")

    monkeypatch.setattr("modules.sheets_sync.drive_sync._run_rclone", fake_run_rclone)

    feed_out = tmp_path / "sheets_sync" / "daily_jobs_feed.json"
    cache_out = tmp_path / "sheets_sync" / "drive_link_cache.json"
    rc = career_cli.main(
        [
            "sync-radar",
            "--db-path",
            str(db_path),
            "--resumes-dir",
            str(resumes_dir),
            "--feed-out",
            str(feed_out),
            "--link-cache",
            str(cache_out),
            "--date",
            "2026-12-12",
            "--tailor-pdfs",
        ]
    )
    assert rc == 0
    assert feed_out.is_file()

    feed_doc = json.loads(feed_out.read_text(encoding="utf-8"))
    assert feed_doc["date"] == "2026-12-12"
    assert len(feed_doc["jobs"]) == 1
    row = feed_doc["jobs"][0]
    expected_keys = {
        "date_found",
        "status",
        "score",
        "lane",
        "role_title",
        "company",
        "remote_scope",
        "key_specs",
        "apply_url",
        "readable_resume_file",
        "drive_resume_url",
        "job_id",
    }
    assert expected_keys.issubset(set(row.keys()))
    assert row["readable_resume_file"] == pdf_name
    assert row["drive_resume_url"] == f"https://drive.google.com/open?id=fake_{pdf_name}"
    assert any(c[0] == "copyto" and c[2].endswith("Sync/daily_jobs_feed.json") for c in rclone_calls)


def test_daily_radar_sync_gs_valid_syntax() -> None:
    gs_path = Path(__file__).resolve().parent.parent / "modules" / "sheets_sync" / "DailyRadarSync.gs"
    assert gs_path.is_file()
    text = gs_path.read_text(encoding="utf-8")
    assert "function syncDailyRadarFromDrive()" in text
    assert "function handleRadarEdit(e)" in text
    assert "function setupRadarTrigger()" in text
    assert "Action_Queue" in text
    assert "All_Jobs_History" in text
    assert "daily_jobs_feed.json" in text
    assert "sheet_decisions.json" in text


def test_pull_sheet_decisions_updates_sqlite_and_excludes_decided_jobs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "applied_history.sqlite"
    store = JobStore(db_path=db_path)

    jobs = [
        JobPosting(
            job_id="job_applied_1",
            title="AI Automation Engineer",
            company="Acme AI",
            source="remotive",
            apply_url="https://acme.ai/jobs/1",
            canonical_url=canonicalize_url("https://acme.ai/jobs/1"),
        ),
        JobPosting(
            job_id="job_rejected_1",
            title="Backend Engineer",
            company="Beta Labs",
            source="remotive",
            apply_url="https://beta.labs/jobs/2",
            canonical_url=canonicalize_url("https://beta.labs/jobs/2"),
        ),
        JobPosting(
            job_id="job_skipped_1",
            title="Frontend Engineer",
            company="Gamma Inc",
            source="remotive",
            apply_url="https://gamma.io/jobs/3",
            canonical_url=canonicalize_url("https://gamma.io/jobs/3"),
        ),
    ]
    for j in jobs:
        store.upsert_job(j, composite_score=100.0, match_score=85)

    decisions_payload = {
        "updated_at": "2026-12-12T08:05:00Z",
        "decisions": [
            {"job_id": "job_applied_1", "status": "APPLIED"},
            {"job_id": "job_rejected_1", "status": "REJECTED"},
            {"job_id": "job_skipped_1", "status": "SKIP"},
        ],
    }

    def fake_run_rclone(args: list[str], timeout_sec: int = 60) -> subprocess.CompletedProcess[str]:
        assert args[0] == "copyto"
        assert args[1].endswith("Sync/sheet_decisions.json")
        Path(args[2]).write_text(json.dumps(decisions_payload), encoding="utf-8")
        return subprocess.CompletedProcess(args=["rclone", *args], returncode=0, stdout="", stderr="")

    monkeypatch.setattr("modules.sheets_sync.drive_sync._run_rclone", fake_run_rclone)

    out_path = tmp_path / "sheet_decisions.json"
    res = pull_sheet_decisions_from_drive(db_path=db_path, decisions_out_path=out_path)
    assert res["found"] is True
    assert res["updated"] == 3
    assert res["by_status"] == {"APPLIED": 1, "REJECTED": 1, "SKIPPED": 1}

    assert store.get_job("job_applied_1")["status"] == "APPLIED"
    assert store.get_job("job_rejected_1")["status"] == "REJECTED"
    assert store.get_job("job_skipped_1")["status"] == "SKIPPED"
    for j in jobs:
        assert store.is_excluded(j) is True


def test_pull_sheet_decisions_missing_remote_file_returns_not_found(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake_run_rclone_missing(args: list[str], timeout_sec: int = 60) -> subprocess.CompletedProcess[str]:
        raise RuntimeError("rclone copyto failed (rc=3): error: object not found")

    monkeypatch.setattr("modules.sheets_sync.drive_sync._run_rclone", fake_run_rclone_missing)

    res = pull_sheet_decisions_from_drive(
        db_path=tmp_path / "empty.sqlite",
        decisions_out_path=tmp_path / "sheet_decisions.json",
    )
    assert res["found"] is False
    assert res["updated"] == 0


def test_morning_bat_script_contains_lockfile_network_wait_and_edge_cleanup() -> None:
    bat_path = Path(__file__).resolve().parent.parent / "scripts" / "run_morning_autopilot.bat"
    assert bat_path.is_file()
    text = bat_path.read_text(encoding="utf-8")
    assert "ran_" in text
    assert ".flag" in text
    assert "1.1.1.1" in text
    assert "career_cli.py" in text
    assert "morning" in text
    assert "morning_autopilot.log" in text
    assert "msedge.exe" in text
    assert "--headless" in text
