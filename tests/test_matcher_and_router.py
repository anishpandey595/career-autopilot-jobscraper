"""Exhaustive parameterized and fuzz tests for JD matcher & Smart Router."""

from __future__ import annotations

from pathlib import Path

import pytest

from modules.resume_engine.matcher import detect_red_flags, match_jd
from modules.resume_engine.schema import CareerProfile, RoutingDecision, load_career_profile

REPO_ROOT = Path(__file__).resolve().parent.parent
PROFILE_PATH = REPO_ROOT / "data" / "career_profile.json"
SAMPLE_JDS_DIR = REPO_ROOT / "data" / "sample_jds"


@pytest.fixture(scope="module")
def profile() -> CareerProfile:
    return load_career_profile(PROFILE_PATH)


@pytest.mark.parametrize(
    "jd_snippet,expected_flag",
    [
        ("Remote Python AI Developer (US Only)", "US Only"),
        ("Must be U.S. only for payroll compliance.", "US Only"),
        ("United States only remote position.", "US Only"),
        ("Candidates must be located in the US.", "US Only"),
        ("Requires US Citizen for defense contract.", "US Citizen"),
        ("U.S. citizenship required.", "US Citizen"),
        ("Green card only or citizenship.", "US Citizen"),
        ("Active security clearance required.", "US Citizen"),
        ("Minimum 5 years of Python backend experience.", "5+ years"),
        ("Looking for 5+ years in ML engineering.", "5+ years"),
        ("7+ yrs building distributed systems.", "5+ years"),
        ("At least 6 years experience required.", "5+ years"),
        ("This is an unpaid internship for 6 months.", "Unpaid"),
        ("Volunteer only, no compensation provided.", "Unpaid"),
        ("Zero stipend internship.", "Unpaid"),
        ("Hiring for BPO voice process night shift.", "BPO/Sales"),
        ("Telecalling and cold calling executive.", "BPO/Sales"),
        ("Inbound call center / telesales role.", "BPO/Sales"),
    ],
)
def test_red_flag_detection_triggers_skip(
    profile: CareerProfile, jd_snippet: str, expected_flag: str
) -> None:
    full_jd = f"{jd_snippet}\nSkills: Python, LLM, RAG, Gemini, Groq, Git, API"
    flags = detect_red_flags(full_jd)
    assert expected_flag in flags
    res = match_jd(full_jd, profile)
    assert res.decision == RoutingDecision.SKIP_RED_FLAG


@pytest.mark.parametrize(
    "safe_snippet",
    [
        "Global Remote Python & AI Engineer. Paid full-time.",
        "1-2 years or final-year CS undergraduate welcome.",
        "Async remote team, worldwide applicants welcome.",
        "Competitive stipend / paid internship.",
        "Building LLM automation workflows and REST APIs.",
    ],
)
def test_safe_jds_do_not_trigger_red_flags(
    profile: CareerProfile, safe_snippet: str
) -> None:
    assert detect_red_flags(safe_snippet) == []
    res = match_jd(safe_snippet, profile)
    assert res.decision != RoutingDecision.SKIP_RED_FLAG


@pytest.mark.parametrize(
    "jd_text,expected_lane",
    [
        (
            "Build video clipping workflows with faster-whisper, FFmpeg, Remotion, "
            "HyperFrames, Reels, Shorts, and DaVinci Resolve.",
            "video-tech",
        ),
        (
            "LLM evaluation & abstention benchmarking analyst using SQL, dataset "
            "analytics, hallucination checks, and JSON extraction.",
            "data-ops",
        ),
        (
            "Mobile engineer for Flutter, Dart, Firebase, Firestore, and Android "
            "NotificationListenerService SMS/UPI parsing.",
            "flutter",
        ),
        (
            "Python automation engineer building LLM chatbots with Gemini, Groq, "
            "REST API, Pydantic, pytest, and Git.",
            "ai-dev",
        ),
    ],
)
def test_lane_detection_accuracy(
    profile: CareerProfile, jd_text: str, expected_lane: str
) -> None:
    res = match_jd(jd_text, profile)
    assert res.target_lane == expected_lane
    assert expected_lane in res.detected_lanes


def test_sample_jd_ai_automation_routes_specific(profile: CareerProfile) -> None:
    jd = (SAMPLE_JDS_DIR / "ai_automation.txt").read_text(encoding="utf-8")
    res = match_jd(jd, profile)
    assert res.decision == RoutingDecision.GENERATE_SPECIFIC
    assert res.target_lane == "ai-dev"
    assert res.score >= 80
    assert len(res.selected_project_ids) == 3
    assert "proj-unmute" not in res.selected_project_ids


def test_sample_jd_data_llm_analyst_routes_specific(profile: CareerProfile) -> None:
    jd = (SAMPLE_JDS_DIR / "data_llm_analyst.txt").read_text(encoding="utf-8")
    res = match_jd(jd, profile)
    assert res.decision == RoutingDecision.GENERATE_SPECIFIC
    assert res.target_lane == "data-ops"
    assert "proj-abstention-rag" in res.selected_project_ids
    assert len(res.selected_project_ids) == 3


def test_sample_jd_ai_video_automation_routes_specific(profile: CareerProfile) -> None:
    jd = (SAMPLE_JDS_DIR / "ai_video_automation.txt").read_text(encoding="utf-8")
    res = match_jd(jd, profile)
    assert res.decision == RoutingDecision.GENERATE_SPECIFIC
    assert res.target_lane == "video-tech"
    assert "proj-ai-video-pipeline" in res.selected_project_ids
    assert "exp-dubuddy" in res.selected_experience_ids


def test_generic_moderate_score_routes_to_use_universal(profile: CareerProfile) -> None:
    # Generic ai-dev JD with moderate overlap (score between 60 and 79)
    jd = (
        "Junior Software Engineer (Remote). Paid role.\n"
        "Looking for Python, Git, REST API, AI, and basic automation scripting.\n"
        "Nice to have: Docker, Kubernetes, AWS."
    )
    res = match_jd(jd, profile)
    assert res.target_lane == "ai-dev"
    assert 0 <= res.score < 80
    assert res.decision == RoutingDecision.USE_UNIVERSAL
    assert "docker" in res.missing_keywords or "aws" in res.missing_keywords


def test_niche_lane_routes_specific_even_below_80(profile: CareerProfile) -> None:
    jd = "Flutter and Dart mobile developer with Firebase and Firestore experience."
    res = match_jd(jd, profile)
    assert res.target_lane == "flutter"
    assert res.decision == RoutingDecision.GENERATE_SPECIFIC
    assert "proj-expenseflow" in res.selected_project_ids


@pytest.mark.parametrize(
    "fuzz_jd",
    [
        "",
        "   \n\t\r\n  ",
        "!!!@@@###$$$%%%^^^&&&***((()))___+++",
        "{\"broken\": [true, null, 123",
        "नमस्ते भारत 🚀 AI Python विकासक",
        "Python " * 100,
    ],
)
def test_empty_malformed_and_unicode_fuzz_jds(
    profile: CareerProfile, fuzz_jd: str
) -> None:
    res = match_jd(fuzz_jd, profile)
    assert 0 <= res.score <= 100
    assert res.decision in {
        RoutingDecision.USE_UNIVERSAL,
        RoutingDecision.GENERATE_SPECIFIC,
        RoutingDecision.SKIP_RED_FLAG,
    }
    assert len(res.selected_project_ids) <= 3


def test_50kb_plus_large_jd_handled_fast_and_deterministically(
    profile: CareerProfile,
) -> None:
    base = (
        "Global Remote Python AI Automation Engineer. "
        "Work with LLM APIs, Gemini, Groq, RAG, Pydantic, pytest, and Git. "
    )
    huge_jd = base * 600  # > 60 KB
    assert len(huge_jd.encode("utf-8")) > 50_000
    res1 = match_jd(huge_jd, profile)
    res2 = match_jd(huge_jd, profile)
    assert res1 == res2
    assert res1.decision == RoutingDecision.GENERATE_SPECIFIC
    assert len(res1.selected_project_ids) == 3


@pytest.mark.parametrize(
    "missing_tech",
    ["kubernetes", "terraform", "pytorch", "snowflake", "rust"],
)
def test_missing_keywords_surfaced_accurately(
    profile: CareerProfile, missing_tech: str
) -> None:
    jd = f"Python AI Engineer with {missing_tech} and REST API experience."
    res = match_jd(jd, profile)
    assert missing_tech in res.missing_keywords


def test_score_is_always_bounded_0_to_100(profile: CareerProfile) -> None:
    heavy_missing = (
        "kubernetes terraform docker aws azure gcp pytorch tensorflow "
        "snowflake spark kafka tableau graphql rust golang java c++ c#"
    )
    res_low = match_jd(heavy_missing, profile)
    assert 0 <= res_low.score <= 100

    heavy_match = " ".join(profile.all_known_skills())
    res_high = match_jd(heavy_match, profile)
    assert 0 <= res_high.score <= 100
    assert res_high.score >= 80
