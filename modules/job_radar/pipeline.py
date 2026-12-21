"""End-to-end Job Radar pipeline: fetch -> dedup -> filter -> Stage 1 match/tailor/render -> digest."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from modules.job_radar.digest import write_digest_files
from modules.job_radar.filters import evaluate_job
from modules.job_radar.models import DailyDigest, JobPosting, RankedJob
from modules.job_radar.sources.arbeitnow import fetch_arbeitnow_jobs
from modules.job_radar.sources.ats_boards import fetch_all_ats_boards
from modules.job_radar.sources.base import SourceFetchError
from modules.job_radar.sources.himalayas import fetch_himalayas_jobs
from modules.job_radar.sources.jobicy import fetch_jobicy_jobs
from modules.job_radar.sources.jobspy_adapter import fetch_jobspy_jobs, is_jobspy_available
from modules.job_radar.sources.remotive import fetch_remotive_jobs
from modules.job_radar.sources.workingnomads import fetch_workingnomads_jobs
from modules.job_radar.store import JobStore, canonicalize_url, make_fingerprint, make_job_id
from modules.resume_engine.matcher import match_jd
from modules.resume_engine.naming import build_readable_resume_stem
from modules.resume_engine.renderer import render_verified_pdf
from modules.resume_engine.schema import RoutingDecision, load_career_profile
from modules.resume_engine.tailor import build_tailored_resume, build_universal_resume


def get_offline_sample_jobs() -> list[JobPosting]:
    """Return deterministic offline sample postings for testing and offline demos."""
    samples = [
        (
            "Junior AI & Python Automation Engineer",
            "GlobalStack AI",
            "sample:offline",
            "https://example.com/jobs/ai-automation?utm_source=test",
            "Worldwide Remote",
            "$45k-$65k",
            "Global remote async team. Build Python automation scripts, LLM APIs (Gemini, Groq), "
            "RAG pipelines, Pydantic schemas, pytest suites, and Git workflows.",
        ),
        (
            "Data & LLM Evaluation Analyst",
            "EvalMetrics Labs",
            "sample:offline",
            "https://example.com/jobs/data-llm",
            "Remote (APAC / Worldwide)",
            "$35/hr",
            "Benchmark standalone LLMs vs abstention RAG pipelines, evaluate hallucination rates, "
            "SQL and JSON extraction analytics.",
        ),
        (
            "AI Video & Media Automation Engineer",
            "ClipForge Studio",
            "sample:offline",
            "https://example.com/jobs/ai-video",
            "Work from anywhere",
            "Not Disclosed",
            "Build automated video clipping pipelines using faster-whisper, FFmpeg, Remotion, "
            "HyperFrames, Reels/Shorts, DaVinci Resolve, and CapCut.",
        ),
        (
            "Senior Staff ML Architect (US Only)",
            "LegacyCorp",
            "sample:offline",
            "https://example.com/jobs/us-only-senior",
            "US Only",
            "$180k-$220k",
            "US Citizen required. 8+ years experience.",
        ),
    ]
    now = datetime.now(timezone.utc).isoformat()
    out: list[JobPosting] = []
    for title, company, source, url, loc, sal, desc in samples:
        out.append(
            JobPosting(
                job_id=make_job_id(company, title, url),
                title=title,
                company=company,
                source=source,
                apply_url=url,
                canonical_url=canonicalize_url(url),
                location=loc,
                remote_scope=loc,
                description=desc,
                salary_raw=sal,
                salary_normalized=sal,
                published_at=now,
                tags=["sample"],
            )
        )
    return out


def fetch_from_sources(
    sources: set[str],
    boards_path: str | Path = "data/company_boards.json",
    offline_sample: bool = False,
) -> tuple[list[JobPosting], dict[str, int], dict[str, str]]:
    """Fetch postings across requested source groups with full error isolation."""
    if offline_sample:
        jobs = get_offline_sample_jobs()
        return jobs, {"offline_sample": len(jobs)}, {}

    all_jobs: list[JobPosting] = []
    counts: dict[str, int] = {}
    errors: dict[str, str] = {}

    if "feeds" in sources or "all" in sources:
        # 100% Free-to-Apply public JSON APIs ONLY (WeWorkRemotely & RemoteOK permanently disabled)
        feed_fetchers: list[tuple[str, Callable[[], list[JobPosting]]]] = [
            ("himalayas", fetch_himalayas_jobs),
            ("remotive", fetch_remotive_jobs),
            ("jobicy", fetch_jobicy_jobs),
            ("workingnomads", fetch_workingnomads_jobs),
            ("arbeitnow", fetch_arbeitnow_jobs),
        ]
        for name, fn in feed_fetchers:
            try:
                batch = fn()
                counts[name] = len(batch)
                all_jobs.extend(batch)
            except (SourceFetchError, Exception) as exc:
                counts[name] = 0
                errors[name] = str(exc)

    if "ats" in sources or "all" in sources:
        try:
            ats_jobs, ats_errors = fetch_all_ats_boards(boards_path=boards_path, timeout=12.0)
            counts["ats_boards"] = len(ats_jobs)
            all_jobs.extend(ats_jobs)
            errors.update(ats_errors)
        except Exception as exc:
            counts["ats_boards"] = 0
            errors["ats_boards"] = str(exc)

    if "jobspy" in sources or "all" in sources:
        if is_jobspy_available():
            try:
                js_jobs = fetch_jobspy_jobs(results_wanted=10)
                counts["jobspy"] = len(js_jobs)
                all_jobs.extend(js_jobs)
            except (SourceFetchError, Exception) as exc:
                counts["jobspy"] = 0
                errors["jobspy"] = str(exc)
        else:
            counts["jobspy"] = 0
            if "jobspy" in sources:
                errors["jobspy"] = "python-jobspy not installed/available"

    return all_jobs, counts, errors


def run_radar_pipeline(
    *,
    top_n: int = 10,
    max_tailor: int = 5,
    sources: set[str] | None = None,
    offline_sample: bool = False,
    no_pdf: bool = False,
    profile_path: str | Path = "data/career_profile.json",
    boards_path: str | Path = "data/company_boards.json",
    db_path: str | Path = "data/applied_history.sqlite",
    digests_dir: str | Path = "outputs/daily_digests",
    resumes_dir: str | Path = "outputs/resumes",
    date_str: str | None = None,
) -> tuple[DailyDigest, dict[str, Path]]:
    """Run full Stage 2 Job Radar pipeline and return (DailyDigest, written_paths)."""
    active_sources = sources or {"feeds", "ats"}
    profile = load_career_profile(profile_path)
    store = JobStore(db_path=db_path)

    raw_jobs, source_counts, source_errors = fetch_from_sources(
        sources=active_sources,
        boards_path=boards_path,
        offline_sample=offline_sample,
    )
    total_fetched = len(raw_jobs)

    # Deduplicate in-batch AND exclude APPLIED/SKIPPED/INTERVIEW/REJECTED from SQLite
    seen_fps: set[str] = set()
    seen_urls: set[str] = set()
    excluded_fps, excluded_urls = store.get_excluded_keys()
    deduped_jobs: list[JobPosting] = []

    for job in raw_jobs:
        fp = make_fingerprint(job.company, job.title)
        canon = job.canonical_url or canonicalize_url(job.apply_url)
        if fp in seen_fps or (canon and canon in seen_urls):
            continue
        if fp in excluded_fps or (canon and canon in excluded_urls):
            continue
        seen_fps.add(fp)
        if canon:
            seen_urls.add(canon)
        deduped_jobs.append(job)

    total_after_dedup = len(deduped_jobs)

    # Filter + Stage 1 match + composite score
    candidates: list[tuple[float, JobPosting, object, object]] = []
    for job in deduped_jobs:
        fd = evaluate_job(job)
        if not fd.passed:
            continue
        jd_blob = f"{job.title}\n{job.company}\n{job.location}\n{job.description}\n{' '.join(job.tags)}"
        mr = match_jd(jd_blob, profile)
        if mr.decision == RoutingDecision.SKIP_RED_FLAG:
            continue
        composite = round(
            float(mr.score)
            + float(fd.foreign_remote_boost)
            + float(fd.ai_boost)
            + float(fd.freshness_boost),
            2,
        )
        candidates.append((composite, job, fd, mr))

    total_after_filter = len(candidates)
    candidates.sort(key=lambda item: (item[0], item[3].score), reverse=True)
    selected = candidates[: max(1, top_n)]

    resumes_path = Path(resumes_dir)
    resumes_path.mkdir(parents=True, exist_ok=True)
    universal_pdf = resumes_path / "Anish_Universal_Resume.pdf"
    universal_html = resumes_path / "Anish_Universal_Resume.html"

    now = datetime.now(timezone.utc)
    resolved_date = date_str or now.strftime("%Y-%m-%d")

    tailored_count = 0
    ranked_jobs: list[RankedJob] = []

    for idx, (composite, job, fd, mr) in enumerate(selected, start=1):
        # Update normalized salary/scope on job copy
        job.salary_normalized = fd.salary_normalized
        job.remote_scope = fd.remote_scope

        pdf_out: str | None = None
        html_out: str | None = None
        decision = mr.decision

        if not no_pdf:
            if decision == RoutingDecision.GENERATE_SPECIFIC and tailored_count < max_tailor:
                base = build_readable_resume_stem(job.company, job.title, date_str=resolved_date)
                t_html = resumes_path / f"{base}.html"
                t_pdf = resumes_path / f"{base}.pdf"
                jd_blob = f"{job.title}\n{job.company}\n{job.description}"
                tailored_resume = build_tailored_resume(
                    profile=profile,
                    match_result=mr,
                    jd_text=jd_blob,
                    use_llm=False,
                )
                render_res = render_verified_pdf(tailored_resume, t_html, t_pdf)
                pdf_out = str(render_res.pdf_path)
                html_out = str(render_res.html_path)
                tailored_count += 1
            else:
                if not universal_pdf.exists():
                    univ_resume = build_universal_resume(profile)
                    render_verified_pdf(univ_resume, universal_html, universal_pdf)
                pdf_out = str(universal_pdf)
                html_out = str(universal_html)
                if decision == RoutingDecision.GENERATE_SPECIFIC and tailored_count >= max_tailor:
                    # Cap reached: reuse universal PDF cleanly
                    decision = RoutingDecision.USE_UNIVERSAL

        store.upsert_job(
            job=job,
            composite_score=composite,
            match_score=mr.score,
            lane=mr.target_lane,
            resume_decision=decision.value,
            resume_pdf_path=pdf_out or "",
        )

        ranked_jobs.append(
            RankedJob(
                rank=idx,
                job=job,
                filter_decision=fd,
                match_result=mr,
                composite_score=composite,
                resume_decision=decision,
                resume_pdf_path=pdf_out,
                resume_html_path=html_out,
            )
        )

    digest = DailyDigest(
        date_str=resolved_date,
        generated_at=now.isoformat(),
        total_fetched=total_fetched,
        total_after_dedup=total_after_dedup,
        total_after_filter=total_after_filter,
        tailored_count=tailored_count,
        source_counts=source_counts,
        source_errors=source_errors,
        jobs=ranked_jobs,
    )
    written = write_digest_files(digest, out_dir=digests_dir)
    return digest, written
