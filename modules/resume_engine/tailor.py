"""Dual-mode resume tailor (Universal deterministic + Tailored with strict LLM guardrails)."""

from __future__ import annotations

import json
import os
import re
from typing import Any

import requests
from dotenv import load_dotenv

from modules.resume_engine.schema import (
    CareerProfile,
    ExperienceItem,
    MatchResult,
    ProjectItem,
    SkillGroup,
    TailoredResume,
)

# Extended tech terms that must NEVER be hallucinated by an LLM if absent from career_profile.json
_GUARDED_TECH_TERMS: tuple[str, ...] = (
    "kubernetes",
    "k8s",
    "terraform",
    "docker",
    "aws",
    "azure",
    "gcp",
    "google cloud platform",
    "pytorch",
    "tensorflow",
    "keras",
    "scikit-learn",
    "snowflake",
    "apache spark",
    "spark",
    "kafka",
    "airflow",
    "tableau",
    "power bi",
    "graphql",
    "rust",
    "golang",
    "java",
    "c++",
    "c#",
    "fastapi",
    "django",
    "flask",
    "next.js",
    "nextjs",
    "postgresql",
    "postgres",
    "mongodb",
    "redis",
    "elasticsearch",
    "react native",
    "swift",
    "kotlin",
    "langchain",
    "llamaindex",
    "hugging face",
    "huggingface",
    "openai",
)

_CGPA_PATTERN = re.compile(
    r"(?:cgpa\s*[:=\-]?\s*(\d+\.\d+)|(\d+\.\d+)\s*cgpa)",
    re.IGNORECASE,
)
_YEARS_EXP_PATTERN = re.compile(
    r"\b([3-9]|1[0-9])\+\s*(?:years?|yrs?)\b",
    re.IGNORECASE,
)
_HTML_INJECTION_PATTERN = re.compile(r"<\s*/?\s*(?:script|iframe|img|svg|object|embed|style)\b|on\w+\s*=", re.IGNORECASE)


def _profile_corpus_lower(profile: CareerProfile) -> str:
    """Build lowercase corpus of all verified facts in career_profile.json."""
    parts: list[str] = [
        profile.locked_facts.full_name,
        profile.locked_facts.location,
        *profile.summary_templates.values(),
    ]
    for edu in profile.education:
        parts.extend([edu.degree, edu.institution, edu.score_label, edu.cgpa])
    for group in profile.skill_groups:
        parts.append(group.category)
        parts.extend(group.items)
    for proj in profile.projects:
        parts.extend([proj.name, proj.role_or_subtitle, *proj.keywords, *proj.bullets])
    for exp in profile.experience:
        parts.extend([exp.title, exp.organization, *exp.keywords, *exp.bullets])
    return " ".join(parts).lower()


def validate_llm_text(text: str, profile: CareerProfile) -> tuple[bool, str | None]:
    """Validate LLM-generated summary or bullet against strict anti-hallucination rules."""
    if not text or not text.strip():
        return False, "empty_output"
    if len(text) > 360:
        return False, "excessive_length"
    if _HTML_INJECTION_PATTERN.search(text):
        return False, "unsafe_html_markup"

    text_lower = text.lower()
    corpus_lower = _profile_corpus_lower(profile)

    # 1. Reject any invented/hallucinated tech not present in career_profile.json
    for term in _GUARDED_TECH_TERMS:
        pattern = rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])"
        if re.search(pattern, text_lower) and not re.search(pattern, corpus_lower):
            return False, f"hallucinated_skill:{term}"

    # 2. Reject altered CGPA
    expected_cgpa = profile.education[0].cgpa if profile.education else "7.04"
    for match in _CGPA_PATTERN.finditer(text):
        found_cgpa = match.group(1) or match.group(2)
        if found_cgpa and found_cgpa != expected_cgpa:
            return False, f"tampered_cgpa:{found_cgpa}"

    # 3. Reject fabricated years of experience (e.g. 5+ years)
    if _YEARS_EXP_PATTERN.search(text):
        return False, "fabricated_years_experience"

    return True, None


def _call_gemini(prompt: str, api_key: str, model: str, timeout: float = 12.0) -> str:
    """Call Gemini Flash REST API via requests."""
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent?key={api_key}"
    )
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.2,
            "responseMimeType": "application/json",
        },
    }
    resp = requests.post(url, json=payload, timeout=timeout)
    resp.raise_for_status()
    data = resp.json()
    return data["candidates"][0]["content"]["parts"][0]["text"]


def _call_groq(prompt: str, api_key: str, model: str, timeout: float = 12.0) -> str:
    """Call Groq OpenAI-compatible REST API via requests."""
    url = "https://api.groq.com/openai/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": model,
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
        "messages": [
            {
                "role": "system",
                "content": (
                    "You align resume bullets to a job description using ONLY verified facts. "
                    "Never add new technologies, metrics, or alter dates/CGPA/titles. "
                    "Return valid JSON only."
                ),
            },
            {"role": "user", "content": prompt},
        ],
    }
    resp = requests.post(url, headers=headers, json=payload, timeout=timeout)
    resp.raise_for_status()
    data = resp.json()
    return data["choices"][0]["message"]["content"]


def _request_llm_alignment(
    jd_text: str,
    summary: str,
    projects: list[ProjectItem],
    profile: CareerProfile,
) -> tuple[str, dict[str, list[str]], str | None, str | None]:
    """Attempt Gemini Flash then Groq alignment; return (summary, bullets_map, provider, fallback_reason)."""
    load_dotenv(override=False)
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    groq_key = os.getenv("GROQ_API_KEY", "").strip()

    if not gemini_key and not groq_key:
        return summary, {p.id: list(p.bullets) for p in projects}, None, "missing_api_keys"

    prompt_payload = {
        "instruction": (
            "Rewrite the summary and project bullets to emphasize keywords from the JD "
            "using ONLY facts already present in the input. Do NOT invent any skills, "
            "numbers, dates, titles, or CGPA. Return JSON with keys: "
            "'summary' (string) and 'project_bullets' (object mapping project id to list of strings)."
        ),
        "jd_excerpt": jd_text[:3000],
        "current_summary": summary,
        "projects": [{"id": p.id, "name": p.name, "bullets": p.bullets} for p in projects],
    }
    prompt_str = json.dumps(prompt_payload, ensure_ascii=False)

    providers: list[tuple[str, Any]] = []
    if gemini_key:
        gemini_model = os.getenv("GEMINI_MODEL", "gemini-2.0-flash").strip() or "gemini-2.0-flash"
        providers.append(("gemini", lambda: _call_gemini(prompt_str, gemini_key, gemini_model)))
    if groq_key:
        groq_model = os.getenv("GROQ_MODEL", "llama-3.1-8b-instant").strip() or "llama-3.1-8b-instant"
        providers.append(("groq", lambda: _call_groq(prompt_str, groq_key, groq_model)))

    errors: list[str] = []
    for provider_name, caller in providers:
        try:
            raw_text = caller()
            parsed = json.loads(raw_text)
            if not isinstance(parsed, dict):
                errors.append(f"{provider_name}:non_dict_json")
                continue

            new_summary = parsed.get("summary", summary)
            ok, reason = validate_llm_text(str(new_summary), profile)
            if not ok:
                errors.append(f"{provider_name}:summary_{reason}")
                continue

            proj_bullets_raw = parsed.get("project_bullets", {})
            if not isinstance(proj_bullets_raw, dict):
                errors.append(f"{provider_name}:invalid_project_bullets")
                continue

            validated_bullets: dict[str, list[str]] = {}
            all_bullets_ok = True
            for proj in projects:
                candidate_list = proj_bullets_raw.get(proj.id, proj.bullets)
                if not isinstance(candidate_list, list) or not candidate_list:
                    all_bullets_ok = False
                    errors.append(f"{provider_name}:missing_bullets_{proj.id}")
                    break
                cleaned_list: list[str] = []
                for b in candidate_list[: len(proj.bullets)]:
                    b_str = str(b).strip()
                    b_ok, b_reason = validate_llm_text(b_str, profile)
                    if not b_ok:
                        all_bullets_ok = False
                        errors.append(f"{provider_name}:bullet_{proj.id}_{b_reason}")
                        break
                    cleaned_list.append(b_str)
                if not all_bullets_ok:
                    break
                validated_bullets[proj.id] = cleaned_list

            if all_bullets_ok:
                return str(new_summary).strip(), validated_bullets, provider_name, None
        except (requests.RequestException, json.JSONDecodeError, KeyError, IndexError, TypeError, ValueError) as exc:
            errors.append(f"{provider_name}:{type(exc).__name__}")

    return (
        summary,
        {p.id: list(p.bullets) for p in projects},
        None,
        ";".join(errors) if errors else "llm_unavailable",
    )


def build_universal_resume(profile: CareerProfile) -> TailoredResume:
    """Build deterministic Universal 1-Page Resume (no LLM, strict universal flags)."""
    summary = profile.summary_templates.get(
        "universal",
        next(iter(profile.summary_templates.values()), ""),
    )
    education = [e for e in profile.education if e.include_in_universal]
    skill_groups = [
        SkillGroup.model_validate(g.model_dump())
        for g in profile.skill_groups
        if g.include_in_universal
    ]
    projects = [
        ProjectItem.model_validate(p.model_dump())
        for p in profile.projects
        if p.include_in_universal
    ][:3]
    experience = [
        ExperienceItem.model_validate(e.model_dump())
        for e in profile.experience
        if e.include_in_universal
    ]

    return TailoredResume(
        mode="universal",
        target_lane="universal",
        locked_facts=profile.locked_facts,
        summary=summary,
        education=education,
        skill_groups=skill_groups,
        projects=projects,
        experience=experience,
        llm_used=False,
        llm_provider=None,
        fallback_reason=None,
    )


def build_tailored_resume(
    profile: CareerProfile,
    match_result: MatchResult,
    jd_text: str = "",
    use_llm: bool = False,
) -> TailoredResume:
    """Build JD-tailored resume (max 3 projects, lane-filtered skills, optional guarded LLM)."""
    target_lane = match_result.target_lane
    summary = profile.summary_templates.get(
        target_lane,
        profile.summary_templates.get("universal", ""),
    )
    education = list(profile.education)

    # Zero-Bhasad skill filtering: only keep skill groups matching target_lane
    skill_groups = [
        SkillGroup.model_validate(g.model_dump())
        for g in profile.skill_groups
        if target_lane in g.lanes
    ]
    if not skill_groups:
        skill_groups = [
            SkillGroup.model_validate(g.model_dump())
            for g in profile.skill_groups
            if g.include_in_universal
        ]

    # Max 3 JD-matched projects in exact ranked order
    projects: list[ProjectItem] = []
    for pid in match_result.selected_project_ids[:3]:
        proj = profile.project_by_id(pid)
        if proj is not None:
            projects.append(ProjectItem.model_validate(proj.model_dump()))

    # Selected experience
    experience: list[ExperienceItem] = []
    for eid in match_result.selected_experience_ids:
        exp = profile.experience_by_id(eid)
        if exp is not None:
            experience.append(ExperienceItem.model_validate(exp.model_dump()))

    llm_used = False
    llm_provider: str | None = None
    fallback_reason: str | None = None

    if use_llm and projects:
        new_summary, new_bullets, provider, reason = _request_llm_alignment(
            jd_text=jd_text,
            summary=summary,
            projects=projects,
            profile=profile,
        )
        if provider is not None:
            summary = new_summary
            for proj in projects:
                if proj.id in new_bullets:
                    proj.bullets = new_bullets[proj.id]
            llm_used = True
            llm_provider = provider
        else:
            fallback_reason = reason

    # Re-inject locked_facts deterministically after any LLM step
    return TailoredResume(
        mode="tailor",
        target_lane=target_lane,
        locked_facts=profile.locked_facts,
        summary=summary,
        education=education,
        skill_groups=skill_groups,
        projects=projects,
        experience=experience,
        llm_used=llm_used,
        llm_provider=llm_provider,
        fallback_reason=fallback_reason,
    )
