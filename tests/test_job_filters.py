"""Exhaustive parameterized tests for Stage 2 geo/seniority/junk filters, boosts, and salary parser."""

from __future__ import annotations

import pytest

from modules.job_radar.filters import evaluate_job, normalize_salary
from modules.job_radar.models import JobPosting


def _make_job(
    title: str = "Junior AI & Python Engineer",
    location: str = "Worldwide",
    remote_scope: str = "Worldwide",
    description: str = "Build Python LLM and RAG workflows.",
    salary_raw: str = "Not Disclosed",
) -> JobPosting:
    return JobPosting(
        job_id="job_test123",
        title=title,
        company="TestCorp",
        source="remotive",
        apply_url="https://example.com/job/1",
        canonical_url="https://example.com/job/1",
        location=location,
        remote_scope=remote_scope,
        description=description,
        salary_raw=salary_raw,
    )


@pytest.mark.parametrize(
    "title,location,desc",
    [
        ("Python Developer", "US Only", "Remote engineering role."),
        ("AI Engineer", "Remote", "Must be located in the United States."),
        ("ML Intern", "Remote", "U.S. citizenship required."),
        ("Backend Dev", "Remote", "Green card required for this role."),
        ("Data Analyst", "Remote", "US work authorization required without sponsorship."),
        ("Python Engineer", "Must reside in UK", "Remote UK team."),
        ("AI Engineer", "Remote", "Must reside in EU for GDPR."),
        ("Software Engineer", "Canada only", "Remote within Canada."),
        ("AI Developer", "Remote", "North America only."),
        ("Python Dev", "New York", "On-site only, no remote."),
        ("Frontend Engineer", "USA", "React and TypeScript."),
        ("Video Editor", "Remote", "Must own a MacBook / macOS required."),
        ("AI Intern", "Remote", "Mac only development environment."),
        ("Python Intern", "Remote", "Unpaid internship for 3 months."),
        ("Growth Intern", "Remote", "Commission only, zero stipend."),
        ("Support Associate", "Remote", "BPO voice process and cold calling."),
        ("Sales Exec", "Remote", "Telecalling and outbound sales."),
        ("Senior AI Engineer", "Worldwide", "Python and LLMs."),
        ("Staff Python Engineer", "Worldwide", "Distributed systems."),
        ("Principal ML Scientist", "Worldwide", "Research."),
        ("Director of Engineering", "Worldwide", "Management."),
        ("VP of AI", "Worldwide", "Executive."),
        ("Python Engineer", "Worldwide", "Minimum 3+ years of experience."),
        ("AI Developer", "Worldwide", "Requires 4+ years in Python."),
        ("ML Engineer", "Worldwide", "5+ years production experience."),
        ("Data Analyst", "Worldwide", "3-5 years of analytics experience."),
    ],
)
def test_hard_killers_reject_restricted_or_senior_jobs(
    title: str, location: str, desc: str
) -> None:
    decision = evaluate_job(_make_job(title=title, location=location, remote_scope=location, description=desc))
    assert decision.passed is False
    assert len(decision.kill_reasons) >= 1


@pytest.mark.parametrize(
    "title,location,desc",
    [
        ("Junior AI & Python Engineer", "Worldwide", "US timezone overlap welcome. Async remote."),
        ("Python Automation Developer", "Work from anywhere", "Overlap with US hours is a plus."),
        ("Data & LLM Evaluation Analyst", "APAC / India Remote", "Benchmark RAG pipelines."),
        ("AI Video Automation Engineer", "Remote - Global", "faster-whisper, Remotion, HyperFrames."),
        ("Flutter & AI Mobile Intern", "India Remote", "Flutter, Firebase, 0-2 years experience."),
        ("Associate Python Developer", "International Remote", "Non-US applicants welcome."),
    ],
)
def test_global_friendly_jobs_never_falsely_killed(
    title: str, location: str, desc: str
) -> None:
    decision = evaluate_job(_make_job(title=title, location=location, remote_scope=location, description=desc))
    assert decision.passed is True
    assert decision.kill_reasons == []


def test_foreign_remote_and_ai_boosts_applied() -> None:
    job = _make_job(
        title="AI LLM & RAG Python Engineer",
        location="Worldwide",
        description="Global remote async team working on Gemini, Groq, RAG, and Python automation.",
    )
    decision = evaluate_job(job)
    assert decision.passed is True
    assert decision.foreign_remote_boost == 15
    assert decision.ai_boost >= 16


def test_undisclosed_salary_not_dropped() -> None:
    job = _make_job(salary_raw="")
    decision = evaluate_job(job)
    assert decision.passed is True
    assert decision.salary_normalized == "Not Disclosed"


@pytest.mark.parametrize(
    "raw_salary,expected",
    [
        ("$80k - $120k", "$80k-$120k"),
        ("$60,000 - $90,000", "$60000-$90000"),
        ("USD 50000-70000", "$50000-$70000"),
        ("$25/hr", "$25/hr"),
        ("$20-$35/hour", "$20-$35/hr"),
        ("$4000/mo", "$4000/mo"),
        ("₹8 LPA - ₹15 LPA", "INR 8-15 LPA"),
        ("INR 12,00,000", "INR 1200000"),
        ("Not Disclosed", "Not Disclosed"),
        ("", "Not Disclosed"),
        (None, "Not Disclosed"),
        ("Competitive", "Not Disclosed"),
    ],
)
def test_salary_normalizer_variants(raw_salary: str | None, expected: str) -> None:
    assert normalize_salary(raw_salary) == expected
