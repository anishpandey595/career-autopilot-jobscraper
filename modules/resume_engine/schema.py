"""Pydantic v2 schema for career_profile.json, JD matching, and tailored resumes."""

from __future__ import annotations

import json
from enum import Enum
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class RoutingDecision(str, Enum):
    """Smart Router outcome for a job description."""

    SKIP_RED_FLAG = "SKIP_RED_FLAG"
    USE_UNIVERSAL = "USE_UNIVERSAL"
    GENERATE_SPECIFIC = "GENERATE_SPECIFIC"


class LockedFacts(BaseModel):
    """Immutable candidate identity and contact facts."""

    model_config = ConfigDict(frozen=True)

    full_name: str = Field(min_length=1)
    email: str = Field(min_length=1)
    phone: str = Field(min_length=1)
    location: str = Field(min_length=1)
    github_username: str = Field(min_length=1)
    github_url: str = Field(min_length=1)
    linkedin_url: str = Field(min_length=1)
    portfolio_url: str = Field(min_length=1)
    target_roles: list[str] = Field(default_factory=list)


class EducationItem(BaseModel):
    """Locked education record."""

    model_config = ConfigDict(frozen=True)

    id: str
    degree: str
    institution: str
    location: str
    start_year: str
    end_year: str
    cgpa: str
    score_label: str
    include_in_universal: bool = True


class SkillGroup(BaseModel):
    """Lane-tagged skill group."""

    id: str
    category: str
    lanes: list[str] = Field(default_factory=list)
    include_in_universal: bool = True
    items: list[str] = Field(default_factory=list)

    @field_validator("items")
    @classmethod
    def _non_empty_items(cls, value: list[str]) -> list[str]:
        return [item.strip() for item in value if item and item.strip()]


class ProjectItem(BaseModel):
    """Lane-tagged project with verified title, dates, and bullets."""

    id: str
    name: str
    url: str
    date_range: str
    role_or_subtitle: str
    lanes: list[str] = Field(default_factory=list)
    include_in_universal: bool = True
    priority: int = Field(default=50, ge=0, le=100)
    keywords: list[str] = Field(default_factory=list)
    bullets: list[str] = Field(default_factory=list)


class ExperienceItem(BaseModel):
    """Lane-tagged internship or leadership experience."""

    id: str
    title: str
    organization: str
    location: str
    date_range: str
    lanes: list[str] = Field(default_factory=list)
    include_in_universal: bool = True
    priority: int = Field(default=50, ge=0, le=100)
    keywords: list[str] = Field(default_factory=list)
    bullets: list[str] = Field(default_factory=list)


class CareerProfile(BaseModel):
    """Single-source-of-truth career profile."""

    schema_version: str
    locked_facts: LockedFacts
    summary_templates: dict[str, str]
    education: list[EducationItem]
    skill_groups: list[SkillGroup]
    projects: list[ProjectItem]
    experience: list[ExperienceItem]

    def all_known_skills(self) -> set[str]:
        """Return lowercase set of all verified skill strings in the profile."""
        skills: set[str] = set()
        for group in self.skill_groups:
            for item in group.items:
                skills.add(item.strip().lower())
        return skills

    def project_by_id(self, project_id: str) -> ProjectItem | None:
        """Lookup a project by ID."""
        for proj in self.projects:
            if proj.id == project_id:
                return proj
        return None

    def experience_by_id(self, exp_id: str) -> ExperienceItem | None:
        """Lookup an experience entry by ID."""
        for exp in self.experience:
            if exp.id == exp_id:
                return exp
        return None


class MatchResult(BaseModel):
    """Deterministic JD match & Smart Router output."""

    score: int = Field(ge=0, le=100)
    decision: RoutingDecision
    target_lane: str
    detected_lanes: list[str] = Field(default_factory=list)
    red_flags: list[str] = Field(default_factory=list)
    matched_keywords: list[str] = Field(default_factory=list)
    missing_keywords: list[str] = Field(default_factory=list)
    selected_project_ids: list[str] = Field(default_factory=list)
    pruned_project_ids: list[str] = Field(default_factory=list)
    selected_experience_ids: list[str] = Field(default_factory=list)
    reasoning: str = ""


class TailoredResume(BaseModel):
    """Final validated resume data ready for rendering."""

    mode: Literal["universal", "tailor"]
    target_lane: str
    locked_facts: LockedFacts
    summary: str
    education: list[EducationItem]
    skill_groups: list[SkillGroup]
    projects: list[ProjectItem]
    experience: list[ExperienceItem]
    llm_used: bool = False
    llm_provider: str | None = None
    fallback_reason: str | None = None
    compact_level: int = Field(default=0, ge=0, le=3)


def load_career_profile(path: str | Path) -> CareerProfile:
    """Load and validate career_profile.json."""
    profile_path = Path(path)
    raw = json.loads(profile_path.read_text(encoding="utf-8"))
    return CareerProfile.model_validate(raw)
