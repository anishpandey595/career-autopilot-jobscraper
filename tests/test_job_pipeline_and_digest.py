"""End-to-end tests for Stage 2 Job Radar pipeline, digest rendering (XSS-safe), and CLI."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from modules.job_radar import cli
from modules.job_radar.digest import render_digest_html, render_digest_markdown
from modules.job_radar.models import DailyDigest, JobPosting, JobStatus
from modules.job_radar.pipeline import run_radar_pipeline
from modules.job_radar.store import JobStore, canonicalize_url, make_job_id
from modules.resume_engine.renderer import RenderResult
from modules.resume_engine.schema import RoutingDecision

REPO_ROOT = Path(__file__).resolve().parent.parent
PROFILE_PATH = REPO_ROOT / "data" / "career_profile.json"
BOARDS_PATH = REPO_ROOT / "data" / "company_boards.json"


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


def _mock_job(idx: int, title: str, desc: str, loc: str = "Worldwide Remote") -> JobPosting:
    url = f"https://example.com/jobs/{idx}?utm_source=feed"
    return JobPosting(
        job_id=make_job_id(f"Company{idx}", title, url),
        title=title,
        company=f"Company{idx}",
        source="remotive",
        apply_url=url,
        canonical_url=canonicalize_url(url),
        location=loc,
        remote_scope=loc,
        description=desc,
        salary_raw="$50k-$70k",
    )


def test_offline_sample_pipeline_generates_digest_and_respects_max_tailor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("modules.job_radar.pipeline.render_verified_pdf", _fake_render_verified_pdf)
    digest, written = run_radar_pipeline(
        top_n=10,
        max_tailor=2,
        offline_sample=True,
        profile_path=PROFILE_PATH,
        boards_path=BOARDS_PATH,
        db_path=tmp_path / "hist.sqlite",
        digests_dir=tmp_path / "digests",
        resumes_dir=tmp_path / "resumes",
        date_str="2026-12-12",
    )
    assert digest.total_fetched == 4
    assert digest.total_after_filter == 3  # US Only Senior job killed
    assert len(digest.jobs) == 3
    assert digest.tailored_count == 2  # capped at max_tailor=2
    assert written["md"].is_file()
    assert written["html"].is_file()
    assert written["json"].is_file()


def test_pipeline_excludes_applied_and_skipped_from_next_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("modules.job_radar.pipeline.render_verified_pdf", _fake_render_verified_pdf)
    db = tmp_path / "hist.sqlite"
    d1, _ = run_radar_pipeline(
        top_n=10,
        max_tailor=2,
        offline_sample=True,
        no_pdf=True,
        profile_path=PROFILE_PATH,
        boards_path=BOARDS_PATH,
        db_path=db,
        digests_dir=tmp_path / "digests",
        resumes_dir=tmp_path / "resumes",
    )
    first_id = d1.jobs[0].job.job_id
    second_id = d1.jobs[1].job.job_id
    store = JobStore(db)
    store.mark_status(first_id, JobStatus.APPLIED)
    store.mark_status(second_id, JobStatus.SKIPPED)

    d2, _ = run_radar_pipeline(
        top_n=10,
        max_tailor=2,
        offline_sample=True,
        no_pdf=True,
        profile_path=PROFILE_PATH,
        boards_path=BOARDS_PATH,
        db_path=db,
        digests_dir=tmp_path / "digests",
        resumes_dir=tmp_path / "resumes",
    )
    remaining_ids = {rj.job.job_id for rj in d2.jobs}
    assert first_id not in remaining_ids
    assert second_id not in remaining_ids
    assert len(d2.jobs) == 1


def test_pipeline_routes_universal_vs_specific_correctly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("modules.job_radar.pipeline.render_verified_pdf", _fake_render_verified_pdf)
    jobs = [
        _mock_job(
            1,
            "AI & Python Automation Engineer",
            "Python, LLM, Gemini, Groq, RAG, Pydantic, pytest, Git, REST API, automation, chatbot, prompt.",
        ),
        _mock_job(
            2,
            "Junior Software Developer",
            "Remote software role using Python and Git.",
        ),
    ]
    monkeypatch.setattr(
        "modules.job_radar.pipeline.fetch_from_sources",
        lambda **kw: (jobs, {"remotive": 2}, {}),
    )

    digest, _ = run_radar_pipeline(
        top_n=5,
        max_tailor=5,
        profile_path=PROFILE_PATH,
        boards_path=BOARDS_PATH,
        db_path=tmp_path / "hist.sqlite",
        digests_dir=tmp_path / "digests",
        resumes_dir=tmp_path / "resumes",
    )
    assert len(digest.jobs) == 2
    assert digest.jobs[0].resume_decision == RoutingDecision.GENERATE_SPECIFIC
    assert "Anish_Resume__" in (digest.jobs[0].resume_pdf_path or "")
    assert digest.jobs[1].resume_decision == RoutingDecision.USE_UNIVERSAL
    assert "Anish_Universal_Resume.pdf" in (digest.jobs[1].resume_pdf_path or "")


def test_pipeline_deduplicates_across_sources_in_single_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    j1 = _mock_job(1, "Python AI Engineer", "Python LLM RAG Git API")
    j2 = JobPosting(
        job_id="job_dup2",
        title="Python AI Engineer!",
        company="Company1, Inc.",
        source="remoteok",
        apply_url="https://example.com/jobs/1?ref=remoteok",
        canonical_url=canonicalize_url("https://example.com/jobs/1?ref=remoteok"),
        location="Worldwide",
        remote_scope="Worldwide",
        description="Python LLM RAG Git API",
    )
    monkeypatch.setattr(
        "modules.job_radar.pipeline.fetch_from_sources",
        lambda **kw: ([j1, j2], {"remotive": 1, "remoteok": 1}, {}),
    )
    digest, _ = run_radar_pipeline(
        no_pdf=True,
        profile_path=PROFILE_PATH,
        boards_path=BOARDS_PATH,
        db_path=tmp_path / "hist.sqlite",
        digests_dir=tmp_path / "digests",
        resumes_dir=tmp_path / "resumes",
    )
    assert digest.total_fetched == 2
    assert digest.total_after_dedup == 1


def test_digest_html_escapes_xss_in_title_and_company(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    xss_job = _mock_job(
        99,
        "Python Dev <script>alert(1)</script>",
        "Python LLM RAG Git API",
    )
    xss_job.company = '<img src=x onerror="alert(2)">'
    monkeypatch.setattr(
        "modules.job_radar.pipeline.fetch_from_sources",
        lambda **kw: ([xss_job], {"remotive": 1}, {}),
    )
    digest, written = run_radar_pipeline(
        no_pdf=True,
        profile_path=PROFILE_PATH,
        boards_path=BOARDS_PATH,
        db_path=tmp_path / "hist.sqlite",
        digests_dir=tmp_path / "digests",
        resumes_dir=tmp_path / "resumes",
    )
    html_text = written["html"].read_text(encoding="utf-8")
    assert "<script>alert(1)</script>" not in html_text
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_text
    assert "<img src=x" not in html_text


def test_empty_digest_renders_cleanly() -> None:
    empty = DailyDigest(
        date_str="2026-12-12",
        generated_at="2026-12-12T00:00:00Z",
        total_fetched=0,
        total_after_dedup=0,
        total_after_filter=0,
        tailored_count=0,
    )
    md = render_digest_markdown(empty)
    html_out = render_digest_html(empty)
    assert "No matching jobs passed filters today" in md
    assert "No matching jobs passed filters today" in html_out


def test_cli_offline_sample_no_pdf_and_stats_and_mark_flags(tmp_path: Path) -> None:
    db = tmp_path / "cli_hist.sqlite"
    digests = tmp_path / "digests"
    resumes = tmp_path / "resumes"

    rc = cli.main(
        [
            "--offline-sample",
            "--no-pdf",
            "--top",
            "5",
            "--db-path",
            str(db),
            "--profile",
            str(PROFILE_PATH),
            "--boards",
            str(BOARDS_PATH),
            "--out-dir",
            str(digests),
            "--resumes-dir",
            str(resumes),
        ]
    )
    assert rc == 0

    json_files = list(digests.glob("*_digest.json"))
    assert len(json_files) == 1
    payload = json.loads(json_files[0].read_text(encoding="utf-8"))
    assert len(payload["jobs"]) == 3
    first_id = payload["jobs"][0]["job"]["job_id"]
    second_id = payload["jobs"][1]["job"]["job_id"]

    assert cli.main(["--mark-applied", first_id, "--db-path", str(db)]) == 0
    assert cli.main(["--mark-skipped", second_id, "--db-path", str(db)]) == 0
    assert cli.main(["--stats", "--db-path", str(db)]) == 0

    stats = JobStore(db).get_stats()
    assert stats["by_status"]["APPLIED"] == 1
    assert stats["by_status"]["SKIPPED"] == 1


@pytest.mark.parametrize(
    "bad_argv",
    [
        ["--top", "0"],
        ["--max-tailor", "-1"],
        ["--sources", "unknown_source"],
        ["--mark-applied", "job_nonexistent_999"],
        ["--mark-skipped", "job_nonexistent_999"],
        ["--profile", "nonexistent_profile.json"],
    ],
)
def test_cli_bad_args_exit_nonzero(tmp_path: Path, bad_argv: list[str]) -> None:
    rc = cli.main(bad_argv + ["--db-path", str(tmp_path / "bad.sqlite")])
    assert rc != 0


@pytest.mark.parametrize(
    "required_field",
    [
        "Job ID",
        "Scores",
        "Lane",
        "Remote Scope",
        "Salary/Stipend",
        "Apply URL",
        "Resume Decision",
        "Resume PDF",
        "Resume HTML",
        "Matched Keywords",
        "Missing Keywords",
    ],
)
def test_digest_markdown_contains_all_required_fields(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, required_field: str
) -> None:
    monkeypatch.setattr("modules.job_radar.pipeline.render_verified_pdf", _fake_render_verified_pdf)
    _, written = run_radar_pipeline(
        top_n=3,
        max_tailor=1,
        offline_sample=True,
        profile_path=PROFILE_PATH,
        boards_path=BOARDS_PATH,
        db_path=tmp_path / "hist.sqlite",
        digests_dir=tmp_path / "digests",
        resumes_dir=tmp_path / "resumes",
    )
    md_text = written["md"].read_text(encoding="utf-8")
    assert required_field in md_text


def test_max_tailor_zero_forces_universal_resume_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("modules.job_radar.pipeline.render_verified_pdf", _fake_render_verified_pdf)
    digest, _ = run_radar_pipeline(
        top_n=5,
        max_tailor=0,
        offline_sample=True,
        profile_path=PROFILE_PATH,
        boards_path=BOARDS_PATH,
        db_path=tmp_path / "hist.sqlite",
        digests_dir=tmp_path / "digests",
        resumes_dir=tmp_path / "resumes",
    )
    assert digest.tailored_count == 0
    for rj in digest.jobs:
        assert rj.resume_decision == RoutingDecision.USE_UNIVERSAL
        assert "Anish_Universal_Resume.pdf" in (rj.resume_pdf_path or "")


def test_pipeline_records_source_errors_without_crashing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "modules.job_radar.pipeline.fetch_from_sources",
        lambda **kw: ([], {"remotive": 0}, {"remotive": "429 Too Many Requests"}),
    )
    digest, written = run_radar_pipeline(
        no_pdf=True,
        profile_path=PROFILE_PATH,
        boards_path=BOARDS_PATH,
        db_path=tmp_path / "hist.sqlite",
        digests_dir=tmp_path / "digests",
        resumes_dir=tmp_path / "resumes",
    )
    assert digest.source_errors["remotive"] == "429 Too Many Requests"
    assert written["json"].is_file()
