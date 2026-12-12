"""Tests for career_profile.json schema, lane tagging, Unmute exclusion, and secret hygiene."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from modules.resume_engine.schema import (
    CareerProfile,
    LockedFacts,
    load_career_profile,
)
from modules.resume_engine.tailor import build_universal_resume

REPO_ROOT = Path(__file__).resolve().parent.parent
PROFILE_PATH = (
    REPO_ROOT / "data" / "career_profile.json"
    if (REPO_ROOT / "data" / "career_profile.json").is_file()
    else REPO_ROOT / "data" / "career_profile.example.json"
)


@pytest.fixture(scope="module")
def profile() -> CareerProfile:
    return load_career_profile(PROFILE_PATH)


def test_profile_file_exists() -> None:
    assert PROFILE_PATH.is_file()


def test_example_profile_template_validates() -> None:
    example_path = REPO_ROOT / "data" / "career_profile.example.json"
    assert example_path.is_file()
    ex = load_career_profile(example_path)
    assert ex.schema_version == "1.0.0"
    assert len(ex.projects) >= 4
    assert "example.com" in ex.locked_facts.email


def test_profile_loads_valid_schema(profile: CareerProfile) -> None:
    assert profile.schema_version == "1.0.0"
    assert len(profile.projects) >= 6
    assert len(profile.experience) >= 2
    assert len(profile.education) >= 1


def test_locked_facts_verified_values(profile: CareerProfile) -> None:
    lf = profile.locked_facts
    assert lf.full_name.strip() != ""
    assert "@" in lf.email
    assert len(lf.phone.strip()) >= 7
    assert lf.github_username.strip() != ""
    assert lf.github_url.startswith("https://github.com/")
    assert lf.location.strip() != ""


def test_locked_facts_linkedin_verified(profile: CareerProfile) -> None:
    assert profile.locked_facts.linkedin_url.startswith("https://www.linkedin.com/in/")


def test_locked_facts_is_frozen(profile: CareerProfile) -> None:
    with pytest.raises(ValidationError):
        profile.locked_facts.full_name = "Someone Else"  # type: ignore[misc]


def test_education_cgpa_and_university_locked(profile: CareerProfile) -> None:
    edu = profile.education[0]
    assert edu.cgpa.strip() != ""
    assert edu.institution.strip() != ""
    assert edu.end_year.strip() != ""
    with pytest.raises(ValidationError):
        edu.cgpa = "9.50"  # type: ignore[misc]


def test_universal_and_lane_project_flags(profile: CareerProfile) -> None:
    universal = build_universal_resume(profile)
    assert len(universal.projects) >= 2
    assert any("ai-dev" in p.lanes for p in profile.projects)
    assert any("video-tech" in p.lanes for p in profile.projects)
    for exp in profile.experience:
        assert 1 <= len(exp.bullets) <= 4


def test_all_known_skills_non_empty(profile: CareerProfile) -> None:
    skills = profile.all_known_skills()
    assert "python" in skills
    assert "flutter" in skills
    assert "faster-whisper" in skills


def test_project_and_exp_lookup_missing_returns_none(profile: CareerProfile) -> None:
    assert profile.project_by_id("does-not-exist") is None
    assert profile.experience_by_id("does-not-exist") is None


def test_invalid_locked_facts_rejected() -> None:
    with pytest.raises(ValidationError):
        LockedFacts(
            full_name="",
            email="a@b.com",
            phone="123",
            location="Delhi",
            github_username="u",
            github_url="https://github.com/u",
            linkedin_url="TODO_VERIFY",
            portfolio_url="https://example.com",
        )


def test_invalid_project_priority_rejected() -> None:
    raw = json.loads(PROFILE_PATH.read_text(encoding="utf-8"))
    raw["projects"][0]["priority"] = 150
    with pytest.raises(ValidationError):
        CareerProfile.model_validate(raw)


def test_gitignore_covers_required_sensitive_paths() -> None:
    gi = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    for required in [
        ".venv/",
        ".env",
        "data/career_profile.json",
        "outputs/",
        "logs/",
        "*.flag",
        "data/*.sqlite",
        "__pycache__/",
        ".pytest_cache/",
    ]:
        assert required in gi, f"Missing {required} in .gitignore"


def test_env_example_has_no_real_keys() -> None:
    env_ex = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    assert "GEMINI_API_KEY=" in env_ex
    assert "GROQ_API_KEY=" in env_ex
    assert "AIza" not in env_ex
    assert "gsk_" not in env_ex


@pytest.mark.parametrize(
    "pattern",
    [
        r"AIza[0-9A-Za-z\-_]{20,}",
        r"gsk_[0-9A-Za-z]{20,}",
        r"sk-[0-9A-Za-z]{20,}",
        r"ghp_[0-9A-Za-z]{20,}",
        r"nvapi-[0-9A-Za-z\-_]{20,}",
    ],
)
def test_no_secret_leaks_in_tracked_repo_files(pattern: str) -> None:
    regex = re.compile(pattern)
    scan_dirs = ["data", "modules", "scripts", "tests"]
    files_to_scan: list[Path] = [REPO_ROOT / ".env.example", REPO_ROOT / "README.md"]
    for d in scan_dirs:
        for p in (REPO_ROOT / d).rglob("*"):
            if p.is_file() and "__pycache__" not in p.parts:
                files_to_scan.append(p)

    for fpath in files_to_scan:
        content = fpath.read_text(encoding="utf-8", errors="replace")
        assert not regex.search(content), f"Potential secret leaked in {fpath}"
