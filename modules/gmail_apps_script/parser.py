"""Deterministic Python mirror for Gmail status/alert classification and Sheet CSV/JSON parsing."""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path

from modules.gmail_apps_script.models import AlertJobItem, EmailStatusEvent
from modules.job_radar.store import canonicalize_url

_NOISE_RE = re.compile(
    r"\b(?:unsubscribe from newsletter|weekly digest|webinar invite|black friday|discount code)\b",
    re.IGNORECASE,
)
_FINANCIAL_DIGEST_RE = re.compile(
    r"\b(?:groww\.in|sensex|nifty|repo rate|stoppage ratio|ipo listing|mutual fund|bse sensex|nifty 50)\b",
    re.IGNORECASE,
)
_BANKING_PHISHING_RE = re.compile(
    r"\b(?:sbi\.co\.in|report\.phishing|state bank of india|sbi yono|unauthorized transaction|kyc update)\b",
    re.IGNORECASE,
)
_INTERNSHALA_TRAININGS_RE = re.compile(
    r"\b(?:learn at your own pace|internshala trainings|certified online training)\b",
    re.IGNORECASE,
)
_UNSOLICITED_INTERNSHIP_RE = re.compile(
    r"\b(?:uptricksservices\.com|earn a certificate|invite you to join our internship program|certificate of completion)\b",
    re.IGNORECASE,
)
_JOB_SAFETY_ADVISORY_RE = re.compile(
    r"\b(?:make your job search safer|job search safer|fake job offer|fraudulent job offer|"
    r"job scam|avoid job scams|beware of fake|stay safe from fraud|recruitment fraud|"
    r"never pay money for a job)\b",
    re.IGNORECASE,
)
_PROMO_JOB_ALERT_RE = re.compile(
    r"(?:new opportunities for|matching your profile|perfect match for these|desired ctc|apply for free on internshala jobs|\bis hiring for\b|\bis promoting\b)",
    re.IGNORECASE,
)
_NOISE_URL_RE = re.compile(
    r"(?:unsubscribe|preferences|optout|privacy|terms|facebook\.com|instagram\.com|twitter\.com|x\.com|youtube\.com|play\.google\.com|apps\.apple\.com)",
    re.IGNORECASE,
)
_FOOTER_LINE_RE = re.compile(
    r"(?:unsubscribe|privacy policy|terms of service|all rights reserved|view in browser|download the app|manage preferences|copyright\s*©)",
    re.IGNORECASE,
)
_OFFER_RE = re.compile(
    r"\b(?:offer letter|pleased to offer|formal offer|compensation package|welcome aboard|job offer)\b",
    re.IGNORECASE,
)
_INTERVIEW_RE = re.compile(
    r"\b(?:interview invitation|schedule an interview|interview slot|calendly\.com|technical round|hr round|hiring manager call|meet the team|zoom interview|google meet)\b",
    re.IGNORECASE,
)
_ASSESSMENT_RE = re.compile(
    r"\b(?:coding challenge|take-home|take home assignment|online assessment|hackerrank|codility|testgorilla|mercor|alignerr|micro1|turing|skills assessment|technical evaluation|complete your assessment)\b",
    re.IGNORECASE,
)
_REJECTED_RE = re.compile(
    r"\b(?:unfortunately|not moving forward|regret to inform|decided not to proceed|other candidates|position has been filled|not selected|application was unsuccessful)\b",
    re.IGNORECASE,
)
_APPLIED_RE = re.compile(
    r"\b(?:thank you for applying|application received|we received your application|successfully applied|"
    r"application submitted|application\s+(?:to\s+.+?\s+)?(?:was\s+|has\s+been\s+)?successfully\s+submitted|"
    r"thanks for your interest in)\b",
    re.IGNORECASE,
)

_URL_RE = re.compile(r"https?://[^\s<>\"')]+")
_AT_LINE_RE = re.compile(r"^(.+?)\s+(?:@|at)\s+([^|\-–]+?)(?:\s*[|\-–]\s*(.+))?$", re.IGNORECASE)
_HIRING_SUBJ_RE = re.compile(
    r"^(.+?)\s+is\s+(?:hiring|promoting)\s+(?:for\s+)?(?:an?\s+)?(.+?)(?:\s*[!|].*)?$",
    re.IGNORECASE,
)
_OPP_SUBJ_RE = re.compile(r"opportunities\s+for\s+['\"]?([^'\"]+)['\"]?", re.IGNORECASE)


def detect_noise_reason(
    subject: str, sender: str = "", body: str = "", user_email: str = ""
) -> str | None:
    """Return a noise reason string if the email must be ignored, else None."""
    from_lower = (sender or "").lower()
    text = f"{subject or ''}\n{sender or ''}\n{body or ''}".lower()
    self_email = (user_email or "").strip().lower()

    if self_email and self_email in from_lower:
        return "self_sent_email"
    if _JOB_SAFETY_ADVISORY_RE.search(text):
        return "job_safety_advisory"
    if "groww.in" in from_lower or _FINANCIAL_DIGEST_RE.search(text):
        return "financial_digest"
    if "sbi.co.in" in from_lower or "report.phishing" in text or _BANKING_PHISHING_RE.search(text):
        return "banking_security_notice"
    if _INTERNSHALA_TRAININGS_RE.search(text):
        return "internshala_trainings_ad"
    if "uptricksservices.com" in from_lower or _UNSOLICITED_INTERNSHIP_RE.search(text):
        return "unsolicited_internship_spam"
    if _NOISE_RE.search(text):
        return "promotional_noise"
    return None


def is_promotional_job_alert(subject: str, sender: str = "", body: str = "") -> bool:
    """Return True if the email is a promotional job-alert blast (never a status update)."""
    from_lower = (sender or "").lower()
    if "student@internshala.com" in from_lower:
        return True
    text = f"{subject or ''}\n{from_lower}\n{body or ''}".lower()
    return bool(_PROMO_JOB_ALERT_RE.search(text))


def classify_status_email(
    subject: str,
    sender: str = "",
    body: str = "",
    user_email: str = "",
) -> tuple[str, float, str]:
    """Classify an application-related email into status, confidence, reason."""
    noise_reason = detect_noise_reason(subject, sender, body, user_email=user_email)
    if noise_reason:
        return "IRRELEVANT", 0.95, noise_reason
    if is_promotional_job_alert(subject, sender, body):
        return "IRRELEVANT", 0.95, "promotional_job_alert"

    text = f"{subject or ''}\n{sender or ''}\n{body or ''}".lower()
    if _OFFER_RE.search(text):
        return "OFFER", 0.95, "offer_signal"
    if _INTERVIEW_RE.search(text):
        return "INTERVIEW", 0.92, "interview_signal"
    if _ASSESSMENT_RE.search(text):
        return "ASSESSMENT", 0.9, "assessment_signal"
    if _REJECTED_RE.search(text):
        return "REJECTED", 0.92, "rejection_signal"
    if _APPLIED_RE.search(text):
        return "APPLIED", 0.88, "applied_confirmation"
    return "IRRELEVANT", 0.2, "no_career_signal"


def detect_portal(sender: str = "", subject: str = "", body: str = "") -> str:
    """Detect job alert portal from email metadata/body."""
    blob = f"{sender}\n{subject}\n{body}".lower()
    if "wellfound" in blob or "angel.co" in blob:
        return "wellfound"
    if "internshala" in blob:
        return "internshala"
    if "linkedin" in blob:
        return "linkedin_alert"
    if "cutshort" in blob:
        return "cutshort"
    if "instahyre" in blob:
        return "instahyre"
    if "himalayas" in blob:
        return "himalayas"
    return "email_alert"


def _extract_subject_role_and_company(subject: str, portal: str) -> tuple[str, str]:
    clean_subj = re.sub(
        r"^(?:new job alert|job alert|internshala|wellfound|cutshort|instahyre|himalayas|linkedin):\s*",
        "",
        subject or "",
        flags=re.IGNORECASE,
    ).strip()

    hiring_m = _HIRING_SUBJ_RE.match(clean_subj)
    if hiring_m:
        company = hiring_m.group(1).strip()
        title = hiring_m.group(2).strip().strip("'\"")
        return title, company

    opp_m = _OPP_SUBJ_RE.search(clean_subj)
    if opp_m:
        title = opp_m.group(1).strip()
        company = "Internshala" if portal == "internshala" else portal
        return title, company

    parts = re.split(r"\s+(?:at|@|-)\s+", clean_subj, maxsplit=1, flags=re.IGNORECASE)
    title = (parts[0] if parts and parts[0] else "Remote Opportunity").strip()
    company = (parts[1] if len(parts) > 1 and parts[1] else portal).strip()
    return title, company


def parse_job_alert_email(
    subject: str,
    sender: str = "",
    body: str = "",
    thread_id: str = "",
    received_at: str = "",
    user_email: str = "",
) -> list[AlertJobItem]:
    """Extract job alert items from Wellfound/Internshala/LinkedIn/Cutshort/Instahyre/Himalayas emails."""
    if detect_noise_reason(subject, sender, body, user_email=user_email):
        return []

    portal = detect_portal(sender, subject, body)
    raw_body = body or ""
    lines = [
        ln.strip()
        for ln in raw_body.splitlines()
        if ln.strip() and not _FOOTER_LINE_RE.search(ln) and not ln.strip().startswith("<")
    ]
    urls = [u for u in _URL_RE.findall(raw_body) if not _NOISE_URL_RE.search(u)]

    items: list[AlertJobItem] = []
    seen_urls: set[str] = set()
    is_internshala_blast = portal == "internshala" and is_promotional_job_alert(subject, sender, body)

    if not is_internshala_blast:
        for idx, line in enumerate(lines):
            at_match = _AT_LINE_RE.match(line)
            if not at_match:
                continue
            title = at_match.group(1).strip()
            company = at_match.group(2).strip()
            url_m = _URL_RE.search(line)
            apply_url = url_m.group(0) if (url_m and not _NOISE_URL_RE.search(url_m.group(0))) else ""
            if not apply_url and idx + 1 < len(lines):
                next_m = _URL_RE.search(lines[idx + 1])
                if next_m and not _NOISE_URL_RE.search(next_m.group(0)):
                    apply_url = next_m.group(0)
            if not apply_url and urls:
                apply_url = urls[0]

            canon = canonicalize_url(apply_url)
            if title and company and canon and canon not in seen_urls:
                seen_urls.add(canon)
                items.append(
                    AlertJobItem(
                        thread_id=thread_id,
                        received_at=received_at,
                        portal=portal,
                        title=title,
                        company=company,
                        apply_url=apply_url,
                        canonical_url=canon,
                        snippet=line[:240],
                    )
                )

    if not items and urls:
        title, company = _extract_subject_role_and_company(subject, portal)
        apply_url = urls[0]
        canon = canonicalize_url(apply_url)
        if canon:
            items.append(
                AlertJobItem(
                    thread_id=thread_id,
                    received_at=received_at,
                    portal=portal,
                    title=title,
                    company=company,
                    apply_url=apply_url,
                    canonical_url=canon,
                    snippet=re.sub(r"\s+", " ", subject or raw_body)[:240].strip(),
                )
            )
    return items


def _read_rows(path: Path, json_tab_key: str) -> list[dict[str, object]]:
    if not path.is_file():
        raise FileNotFoundError(f"Export file not found: {path}")
    suffix = path.suffix.lower()
    if suffix == ".json":
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
        if isinstance(raw, dict):
            rows = raw.get(json_tab_key, [])
            return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
        if isinstance(raw, list):
            return [r for r in raw if isinstance(r, dict)]
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        return [dict(r) for r in reader]


def load_status_events(path: str | Path) -> list[EmailStatusEvent]:
    """Load EmailStatusEvent list from CSV or JSON Sheet export."""
    rows = _read_rows(Path(path), "Applications_Tracker")
    events: list[EmailStatusEvent] = []
    for row in rows:
        tid = str(row.get("thread_id") or "").strip()
        if not tid:
            continue
        subj = str(row.get("subject") or "").strip()
        sender = str(row.get("sender") or "").strip()
        snippet = str(row.get("snippet") or "").strip()
        status = str(row.get("detected_status") or "").strip().upper()
        if not status:
            status, conf, reason = classify_status_email(subj, sender, snippet)
        else:
            try:
                conf = float(row.get("confidence") or 0.9)
            except (TypeError, ValueError):
                conf = 0.9
            reason = str(row.get("reason") or "sheet_export")
        events.append(
            EmailStatusEvent(
                thread_id=tid,
                message_id=str(row.get("message_id") or "").strip(),
                received_at=str(row.get("received_at") or "").strip(),
                sender=sender,
                subject=subj,
                detected_status=status,
                confidence=max(0.0, min(1.0, conf)),
                reason=reason,
                snippet=snippet,
            )
        )
    return events


def load_alert_items(path: str | Path) -> list[AlertJobItem]:
    """Load AlertJobItem list from CSV or JSON Sheet export."""
    rows = _read_rows(Path(path), "Job_Alerts_Inbox")
    items: list[AlertJobItem] = []
    for row in rows:
        title = str(row.get("title") or "").strip()
        apply_url = str(row.get("apply_url") or "").strip()
        if not title or not apply_url:
            continue
        canon = str(row.get("canonical_url") or "").strip() or canonicalize_url(apply_url)
        items.append(
            AlertJobItem(
                thread_id=str(row.get("thread_id") or "").strip(),
                received_at=str(row.get("received_at") or "").strip(),
                portal=str(row.get("portal") or "email_alert").strip(),
                title=title,
                company=str(row.get("company") or "Unknown").strip() or "Unknown",
                apply_url=apply_url,
                canonical_url=canon,
                snippet=str(row.get("snippet") or "").strip(),
            )
        )
    return items
