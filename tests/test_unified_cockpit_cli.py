"""Tests for Stage 4 unified career_cli.py cockpit and PowerShell 5.1 script hygiene."""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path

import pytest

import career_cli
from modules.resume_engine.renderer import RenderResult

REPO_ROOT = Path(__file__).resolve().parent.parent
PROFILE_PATH = REPO_ROOT / "data" / "career_profile.json"
BOARDS_PATH = REPO_ROOT / "data" / "company_boards.json"
SAMPLE_JDS_DIR = REPO_ROOT / "data" / "sample_jds"


def _fake_render_verified_pdf(resume, html_out_path, pdf_out_path, **kwargs) -> RenderResult:
    hp = Path(html_out_path)
    pp = Path(pdf_out_path)
    hp.parent.mkdir(parents=True, exist_ok=True)
    pp.parent.mkdir(parents=True, exist_ok=True)
    hp.write_text("<html><body>mock</body></html>", encoding="utf-8")
    pp.write_bytes(b"%PDF-1.4 mock 1-page pdf")
    return RenderResult(
        html_path=hp,
        pdf_path=pp,
        page_count=1,
        compact_level=0,
        trimmed_bullets=0,
        extracted_text="Anish Kumar Pandey 7.04",
    )


def test_career_cli_status_returns_all_4_stages(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rc = career_cli.main(
        [
            "status",
            "--db-path",
            str(tmp_path / "jobs.sqlite"),
            "--linkedin-db",
            str(tmp_path / "li.sqlite"),
            "--resumes-dir",
            str(tmp_path / "resumes"),
            "--digests-dir",
            str(tmp_path / "digests"),
            "--linkedin-drafts-dir",
            str(tmp_path / "li_drafts"),
            "--env-file",
            str(tmp_path / ".env"),
        ]
    )
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert set(out.keys()) == {
        "stage_1_resume_engine",
        "stage_2_job_radar",
        "stage_3_linkedin_publisher",
        "stage_4_gmail_sync",
    }


def test_career_cli_sync_gmail_end_to_end(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    statuses_csv = tmp_path / "statuses.csv"
    with statuses_csv.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["thread_id", "sender", "subject", "detected_status", "snippet"])
        w.writerow(["th_1", "hr@acme.io", "Interview Invitation", "INTERVIEW", "Calendly link"])

    rc = career_cli.main(
        [
            "sync-gmail",
            "--statuses",
            str(statuses_csv),
            "--db-path",
            str(tmp_path / "jobs.sqlite"),
            "--profile",
            str(PROFILE_PATH),
        ]
    )
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["statuses_processed"] == 1
    assert out["statuses_updated"] == 1


def test_career_cli_canva_prep_universal_and_jd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        "modules.resume_engine.canva_bridge.render_verified_pdf",
        _fake_render_verified_pdf,
    )
    rc1 = career_cli.main(
        [
            "canva-prep",
            "--universal",
            "--profile",
            str(PROFILE_PATH),
            "--out-root",
            str(tmp_path / "canva"),
        ]
    )
    assert rc1 == 0
    out1 = json.loads(capsys.readouterr().out)
    assert out1["slug"] == "universal"
    assert out1["page_count"] == 1

    rc2 = career_cli.main(
        [
            "canva-prep",
            "--jd",
            str(SAMPLE_JDS_DIR / "ai_automation.txt"),
            "--profile",
            str(PROFILE_PATH),
            "--out-root",
            str(tmp_path / "canva"),
        ]
    )
    assert rc2 == 0
    out2 = json.loads(capsys.readouterr().out)
    assert out2["target_lane"] == "ai-dev"


def test_career_cli_morning_offline_orchestration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("modules.job_radar.pipeline.render_verified_pdf", _fake_render_verified_pdf)
    statuses_csv = tmp_path / "statuses.csv"
    with statuses_csv.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["thread_id", "sender", "subject", "detected_status", "snippet"])
        w.writerow(["th_m1", "jobs@lever.co", "Thank you for applying", "APPLIED", "Received"])

    rc = career_cli.main(
        [
            "morning",
            "--offline-sample",
            "--no-pdf",
            "--top",
            "5",
            "--max-tailor",
            "2",
            "--statuses-file",
            str(statuses_csv),
            "--db-path",
            str(tmp_path / "jobs.sqlite"),
            "--profile",
            str(PROFILE_PATH),
            "--boards",
            str(BOARDS_PATH),
            "--digests-dir",
            str(tmp_path / "digests"),
            "--resumes-dir",
            str(tmp_path / "resumes"),
            "--env-file",
            str(tmp_path / ".env"),
        ]
    )
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["gmail_sync"]["statuses_updated"] == 1
    assert out["radar"]["top_selected"] == 3
    assert Path(out["radar"]["digest_md"]).is_file()


@pytest.mark.parametrize(
    "bad_argv",
    [
        ["sync-gmail"],  # missing --statuses and --alerts
        ["sync-gmail", "--statuses", "missing_file_xyz.csv"],
        ["canva-prep", "--jd", "missing_jd_xyz.txt"],
        ["morning", "--top", "0"],
        ["morning", "--max-tailor", "-1"],
    ],
)
def test_career_cli_bad_args_exit_nonzero(bad_argv: list[str]) -> None:
    assert career_cli.main(bad_argv) != 0


@pytest.mark.parametrize(
    "ps1_path",
    sorted((REPO_ROOT / "scripts").glob("*.ps1")),
)
def test_powershell_scripts_strict_ps51_syntax_hygiene(ps1_path: Path) -> None:
    text = ps1_path.read_text(encoding="utf-8")
    assert "&&" not in text, f"Forbidden bash '&&' found in {ps1_path}"
    assert "||" not in text, f"Forbidden bash '||' found in {ps1_path}"
    assert "rm -rf" not in text, f"Forbidden 'rm -rf' found in {ps1_path}"
    assert not re.search(r"(?m)^\s*export\s+", text), f"Forbidden bash 'export' in {ps1_path}"
    assert not re.search(r"\bgrep\b", text), f"Forbidden POSIX 'grep' in {ps1_path}"
    assert "OutputEncoding" in text


@pytest.mark.parametrize(
    "script_name",
    [
        "run_resume.ps1",
        "run_daily_radar.ps1",
        "run_linkedin.ps1",
        "run_autopilot.ps1",
    ],
)
def test_all_four_ps1_scripts_exist_and_restore_location(script_name: str) -> None:
    p = REPO_ROOT / "scripts" / script_name
    assert p.is_file()
    text = p.read_text(encoding="utf-8")
    assert "Push-Location" in text
    assert "Pop-Location" in text
    assert "$LASTEXITCODE" in text


@pytest.mark.parametrize(
    "missing_cmd",
    [
        [],
        ["canva-prep"],
        ["unknown-subcmd"],
    ],
)
def test_career_cli_missing_subcommand_or_flags_exits_nonzero(missing_cmd: list[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        career_cli.main(missing_cmd)
    assert exc_info.value.code != 0


def test_career_cli_morning_with_alerts_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("modules.job_radar.pipeline.render_verified_pdf", _fake_render_verified_pdf)
    alerts_json = tmp_path / "alerts.json"
    alerts_json.write_text(
        json.dumps(
            [
                {
                    "thread_id": "th_al_1",
                    "portal": "wellfound",
                    "title": "Python AI Engineer",
                    "company": "RemoteLabs",
                    "apply_url": "https://wellfound.com/jobs/777",
                    "snippet": "Worldwide remote Python LLM RAG",
                }
            ]
        ),
        encoding="utf-8",
    )
    rc = career_cli.main(
        [
            "morning",
            "--offline-sample",
            "--no-pdf",
            "--alerts-file",
            str(alerts_json),
            "--db-path",
            str(tmp_path / "jobs.sqlite"),
            "--profile",
            str(PROFILE_PATH),
            "--boards",
            str(BOARDS_PATH),
            "--digests-dir",
            str(tmp_path / "digests"),
            "--resumes-dir",
            str(tmp_path / "resumes"),
            "--env-file",
            str(tmp_path / ".env"),
        ]
    )
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["gmail_sync"]["alerts_processed"] == 1
    assert out["gmail_sync"]["alerts_passed_filter"] == 1


def test_collect_unified_status_detects_existing_artifacts(tmp_path: Path) -> None:
    resumes_dir = tmp_path / "resumes"
    resumes_dir.mkdir()
    (resumes_dir / "Anish_Universal_Resume.pdf").write_bytes(b"%PDF-1.4")

    digests_dir = tmp_path / "digests"
    digests_dir.mkdir()
    (digests_dir / "2026-12-12_digest.json").write_text("{}", encoding="utf-8")

    li_drafts = tmp_path / "li_drafts"
    li_drafts.mkdir()
    (li_drafts / "p1_draft.json").write_text("{}", encoding="utf-8")

    status = career_cli.collect_unified_status(
        db_path=tmp_path / "jobs.sqlite",
        linkedin_db_path=tmp_path / "li.sqlite",
        resumes_dir=resumes_dir,
        digests_dir=digests_dir,
        linkedin_drafts_dir=li_drafts,
        env_file=tmp_path / ".env",
    )
    assert status["stage_1_resume_engine"]["universal_pdf_exists"] is True
    assert status["stage_2_job_radar"]["latest_digest"] is not None
    assert status["stage_3_linkedin_publisher"]["draft_files_count"] == 1
