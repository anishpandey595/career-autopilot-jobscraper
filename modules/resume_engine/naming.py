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
