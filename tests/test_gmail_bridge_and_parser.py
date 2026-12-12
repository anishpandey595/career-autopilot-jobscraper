"""Exhaustive tests for Stage 4 Gmail Apps Script JS/Python parity, parser, and Sync Bridge."""

from __future__ import annotations

import csv
import json
import sqlite3
import subprocess
from pathlib import Path

import pytest

from modules.gmail_apps_script.parser import (
    classify_status_email,
    detect_portal,
    load_alert_items,
    load_status_events,
    parse_job_alert_email,
)
from modules.gmail_apps_script.sync_bridge import (
    STATUS_PRECEDENCE,
    get_last_gmail_sync,
    sync_gmail_exports,
)
from modules.job_radar.models import JobPosting, JobStatus
from modules.job_radar.store import JobStore

REPO_ROOT = Path(__file__).resolve().parent.parent
PROFILE_PATH = REPO_ROOT / "data" / "career_profile.json"
JS_CORE_PATH = REPO_ROOT / "modules" / "gmail_apps_script" / "classifier_core.js"
CODE_GS_PATH = REPO_ROOT / "modules" / "gmail_apps_script" / "Code.gs"


@pytest.mark.parametrize(
    "subject,sender,body,expected_status",
    [
        ("Interview Invitation - AI Engineer", "hr@acme.ai", "Please pick a Calendly.com slot for technical round.", "INTERVIEW"),
        ("Schedule an interview with GlobalStack", "talent@globalstack.io", "Zoom interview invite attached.", "INTERVIEW"),
        ("Your Alignerr AI Trainer Assessment", "noreply@alignerr.com", "Please complete your assessment.", "ASSESSMENT"),
        ("micro1 Technical Evaluation", "team@micro1.ai", "Start your online assessment.", "ASSESSMENT"),
        ("Turing Coding Challenge", "jobs@turing.com", "Complete the HackerRank coding challenge.", "ASSESSMENT"),
        ("Mercor AI Screening", "ops@mercor.com", "Complete your Mercor skills assessment.", "ASSESSMENT"),
        ("Formal Offer Letter - Junior AI Dev", "people@startup.com", "We are pleased to offer you the role.", "OFFER"),
        ("Job Offer & Compensation Package", "hr@company.io", "Welcome aboard!", "OFFER"),
        ("Update on your application", "no-reply@greenhouse.io", "Unfortunately we are not moving forward.", "REJECTED"),
        ("Application status", "jobs@lever.co", "We regret to inform you that the position has been filled.", "REJECTED"),
        ("Thank you for applying to Vercel", "no-reply@greenhouse.io", "We received your application.", "APPLIED"),
        ("Application submitted on Internshala", "noreply@internshala.com", "Successfully applied to Python Intern.", "APPLIED"),
        ("Weekly Digest: Top AI News", "news@tech.io", "Unsubscribe from newsletter anytime.", "IRRELEVANT"),
        ("Black Friday 50% off!", "promo@shop.com", "Use discount code SAVE50.", "IRRELEVANT"),
    ],
)
def test_classify_status_email_variants(
    subject: str, sender: str, body: str, expected_status: str
) -> None:
    status, conf, _ = classify_status_email(subject, sender, body)
    assert status == expected_status
    assert 0.0 <= conf <= 1.0


@pytest.mark.parametrize(
    "sender,subject,expected_portal",
    [
        ("alerts@wellfound.com", "New jobs on Wellfound", "wellfound"),
        ("jobs@internshala.com", "Internshala Python Alerts", "internshala"),
        ("jobalerts-noreply@linkedin.com", "LinkedIn Job Alert", "linkedin_alert"),
        ("noreply@cutshort.io", "Cutshort AI Matches", "cutshort"),
        ("alerts@instahyre.com", "Instahyre Matches", "instahyre"),
        ("digest@himalayas.app", "Himalayas Remote Jobs", "himalayas"),
    ],
)
def test_detect_portal_variants(sender: str, subject: str, expected_portal: str) -> None:
    assert detect_portal(sender, subject, "") == expected_portal


@pytest.mark.parametrize(
    "portal_sender,body_line,expected_portal",
    [
        ("alerts@wellfound.com", "Junior AI Engineer @ VectorLabs - https://wellfound.com/jobs/1?utm_source=email", "wellfound"),
        ("jobs@internshala.com", "Python Intern at DataCraft | https://internshala.com/job/2?ref=mail", "internshala"),
        ("jobalerts@linkedin.com", "LLM Analyst @ EvalCo - https://linkedin.com/jobs/view/3?trk=alert", "linkedin_alert"),
        ("noreply@cutshort.io", "AI Automation Dev @ FlowOps - https://cutshort.io/job/4", "cutshort"),
        ("alerts@instahyre.com", "Python Developer @ CloudNine - https://instahyre.com/job/5", "instahyre"),
        ("jobs@himalayas.app", "Remote AI Engineer @ AsyncHQ - https://himalayas.app/jobs/6", "himalayas"),
    ],
)
def test_parse_job_alert_email_multi_portal(
    portal_sender: str, body_line: str, expected_portal: str
) -> None:
    items = parse_job_alert_email("Job Alert", portal_sender, body_line)
    assert len(items) == 1
    assert items[0].portal == expected_portal
    assert "utm_source" not in items[0].canonical_url
    assert "trk=" not in items[0].canonical_url


def test_parse_job_alert_email_empty_returns_empty() -> None:
    assert parse_job_alert_email("Empty", "a@b.com", "No links here.") == []


def test_load_status_events_csv_and_json(tmp_path: Path) -> None:
    csv_path = tmp_path / "statuses.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["thread_id", "message_id", "received_at", "sender", "subject", "detected_status", "confidence", "reason", "snippet"])
        w.writerow(["t_1", "m_1", "2026-12-12T10:00:00Z", "hr@acme.ai", "Interview Invitation", "INTERVIEW", "0.92", "interview_signal", "Pick a slot"])
        w.writerow(["", "m_bad", "", "", "Missing thread id", "APPLIED", "0.8", "", ""])  # skipped

    events = load_status_events(csv_path)
    assert len(events) == 1
    assert events[0].thread_id == "t_1"
    assert events[0].detected_status == "INTERVIEW"

    json_path = tmp_path / "export.json"
    json_path.write_text(
        json.dumps(
            {
                "Applications_Tracker": [
                    {
                        "thread_id": "t_2",
                        "sender": "jobs@alignerr.com",
                        "subject": "Alignerr Assessment",
                        "detected_status": "ASSESSMENT",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    events_j = load_status_events(json_path)
    assert len(events_j) == 1
    assert events_j[0].detected_status == "ASSESSMENT"


def test_load_alert_items_malformed_and_xss_resilient(tmp_path: Path) -> None:
    json_path = tmp_path / "alerts.json"
    json_path.write_text(
        json.dumps(
            [
                {"title": "", "apply_url": "https://x.com/1"},  # invalid empty title
                {
                    "title": "Python AI Dev <script>alert(1)</script>",
                    "company": "RemoteCo",
                    "portal": "wellfound",
                    "apply_url": "https://wellfound.com/jobs/99?utm_medium=mail",
                    "snippet": "Python LLM RAG Worldwide Remote",
                },
            ]
        ),
        encoding="utf-8",
    )
    alerts = load_alert_items(json_path)
    assert len(alerts) == 1
    assert "utm_medium" not in alerts[0].canonical_url


@pytest.mark.parametrize(
    "existing_status,incoming_status,should_upgrade",
    [
        ("NEW", "APPLIED", True),
        ("APPLIED", "ASSESSMENT", True),
        ("ASSESSMENT", "INTERVIEW", True),
        ("INTERVIEW", "OFFER", True),
        ("INTERVIEW", "APPLIED", False),
        ("OFFER", "INTERVIEW", False),
        ("OFFER", "APPLIED", False),
        ("REJECTED", "APPLIED", False),
    ],
)
def test_sync_bridge_strict_status_precedence(
    tmp_path: Path, existing_status: str, incoming_status: str, should_upgrade: bool
) -> None:
    db = tmp_path / "hist.sqlite"
    store = JobStore(db)
    posting = JobPosting(
        job_id="job_acme1",
        title="AI Engineer",
        company="AcmeAI",
        source="remotive",
        apply_url="https://acme.ai/jobs/1",
        canonical_url="https://acme.ai/jobs/1",
    )
    store.upsert_job(posting)
    store.mark_status("job_acme1", JobStatus(existing_status))

    csv_path = tmp_path / "statuses.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["thread_id", "sender", "subject", "detected_status", "snippet"])
        w.writerow([f"th_{existing_status}_{incoming_status}", "hr@acmeai.com", "Status Update", incoming_status, "Update"])

    summary = sync_gmail_exports(statuses_path=csv_path, db_path=db, profile_path=PROFILE_PATH)
    row = store.get_job("job_acme1")
    assert row is not None
    if should_upgrade:
        assert row["status"] == incoming_status
        assert summary.statuses_updated == 1
    else:
        assert row["status"] == existing_status
        assert summary.statuses_skipped_precedence == 1


def test_sync_bridge_thread_id_idempotency(tmp_path: Path) -> None:
    db = tmp_path / "hist.sqlite"
    csv_path = tmp_path / "statuses.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["thread_id", "sender", "subject", "detected_status", "snippet"])
        w.writerow(["th_dup_1", "hr@startup.io", "Interview Invitation", "INTERVIEW", "Pick a time"])

    s1 = sync_gmail_exports(statuses_path=csv_path, db_path=db, profile_path=PROFILE_PATH)
    assert s1.statuses_updated == 1
    assert s1.statuses_deduped == 0

    s2 = sync_gmail_exports(statuses_path=csv_path, db_path=db, profile_path=PROFILE_PATH)
    assert s2.statuses_updated == 0
    assert s2.statuses_deduped == 1
    assert get_last_gmail_sync(db) is not None


def test_sync_bridge_alerts_route_through_stage1_and_stage2(tmp_path: Path) -> None:
    db = tmp_path / "hist.sqlite"
    alerts_json = tmp_path / "alerts.json"
    alerts_json.write_text(
        json.dumps(
            [
                {
                    "thread_id": "th_a1",
                    "portal": "wellfound",
                    "title": "Junior AI & Python Automation Engineer",
                    "company": "GlobalAI",
                    "apply_url": "https://wellfound.com/jobs/101?utm_source=email",
                    "snippet": "Worldwide remote. Python, LLM, Gemini, Groq, RAG, Pydantic, pytest, Git.",
                },
                {
                    "thread_id": "th_a2",
                    "portal": "linkedin_alert",
                    "title": "Senior Staff Architect (US Only)",
                    "company": "USCorp",
                    "apply_url": "https://linkedin.com/jobs/view/202",
                    "snippet": "US Citizen required, 8+ years experience.",
                },
            ]
        ),
        encoding="utf-8",
    )
    summary = sync_gmail_exports(alerts_path=alerts_json, db_path=db, profile_path=PROFILE_PATH)
    assert summary.alerts_processed == 2
    assert summary.alerts_passed_filter == 1  # US Only Senior killed
    assert summary.alerts_routed_specific == 1


def test_node_js_executes_classifier_core_and_syntax_checks_code_gs() -> None:
    # 1. Syntax-check Code.gs via V8 vm.Script (supports .gs extension)
    gs_check = subprocess.run(
        [
            "node",
            "-e",
            "const fs=require('fs'),vm=require('vm');new vm.Script(fs.readFileSync(process.argv[1],'utf8'));",
            str(CODE_GS_PATH),
        ],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert gs_check.returncode == 0, gs_check.stderr

    # 2. Verify Code.gs never calls destructive GmailApp methods
    gs_text = CODE_GS_PATH.read_text(encoding="utf-8")
    for forbidden in ("moveToTrash", "deleteMessage", "deleteThread", "sendEmail", "moveToArchive"):
        assert forbidden not in gs_text

    # 3. Execute real unit assertions against classifier_core.js under Node.js
    js_test = f"""
    const assert = require('assert');
    const core = require({json.dumps(str(JS_CORE_PATH))});
    assert.strictEqual(core.classifyStatusEmail('Interview Invitation', 'hr@x.com', 'Calendly.com').status, 'INTERVIEW');
    assert.strictEqual(core.classifyStatusEmail('Alignerr Assessment', 'a@b.com', 'Complete your assessment').status, 'ASSESSMENT');
    assert.strictEqual(core.classifyStatusEmail('Formal Offer Letter', 'hr@x.com', 'Pleased to offer').status, 'OFFER');
    assert.strictEqual(core.classifyStatusEmail('Update', 'hr@x.com', 'Unfortunately not moving forward').status, 'REJECTED');
    assert.strictEqual(core.classifyStatusEmail('Thanks', 'no-reply@greenhouse.io', 'Thank you for applying').status, 'APPLIED');
    assert.strictEqual(core.classifyStatusEmail('Weekly Digest', 'news@x.com', 'Unsubscribe from newsletter').status, 'IRRELEVANT');
    assert.strictEqual(core.normalizeUrl('https://ex.com/j/1/?utm_source=a&ref=b#top'), 'https://ex.com/j/1');
    const alerts = core.parseJobAlertEmail('Alert', 'alerts@wellfound.com', 'AI Dev @ Acme - https://wellfound.com/jobs/1?utm_source=mail');
    assert.strictEqual(alerts.length, 1);
    assert.strictEqual(alerts[0].portal, 'wellfound');
    assert.strictEqual(alerts[0].canonical_url, 'https://wellfound.com/jobs/1');
    console.log('NODE_CLASSIFIER_CORE_OK');
    """
    proc = subprocess.run(
        ["node", "-e", js_test],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, proc.stderr
    assert "NODE_CLASSIFIER_CORE_OK" in proc.stdout


@pytest.mark.parametrize(
    "lower_status,higher_status",
    [
        ("NEW", "SHORTLISTED"),
        ("SHORTLISTED", "APPLIED"),
        ("APPLIED", "ASSESSMENT"),
        ("ASSESSMENT", "INTERVIEW"),
        ("INTERVIEW", "OFFER"),
        ("INTERVIEW", "REJECTED"),
    ],
)
def test_status_precedence_monotonic_order(lower_status: str, higher_status: str) -> None:
    assert STATUS_PRECEDENCE[lower_status] < STATUS_PRECEDENCE[higher_status]


@pytest.mark.parametrize(
    "portal_sender,subj",
    [
        ("alerts@wellfound.com", "Wellfound: AI Engineer at StartupX"),
        ("jobs@internshala.com", "Internshala: Python Intern - DataCo"),
        ("jobalerts@linkedin.com", "LinkedIn: Junior Dev @ CloudCo"),
        ("noreply@cutshort.io", "Cutshort: LLM Dev at BotCo"),
        ("alerts@instahyre.com", "Instahyre: Backend Intern - NetCo"),
        ("jobs@himalayas.app", "Himalayas: Remote AI @ AsyncCo"),
    ],
)
def test_parse_job_alert_email_subject_fallback(portal_sender: str, subj: str) -> None:
    body = "Apply directly here: https://example.com/apply/123?utm_source=digest"
    items = parse_job_alert_email(subj, portal_sender, body)
    assert len(items) == 1
    assert "utm_source" not in items[0].canonical_url


def test_load_status_events_auto_classifies_blank_status_column(tmp_path: Path) -> None:
    csv_path = tmp_path / "blank_status.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["thread_id", "sender", "subject", "detected_status", "snippet"])
        w.writerow(["th_auto_1", "hr@acme.ai", "Coding Challenge Invite", "", "Complete your HackerRank"])
    events = load_status_events(csv_path)
    assert len(events) == 1
    assert events[0].detected_status == "ASSESSMENT"


def test_sync_bridge_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        sync_gmail_exports(statuses_path=tmp_path / "nope.csv", db_path=tmp_path / "db.sqlite")


def _build_100_plus_regression_cases() -> list[tuple[str, str, str, str, str, int]]:
    """Build 112 deterministic regression cases covering noise, Internshala blasts, and genuine ATS."""
    cases: list[tuple[str, str, str, str, str, int]] = []

    # 1. Self-sent emails (12 cases)
    for idx, subj in enumerate(
        [
            "Offer Letter Draft",
            "Interview Notes",
            "My Resume PDF",
            "Coding Challenge Practice",
            "Application Tracker Backup",
            "Test Job Alert",
            "Salary Compensation Notes",
            "Rejected Companies List",
            "Internshala Notes",
            "Python Script",
            "Meeting Link",
            "Follow up email",
        ],
        start=1,
    ):
        cases.append(
            (
                f"self_{idx}",
                subj,
                "Candidate User <candidate@example.com>",
                "Offer letter compensation package interview invitation https://example.com/j/1",
                "IRRELEVANT",
                0,
            )
        )

    # 2. Financial / Groww digests (18 cases)
    groww_subjects = [
        ("Market Wrap: Sensex jumps 400 pts", "digest@groww.in", "Nifty 50 closes higher. Unsubscribe https://groww.in/unsubscribe"),
        ("RBI keeps Repo Rate unchanged", "news@groww.in", "Stoppage ratio and bond yields update."),
        ("IPO Listing Alert: TechCo", "alerts@groww.in", "IPO listing gains and mutual fund SIPs."),
        ("Nifty hits all-time high", "updates@groww.in", "BSE Sensex & Nifty analysis."),
        ("Weekly Mutual Fund Digest", "digest@groww.in", "Compensation package for fund managers? No, SIP returns."),
        ("Sensex & Nifty Opening Bell", "markets@broker.in", "Sensex opens flat ahead of repo rate decision."),
        ("Stoppage ratio in F&O", "research@finance.in", "Stoppage ratio and Nifty bank outlook."),
        ("Upcoming IPO Listing Dates", "ipo@groww.in", "Apply for IPO listing on Groww.in"),
        ("Repo Rate Impact on Debt Funds", "news@groww.in", "RBI repo rate commentary."),
    ]
    for idx in range(2):
        for j, (s, frm, b) in enumerate(groww_subjects, start=1):
            cases.append((f"groww_{idx}_{j}", s, frm, b, "IRRELEVANT", 0))

    # 3. Banking / SBI / Phishing notices (16 cases)
    sbi_cases = [
        ("Important: Report Phishing Emails", "noreply@sbi.co.in", "Forward suspicious mails to report.phishing@sbi.co.in"),
        ("SBI YONO Security Alert", "alerts@sbi.co.in", "Unauthorized transaction alert. Never share OTP."),
        ("State Bank of India KYC Update", "care@sbi.co.in", "Update KYC at your nearest branch."),
        ("Phishing Awareness Notice", "security@bank.in", "Report.phishing immediately if you see fake job offer links."),
        ("SBI Debit Card Usage", "info@sbi.co.in", "Thank you for using State Bank of India."),
        ("Account Statement Ready", "estatements@sbi.co.in", "Your monthly SBI statement."),
        ("Report.phishing Advisory", "alert@cert.in", "Beware of phishing attacks."),
        ("SBI NetBanking Login", "noreply@sbi.co.in", "New login detected on SBI YONO."),
    ]
    for idx in range(2):
        for j, (s, frm, b) in enumerate(sbi_cases, start=1):
            cases.append((f"sbi_{idx}_{j}", s, frm, b, "IRRELEVANT", 0))

    # 4. Internshala Trainings course ads (14 cases)
    for idx in range(1, 15):
        cases.append(
            (
                f"trainings_{idx}",
                f"Learn at your own pace: Python & AI Course #{idx}",
                "trainings@internshala.com",
                "Internshala Trainings certified online training. Get job offer ready! https://trainings.internshala.com/course",
                "IRRELEVANT",
                0,
            )
        )

    # 5. Unsolicited mass internship-program invites / Uptricks (14 cases)
    for idx in range(1, 15):
        cases.append(
            (
                f"uptricks_{idx}",
                f"We invite you to join our internship program #{idx}",
                f"hr{idx}@uptricksservices.com",
                "Earn a certificate of completion in 4 weeks! Offer letter issued after registration fee. https://uptricksservices.com/apply",
                "IRRELEVANT",
                0,
            )
        )

    # 6. Internshala promotional job-alert blasts (20 cases — NEVER OFFER/SHORTLISTED/REJECTED, 1 clean alert)
    internshala_blasts = [
        ("Acme AI is hiring for Python Developer", "student@internshala.com", "Apply for free on Internshala Jobs! Compensation package & offer letter details inside.\nhttps://internshala.com/job/detail/101?utm_source=email\nUnsubscribe: https://internshala.com/unsubscribe"),
        ("5 new opportunities for 'AI Engineer'", "student@internshala.com", "Matching your profile and desired CTC. Unfortunately seats fill fast!\nhttps://internshala.com/jobs/ai-engineer-102"),
        ("VectorLabs is promoting Backend Intern", "alerts@internshala.com", "Perfect match for these roles. Coding challenge not required.\nhttps://internshala.com/internship/detail/103"),
        ("DataCraft is hiring for an LLM Analyst", "student@internshala.com", "Desired CTC: 8 LPA. Apply for free on Internshala Jobs.\nhttps://internshala.com/job/detail/104\nPrivacy Policy: https://internshala.com/privacy"),
        ("New opportunities for 'Automation Engineer'", "student@internshala.com", "We are pleased to offer matching your profile alerts.\nhttps://internshala.com/job/detail/105"),
    ]
    for idx in range(4):
        for j, (s, frm, b) in enumerate(internshala_blasts, start=1):
            cases.append((f"ishala_blast_{idx}_{j}", s, frm, b, "IRRELEVANT", 1))

    # 7. Genuine ATS offers, interviews, assessments, rejections, applied (18 cases)
    genuine_ats = [
        ("Formal Offer Letter - AI Engineer", "people@vectorlabs.ai", "We are pleased to offer you the full-time role.", "OFFER"),
        ("Job Offer & Compensation Package", "talent@acmecorp.io", "Welcome aboard! Attached is your offer letter.", "OFFER"),
        ("Offer Letter from CloudNine", "hr@cloudnine.dev", "Please sign your formal offer by Friday.", "OFFER"),
        ("Interview Invitation: Technical Round", "recruiting@ashbyhq.com", "Schedule an interview via calendly.com/team/30min", "INTERVIEW"),
        ("Hiring Manager Call - AI Dev", "hr@greenhouse.io", "Join our Zoom interview on Tuesday.", "INTERVIEW"),
        ("Google Meet Interview Slot", "talent@lever.co", "Please pick an interview slot for the HR round.", "INTERVIEW"),
        ("Your Alignerr Coding Challenge", "noreply@alignerr.com", "Complete your assessment on HackerRank.", "ASSESSMENT"),
        ("micro1 Online Assessment", "ops@micro1.ai", "Please finish your technical evaluation.", "ASSESSMENT"),
        ("Mercor Skills Assessment", "team@mercor.com", "Complete your assessment within 48 hours.", "ASSESSMENT"),
        ("Codility Take-Home Assignment", "jobs@startup.io", "Your take home assignment link is ready.", "ASSESSMENT"),
        ("Update on your application", "no-reply@greenhouse.io", "Unfortunately we are not moving forward at this time.", "REJECTED"),
        ("Application Status Update", "jobs@lever.co", "We regret to inform you that we selected other candidates.", "REJECTED"),
        ("Position Update - Backend Role", "hr@company.com", "The position has been filled; your application was unsuccessful.", "REJECTED"),
        ("Thank you for applying to OpenAI", "no-reply@ashbyhq.com", "We received your application for AI Engineer.", "APPLIED"),
        ("Application submitted on Internshala", "noreply@internshala.com", "Successfully applied to Python Developer Intern.", "APPLIED"),
        ("Application Received - DataCraft", "jobs@greenhouse.io", "Thanks for your interest in DataCraft.", "APPLIED"),
        ("Welcome aboard! Formal Offer", "ceo@tinyai.co", "We are pleased to offer you the AI Automation role.", "OFFER"),
        ("Interview Invitation - Final Round", "founder@evalco.ai", "Meet the team in a Google Meet interview.", "INTERVIEW"),
    ]
    for idx, (s, frm, b, exp) in enumerate(genuine_ats, start=1):
        cases.append((f"ats_{idx}", s, frm, b, exp, 0))

    assert len(cases) >= 100
    return cases


_REGRESSION_CASES = _build_100_plus_regression_cases()


@pytest.mark.parametrize(
    "case_id,subject,sender,body,expected_status,expected_alert_count",
    _REGRESSION_CASES,
    ids=[c[0] for c in _REGRESSION_CASES],
)
def test_100_plus_noise_internshala_and_ats_regressions(
    case_id: str,
    subject: str,
    sender: str,
    body: str,
    expected_status: str,
    expected_alert_count: int,
) -> None:
    status, conf, _ = classify_status_email(
        subject, sender, body, user_email="candidate@example.com"
    )
    assert status == expected_status, f"{case_id}: expected {expected_status}, got {status}"
    assert 0.0 <= conf <= 1.0

    alerts = parse_job_alert_email(
        subject, sender, body, user_email="candidate@example.com"
    )
    if expected_alert_count == 0 and expected_status == "IRRELEVANT":
        assert alerts == [], f"{case_id}: noise email must produce 0 alerts"
    elif expected_alert_count > 0:
        assert len(alerts) == expected_alert_count
        assert alerts[0].portal == "internshala"
        assert "unsubscribe" not in alerts[0].canonical_url.lower()
        assert "privacy" not in alerts[0].canonical_url.lower()
        assert "<" not in alerts[0].title


@pytest.mark.parametrize(
    "subject,sender,body,exp_title,exp_company",
    [
        (
            "Acme AI is hiring for Python Developer",
            "student@internshala.com",
            "Apply for free on Internshala Jobs\nhttps://internshala.com/job/detail/101?utm_source=mail\nUnsubscribe: https://internshala.com/unsubscribe",
            "Python Developer",
            "Acme AI",
        ),
        (
            "5 new opportunities for 'AI Engineer'",
            "student@internshala.com",
            "Perfect match for these roles!\nhttps://internshala.com/jobs/ai-engineer-202\nPrivacy Policy: https://internshala.com/privacy",
            "AI Engineer",
            "Internshala",
        ),
        (
            "DataCraft is hiring for an LLM Analyst!",
            "student@internshala.com",
            "Desired CTC 8 LPA\nhttps://internshala.com/job/detail/303",
            "LLM Analyst",
            "DataCraft",
        ),
    ],
)
def test_internshala_subject_extraction_avoids_html_footer(
    subject: str, sender: str, body: str, exp_title: str, exp_company: str
) -> None:
    status, _, _ = classify_status_email(subject, sender, body)
    assert status == "IRRELEVANT"
    alerts = parse_job_alert_email(subject, sender, body)
    assert len(alerts) == 1
    assert alerts[0].title == exp_title
    assert alerts[0].company == exp_company


def test_node_js_runs_all_100_plus_regression_cases_parity() -> None:
    payload = [
        {"id": c[0], "subject": c[1], "sender": c[2], "body": c[3], "expected_status": c[4], "expected_alert_count": c[5]}
        for c in _REGRESSION_CASES
    ]
    js_script = f"""
    const assert = require('assert');
    const core = require({json.dumps(str(JS_CORE_PATH))});
    const cases = {json.dumps(payload)};
    for (const c of cases) {{
      const res = core.classifyStatusEmail(c.subject, c.sender, c.body, 'candidate@example.com');
      assert.strictEqual(res.status, c.expected_status, c.id + ': status mismatch ' + res.status + ' != ' + c.expected_status);
      const alerts = core.parseJobAlertEmail(c.subject, c.sender, c.body, 'candidate@example.com');
      if (c.expected_alert_count === 0 && c.expected_status === 'IRRELEVANT') {{
        assert.strictEqual(alerts.length, 0, c.id + ': expected 0 alerts');
      }} else if (c.expected_alert_count > 0) {{
        assert.strictEqual(alerts.length, c.expected_alert_count, c.id + ': expected ' + c.expected_alert_count + ' alerts');
        assert.strictEqual(alerts[0].portal, 'internshala');
      }}
    }}
    console.log('NODE_REGRESSION_PARITY_OK_' + cases.length);
    """
    proc = subprocess.run(
        ["node", "-e", js_script],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stderr
    assert f"NODE_REGRESSION_PARITY_OK_{len(payload)}" in proc.stdout
