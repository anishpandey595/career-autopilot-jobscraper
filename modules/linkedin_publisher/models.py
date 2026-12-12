"""Pydantic v2 models for Stage 3 Official LinkedIn Publisher."""

from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, field_validator


class PublishStatus(str, Enum):
    """Lifecycle status of a LinkedIn post draft."""

    DRAFT = "DRAFT"
    PUBLISHED = "PUBLISHED"
    FAILED = "FAILED"


class ProjectContext(BaseModel):
    """Normalized project context from a local git repo or career_profile.json."""

    project_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    subtitle: str = Field(default="")
    source_type: Literal["career_profile", "local_repo"]
    repo_path: str | None = None
    github_url: str | None = None
    live_url: str | None = None
    stack: list[str] = Field(default_factory=list)
    bullets: list[str] = Field(default_factory=list)
    recent_commits: list[str] = Field(default_factory=list)
    readme_excerpt: str = Field(default="")


class PostDraft(BaseModel):
    """Validated LinkedIn post draft with strict character and hashtag limits."""

    project_id: str = Field(min_length=1)
    project_name: str = Field(min_length=1)
    post_text: str = Field(min_length=1, max_length=3000)
    first_comment_text: str = Field(default="", max_length=1250)
    hashtags: list[str] = Field(default_factory=list, max_length=5)
    image_path: str | None = None
    content_hash: str = Field(min_length=16)
    llm_used: bool = False
    llm_provider: str | None = None
    fallback_reason: str | None = None
    created_at: str = Field(default="")

    @field_validator("hashtags")
    @classmethod
    def _validate_hashtags(cls, value: list[str]) -> list[str]:
        if len(value) > 5:
            raise ValueError("Maximum 5 hashtags allowed.")
        cleaned: list[str] = []
        for tag in value:
            t = tag.strip()
            if not t:
                continue
            if not t.startswith("#"):
                t = f"#{t}"
            cleaned.append(t)
        return cleaned


class PublishResult(BaseModel):
    """Outcome of a dry-run or live LinkedIn publish attempt."""

    dry_run: bool
    post_published: bool
    post_urn: str | None = None
    image_urn: str | None = None
    comment_posted: bool = False
    comment_urn: str | None = None
    comment_warning: str | None = None
    ready_to_paste_comment: str | None = None
    status: PublishStatus
    message: str = ""


class TokenStatus(BaseModel):
    """LinkedIn OAuth token status with 60-day expiry tracking."""

    state: Literal["valid", "expiring_soon", "expired", "missing"]
    has_token: bool
    has_person_urn: bool
    expires_at: str | None = None
    days_remaining: int | None = None
    message: str
