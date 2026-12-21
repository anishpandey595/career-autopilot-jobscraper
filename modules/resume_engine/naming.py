"""Human-readable resume filename helpers."""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timezone

BASE_RESUME_FILENAMES: frozenset[str] = frozenset(
    {
        "Anish_Universal_Resume.pdf",
        "Anish_Tailored_ai_automation.pdf",
        "Anish_Tailored_data_llm_analyst.pdf",
        "Anish_Tailored_ai_video_automation.pdf",
    }
)

_VIDEO_RESUME_RE = re.compile(
    r"\b(?:video|dubbing|subtitl\w*|captions?|ffmpeg|faster-?whisper|whisper|"
    r"remotion|hyperframes|freecut|davinci|capcut|reels?|shorts?|video\s+clip\w*|"
    r"video\s+edit\w*|media\s+pipeline|youtube|lip-?sync|post-?production)\b",
    re.IGNORECASE,
)

_DATA_RESUME_RE = re.compile(
    r"\b(?:data\s+analyst|data\s+scientist|data\s+engineer|analytics|sql|"
    r"abstention|benchmark\w*|llm\s+eval\w*|rag\s+eval\w*|hallucination|"
    r"dataset\w*|json\s+extraction|structured\s+data|power\s+bi|tableau|"
    r"pandas|numpy|etl|data\s+warehouse|data\s+ops|reporting\s+analyst)\b",
    re.IGNORECASE,
)

_AI_AUTOMATION_RESUME_RE = re.compile(
    r"\b(?:ai|llm|rag|agent\w*|automation|automate\w*|gemini|groq|openai|"
    r"anthropic|chatbot\w*|prompt\w*|langchain|langgraph|workflow\w*|"
    r"n8n|zapier|machine\s+learning|ml\s+engineer|ai\s+trainer|coding\s+specialist|"
    r"python\s+(?:engineer|developer|automation|backend)|orchestrator|pydantic)\b",
    re.IGNORECASE,
)

_GENERAL_NON_AI_SWE_RE = re.compile(
    r"\b(?:frontend|front-?end|react|vue|angular|css|html|flutter|dart|android|ios|mobile)\b",
    re.IGNORECASE,
)


def recommend_resume_for_job(
    title: str,
    description: str = "",
    lane: str = "",
) -> tuple[str, str]:
    """Deterministically map a job to one of the 4 ready base resumes.

    Returns (human_readable_label, pdf_filename).
    """
    t = (title or "").strip()
    d = (description or "").strip()[:4000]
    blob = f"{t}\n{d}"
    lane_norm = (lane or "").strip().lower()

    # 1. Title-priority checks (highest precision)
    if _VIDEO_RESUME_RE.search(t) or lane_norm == "video-tech":
        return ("AI Video Automation Resume", "Anish_Tailored_ai_video_automation.pdf")
    if _DATA_RESUME_RE.search(t) or lane_norm == "data-ops":
        return ("Data & LLM Analyst Resume", "Anish_Tailored_data_llm_analyst.pdf")
    if _AI_AUTOMATION_RESUME_RE.search(t):
        return ("AI Automation Resume", "Anish_Tailored_ai_automation.pdf")
    if _GENERAL_NON_AI_SWE_RE.search(t) or lane_norm == "flutter":
        return ("Universal ATS Resume", "Anish_Universal_Resume.pdf")

    # 2. Secondary description signals for generic titles (e.g. "Software Engineer")
    video_hits = len(_VIDEO_RESUME_RE.findall(blob))
    data_hits = len(_DATA_RESUME_RE.findall(blob))
    ai_hits = len(_AI_AUTOMATION_RESUME_RE.findall(blob))

    if video_hits >= 2 and video_hits >= data_hits and video_hits >= ai_hits:
        return ("AI Video Automation Resume", "Anish_Tailored_ai_video_automation.pdf")
    if data_hits >= 2 and data_hits >= ai_hits:
        return ("Data & LLM Analyst Resume", "Anish_Tailored_data_llm_analyst.pdf")
    if ai_hits >= 2:
        return ("AI Automation Resume", "Anish_Tailored_ai_automation.pdf")

    return ("Universal ATS Resume", "Anish_Universal_Resume.pdf")

_NON_ALNUM_RE = re.compile(r"[^A-Za-z0-9]+")


def slugify_component(text: str, max_len: int = 36) -> str:
    """Convert company or role text into a clean underscore-delimited slug."""
    normalized = unicodedata.normalize("NFKD", (text or "").strip())
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii")
    cleaned = _NON_ALNUM_RE.sub("_", ascii_text).strip("_")
    if not cleaned:
        return "Unknown"
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len].rstrip("_")
    return cleaned or "Unknown"


def build_readable_resume_stem(
    company: str,
    role_title: str,
    date_str: str | None = None,
) -> str:
    """Return stem formatted as Anish_Resume__<Company_Slug>__<Role_Slug>__<YYYY-MM-DD>."""
    resolved_date = date_str or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    company_slug = slugify_component(company, max_len=28)
    role_slug = slugify_component(role_title, max_len=40)
    return f"Anish_Resume__{company_slug}__{role_slug}__{resolved_date}"


def build_readable_resume_filename(
    company: str,
    role_title: str,
    date_str: str | None = None,
    ext: str = ".pdf",
) -> str:
    """Return full filename formatted as Anish_Resume__<Company_Slug>__<Role_Slug>__<YYYY-MM-DD>.pdf."""
    stem = build_readable_resume_stem(company=company, role_title=role_title, date_str=date_str)
    suffix = ext if ext.startswith(".") else f".{ext}"
    return f"{stem}{suffix}"
