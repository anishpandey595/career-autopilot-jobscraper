"""Precision allowlist geo-filter, role/company/seniority hard filters, score gates, and salary normalizer."""

from __future__ import annotations

import re
from datetime import datetime, timezone

from urllib.parse import urlparse

from modules.job_radar.models import FilterDecision, JobPosting

MIN_MATCH_SCORE = 65

# Strict Paid / Paywalled Job-Seeker Board URL Blocklist (subdomain-safe match)
_PAID_OR_PAYWALLED_APPLY_DOMAINS: tuple[str, ...] = (
    "weworkremotely.com",
    "remoteok.com",
    "remoteok.io",
    "flexjobs.com",
    "virtualvocations.com",
    "remote.co",
    "theladders.com",
    "jobleads.com",
    "dynamitejobs.com",
    "nodesk.co",
    "justremote.co",
    "workingnotworking.com",
)


def is_free_to_apply_url(url: str | None) -> bool:
    """Return False if url belongs to any paid/paywalled seeker board domain or subdomain."""
    raw = (url or "").strip()
    if not raw:
        return True
    try:
        parsed = urlparse(raw if "://" in raw else f"https://{raw}")
        host = (parsed.hostname or "").lower().rstrip(".")
    except ValueError:
        return True
    if not host:
        return True
    for blocked in _PAID_OR_PAYWALLED_APPLY_DOMAINS:
        if host == blocked or host.endswith(f".{blocked}"):
            return False
    return True

# Hard geo-lock & citizenship patterns checked against full text (title + location + JD)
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
            r"\b(?:must\s+reside\s+in\s+(?:the\s+)?(?:uk|u\.k\.|eu|europe|canada|spain|netherlands|philippines|latam|emea|germany|kuwait|serbia|lithuania)|"
            r"(?:uk|u\.k\.|eu|europe|canada|north\s+america|spain|netherlands|philippines|latam|emea|germany|kuwait|serbia|lithuania|singapore)\s+only)\b",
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

# --- Strict Allowlist Geo-Filtering (applied strictly to location / fallback remote_scope) ---
# Generic boilerplate words stripped when checking if a location field is unspecified remote.
_GENERIC_REMOTE_WORDS_RE = re.compile(
    r"\b(?:fully\s+remote|100%\s+remote|remote\s+only|remote|distributed|flexible|"
    r"unknown|unspecified|n/a|na|none|anywhere|global|worldwide|work\s+from\s+anywhere|"
    r"anywhere\s+in\s+the\s+world|everywhere|international)\b",
    re.IGNORECASE,
)

# Explicit India / Global / APAC allowlist tokens
_INDIA_ALLOW_RE = re.compile(
    r"\b(?:india|indian|bengaluru|bangalore|mumbai|delhi|new\s+delhi|ncr|"
    r"gurugram|gurgaon|noida|hyderabad|pune|chennai|kolkata|ahmedabad|jaipur|"
    r"kochi|chandigarh|ist|gmt\s*\+?\s*5:?30|utc\s*\+?\s*5:?30)\b",
    re.IGNORECASE,
)
_GLOBAL_ALLOW_RE = re.compile(
    r"\b(?:worldwide|global(?:\s+remote)?|work\s+from\s+anywhere|"
    r"anywhere\s+in\s+the\s+world|anywhere|everywhere|international(?:\s+remote)?)\b",
    re.IGNORECASE,
)
_APAC_ALLOW_RE = re.compile(
    r"\b(?:apac|asia(?:\s*-?\s*pacific)?)\b",
    re.IGNORECASE,
)

# Explicit non-India countries/cities/regions used to catch compound restrictions like
# "Belgrade (Remote)", "APAC (Singapore Only)", "EMEA, LATAM, Canada, USA", "Kuwait City, Kuwait".
_NON_INDIA_SPECIFIC_RE = re.compile(
    r"\b(?:usa|u\.s\.a?\.?|united\s+states|us\s+only|north\s+america|"
    r"new\s+york|san\s+francisco|los\s+angeles|austin|seattle|boston|chicago|miami|denver|atlanta|"
    r"california|texas|florida|virginia|massachusetts|washington\s+dc|"
    r"uk|u\.k\.|united\s+kingdom|london|england|scotland|manchester|ireland|dublin|"
    r"eu|europe|european\s+union|emea|germany|berlin|munich|france|paris|spain|madrid|barcelona|"
    r"netherlands|amsterdam|poland|warsaw|krakow|portugal|lisbon|italy|milan|rome|"
    r"sweden|stockholm|norway|oslo|denmark|copenhagen|finland|helsinki|"
    r"switzerland|zurich|belgium|brussels|austria|vienna|czech|prague|romania|bucharest|"
    r"bulgaria|sofia|hungary|budapest|greece|athens|croatia|zagreb|"
    r"lithuania|vilnius|latvia|riga|estonia|tallinn|serbia|belgrade|ukraine|kyiv|russia|moscow|"
    r"turkey|istanbul|kuwait(?:\s+city)?|uae|dubai|abu\s+dhabi|saudi\s+arabia|riyadh|"
    r"qatar|doha|bahrain|oman|jordan|egypt|cairo|israel|tel\s+aviv|"
    r"canada|toronto|vancouver|montreal|latam|latin\s+america|south\s+america|"
    r"brazil|mexico|argentina|colombia|chile|peru|"
    r"philippines|manila|singapore|indonesia|jakarta|vietnam|hanoi|thailand|bangkok|"
    r"malaysia|kuala\s+lumpur|hong\s+kong|taiwan|taipei|china|beijing|shanghai|"
    r"japan|tokyo|korea|seoul|pakistan|lahore|karachi|bangladesh|dhaka|sri\s+lanka|colombo|nepal|kathmandu|"
    r"oceania|australia|sydney|melbourne|new\s+zealand|auckland|"
    r"south\s+africa|cape\s+town|johannesburg|nigeria|lagos|kenya|nairobi)\b",
    re.IGNORECASE,
)
_EXPLICIT_LOC_STATE_CODE_RE = re.compile(r",\s*(?:NY|CA|TX|WA|MA|IL|FL|VA|CO|GA|NC|NJ|PA)\b")

# Non-target Corporate Sales / Marketing / Ops / IT / Admin / HR / Rater / Writer / Web3 titles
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
    r"customer\s+success|graphic\s+designer|artist|"
    r"ads?\s+quality\s+rater|search\s+quality\s+rater|quality\s+rater|"
    r"office\s+assistant|virtual\s+assistant|administrative\s+assistant|admin\s+assistant|executive\s+assistant|"
    r"freelance\s+writer|content\s+writer|technical\s+writer|"
    r"smart\s+contract|solidity|blockchain|web3|defi|"
    r"community\s*(?:&|and)\s*belonging|community\s+partner|candidate\s+experience|"
    r"people\s+partner|talent\s+partner|social\s+media\s+manager|"
    r"product\s+manager|project\s+manager|program\s+manager|"
    r"welsh|language\s+specialist|audio\s+specialist)\b",
    re.IGNORECASE,
)

# Explicit non-India geo tags embedded inside the job title itself
_TITLE_NON_INDIA_GEO_RE = re.compile(
    r"\b(?:latam|emea|europe\s+only|us\s+only|usa\s+only|uk\s+only|canada\s+only)\b|"
    r"\(\s*remote\s*,\s*(?:latam|emea|us|usa|uk|eu|europe|canada)\s*\)",
    re.IGNORECASE,
)

# Known noisy/low-signal companies blocked outright
_NON_TARGET_COMPANY_RE = re.compile(
    r"\b(?:iapwe|coalition\s+technologies)\b",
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


def passes_min_score_gate(score: float | int, min_score: int = MIN_MATCH_SCORE) -> bool:
    """Return True if score meets the minimum relevance gate."""
    return float(score) >= float(min_score)


def _strip_generic_remote_tokens(text: str) -> str:
    """Remove boilerplate remote/punctuation tokens to see if specific place names remain."""
    cleaned = _GENERIC_REMOTE_WORDS_RE.sub(" ", text)
    cleaned = re.sub(r"[\s,;:|/\-–()\[\]]+", " ", cleaned).strip()
    return cleaned


def _evaluate_location_allowlist(loc_raw: str, scope_raw: str) -> tuple[bool, str | None, str]:
    """Evaluate strict India / Worldwide / APAC allowlist on location (fallback remote_scope).

    Returns (allowed, kill_reason_or_none, normalized_scope_label).
    Generic words in job description are NEVER consulted here.
    """
    primary = (loc_raw or "").strip()
    fallback = (scope_raw or "").strip()

    # Check whether primary itself is empty / generic ("Remote", "Unknown", etc.)
    primary_remainder = _strip_generic_remote_tokens(primary)
    primary_is_generic = not primary or not primary_remainder

    # Strictly inspect primary location if it names any concrete place
    target = primary if not primary_is_generic else (fallback if fallback else primary)
    target_lower = target.lower()

    if not target or not target.strip():
        return True, None, "Remote"

    # Strip "(Remote)", "Remote", etc. to inspect actual geographic constraints
    stripped = re.sub(r"\(\s*remote\s*\)", " ", target, flags=re.IGNORECASE)
    stripped = re.sub(r"\b(?:fully\s+remote|100%\s+remote|remote\s+only|remote|unknown|unspecified|n/a|na|none|flexible|distributed)\b", " ", stripped, flags=re.IGNORECASE)
    stripped_clean = re.sub(r"[\s,;:|/\-–()\[\]]+", " ", stripped).strip()

    # Pure generic remote (e.g. "Remote", "Fully Remote", "Unknown", "") -> allowed
    if not stripped_clean:
        return True, None, target if target_lower not in {"unknown", "unspecified", "n/a", "na", "none"} else "Remote"

    has_india = bool(_INDIA_ALLOW_RE.search(target))
    has_global = bool(_GLOBAL_ALLOW_RE.search(target))
    has_apac = bool(_APAC_ALLOW_RE.search(target))
    has_non_india = bool(
        _NON_INDIA_SPECIFIC_RE.search(target)
        or _EXPLICIT_LOC_STATE_CODE_RE.search(target)
    )

    # Hard-reject if target names a non-India country/city/region without explicit India or Global-open term
    if has_non_india and not (has_india or has_global):
        if re.search(r"\b(?:usa|u\.s\.a?\.?|united\s+states|us\s+only)\b", target, re.IGNORECASE) or _EXPLICIT_LOC_STATE_CODE_RE.search(target):
            return False, "US Only", target
        return False, "Region Lock (Not in Allowlist)", target

    # Pure Allowlist Check: anything not matching India, Worldwide/Global/Anywhere, or APAC is rejected!
    if not (has_india or has_global or has_apac):
        return False, "Region Lock (Not in Allowlist)", target

    # Passed allowlist cleanly
    if has_india:
        return True, None, target
    if has_global:
        return True, None, "Worldwide / Global Remote"
    return True, None, target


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
    """Evaluate a JobPosting against strict allowlist geo-rules, role/company blocks, and boosts."""
    title = job.title or ""
    company = job.company or ""
    loc_raw = (job.location or "").strip()
    scope_raw = (job.remote_scope or "").strip()
    loc_and_scope = f"{loc_raw} {scope_raw}".strip()
    full_text = f"{title}\n{loc_and_scope}\n{job.description}"

    kill_reasons: list[str] = []

    if not is_free_to_apply_url(job.apply_url) or not is_free_to_apply_url(job.canonical_url):
        kill_reasons.append("Paid / Paywalled Job Board")

    for label, pattern in _GEO_KILL_PATTERNS:
        if pattern.search(full_text):
            kill_reasons.append(label)

    loc_allowed, loc_kill_reason, resolved_scope = _evaluate_location_allowlist(loc_raw, scope_raw)
    if not loc_allowed and loc_kill_reason:
        kill_reasons.append(loc_kill_reason)

    for label, pattern in _HARDWARE_AND_COMP_KILL_PATTERNS:
        if pattern.search(full_text):
            kill_reasons.append(label)

    if _NON_TARGET_TITLE_RE.search(title):
        kill_reasons.append("Non-Target Role (Sales/Marketing/Ops/IT/Rater/Writer/Web3)")

    if _TITLE_NON_INDIA_GEO_RE.search(title):
        kill_reasons.append("Region Lock (Title Geo Tag)")

    if _NON_TARGET_COMPANY_RE.search(company):
        kill_reasons.append("Blocked Company (Low-Signal/Spam)")

    if _SENIOR_TITLE_RE.search(title):
        kill_reasons.append("Seniority (Title)")
    if _SENIOR_YEARS_RE.search(full_text):
        kill_reasons.append("Seniority (3+ years)")

    # Deduplicate kill_reasons preserving order
    deduped_kills = list(dict.fromkeys(kill_reasons))

    # Boosts & strict remote_scope display (never override rejected location with "Worldwide")
    if not loc_allowed:
        remote_scope = resolved_scope
        foreign_remote_boost = 0
    elif _INDIA_ALLOW_RE.search(loc_raw) or _APAC_ALLOW_RE.search(loc_raw) or _GLOBAL_ALLOW_RE.search(loc_raw):
        remote_scope = resolved_scope
        foreign_remote_boost = 15
    else:
        foreign_remote_boost = 15 if _GLOBAL_FRIENDLY_RE.search(full_text) else 0
        remote_scope = resolved_scope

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
