"""Privacy-safe Canva-ready resume bundle + Gemini Canva Connector payload generator."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from modules.job_radar.store import JobStore
from modules.resume_engine.matcher import match_jd
from modules.resume_engine.renderer import render_verified_pdf
from modules.resume_engine.schema import CareerProfile, TailoredResume, load_career_profile
from modules.resume_engine.tailor import build_tailored_resume, build_universal_resume


@dataclass(frozen=True)
class CanvaBundleResult:
    """Paths and metadata for a generated Canva-ready resume bundle."""

    slug: str
    bundle_dir: Path
    pdf_path: Path
    html_path: Path
    payload_json_path: Path
    gemini_prompt_path: Path
    page_count: int
    target_lane: str


def _slugify(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_") or "resume"


def _build_privacy_safe_payload(resume: TailoredResume) -> dict[str, Any]:
    """Build structured Canva payload WITHOUT private phone or email."""
    lf = resume.locked_facts
    public_links = {
        "github": lf.github_url,
        "portfolio": lf.portfolio_url,
    }
    if lf.linkedin_url and lf.linkedin_url != "TODO_VERIFY":
        public_links["linkedin"] = lf.linkedin_url

    headline = (
        f"{lf.full_name} — {resume.target_lane.upper()} & Python AI Builder"
        if resume.mode == "tailor"
        else f"{lf.full_name} — AI, Python Automation & Software Builder"
    )

    return {
        "privacy_mode": "no_private_contact",
        "full_name": lf.full_name,
        "location": lf.location,
        "headline": headline,
        "mode": resume.mode,
        "target_lane": resume.target_lane,
        "public_links": public_links,
        "summary": resume.summary,
        "skill_groups": [
            {"category": g.category, "items": list(g.items)}
            for g in resume.skill_groups
        ],
        "projects": [
            {
                "name": p.name,
                "role_or_subtitle": p.role_or_subtitle,
                "date_range": p.date_range,
                "url": p.url,
                "bullets": list(p.bullets),
            }
            for p in resume.projects[:3]
        ],
        "experience": [
            {
                "title": e.title,
                "organization": e.organization,
                "date_range": e.date_range,
                "location": e.location,
                "bullets": list(e.bullets),
            }
            for e in resume.experience
        ],
        "education": [
            {
                "degree": edu.degree,
                "institution": edu.institution,
                "years": f"{edu.start_year}-{edu.end_year}",
                "score": edu.score_label,
            }
            for edu in resume.education
        ],
    }


def _build_gemini_canva_prompt(payload: dict[str, Any]) -> str:
    """Create a single copy-paste prompt for Gemini Canva Connector (no private phone/email)."""
    payload_str = json.dumps(payload, indent=2, ensure_ascii=False)
    return (
        "Use the Canva connector to create a clean, single-page, ATS-readable 1-column resume design.\n"
        "Rules:\n"
        "1. Keep exact name, CGPA (7.04), institution, dates, and project titles unchanged.\n"
        "2. Leave placeholder tokens [EMAIL_PLACEHOLDER] and [PHONE_PLACEHOLDER] in the header for me to fill privately inside Canva.\n"
        "3. Do NOT add any extra skills, metrics, or second page.\n"
        "4. Return the live Canva edit link once created.\n\n"
        "Structured Resume Payload:\n"
        f"{payload_str}\n"
    )


def generate_canva_bundle(
    *,
    universal: bool = False,
    jd_path: str | Path | None = None,
    job_id: str | None = None,
    profile_path: str | Path = "data/career_profile.json",
    db_path: str | Path = "data/applied_history.sqlite",
    out_root: str | Path = "outputs/canva_ready",
    slug_override: str | None = None,
) -> CanvaBundleResult:
    """Generate a privacy-safe Canva-ready bundle (PDF, HTML, JSON payload, Gemini prompt)."""
    modes_selected = sum([bool(universal), bool(jd_path), bool(job_id)])
    if modes_selected != 1:
        raise ValueError("Specify exactly one of: universal=True, jd_path, or job_id.")

    profile: CareerProfile = load_career_profile(profile_path)

    if universal:
        slug = _slugify(slug_override or "universal")
        resume = build_universal_resume(profile)
    elif jd_path:
        jp = Path(jd_path)
        if not jp.is_file():
            raise FileNotFoundError(f"JD file not found: {jp}")
        jd_text = jp.read_text(encoding="utf-8", errors="replace")
        mr = match_jd(jd_text, profile)
        slug = _slugify(slug_override or jp.stem)
        resume = build_tailored_resume(profile, mr, jd_text=jd_text, use_llm=False)
    else:
        assert job_id is not None
        store = JobStore(db_path=db_path)
        row = store.get_job(job_id)
        if row is None:
            raise ValueError(f"job_id not found in SQLite store: {job_id}")
        raw_desc = ""
        if row.get("raw_json"):
            try:
                raw_desc = str(json.loads(str(row["raw_json"])).get("description") or "")
            except ValueError:
                raw_desc = ""
        jd_text = f"{row.get('title', '')}\n{row.get('company', '')}\n{raw_desc}"
        mr = match_jd(jd_text, profile)
        slug = _slugify(slug_override or job_id)
        resume = build_tailored_resume(profile, mr, jd_text=jd_text, use_llm=False)

    bundle_dir = Path(out_root) / slug
    bundle_dir.mkdir(parents=True, exist_ok=True)

    html_path = bundle_dir / f"{slug}.html"
    pdf_path = bundle_dir / f"{slug}.pdf"
    payload_path = bundle_dir / f"{slug}_canva_payload.json"
    prompt_path = bundle_dir / f"{slug}_gemini_canva_prompt.txt"

    render_res = render_verified_pdf(resume, html_path, pdf_path)
    payload = _build_privacy_safe_payload(resume)
    prompt_text = _build_gemini_canva_prompt(payload)

    payload_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    prompt_path.write_text(prompt_text, encoding="utf-8")

    return CanvaBundleResult(
        slug=slug,
        bundle_dir=bundle_dir,
        pdf_path=render_res.pdf_path,
        html_path=render_res.html_path,
        payload_json_path=payload_path,
        gemini_prompt_path=prompt_path,
        page_count=render_res.page_count,
        target_lane=resume.target_lane,
    )
