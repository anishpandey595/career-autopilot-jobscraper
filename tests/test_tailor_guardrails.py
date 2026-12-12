"""Tests for tailor.py Zero-Bhasad rules, locked facts, and LLM anti-hallucination guardrails."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import requests

from modules.resume_engine.matcher import match_jd
from modules.resume_engine.schema import CareerProfile, load_career_profile
from modules.resume_engine.tailor import (
    build_tailored_resume,
    build_universal_resume,
    validate_llm_text,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
PROFILE_PATH = REPO_ROOT / "data" / "career_profile.json"
SAMPLE_JDS_DIR = REPO_ROOT / "data" / "sample_jds"


@pytest.fixture(scope="module")
def profile() -> CareerProfile:
    return load_career_profile(PROFILE_PATH)


def test_universal_mode_is_deterministic_and_excludes_non_universal(
    profile: CareerProfile,
) -> None:
    res = build_universal_resume(profile)
    assert res.mode == "universal"
    assert res.llm_used is False
    assert res.llm_provider is None
    assert len(res.projects) == 3
    proj_ids = {p.id for p in res.projects}
    assert proj_ids == {"proj-expenseflow", "proj-askjimmy", "proj-abstention-rag"}
    assert "proj-unmute" not in proj_ids
    assert [e.id for e in res.experience] == ["exp-dubuddy"]


def test_tailor_mode_enforces_max_3_projects(profile: CareerProfile) -> None:
    jd = (SAMPLE_JDS_DIR / "ai_automation.txt").read_text(encoding="utf-8")
    mr = match_jd(jd, profile)
    res = build_tailored_resume(profile, mr, jd_text=jd, use_llm=False)
    assert len(res.projects) <= 3
    assert len(res.projects) == 3


def test_tailor_mode_zero_bhasad_drops_unrelated_skills_video_lane(
    profile: CareerProfile,
) -> None:
    jd = (SAMPLE_JDS_DIR / "ai_video_automation.txt").read_text(encoding="utf-8")
    mr = match_jd(jd, profile)
    res = build_tailored_resume(profile, mr, jd_text=jd, use_llm=False)
    group_ids = {g.id for g in res.skill_groups}
    assert "skills-video-tech" in group_ids
    assert "skills-mobile" not in group_ids
    assert "skills-ai-llm" not in group_ids


def test_tailor_mode_zero_bhasad_drops_video_skills_for_data_lane(
    profile: CareerProfile,
) -> None:
    jd = (SAMPLE_JDS_DIR / "data_llm_analyst.txt").read_text(encoding="utf-8")
    mr = match_jd(jd, profile)
    res = build_tailored_resume(profile, mr, jd_text=jd, use_llm=False)
    group_ids = {g.id for g in res.skill_groups}
    assert "skills-ai-llm" in group_ids
    assert "skills-video-tech" not in group_ids
    assert "skills-mobile" not in group_ids


def test_use_llm_missing_keys_falls_back_to_deterministic(
    profile: CareerProfile, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setattr("modules.resume_engine.tailor.load_dotenv", lambda **_: False)
    jd = (SAMPLE_JDS_DIR / "ai_automation.txt").read_text(encoding="utf-8")
    mr = match_jd(jd, profile)
    res = build_tailored_resume(profile, mr, jd_text=jd, use_llm=True)
    assert res.llm_used is False
    assert res.llm_provider is None
    assert res.fallback_reason == "missing_api_keys"
    assert res.locked_facts == profile.locked_facts


@pytest.mark.parametrize(
    "hallucinated_tech",
    [
        "Kubernetes",
        "PyTorch",
        "TensorFlow",
        "Docker",
        "AWS",
        "Terraform",
        "Snowflake",
        "Apache Spark",
        "Rust",
        "Golang",
        "GraphQL",
        "PostgreSQL",
        "MongoDB",
        "LangChain",
        "OpenAI",
    ],
)
def test_validator_rejects_hallucinated_skills(
    profile: CareerProfile, hallucinated_tech: str
) -> None:
    text = f"Built scalable Python automation pipelines using {hallucinated_tech} and REST APIs."
    ok, reason = validate_llm_text(text, profile)
    assert ok is False
    assert reason is not None
    assert reason.startswith("hallucinated_skill:")


@pytest.mark.parametrize(
    "tampered_cgpa",
    [
        "CS undergrad with 8.95 CGPA at University of Delhi.",
        "Graduating 2027, CGPA: 9.10.",
        "Maintained CGPA=7.50 in B.Sc. Computer Science.",
        "Achieved 8.0 CGPA across semesters.",
    ],
)
def test_validator_rejects_cgpa_tampering(
    profile: CareerProfile, tampered_cgpa: str
) -> None:
    ok, reason = validate_llm_text(tampered_cgpa, profile)
    assert ok is False
    assert reason is not None
    assert reason.startswith("tampered_cgpa:")


def test_validator_accepts_verified_cgpa(profile: CareerProfile) -> None:
    ok, reason = validate_llm_text(
        "B.Sc. (Hons) Computer Science undergraduate (CGPA 7.04) building Python and RAG systems.",
        profile,
    )
    assert ok is True
    assert reason is None


def test_validator_rejects_fabricated_years_experience(profile: CareerProfile) -> None:
    ok, reason = validate_llm_text(
        "Senior engineer with 5+ years of Python automation experience.", profile
    )
    assert ok is False
    assert reason == "fabricated_years_experience"


@pytest.mark.parametrize(
    "xss_payload",
    [
        "Built AI tools <script>alert(1)</script>",
        "Python developer <img src=x onerror=alert(1)>",
        "RAG pipeline <svg onload=alert(1)>",
        "Automation <iframe src='https://evil.test'></iframe>",
    ],
)
def test_validator_rejects_xss_payloads(
    profile: CareerProfile, xss_payload: str
) -> None:
    ok, reason = validate_llm_text(xss_payload, profile)
    assert ok is False
    assert reason == "unsafe_html_markup"


def test_mocked_gemini_success_preserves_locked_facts(
    profile: CareerProfile, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "dummy-gemini-test-key")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)

    jd = (SAMPLE_JDS_DIR / "ai_automation.txt").read_text(encoding="utf-8")
    mr = match_jd(jd, profile)
    selected = [profile.project_by_id(pid) for pid in mr.selected_project_ids[:3]]

    llm_json = {
        "summary": "Computer Science undergraduate (CGPA 7.04) building Python automation and RAG workflows.",
        "project_bullets": {
            p.id: [f"Aligned: {b}" for b in p.bullets]
            for p in selected
            if p is not None
        },
    }

    mock_resp = MagicMock()
    mock_resp.raise_for_status.return_value = None
    mock_resp.json.return_value = {
        "candidates": [{"content": {"parts": [{"text": json.dumps(llm_json)}]}}]
    }
    monkeypatch.setattr("modules.resume_engine.tailor.requests.post", lambda *a, **kw: mock_resp)

    res = build_tailored_resume(profile, mr, jd_text=jd, use_llm=True)
    assert res.llm_used is True
    assert res.llm_provider == "gemini"
    assert res.locked_facts == profile.locked_facts
    assert res.projects[0].bullets[0].startswith("Aligned: ")


@pytest.mark.parametrize(
    "error_exc",
    [
        requests.HTTPError("429 Too Many Requests"),
        requests.HTTPError("500 Internal Server Error"),
        requests.Timeout("Read timed out"),
        requests.ConnectionError("Network unreachable"),
    ],
)
def test_gemini_failure_falls_back_to_groq(
    profile: CareerProfile,
    monkeypatch: pytest.MonkeyPatch,
    error_exc: Exception,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "dummy-gemini")
    monkeypatch.setenv("GROQ_API_KEY", "dummy-groq")

    jd = (SAMPLE_JDS_DIR / "ai_automation.txt").read_text(encoding="utf-8")
    mr = match_jd(jd, profile)
    selected = [profile.project_by_id(pid) for pid in mr.selected_project_ids[:3]]

    llm_json = {
        "summary": "Computer Science undergraduate (CGPA 7.04) building Python LLM automation.",
        "project_bullets": {
            p.id: list(p.bullets) for p in selected if p is not None
        },
    }

    def fake_post(url: str, *args, **kwargs):
        if "generativelanguage.googleapis.com" in url:
            raise error_exc
        resp = MagicMock()
        resp.raise_for_status.return_value = None
        resp.json.return_value = {
            "choices": [{"message": {"content": json.dumps(llm_json)}}]
        }
        return resp

    monkeypatch.setattr("modules.resume_engine.tailor.requests.post", fake_post)
    res = build_tailored_resume(profile, mr, jd_text=jd, use_llm=True)
    assert res.llm_used is True
    assert res.llm_provider == "groq"


def test_both_gemini_and_groq_fail_falls_back_offline(
    profile: CareerProfile, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "dummy-gemini")
    monkeypatch.setenv("GROQ_API_KEY", "dummy-groq")

    def always_fail(*args, **kwargs):
        raise requests.Timeout("timeout")

    monkeypatch.setattr("modules.resume_engine.tailor.requests.post", always_fail)
    jd = (SAMPLE_JDS_DIR / "ai_automation.txt").read_text(encoding="utf-8")
    mr = match_jd(jd, profile)
    res = build_tailored_resume(profile, mr, jd_text=jd, use_llm=True)
    assert res.llm_used is False
    assert res.llm_provider is None
    assert res.fallback_reason is not None
    assert "Timeout" in res.fallback_reason


def test_hallucinating_llm_response_rejected_and_falls_back(
    profile: CareerProfile, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "dummy-gemini")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)

    jd = (SAMPLE_JDS_DIR / "ai_automation.txt").read_text(encoding="utf-8")
    mr = match_jd(jd, profile)
    selected = [profile.project_by_id(pid) for pid in mr.selected_project_ids[:3]]

    bad_llm_json = {
        "summary": "Expert in Kubernetes, PyTorch, and AWS with 5+ years experience.",
        "project_bullets": {
            p.id: list(p.bullets) for p in selected if p is not None
        },
    }

    mock_resp = MagicMock()
    mock_resp.raise_for_status.return_value = None
    mock_resp.json.return_value = {
        "candidates": [{"content": {"parts": [{"text": json.dumps(bad_llm_json)}]}}]
    }
    monkeypatch.setattr("modules.resume_engine.tailor.requests.post", lambda *a, **kw: mock_resp)

    res = build_tailored_resume(profile, mr, jd_text=jd, use_llm=True)
    assert res.llm_used is False
    assert res.fallback_reason is not None
    assert "hallucinated_skill" in res.fallback_reason
    assert "Kubernetes" not in res.summary
    assert res.locked_facts == profile.locked_facts


def test_malformed_json_from_llm_rejected_cleanly(
    profile: CareerProfile, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "dummy-gemini")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)

    mock_resp = MagicMock()
    mock_resp.raise_for_status.return_value = None
    mock_resp.json.return_value = {
        "candidates": [{"content": {"parts": [{"text": "{not valid json"}]}}]
    }
    monkeypatch.setattr("modules.resume_engine.tailor.requests.post", lambda *a, **kw: mock_resp)

    jd = (SAMPLE_JDS_DIR / "ai_automation.txt").read_text(encoding="utf-8")
    mr = match_jd(jd, profile)
    res = build_tailored_resume(profile, mr, jd_text=jd, use_llm=True)
    assert res.llm_used is False
    assert res.fallback_reason is not None
