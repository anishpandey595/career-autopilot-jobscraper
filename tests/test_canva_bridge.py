"""Tests for Stage 4 privacy-safe Canva Bridge & Gemini Canva Connector payload."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pypdf import PdfReader

from modules.job_radar.models import JobPosting
from modules.job_radar.store import JobStore
from modules.resume_engine.canva_bridge import generate_canva_bundle
from modules.resume_engine.renderer import RenderResult
from modules.resume_engine.schema import load_career_profile

REPO_ROOT = Path(__file__).resolve().parent.parent
PROFILE_PATH = (
    REPO_ROOT / "data" / "career_profile.json"
    if (REPO_ROOT / "data" / "career_profile.json").is_file()
    else REPO_ROOT / "data" / "career_profile.example.json"
)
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


def test_canva_bundle_universal_real_pdf_and_privacy_guard(tmp_path: Path) -> None:
    res = generate_canva_bundle(
        universal=True,
        profile_path=PROFILE_PATH,
        out_root=tmp_path / "canva_ready",
    )
    assert res.page_count == 1
    assert res.pdf_path.is_file()
    assert res.html_path.is_file()
    assert res.payload_json_path.is_file()
    assert res.gemini_prompt_path.is_file()
    assert len(PdfReader(str(res.pdf_path)).pages) == 1

    payload_text = res.payload_json_path.read_text(encoding="utf-8")
    prompt_text = res.gemini_prompt_path.read_text(encoding="utf-8")

    # Privacy guard: personal phone & email MUST NOT be exposed in Canva payload/prompt
    profile = load_career_profile(PROFILE_PATH)
    for sensitive in (profile.locked_facts.email, profile.locked_facts.phone, "C:\\Users\\"):
        assert sensitive not in payload_text
        assert sensitive not in prompt_text

    payload = json.loads(payload_text)
    assert payload["privacy_mode"] == "no_private_contact"
    assert payload["full_name"] == profile.locked_facts.full_name
    assert len(payload["projects"]) <= 3
    assert "[EMAIL_PLACEHOLDER]" in prompt_text
    assert "[PHONE_PLACEHOLDER]" in prompt_text


@pytest.mark.parametrize(
    "jd_filename,expected_lane",
    [
        ("ai_automation.txt", "ai-dev"),
        ("data_llm_analyst.txt", "data-ops"),
        ("ai_video_automation.txt", "video-tech"),
    ],
)
def test_canva_bundle_jd_tailored_zero_bhasad(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    jd_filename: str,
    expected_lane: str,
) -> None:
    monkeypatch.setattr(
        "modules.resume_engine.canva_bridge.render_verified_pdf",
        _fake_render_verified_pdf,
    )
    res = generate_canva_bundle(
        jd_path=SAMPLE_JDS_DIR / jd_filename,
        profile_path=PROFILE_PATH,
        out_root=tmp_path / "canva_ready",
    )
    assert res.target_lane == expected_lane
    payload = json.loads(res.payload_json_path.read_text(encoding="utf-8"))
    assert payload["target_lane"] == expected_lane
    assert len(payload["projects"]) <= 3
    assert all("unmute" not in p["name"].lower() for p in payload["projects"])


def test_canva_bundle_from_sqlite_job_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "modules.resume_engine.canva_bridge.render_verified_pdf",
        _fake_render_verified_pdf,
    )
    db = tmp_path / "hist.sqlite"
    store = JobStore(db)
    store.upsert_job(
        JobPosting(
            job_id="job_video_99",
            title="AI Video Automation Engineer",
            company="ClipStudio",
            source="remotive",
            apply_url="https://example.com/v99",
            description="faster-whisper, FFmpeg, Remotion, HyperFrames, DaVinci Resolve, CapCut.",
        )
    )

    res = generate_canva_bundle(
        job_id="job_video_99",
        profile_path=PROFILE_PATH,
        db_path=db,
        out_root=tmp_path / "canva_ready",
    )
    assert res.target_lane == "video-tech"
    assert res.slug == "job_video_99"
    assert res.payload_json_path.is_file()


@pytest.mark.parametrize(
    "kwargs",
    [
        {"universal": False},
        {"universal": True, "jd_path": "x.txt"},
        {"jd_path": "nonexistent_jd_12345.txt"},
        {"job_id": "nonexistent_job_12345"},
    ],
)
def test_canva_bundle_invalid_inputs_raise(tmp_path: Path, kwargs: dict) -> None:
    with pytest.raises((ValueError, FileNotFoundError)):
        generate_canva_bundle(
            profile_path=PROFILE_PATH,
            db_path=tmp_path / "empty.sqlite",
            out_root=tmp_path / "out",
            **kwargs,
        )


@pytest.mark.parametrize(
    "raw_slug,expected",
    [
        ("Universal Resume", "universal_resume"),
        ("ai-automation.txt", "ai_automation_txt"),
        ("Job #123 @ Acme!", "job_123_acme"),
        ("---", "resume"),
    ],
)
def test_canva_slugify_variants(raw_slug: str, expected: str) -> None:
    from modules.resume_engine.canva_bridge import _slugify

    assert _slugify(raw_slug) == expected


@pytest.mark.parametrize(
    "required_key",
    [
        "privacy_mode",
        "full_name",
        "location",
        "headline",
        "mode",
        "target_lane",
        "public_links",
        "summary",
        "skill_groups",
        "projects",
        "experience",
        "education",
    ],
)
def test_canva_payload_contains_all_required_keys(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, required_key: str
) -> None:
    monkeypatch.setattr(
        "modules.resume_engine.canva_bridge.render_verified_pdf",
        _fake_render_verified_pdf,
    )
    res = generate_canva_bundle(
        universal=True,
        profile_path=PROFILE_PATH,
        out_root=tmp_path / "canva",
    )
    payload = json.loads(res.payload_json_path.read_text(encoding="utf-8"))
    assert required_key in payload


@pytest.mark.parametrize(
    "forbidden_secret_pattern",
    [
        "AIza",
        "gsk_",
        "Bearer ",
        "C:\\Users\\",
    ],
)
def test_canva_prompt_and_payload_never_expose_private_contact_or_secrets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, forbidden_secret_pattern: str
) -> None:
    monkeypatch.setattr(
        "modules.resume_engine.canva_bridge.render_verified_pdf",
        _fake_render_verified_pdf,
    )
    profile = load_career_profile(PROFILE_PATH)
    res = generate_canva_bundle(
        jd_path=SAMPLE_JDS_DIR / "ai_automation.txt",
        profile_path=PROFILE_PATH,
        out_root=tmp_path / "canva",
    )
    payload_text = res.payload_json_path.read_text(encoding="utf-8")
    prompt_text = res.gemini_prompt_path.read_text(encoding="utf-8")
    for tok in (forbidden_secret_pattern, profile.locked_facts.email, profile.locked_facts.phone):
        assert tok not in payload_text
        assert tok not in prompt_text


def test_canva_bundle_slug_override(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "modules.resume_engine.canva_bridge.render_verified_pdf",
        _fake_render_verified_pdf,
    )
    res = generate_canva_bundle(
        universal=True,
        profile_path=PROFILE_PATH,
        out_root=tmp_path / "canva",
        slug_override="Custom_Export_V1",
    )
    assert res.slug == "custom_export_v1"
    assert (tmp_path / "canva" / "custom_export_v1" / "custom_export_v1.pdf").is_file()
