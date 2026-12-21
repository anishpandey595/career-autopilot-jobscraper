"""Precision geo/seniority/junk hard filters, foreign-remote/AI boosts, and salary normalizer."""

from __future__ import annotations

import re
from datetime import datetime, timezone

from modules.job_radar.models import FilterDecision, JobPosting

# Hard geo-lock & citizenship patterns (never match "US timezone overlap welcome")
_GEO_KILL_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "US Only",
        re.compile(
            r"\b(?:u\.?s\.?a?\.?\s*only|united\s+states\s+only|us-based\s+only|"
            r"must\s+be\s+(?:located|based)\s+in\s+(?:the\s+)?(?:us|usa|u\.s\.a?\.|united\s+states)|"
            r"must\s+reside\s+in\s+(?:the\s+)?(?:us|usa|u\.s\.a?\.|united\s+states)|"
            r"only\s+available\s+in\s+(?:the\s+)?(?:us|usa|u\.s\.a?\.|united\s+states))\b",
            re.IGNORECASE,
        ),
    ),
    (
        "US Citizen / Work Auth",
        re.compile(
            r"\b(?:u\.?s\.?\s*citizens?(?:hip)?|united\s+states\s+citizens?(?:hip)?|"
            r"green\s+card\s+(?:only|required)|security\s+clearance|"
            r"u\.?s\.?\s*work\s+authorization\s+required|"
            r"authorized\s+to\s+work\s+in\s+(?:the\s+)?(?:us|u\.s\.|united\s+states)\s+without\s+sponsorship)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "Region Lock (UK/EU/Canada)",
        re.compile(
            r"\b(?:must\s+reside\s+in\s+(?:the\s+)?(?:uk|u\.k\.|eu|europe|canada|spain|netherlands|philippines|latam|emea)|"
            r"(?:uk|u\.k\.|eu|europe|canada|north\s+america|spain|netherlands|philippines|latam|emea)\s+only)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "On-site Only",
        re.compile(
            r"\b(?:on-?site\s+only|in-?office\s+only|no\s+remote)\b",
            re.IGNORECASE,
        ),
    ),
]

# Explicit non-India locations checked strictly against location/remote_scope field
# (NEVER overridden by generic words like "worldwide" in job description body).
_EXPLICIT_NON_INDIA_LOC_RE = re.compile(
    r"\b(?:usa|u\.s\.a?\.?|united\s+states|us\s+only|"
    r"new\s+york|san\s+francisco|los\s+angeles|austin|seattle|boston|chicago|miami|denver|atlanta|"
    r"california|texas|florida|virginia|massachusetts|washington\s+dc|"
    r"uk|u\.k\.|united\s+kingdom|london|england|scotland|manchester|ireland|dublin|"
    r"eu|europe|emea|germany|berlin|munich|france|paris|spain|madrid|barcelona|"
    r"netherlands|amsterdam|poland|warsaw|portugal|lisbon|italy|milan|rome|"
    r"sweden|stockholm|norway|denmark|finland|switzerland|zurich|belgium|austria|vienna|czech|romania|"
    r"canada|toronto|vancouver|montreal|north\s+america|"
    r"latam|latin\s+america|south\s+america|brazil|mexico|argentina|colombia|chile|"
    r"philippines|manila|oceania|australia|sydney|melbourne|new\s+zealand|"
    r"japan|tokyo|korea|israel|tel\s+aviv|south\s+africa|nigeria|kenya)\b",
    re.IGNORECASE,
)
_EXPLICIT_LOC_STATE_CODE_RE = re.compile(r",\s*(?:NY|CA|TX|WA|MA|IL|FL|VA|CO|GA|NC|NJ|PA)\b")

_LOC_FIELD_INDIA_OR_GLOBAL_RE = re.compile(
    r"\b(?:india|worldwide|global|work\s+from\s+anywhere|anywhere\s+in\s+the\s+world|"
    r"everywhere|apac|international|asia)\b",
    re.IGNORECASE,
)

# Non-target Corporate Sales / Marketing / Ops / IT / Admin / HR titles
_NON_TARGET_TITLE_RE = re.compile(
    r"\b(?:sales|account\s+executive|inside\s+sales|own\s+quota|quota|outbound\s+sales|"
    r"business\s+development\s+rep(?:resentative)?|bdr|sdr|pre-?sales|post-?sales|"
    r"product\s+marketing|partner\s+marketing|growth\s+marketing|content\s+marketing|"
    r"marketing\s+manager|marketing\s+copywriter|copywriter|brand\s+marketing|email\s+marketing|"
    r"deal\s+operations|billing\s+operations|marketplace\s+operations|"
    r"operations\s+specialist|operations\s+manager|revenue\s+ops|revops|"
    r"service\s+desk|help\s+desk|network\s+administrator|network\s+admin|"
    r"iam\s+engineer|corporate\s+it|it\s+engineer|it\s+support|desktop\s+support|"
    r"payroll|recruiter|talent\s+acquisition|human\s+resources|people\s+ops|"
    r"customer\s+success|graphic\s+designer|artist)\b",
    re.IGNORECASE,
)

_HARDWARE_AND_COMP_KILL_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "Mac-only",
        re.compile(
            r"\b(?:must\s+own\s+a\s+macbook|macbook\s+required|macos\s+required|"
            r"mac\s+only|apple\s+silicon\s+required)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "Unpaid / Commission-only",
        re.compile(
            r"\b(?:unpaid|no\s+compensation|volunteer\s+only|zero\s+stipend|"
            r"commission\s+only|100%\s+commission)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "BPO / Sales / Cold Calling",
        re.compile(
            r"\b(?:bpo|telecalling|cold\s+calling|telesales|voice\s+process|"
            r"call\s+center|outbound\s+sales)\b",
            re.IGNORECASE,
        ),
    ),
]

_SENIOR_TITLE_RE = re.compile(
    r"\b(?:senior|sr\.?|staff|principal|director|vp|vice\s+president|head\s+of|architect)\b",
    re.IGNORECASE,
)

_SENIOR_YEARS_RE = re.compile(
    r"\b(?:(?:3|4|5|6|7|8|9|10)\+\s*(?:years?|yrs?)|"
    r"(?:minimum|at\s+least)\s+(?:3|4|5|6|7|8|9|10)\s*(?:years?|yrs?)|"
    r"(?:3|4|5)\s*-\s*(?:5|6|7|8|10)\s*(?:years?|yrs?))\b",
    re.IGNORECASE,
)

_GLOBAL_FRIENDLY_RE = re.compile(
    r"\b(?:worldwide|global\s+remote|work\s+from\s+anywhere|anywhere|"
    r"async|apac|india|international|everywhere|remote\s*-\s*global)\b",
    re.IGNORECASE,
)

_AI_BOOST_TERMS: tuple[str, ...] = (
    "ai",
    "llm",
    "rag",
    "python",
    "gemini",
    "groq",
    "agent",
    "automation",
    "faster-whisper",
    "remotion",
    "hyperframes",
    "flutter",
    "prompt",
    "chatbot",
)

_SALARY_USD_RANGE_RE = re.compile(
    r"(?:\$|usd\s*)\s*(\d[\d,]*(?:\.\d+)?)\s*(k)?\s*(?:-|to|–)\s*(?:\$|usd\s*)?\s*(\d[\d,]*(?:\.\d+)?)\s*(k)?(?:\s*/?\s*(hr|hour|yr|year|mo|month))?",
    re.IGNORECASE,
)
_SALARY_USD_SINGLE_RE = re.compile(
    r"(?:\$|usd\s*)\s*(\d[\d,]*(?:\.\d+)?)\s*(k)?\s*(\+)?(?:\s*/?\s*(hr|hour|yr|year|mo|month))?",
    re.IGNORECASE,
)
_SALARY_INR_RE = re.compile(
    r"(?:₹|inr\s*|rs\.?\s*)\s*(\d[\d,]*(?:\.\d+)?)\s*(lpa|lac|lakhs?|k)?(?:\s*(?:-|to|–)\s*(?:₹|inr\s*)?\s*(\d[\d,]*(?:\.\d+)?)\s*(lpa|lac|lakhs?|k)?)?",
    re.IGNORECASE,
)


def normalize_salary(raw: str | None) -> str:
    """Normalize USD/INR/hourly salary strings cleanly; default to 'Not Disclosed'."""
    text = (raw or "").strip()
    if not text or text.lower() in {"not disclosed", "n/a", "na", "none", "undisclosed", "competitive"}:
        return "Not Disclosed"

    m_inr = _SALARY_INR_RE.search(text)
    if m_inr:
        v1 = m_inr.group(1).replace(",", "")
        u1 = (m_inr.group(2) or "").upper()
        v2 = m_inr.group(3)
        u2 = (m_inr.group(4) or u1).upper()
        if v2:
            v2 = v2.replace(",", "")
            unit = f" {u2}" if u2 else ""
            return f"INR {v1}-{v2}{unit}".strip()
        unit = f" {u1}" if u1 else ""
        return f"INR {v1}{unit}".strip()

    m_range = _SALARY_USD_RANGE_RE.search(text)
    if m_range:
        v1 = m_range.group(1).replace(",", "")
        k1 = "k" if m_range.group(2) else ""
        v2 = m_range.group(3).replace(",", "")
        k2 = "k" if m_range.group(4) else k1
        period = (m_range.group(5) or "").lower()
        suffix = "/hr" if period in {"hr", "hour"} else ("/mo" if period in {"mo", "month"} else "")
        return f"${v1}{k1}-${v2}{k2}{suffix}"

    m_single = _SALARY_USD_SINGLE_RE.search(text)
    if m_single:
        v1 = m_single.group(1).replace(",", "")
        k1 = "k" if m_single.group(2) else ""
        plus = "+" if m_single.group(3) else ""
        period = (m_single.group(4) or "").lower()
        suffix = "/hr" if period in {"hr", "hour"} else ("/mo" if period in {"mo", "month"} else "")
        return f"${v1}{k1}{plus}{suffix}"

    return text[:60]


def _compute_freshness_boost(published_at: str) -> int:
    """Return +10 for <=3 days old, +5 for <=7 days old, 0 otherwise."""
    raw = (published_at or "").strip()
    if not raw:
        return 0
    try:
        iso = raw.replace("Z", "+00:00")
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        age_days = (datetime.now(timezone.utc) - dt).days
        if age_days <= 3:
            return 10
        if age_days <= 7:
            return 5
    except ValueError:
        return 0
    return 0


def evaluate_job(job: JobPosting) -> FilterDecision:
    """Evaluate a JobPosting against hard auto-killers and foreign-remote/AI boosts."""
    title = job.title or ""
    loc_raw = (job.location or "").strip()
    scope_raw = (job.remote_scope or "").strip()
    loc_and_scope = f"{loc_raw} {scope_raw}".strip()
    full_text = f"{title}\n{loc_and_scope}\n{job.description}"

    kill_reasons: list[str] = []

    for label, pattern in _GEO_KILL_PATTERNS:
        if pattern.search(full_text):
            kill_reasons.append(label)

    # Strict location precedence: explicit non-India location in location (or fallback remote_scope)
    # is HARD-BLOCKED even if remote_scope/description mentions "worldwide" / "anywhere".
    loc_raw_has_global_or_india = bool(_LOC_FIELD_INDIA_OR_GLOBAL_RE.search(loc_raw))
    scope_raw_has_global_or_india = bool(_LOC_FIELD_INDIA_OR_GLOBAL_RE.search(scope_raw))
    loc_raw_has_non_india = bool(
        _EXPLICIT_NON_INDIA_LOC_RE.search(loc_raw)
        or _EXPLICIT_LOC_STATE_CODE_RE.search(loc_raw)
    )
    scope_raw_has_non_india = bool(
        _EXPLICIT_NON_INDIA_LOC_RE.search(scope_raw)
        or _EXPLICIT_LOC_STATE_CODE_RE.search(scope_raw)
    )
    loc_field_has_non_india = (
        (loc_raw_has_non_india and not loc_raw_has_global_or_india)
        or (not loc_raw and scope_raw_has_non_india and not scope_raw_has_global_or_india)
    )
    if not loc_raw_has_non_india and scope_raw_has_non_india and not scope_raw_has_global_or_india:
        loc_field_has_non_india = True

    loc_field_has_global_or_india = (
        loc_raw_has_global_or_india
        or (not loc_raw_has_non_india and scope_raw_has_global_or_india)
    )

    if loc_field_has_non_india:
        target_loc_text = loc_raw if loc_raw_has_non_india else scope_raw
        if re.search(r"\b(?:usa|u\.s\.a?\.?|united\s+states|us\s+only)\b", target_loc_text, re.IGNORECASE) or _EXPLICIT_LOC_STATE_CODE_RE.search(target_loc_text):
            kill_reasons.append("US Only")
        else:
            kill_reasons.append("Region Lock (Non-India Location)")

    # Pure location field equal to just "US" / "United States" / "USA" without India/Worldwide in location field
    loc_lower = loc_and_scope.lower()
    pure_us_loc = any(
        re.fullmatch(r"\s*(?:usa|u\.s\.a?\.?|united\s+states|us)\s*", (val or "").lower())
        for val in (job.location, job.remote_scope)
    )
    if pure_us_loc and not loc_raw_has_global_or_india:
        if "US Only" not in kill_reasons:
            kill_reasons.append("US Only")

    for label, pattern in _HARDWARE_AND_COMP_KILL_PATTERNS:
        if pattern.search(full_text):
            kill_reasons.append(label)

    if _NON_TARGET_TITLE_RE.search(title):
        kill_reasons.append("Non-Target Role (Sales/Marketing/Ops/IT)")

    if _SENIOR_TITLE_RE.search(title):
        kill_reasons.append("Seniority (Title)")
    if _SENIOR_YEARS_RE.search(full_text):
        kill_reasons.append("Seniority (3+ years)")

    # Deduplicate kill_reasons preserving order
    deduped_kills = list(dict.fromkeys(kill_reasons))

    # Boosts & strict remote_scope display (never override explicit non-India loc_raw with "Worldwide")
    if loc_field_has_non_india:
        remote_scope = loc_raw or scope_raw or "Restricted"
        foreign_remote_boost = 0
    elif "india" in loc_lower or "apac" in loc_lower or "worldwide" in loc_lower:
        remote_scope = scope_raw if scope_raw and scope_raw != "Unknown" else (loc_raw or "Worldwide / Global Remote")
        foreign_remote_boost = 15
    elif loc_field_has_global_or_india:
        remote_scope = "Worldwide / Global Remote"
        foreign_remote_boost = 15
    else:
        foreign_remote_boost = 15 if _GLOBAL_FRIENDLY_RE.search(full_text) else 0
        remote_scope = scope_raw if scope_raw and scope_raw != "Unknown" else (loc_raw or "Remote")

    text_lower = full_text.lower()
    ai_hits = sum(
        1
        for term in _AI_BOOST_TERMS
        if re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", text_lower)
    )
    ai_boost = min(20, ai_hits * 4)
    freshness_boost = _compute_freshness_boost(job.published_at)
    salary_norm = normalize_salary(job.salary_raw)

    return FilterDecision(
        passed=len(deduped_kills) == 0,
        kill_reasons=deduped_kills,
        foreign_remote_boost=foreign_remote_boost,
        ai_boost=ai_boost,
        freshness_boost=freshness_boost,
        remote_scope=remote_scope,
        salary_normalized=salary_norm,
    )
