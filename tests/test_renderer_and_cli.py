"""End-to-end tests for ATS HTML renderer, headless Edge PDF export, pypdf compaction, and CLI."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from modules.resume_engine import cli
from modules.resume_engine.matcher import match_jd
from modules.resume_engine.renderer import (
    render_html,
    render_verified_pdf,
    verify_pdf_one_page,
)
from modules.resume_engine.schema import (
    CareerProfile,
    ProjectItem,
    TailoredResume,
    load_career_profile,
)
from modules.resume_engine.tailor import build_tailored_resume, build_universal_resume

REPO_ROOT = Path(__file__).resolve().parent.parent
PROFILE_PATH = REPO_ROOT / "data" / "career_profile.json"
SAMPLE_JDS_DIR = REPO_ROOT / "data" / "sample_jds"


@pytest.fixture(scope="module")
def profile() -> CareerProfile:
    return load_career_profile(PROFILE_PATH)


def test_render_html_is_single_column_ats_safe(profile: CareerProfile) -> None:
    resume = build_universal_resume(profile)
    html = render_html(resume)
    assert "<table" not in html.lower()
    assert "display: grid" not in html.lower()
    assert "<header>" in html
    assert "Anish Kumar Pandey" in html
    assert "7.04" in html


def test_render_html_autoescapes_xss_payloads(profile: CareerProfile) -> None:
    resume = build_universal_resume(profile)
    malicious = TailoredResume.model_validate(resume.model_dump())
    malicious.summary = "Python dev <script>alert('xss')</script> & <img src=x onerror=alert(1)>"
    html = render_html(malicious)
    assert "<script>" not in html
    assert "&lt;script&gt;" in html
    assert "<img src=x" not in html


def test_edge_pdf_render_universal_one_page_and_ats_order(
    profile: CareerProfile, tmp_path: Path
) -> None:
    resume = build_universal_resume(profile)
    res = render_verified_pdf(
        resume,
        tmp_path / "universal.html",
        tmp_path / "universal.pdf",
    )
    assert res.page_count == 1
    assert res.pdf_path.is_file()
    assert res.pdf_path.stat().st_size > 1000

    text = res.extracted_text
    text_lower = text.lower()
    assert "anish kumar pandey" in text_lower
    assert "7.04" in text
    assert "Unmute" not in text
    # Verify linear ATS reading order: Name -> Summary -> Skills -> Projects -> Experience -> Education
    assert text_lower.index("anish kumar pandey") < text_lower.index("summary")
    assert text_lower.index("summary") < text_lower.index("technical skills")
    assert text_lower.index("technical skills") < text_lower.index("projects")
    assert text_lower.index("projects") < text_lower.index("education")


@pytest.mark.parametrize(
    "jd_filename",
    [
        "ai_automation.txt",
        "data_llm_analyst.txt",
        "ai_video_automation.txt",
    ],
)
def test_edge_pdf_render_sample_jds_one_page(
    profile: CareerProfile, tmp_path: Path, jd_filename: str
) -> None:
    jd_text = (SAMPLE_JDS_DIR / jd_filename).read_text(encoding="utf-8")
    mr = match_jd(jd_text, profile)
    resume = build_tailored_resume(profile, mr, jd_text=jd_text, use_llm=False)
    stem = jd_filename.replace(".txt", "")
    res = render_verified_pdf(
        resume,
        tmp_path / f"{stem}.html",
        tmp_path / f"{stem}.pdf",
    )
    assert res.page_count == 1
    pages, _ = verify_pdf_one_page(res.pdf_path)
    assert pages == 1
    assert "anish kumar pandey" in res.extracted_text.lower()


def test_synthetic_two_page_overflow_auto_compacts_to_one_page(
    profile: CareerProfile, tmp_path: Path
) -> None:
    base = build_universal_resume(profile)
    overflow = TailoredResume.model_validate(base.model_dump())
    # Inject bloated bullets to force >1 page even at compact_level=3 (triggers bullet trimming)
    overflow.projects = [
        ProjectItem(
            id=f"proj-overflow-{i}",
            name=f"Overflow Project {i}",
            url="https://github.com/anishpandey595",
            date_range="2025",
            role_or_subtitle="Python Automation",
            lanes=["ai-dev"],
            bullets=[
                f"Detailed engineering bullet {i}.{j} describing deterministic parsing, "
                "API orchestration, offline-first validation, and reproducible testing across "
                "multiple distributed environments with strict latency budgets."
                for j in range(1, 9)
            ],
        )
        for i in range(1, 5)
    ]

    res = render_verified_pdf(
        overflow,
        tmp_path / "overflow.html",
        tmp_path / "overflow.pdf",
    )
    assert res.page_count == 1
    assert res.compact_level >= 1
    assert res.trimmed_bullets >= 1


def test_cli_universal_end_to_end(tmp_path: Path) -> None:
    rc = cli.main(
        [
            "--mode",
            "universal",
            "--profile",
            str(PROFILE_PATH),
            "--out-dir",
            str(tmp_path),
            "--name",
            "Test_Universal",
        ]
    )
    assert rc == 0
    assert (tmp_path / "Test_Universal.pdf").is_file()
    assert (tmp_path / "Test_Universal.html").is_file()
    report = json.loads((tmp_path / "Test_Universal_report.json").read_text(encoding="utf-8"))
    assert report["page_count"] == 1
    assert report["mode"] == "universal"


@pytest.mark.parametrize(
    "jd_filename,expected_lane",
    [
        ("ai_automation.txt", "ai-dev"),
        ("data_llm_analyst.txt", "data-ops"),
        ("ai_video_automation.txt", "video-tech"),
    ],
)
def test_cli_tailor_sample_jds_end_to_end(
    tmp_path: Path, jd_filename: str, expected_lane: str
) -> None:
    jd_path = SAMPLE_JDS_DIR / jd_filename
    rc = cli.main(
        [
            "--mode",
            "tailor",
            "--jd",
            str(jd_path),
            "--profile",
            str(PROFILE_PATH),
            "--out-dir",
            str(tmp_path),
        ]
    )
    assert rc == 0
    stem = jd_path.stem
    assert (tmp_path / f"Anish_Tailored_{stem}.pdf").is_file()
    assert (tmp_path / f"Anish_Tailored_{stem}.html").is_file()
    report = json.loads(
        (tmp_path / f"Anish_Tailored_{stem}_report.json").read_text(encoding="utf-8")
    )
    assert report["page_count"] == 1
    assert report["skipped"] is False
    assert report["match_result"]["target_lane"] == expected_lane
    assert len(report["selected_project_ids"]) <= 3


def test_cli_red_flag_jd_skips_pdf_generation(tmp_path: Path) -> None:
    bad_jd = tmp_path / "bad_jd.txt"
    bad_jd.write_text("Python AI Engineer - US Citizen & US Only, 5+ years.", encoding="utf-8")
    rc = cli.main(
        [
            "--mode",
            "tailor",
            "--jd",
            str(bad_jd),
            "--profile",
            str(PROFILE_PATH),
            "--out-dir",
            str(tmp_path),
        ]
    )
    assert rc == 0
    assert not (tmp_path / "Anish_Tailored_bad_jd.pdf").exists()
    report = json.loads(
        (tmp_path / "Anish_Tailored_bad_jd_report.json").read_text(encoding="utf-8")
    )
    assert report["skipped"] is True
    assert report["decision"] == "SKIP_RED_FLAG"


@pytest.mark.parametrize(
    "bad_argv",
    [
        ["--mode", "tailor"],  # missing --jd
        ["--mode", "tailor", "--jd", "nonexistent_jd_xyz.txt"],
        ["--mode", "universal", "--profile", "nonexistent_profile_xyz.json"],
    ],
)
def test_cli_bad_arguments_exit_nonzero(bad_argv: list[str]) -> None:
    rc = cli.main(bad_argv)
    assert rc != 0


def test_cli_invalid_mode_exits_nonzero() -> None:
    with pytest.raises(SystemExit) as exc_info:
        cli.main(["--mode", "invalid_mode"])
    assert exc_info.value.code != 0
