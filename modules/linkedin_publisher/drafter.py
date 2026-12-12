"""Anti-slop Builder-Style LinkedIn post drafter + mandatory public secret-leak blocker."""

from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import datetime, timezone

import requests
from dotenv import load_dotenv

from modules.linkedin_publisher.models import PostDraft, ProjectContext

# Mandatory secret-leak patterns (hard-rejected before any post can be saved/published)
_SECRET_LEAK_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("Google/Gemini API Key", re.compile(r"AIza[0-9A-Za-z\-_]{20,}")),
    ("Groq API Key", re.compile(r"gsk_[0-9A-Za-z]{20,}")),
    ("OpenAI/Generic sk- Key", re.compile(r"\bsk-[0-9A-Za-z\-_]{20,}")),
    ("GitHub PAT", re.compile(r"\b(?:ghp|gho|ghu|ghs)_[0-9A-Za-z]{20,}")),
    ("NVIDIA API Key", re.compile(r"\bnvapi-[0-9A-Za-z\-_]{20,}")),
    ("Bearer Token", re.compile(r"\bBearer\s+[A-Za-z0-9\-._~+/]{16,}=*", re.IGNORECASE)),
    ("Private Key Block", re.compile(r"-----BEGIN\s+[A-Z\s]*PRIVATE KEY-----")),
    ("Windows Local Path", re.compile(r"[A-Za-z]:[/\\]Users[/\\]", re.IGNORECASE)),
    (
        "Personal Phone Number",
        re.compile(r"(?:\+\d{1,3}[\s\-]?)?\b\d{5}[\s\-]?\d{5}\b|\+\d{1,3}[\s\-]\d{7,12}"),
    ),
]

_SLOP_OPENERS: tuple[str, ...] = (
    "i am thrilled to announce",
    "i'm thrilled to announce",
    "thrilled to announce",
    "i am delighted to share",
    "delighted to share",
    "i am excited to share",
    "i'm excited to share",
    "excited to share",
    "i am humbled to",
    "honored to announce",
    "big news!",
)

_URL_RE = re.compile(r"https?://\S+")
_EMOJI_RE = re.compile(
    "[\U0001F300-\U0001FAFF\U00002600-\U000027BF]",
    flags=re.UNICODE,
)


class SecretLeakError(ValueError):
    """Raised when a draft or comment contains secrets, local paths, or phone numbers."""


class AntiSlopError(ValueError):
    """Raised when a draft violates anti-slop or length constraints."""


def validate_public_draft(post_text: str, first_comment_text: str = "") -> None:
    """Hard-reject any draft or comment containing API keys, Bearer tokens, C:\\Users\\ paths, or phone numbers."""
    combined = f"{post_text}\n{first_comment_text}"
    for label, pattern in _SECRET_LEAK_PATTERNS:
        if pattern.search(combined):
            raise SecretLeakError(f"Blocked public draft: detected {label}.")


def count_emojis(text: str) -> int:
    """Count Unicode emojis in text."""
    return len(_EMOJI_RE.findall(text or ""))


def has_slop_opener(text: str) -> bool:
    """Check if text starts with or contains cliché LinkedIn slop openers."""
    low = (text or "").strip().lower()
    return any(low.startswith(op) or f"\n{op}" in low for op in _SLOP_OPENERS)


def _strip_slop_openers(text: str) -> str:
    cleaned = text.strip()
    for op in _SLOP_OPENERS:
        if cleaned.lower().startswith(op):
            cleaned = cleaned[len(op) :].lstrip(" :,-!.\n")
            if cleaned:
                cleaned = cleaned[0].upper() + cleaned[1:]
    return cleaned


def _extract_urls_to_comment(post_text: str, base_comment: str) -> tuple[str, str]:
    """Strip external URLs from post_text and append them to first_comment_text."""
    found_urls = _URL_RE.findall(post_text)
    cleaned_post = _URL_RE.sub("", post_text)
    cleaned_post = re.sub(r"[ \t]{2,}", " ", cleaned_post)
    cleaned_post = re.sub(r"\n{3,}", "\n\n", cleaned_post).strip()

    comment_parts = [base_comment.strip()] if base_comment.strip() else []
    for u in found_urls:
        if u not in "\n".join(comment_parts):
            comment_parts.append(u)
    return cleaned_post, "\n".join(comment_parts).strip()


def _build_deterministic_post(ctx: ProjectContext) -> tuple[str, str, list[str]]:
    """Build crisp first-person Builder-Style post + first comment + hashtags."""
    hashtags = ["#BuildInPublic", "#Python", "#AIEngineering"]
    low_stack = " ".join(ctx.stack).lower()
    if "flutter" in low_stack:
        hashtags.append("#Flutter")
    elif "rag" in low_stack or "llm" in low_stack:
        hashtags.append("#LLM")
    else:
        hashtags.append("#SoftwareEngineering")
    hashtags = hashtags[:5]

    b1 = ctx.bullets[0] if len(ctx.bullets) > 0 else f"Built {ctx.name} to solve a real workflow bottleneck."
    b2 = ctx.bullets[1] if len(ctx.bullets) > 1 else "Designed for deterministic local-first execution before cloud escalation."
    b3 = ctx.bullets[2] if len(ctx.bullets) > 2 else "Verified end-to-end with automated tests and strict secret hygiene."

    stack_line = ", ".join(ctx.stack[:6]) if ctx.stack else "Python"
    hook = f"Most tools break when offline or under rate limits — so I built {ctx.name}."

    post_lines = [
        hook,
        "",
        "What was built:",
        f"- {b1}",
        f"- {b2}",
        "",
        f"Stack & architecture ({stack_line}):",
        f"- {b3}",
        "",
        "Takeaway:",
        "Deterministic local rules + clean fallback paths beat brittle wrappers every time.",
        "",
        " ".join(hashtags),
    ]
    post_text = "\n".join(post_lines)

    comment_lines: list[str] = []
    if ctx.live_url:
        comment_lines.append(f"Live demo: {ctx.live_url}")
    if ctx.github_url:
        comment_lines.append(f"Source & repo: {ctx.github_url}")
    if not comment_lines:
        comment_lines.append("Happy to share architecture details in the replies.")
    first_comment = "\n".join(comment_lines)

    return post_text, first_comment, hashtags


def _call_llm_for_post(
    ctx: ProjectContext,
    base_post: str,
    timeout: float = 12.0,
) -> tuple[str | None, str | None, str | None]:
    """Optional Gemini Flash -> Groq fallback to polish builder post; returns (text, provider, fallback_reason)."""
    load_dotenv(override=False)
    gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
    groq_key = os.getenv("GROQ_API_KEY", "").strip()
    if not gemini_key and not groq_key:
        return None, None, "missing_api_keys"

    prompt = (
        "Rewrite this LinkedIn builder post in crisp first-person style: "
        "Hook/Problem -> What Was Built -> Stack & Architecture -> Takeaways. "
        "Rules: NO cliché openers ('I am thrilled/excited/delighted to announce'), "
        "max 4 emojis, NO external URLs in post body, NO fabricated metrics, max 2500 chars. "
        f"Project: {ctx.name} ({ctx.subtitle}). Draft:\n{base_post}"
    )

    if gemini_key:
        model = os.getenv("GEMINI_MODEL", "gemini-2.0-flash").strip() or "gemini-2.0-flash"
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={gemini_key}"
        try:
            resp = requests.post(
                url,
                json={"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"temperature": 0.3}},
                timeout=timeout,
            )
            resp.raise_for_status()
            text = resp.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
            return text, "gemini", None
        except (requests.RequestException, KeyError, IndexError, ValueError, TypeError) as gem_exc:
            gem_err = f"gemini:{type(gem_exc).__name__}"
        else:
            gem_err = ""
    else:
        gem_err = "gemini:no_key"

    if groq_key:
        model = os.getenv("GROQ_MODEL", "llama-3.1-8b-instant").strip() or "llama-3.1-8b-instant"
        try:
            resp = requests.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {groq_key}", "Content-Type": "application/json"},
                json={
                    "model": model,
                    "temperature": 0.3,
                    "messages": [{"role": "user", "content": prompt}],
                },
                timeout=timeout,
            )
            resp.raise_for_status()
            text = resp.json()["choices"][0]["message"]["content"].strip()
            return text, "groq", None
        except (requests.RequestException, KeyError, IndexError, ValueError, TypeError) as groq_exc:
            return None, None, f"{gem_err};groq:{type(groq_exc).__name__}"

    return None, None, gem_err


def create_post_draft(
    ctx: ProjectContext,
    image_path: str | None = None,
    use_llm: bool = False,
) -> PostDraft:
    """Generate a validated, anti-slop, secret-free PostDraft from ProjectContext."""
    base_post, base_comment, hashtags = _build_deterministic_post(ctx)
    post_text = base_post
    llm_used = False
    llm_provider: str | None = None
    fallback_reason: str | None = None

    if use_llm:
        llm_text, provider, err = _call_llm_for_post(ctx, base_post)
        if llm_text and provider:
            candidate = _strip_slop_openers(llm_text)
            if (
                not has_slop_opener(candidate)
                and count_emojis(candidate) <= 6
                and len(candidate) <= 3000
            ):
                try:
                    validate_public_draft(candidate, base_comment)
                    post_text = candidate
                    llm_used = True
                    llm_provider = provider
                except SecretLeakError as sec_exc:
                    fallback_reason = f"{provider}:{sec_exc}"
            else:
                fallback_reason = f"{provider}:anti_slop_or_length_rejected"
        else:
            fallback_reason = err

    post_text = _strip_slop_openers(post_text)
    post_text, first_comment = _extract_urls_to_comment(post_text, base_comment)

    if len(post_text) > 3000:
        post_text = post_text[:2997].rstrip() + "..."
    if len(first_comment) > 1250:
        first_comment = first_comment[:1247].rstrip() + "..."

    if count_emojis(post_text) > 6:
        raise AntiSlopError("Post exceeds maximum of 6 emojis.")
    if has_slop_opener(post_text):
        raise AntiSlopError("Post contains a cliché slop opener.")

    # Mandatory Public Draft Secret-Leak Blocker
    validate_public_draft(post_text, first_comment)

    content_hash = hashlib.sha256(
        f"{ctx.project_id}|{post_text}|{first_comment}".encode("utf-8")
    ).hexdigest()

    return PostDraft(
        project_id=ctx.project_id,
        project_name=ctx.name,
        post_text=post_text,
        first_comment_text=first_comment,
        hashtags=hashtags,
        image_path=image_path,
        content_hash=content_hash,
        llm_used=llm_used,
        llm_provider=llm_provider,
        fallback_reason=fallback_reason,
        created_at=datetime.now(timezone.utc).isoformat(),
    )
