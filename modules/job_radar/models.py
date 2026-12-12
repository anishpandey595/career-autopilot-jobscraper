"""Pydantic v2 models for Stage 2 Job Radar."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field

from modules.resume_engine.schema import MatchResult, RoutingDecision


class JobStatus(str, Enum):
    """Lifecycle status of a tracked job in SQLite."""

    NEW = "NEW"
    SHORTLISTED = "SHORTLISTED"
    APPLIED = "APPLIED"
    ASSESSMENT = "ASSESSMENT"
    INTERVIEW = "INTERVIEW"
    OFFER = "OFFER"
    REJECTED = "REJECTED"
    SKIPPED = "SKIPPED"


class JobPosting(BaseModel):
    """Normalized job posting from any feed, ATS board, or adapter."""

    job_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    company: str = Field(default="Unknown")
    source: str = Field(min_length=1)
    apply_url: str = Field(min_length=1)
    canonical_url: str = Field(default="")
    location: str = Field(default="Remote")
    remote_scope: str = Field(default="Unknown")
    description: str = Field(default="")
    salary_raw: str = Field(default="Not Disclosed")
    salary_normalized: str = Field(default="Not Disclosed")
    published_at: str = Field(default="")
    tags: list[str] = Field(default_factory=list)


class FilterDecision(BaseModel):
    """Hard filter + foreign-remote/AI boost evaluation."""

    passed: bool
    kill_reasons: list[str] = Field(default_factory=list)
    foreign_remote_boost: int = Field(default=0, ge=0)
    ai_boost: int = Field(default=0, ge=0)
    freshness_boost: int = Field(default=0, ge=0)
    remote_scope: str = Field(default="Unknown")
    salary_normalized: str = Field(default="Not Disclosed")


class RankedJob(BaseModel):
    """Scored, routed, and optionally resume-tailored job for Daily Digest."""

    rank: int = Field(ge=1)
    job: JobPosting
    filter_decision: FilterDecision
    match_result: MatchResult
    composite_score: float
    resume_decision: RoutingDecision
    resume_pdf_path: str | None = None
    resume_html_path: str | None = None


class DailyDigest(BaseModel):
    """Daily Top-N Action Digest payload."""

    date_str: str
    generated_at: str
    total_fetched: int = Field(ge=0)
    total_after_dedup: int = Field(ge=0)
    total_after_filter: int = Field(ge=0)
    tailored_count: int = Field(ge=0)
    source_counts: dict[str, int] = Field(default_factory=dict)
    source_errors: dict[str, str] = Field(default_factory=dict)
    jobs: list[RankedJob] = Field(default_factory=list)
