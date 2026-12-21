"""Deterministic JD parser, red-flag detector, lane classifier, and Smart Router."""

from __future__ import annotations

import re
from typing import Iterable

from modules.resume_engine.schema import (
    CareerProfile,
    MatchResult,
    RoutingDecision,
)

# Compiled red-flag patterns (hard-skip filters)
_RED_FLAG_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "US Only",
        re.compile(
            r"\b(?:u\.?s\.?a?\.?\s*only|united\s+states\s+only|us-based\s+only|"
            r"must\s+be\s+(?:located|based)\s+in\s+(?:the\s+)?(?:us|usa|u\.s\.a?\.|united\s+states))\b",
            re.IGNORECASE,
        ),
    ),
    (
        "US Citizen",
        re.compile(
            r"\b(?:u\.?s\.?\s*citizens?(?:hip)?|united\s+states\s+citizens?(?:hip)?|"
            r"green\s+card\s+only|security\s+clearance|itar\s+restricted)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "5+ years",
        re.compile(
            r"\b(?:(?:5|6|7|8|9|10)\+\s*(?:years?|yrs?)|"
            r"(?:minimum|at\s+least)\s+(?:5|6|7|8|9|10)\s*(?:years?|yrs?))\b",
            re.IGNORECASE,
        ),
    ),
    (
        "Unpaid",
        re.compile(
            r"\b(?:unpaid|no\s+compensation|volunteer\s+only|zero\s+stipend)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "BPO/Sales",
        re.compile(
            r"\b(?:bpo|telecalling|cold\s+calling|telesales|voice\s+process|"
            r"call\s+center|outbound\s+sales(?:\s+executive)?|"
            r"account\s+executive|inside\s+sales|own\s+quota|"
            r"product\s+marketing|partner\s+marketing|marketing\s+copywriter|"
            r"deal\s+operations|billing\s+operations|marketplace\s+operations|"
            r"operations\s+specialist|service\s+desk|help\s+desk|"
            r"network\s+administrator|iam\s+engineer|corporate\s+it|it\s+engineer|"
            r"payroll|recruiter|human\s+resources|customer\s+success|"
            r"ads?\s+quality\s+rater|search\s+quality\s+rater|quality\s+rater|"
            r"office\s+assistant|virtual\s+assistant|administrative\s+assistant|"
            r"admin\s+assistant|executive\s+assistant|"
            r"freelance\s+writer|content\s+writer|technical\s+writer|"
            r"smart\s+contract|solidity|blockchain|web3|defi|"
            r"iapwe|coalition\s+technologies|"
            r"community\s*(?:&|and)\s*belonging|community\s+partner|candidate\s+experience|"
            r"people\s+partner|talent\s+partner|social\s+media\s+manager|"
            r"product\s+manager|project\s+manager|program\s+manager|"
            r"welsh|language\s+specialist|audio\s+specialist)\b|"
            r"\(\s*remote\s*,\s*(?:latam|emea|us|usa|uk|eu|europe|canada)\s*\)",
            re.IGNORECASE,
        ),
    ),
]

_LANE_SIGNALS: dict[str, tuple[str, ...]] = {
    "video-tech": (
        "faster-whisper",
        "whisper",
        "ffmpeg",
        "libx264",
        "remotion",
        "hyperframes",
        "freecut",
        "davinci resolve",
        "capcut",
        "reels",
        "shorts",
        "video editing",
        "video clipping",
        "clipping",
        "captions",
        "subtitles",
        "media pipeline",
    ),
    "data-ops": (
        "abstention",
        "benchmark",
        "llm evaluation",
        "rag evaluation",
        "evaluation",
        "hallucination",
        "data analyst",
        "sql",
        "dataset",
        "analytics",
        "precision",
        "recall",
        "json extraction",
        "structured data",
    ),
    "flutter": (
        "flutter",
        "dart",
        "firebase",
        "firestore",
        "android",
        "notificationlistenerservice",
        "mobile app",
        "upi",
        "sms",
        "gpay",
    ),
    "ai-dev": (
        "python",
        "llm",
        "rag",
        "ai",
        "gemini",
        "groq",
        "api",
        "rest api",
        "automation",
        "chatbot",
        "prompt",
        "pydantic",
        "pytest",
        "git",
        "byok",
        "workflow",
    ),
}

_NICHE_LANES = {"video-tech", "data-ops", "flutter"}

# Common industry tech keywords to surface in missing_keywords if JD asks for them
# and they are not in the candidate's verified profile.
_EXTERNAL_TECH_VOCAB: tuple[str, ...] = (
    "kubernetes",
    "terraform",
    "docker",
    "aws",
    "azure",
    "gcp",
    "pytorch",
    "tensorflow",
    "snowflake",
    "spark",
    "kafka",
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
    "next.js",
    "postgresql",
    "mongodb",
    "redis",
)

# Limit JD scan size to prevent pathological latency on huge blobs, while still
# scanning up to 100 KB deterministically.
_MAX_JD_CHARS = 100_000


def _contains_term(text_lower: str, term: str) -> bool:
    """Match a keyword/phrase safely with word-like boundaries."""
    escaped = re.escape(term.lower())
    pattern = rf"(?<![a-z0-9]){escaped}(?![a-z0-9])"
    return re.search(pattern, text_lower) is not None


def detect_red_flags(jd_text: str) -> list[str]:
    """Return list of triggered hard red-flag labels."""
    if not jd_text or not jd_text.strip():
        return []
    sample = jd_text[:_MAX_JD_CHARS]
    found: list[str] = []
    for label, pattern in _RED_FLAG_PATTERNS:
        if pattern.search(sample):
            found.append(label)
    return found


def _collect_profile_keywords(profile: CareerProfile) -> list[str]:
    """Collect deduplicated lowercase keywords from skills, projects, and experience."""
    seen: set[str] = set()
    ordered: list[str] = []

    def _add(items: Iterable[str]) -> None:
        for item in items:
            norm = item.strip().lower()
            if norm and norm not in seen:
                seen.add(norm)
                ordered.append(norm)

    for group in profile.skill_groups:
        _add(group.items)
    for proj in profile.projects:
        _add(proj.keywords)
    for exp in profile.experience:
        _add(exp.keywords)
    return ordered


def match_jd(jd_text: str, profile: CareerProfile) -> MatchResult:
    """Analyze a job description against CareerProfile and route deterministically."""
    cleaned = (jd_text or "").strip()[:_MAX_JD_CHARS]
    if not cleaned:
        universal_proj_ids = [
            p.id for p in profile.projects if p.include_in_universal
        ][:3]
        pruned = [p.id for p in profile.projects if p.id not in universal_proj_ids]
        universal_exp_ids = [
            e.id for e in profile.experience if e.include_in_universal
        ]
        return MatchResult(
            score=0,
            decision=RoutingDecision.USE_UNIVERSAL,
            target_lane="ai-dev",
            detected_lanes=[],
            red_flags=[],
            matched_keywords=[],
            missing_keywords=[],
            selected_project_ids=universal_proj_ids,
            pruned_project_ids=pruned,
            selected_experience_ids=universal_exp_ids,
            reasoning="Empty job description; defaulting to Universal Resume.",
        )

    text_lower = cleaned.lower()
    red_flags = detect_red_flags(cleaned)

    # 1. Lane detection
    lane_hits: dict[str, int] = {}
    for lane, signals in _LANE_SIGNALS.items():
        hits = sum(1 for sig in signals if _contains_term(text_lower, sig))
        if hits > 0:
            lane_hits[lane] = hits

    lane_priority = {"video-tech": 4, "data-ops": 3, "flutter": 2, "ai-dev": 1}
    if lane_hits:
        detected_lanes = sorted(
            lane_hits.keys(),
            key=lambda l: (lane_hits[l], lane_priority.get(l, 0)),
            reverse=True,
        )
        target_lane = detected_lanes[0]
    else:
        detected_lanes = []
        target_lane = "ai-dev"

    # 2. Keyword matching
    profile_keywords = _collect_profile_keywords(profile)
    matched_keywords = sorted(
        kw for kw in profile_keywords if _contains_term(text_lower, kw)
    )

    known_skills_lower = profile.all_known_skills()
    missing_keywords = sorted(
        tech
        for tech in _EXTERNAL_TECH_VOCAB
        if _contains_term(text_lower, tech)
        and tech not in known_skills_lower
        and not any(tech in sk for sk in known_skills_lower)
    )

    # 3. Project scoring & top-3 selection (Zero-Bhasad rule)
    proj_scores: list[tuple[float, str]] = []
    for proj in profile.projects:
        kw_hits = sum(1 for kw in proj.keywords if _contains_term(text_lower, kw))
        lane_bonus = 15.0 if target_lane in proj.lanes else 0.0
        secondary_bonus = sum(
            5.0 for dl in detected_lanes[1:] if dl in proj.lanes
        )
        total = kw_hits * 10.0 + lane_bonus + secondary_bonus + (proj.priority / 20.0)
        proj_scores.append((total, proj.id))

    proj_scores.sort(key=lambda item: item[0], reverse=True)
    selected_project_ids = [pid for _, pid in proj_scores[:3]]
    pruned_project_ids = [pid for _, pid in proj_scores[3:]]

    # 4. Experience selection
    selected_experience_ids: list[str] = []
    for exp in profile.experience:
        exp_kw_hits = sum(1 for kw in exp.keywords if _contains_term(text_lower, kw))
        if exp.include_in_universal or target_lane in exp.lanes or exp_kw_hits >= 2:
            selected_experience_ids.append(exp.id)

    # 5. Deterministic 0-100 match score
    kw_score = min(70, len(matched_keywords) * 6)
    top_lane_hits = lane_hits.get(target_lane, 0)
    lane_score = 15 if top_lane_hits >= 3 else (10 if top_lane_hits >= 1 else 0)
    top_proj_score = proj_scores[0][0] if proj_scores else 0.0
    proj_bonus = 15 if top_proj_score >= 30.0 else (8 if top_proj_score >= 15.0 else 0)
    missing_penalty = min(20, len(missing_keywords) * 5)

    raw_score = kw_score + lane_score + proj_bonus - missing_penalty
    score = max(0, min(100, raw_score))

    # 6. Smart Router decision
    if red_flags:
        decision = RoutingDecision.SKIP_RED_FLAG
        reasoning = f"Hard red flag(s) detected: {', '.join(red_flags)}."
    elif score >= 80 or (target_lane in _NICHE_LANES and lane_hits.get(target_lane, 0) >= 2):
        decision = RoutingDecision.GENERATE_SPECIFIC
        reasoning = (
            f"Strong match (score={score}, lane={target_lane}); "
            "generating tailored 1-page resume."
        )
    else:
        decision = RoutingDecision.USE_UNIVERSAL
        reasoning = (
            f"Moderate/generic match (score={score}, lane={target_lane}); "
            "routing to Universal 1-page resume."
        )

    return MatchResult(
        score=score,
        decision=decision,
        target_lane=target_lane,
        detected_lanes=detected_lanes,
        red_flags=red_flags,
        matched_keywords=matched_keywords,
        missing_keywords=missing_keywords,
        selected_project_ids=selected_project_ids,
        pruned_project_ids=pruned_project_ids,
        selected_experience_ids=selected_experience_ids,
        reasoning=reasoning,
    )
