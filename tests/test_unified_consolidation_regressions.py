"""120+ regression tests for Master Sheet consolidation, Drive caching, Gmail fixes, and strict geo/role filters."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from modules.gmail_apps_script.parser import classify_status_email
from modules.job_radar.filters import evaluate_job
from modules.job_radar.models import JobPosting, JobStatus
from modules.job_radar.store import JobStore, canonicalize_url
from modules.resume_engine.matcher import detect_red_flags, match_jd
from modules.resume_engine.naming import BASE_RESUME_FILENAMES
from modules.resume_engine.schema import RoutingDecision, load_career_profile
from modules.sheets_sync.drive_sync import sync_radar_to_drive

REPO_ROOT = Path(__file__).resolve().parent.parent
PROFILE_PATH = REPO_ROOT / "data" / "career_profile.json"
UNIFIED_GS_PATH = REPO_ROOT / "modules" / "sheets_sync" / "UnifiedCareerAutopilot.gs"
JS_CORE_PATH = REPO_ROOT / "modules" / "gmail_apps_script" / "classifier_core.js"


@pytest.fixture(scope="module")
def profile():
    return load_career_profile(PROFILE_PATH)


def _job(
    title: str = "Junior AI & Python Engineer",
    location: str = "Anywhere in the World",
    remote_scope: str = "Worldwide / Global Remote",
    description: str = "Build Python LLM and RAG workflows. Worldwide remote friendly.",
) -> JobPosting:
    return JobPosting(
        job_id="job_reg_test",
        title=title,
        company="TestCorp",
        source="remotive",
        apply_url="https://example.com/jobs/reg",
        canonical_url=canonicalize_url("https://example.com/jobs/reg"),
        location=location,
        remote_scope=remote_scope,
        description=description,
    )


# ---------------------------------------------------------------------------
# 1. Geo-lock strict precedence matrix (32 cases)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "loc,polluted_scope",
    [
        ("New York, NY; San Francisco, CA", "Worldwide / Global Remote"),
        ("USA", "Worldwide / Global Remote"),
        ("USA Only", "Worldwide / Global Remote"),
        ("US Only", "Worldwide / Global Remote"),
        ("United States", "Worldwide / Global Remote"),
        ("United States Only", "Worldwide / Global Remote"),
        ("Austin, TX", "Worldwide / Global Remote"),
        ("Seattle, WA", "Worldwide / Global Remote"),
        ("Boston, MA", "Worldwide / Global Remote"),
        ("Chicago, IL", "Worldwide / Global Remote"),
        ("Los Angeles, CA", "Worldwide / Global Remote"),
        ("Miami, FL", "Worldwide / Global Remote"),
        ("Spain", "Spain"),
        ("Madrid", "Worldwide / Global Remote"),
        ("Barcelona", "Worldwide / Global Remote"),
        ("Philippines", "Philippines"),
        ("Manila", "Worldwide / Global Remote"),
        ("Netherlands", "Worldwide / Global Remote"),
        ("Amsterdam", "Worldwide / Global Remote"),
        ("UK", "Worldwide / Global Remote"),
        ("United Kingdom", "Worldwide / Global Remote"),
        ("London", "Worldwide / Global Remote"),
        ("Germany", "Worldwide / Global Remote"),
        ("Berlin", "Worldwide / Global Remote"),
        ("Poland, UK, USA", "Worldwide / Global Remote"),
        ("EMEA, LATAM, Canada, USA", "Worldwide / Global Remote"),
        ("LATAM", "Worldwide / Global Remote"),
        ("Canada", "Worldwide / Global Remote"),
        ("France", "Worldwide / Global Remote"),
        ("Oceania", "Worldwide / Global Remote"),
        ("Australia", "Worldwide / Global Remote"),
        ("Brazil", "Worldwide / Global Remote"),
    ],
)
def test_strict_non_india_location_not_overridden_by_body_or_scope(
    loc: str, polluted_scope: str
) -> None:
    desc = "We are a worldwide global remote company accepting applications from anywhere."
    fd = evaluate_job(_job(location=loc, remote_scope=polluted_scope, description=desc))
    assert fd.passed is False, f"Expected blocked for loc={loc!r}, scope={polluted_scope!r}"
    assert fd.remote_scope != "Worldwide / Global Remote"
    assert fd.foreign_remote_boost == 0


# ---------------------------------------------------------------------------
# 2. Non-target role title kill matrix (28 cases)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "bad_title",
    [
        "Enterprise Account Executive (Financial Services)",
        "Strategic Account Executive - Netherlands",
        "Inside Sales Representative 2 - Own Quota",
        "Outbound Sales Specialist",
        "Sales Development Representative (SDR)",
        "Business Development Representative (BDR)",
        "Product Marketing - Agents",
        "Partner Marketing Manager",
        "Growth Marketing Lead",
        "Content Marketing Manager",
        "Marketing Copywriter",
        "Copywriter",
        "Brand Marketing Associate",
        "Email Marketing Specialist",
        "Deal Operations Strategist",
        "Billing Operations Manager",
        "Marketplace Operations",
        "Operations Specialist",
        "Revenue Ops Analyst",
        "Service Desk Engineer",
        "Help Desk Technician",
        "Network Administrator (Remote)",
        "IAM Engineer",
        "Corporate IT Support",
        "IT Engineer",
        "Payroll Coordinator",
        "Technical Recruiter",
        "Customer Success Systems Manager",
    ],
)
def test_non_target_sales_marketing_ops_it_titles_blocked(bad_title: str) -> None:
    fd = evaluate_job(_job(title=bad_title))
    assert fd.passed is False, f"Expected blocked for title={bad_title!r}"
    assert any("Non-Target Role" in r or "Sales" in r for r in fd.kill_reasons)


@pytest.mark.parametrize(
    "matcher_bad_snippet",
    [
        "Enterprise Account Executive for SaaS sales",
        "Inside Sales Representative with Own Quota",
        "Product Marketing manager role",
        "Partner Marketing team",
        "Marketing Copywriter for landing pages",
        "Deal Operations specialist",
        "Billing Operations role",
        "Marketplace Operations analyst",
        "Operations Specialist remote",
        "Service Desk technician",
        "Help Desk analyst",
        "Network Administrator Linux",
        "IAM Engineer Okta",
        "Corporate IT admin",
        "IT Engineer remote",
        "Payroll specialist",
        "Recruiter hiring engineers",
        "Human Resources generalist",
        "Customer Success manager",
        "USA Only remote position",
    ],
)
def test_matcher_red_flags_block_noise_roles(profile, matcher_bad_snippet: str) -> None:
    flags = detect_red_flags(matcher_bad_snippet)
    assert len(flags) >= 1, f"Expected red flag for {matcher_bad_snippet!r}"
    res = match_jd(f"{matcher_bad_snippet}\nPython LLM RAG API", profile)
    assert res.decision == RoutingDecision.SKIP_RED_FLAG


# ---------------------------------------------------------------------------
# 3. Clean global / India AI, Data, Video, Flutter roles MUST pass (10 cases)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "title,location",
    [
        ("Junior AI & Python Automation Engineer", "Anywhere in the World"),
        ("AI Creative Engineer (Social Media)", "Anywhere in the World"),
        ("Data & LLM Evaluation Analyst", "India Remote"),
        ("Frontend Engineer", "Anywhere in the World"),
        ("Machine Learning Engineer, Assistance Engineering", "Anywhere in the World"),
        ("Flutter & Dart Developer", "India"),
        ("Python Automation Intern", "Worldwide"),
        ("AI Video Clipping Engineer", "Work from anywhere"),
        ("Junior Backend Engineer (Python)", "APAC / India Remote"),
        ("Associate Data Analyst", "Remote - Global"),
    ],
)
def test_legitimate_target_roles_pass_filters(title: str, location: str) -> None:
    fd = evaluate_job(_job(title=title, location=location, remote_scope=location))
    assert fd.passed is True, f"False block for {title!r} @ {location!r}: {fd.kill_reasons}"


# ---------------------------------------------------------------------------
# 4. Naukri safety advisory & Wellfound confirmation Gmail parity (20 cases)
# ---------------------------------------------------------------------------
_GMAIL_FIX_CASES = [
    ("How to make your job search safer", "info@naukri.com", "Watch out for a fake job offer asking for fees.", "IRRELEVANT"),
    ("Safety tips for job seekers", "tips@naukri.com", "Never accept a fraudulent job offer or pay money.", "IRRELEVANT"),
    ("Avoid job scams this season", "noreply@portal.com", "Signs of a job scam: instant job offer without interview.", "IRRELEVANT"),
    ("Stay safe from fraud", "trust@jobs.in", "Beware of fake recruiters sending a job offer.", "IRRELEVANT"),
    ("Recruitment fraud advisory", "security@company.com", "Please note: never pay money for a job offer.", "IRRELEVANT"),
    ("Make your job search safer with these 5 checks", "naukri@naukri.com", "Fake job offer letters are common.", "IRRELEVANT"),
    ("Alert: Job Scam Prevention", "help@board.io", "Report any fraudulent job offer immediately.", "IRRELEVANT"),
    ("How to spot a fake job offer", "blog@careers.com", "A real job offer never asks for deposits.", "IRRELEVANT"),
    ("Application to Elvoro successfully submitted", "team@wellfound.com", "Your application to Elvoro successfully submitted.", "APPLIED"),
    ("Your application to Acme AI was successfully submitted", "no-reply@wellfound.com", "We will notify you if they reply.", "APPLIED"),
    ("Application has been successfully submitted", "jobs@angel.co", "Thanks! View your applications on Wellfound.", "APPLIED"),
    ("Application to Ritual successfully submitted", "notifications@wellfound.com", "Application to Ritual successfully submitted on Wellfound.", "APPLIED"),
    ("Application to Airbnb was successfully submitted", "careers@airbnb.com", "Recruiting team received it.", "APPLIED"),
    ("Application successfully submitted", "noreply@ashbyhq.com", "Thank you for your time.", "APPLIED"),
    ("Thank you for applying to OpenAI", "no-reply@ashbyhq.com", "We received your application.", "APPLIED"),
    ("Formal Offer Letter - AI Engineer", "people@startup.ai", "We are pleased to offer you the position.", "OFFER"),
    ("Job Offer & Compensation Package", "hr@goodco.io", "Welcome aboard! Signed offer letter attached.", "OFFER"),
    ("Interview Invitation", "talent@goodco.io", "Pick a Calendly.com slot for your technical round.", "INTERVIEW"),
    ("Online Assessment Ready", "noreply@alignerr.com", "Please complete your assessment.", "ASSESSMENT"),
    ("Application Status Update", "jobs@lever.co", "Unfortunately we are not moving forward.", "REJECTED"),
]


@pytest.mark.parametrize("subject,sender,body,expected", _GMAIL_FIX_CASES)
def test_naukri_and_wellfound_python_classifier(
    subject: str, sender: str, body: str, expected: str
) -> None:
    status, conf, _ = classify_status_email(subject, sender, body)
    assert status == expected
    assert 0.0 <= conf <= 1.0


def test_naukri_and_wellfound_js_parity_both_core_and_unified_gs() -> None:
    payload = [
        {"subject": s, "sender": frm, "body": b, "expected": exp}
        for s, frm, b, exp in _GMAIL_FIX_CASES
    ]
    js = f"""
    const assert = require('assert');
    const core = require({json.dumps(str(JS_CORE_PATH))});
    const unified = require({json.dumps(str(UNIFIED_GS_PATH))});
    const cases = {json.dumps(payload)};
    for (const c of cases) {{
      const r1 = core.classifyStatusEmail(c.subject, c.sender, c.body);
      const r2 = unified.classifyStatusEmail(c.subject, c.sender, c.body);
      assert.strictEqual(r1.status, c.expected, 'classifier_core mismatch for ' + c.subject + ': ' + r1.status);
      assert.strictEqual(r2.status, c.expected, 'UnifiedCareerAutopilot mismatch for ' + c.subject + ': ' + r2.status);
    }}
    console.log('GMAIL_UNIFIED_PARITY_OK_' + cases.length);
    """
    proc = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=15)
    assert proc.returncode == 0, proc.stderr
    assert f"GMAIL_UNIFIED_PARITY_OK_{len(_GMAIL_FIX_CASES)}" in proc.stdout


# ---------------------------------------------------------------------------
# 5. drive_sync.py flat Resumes/, caching, retry & decoupling (10 tests)
# ---------------------------------------------------------------------------
def _seed_drive_fixture(tmp_path: Path):
    resumes_dir = tmp_path / "resumes"
    resumes_dir.mkdir(exist_ok=True)
    for base in BASE_RESUME_FILENAMES:
        (resumes_dir / base).write_bytes(b"%PDF-1.4 base")
    active_pdf = "Anish_Resume__ActiveCo__AI_Eng__2026-12-21.pdf"
    skipped_pdf = "Anish_Resume__NoiseCo__Sales__2026-12-16.pdf"
    (resumes_dir / active_pdf).write_bytes(b"%PDF-1.4 active")
    (resumes_dir / skipped_pdf).write_bytes(b"%PDF-1.4 skipped")

    db_path = tmp_path / "hist.sqlite"
    store = JobStore(db_path=db_path)
    j1 = JobPosting(
        job_id="job_active_1",
        title="AI Engineer",
        company="ActiveCo",
        source="remotive",
        apply_url="https://active.co/1",
        canonical_url="https://active.co/1",
        location="Worldwide",
        remote_scope="Worldwide",
    )
    j2 = JobPosting(
        job_id="job_skip_1",
        title="Inside Sales",
        company="NoiseCo",
        source="remotive",
        apply_url="https://noise.co/2",
        canonical_url="https://noise.co/2",
        location="USA",
        remote_scope="USA",
    )
    store.upsert_job(j1, composite_score=130.0, match_score=90, lane="ai-dev", resume_pdf_path=str(resumes_dir / active_pdf))
    store.upsert_job(j2, composite_score=80.0, match_score=50, lane="ai-dev", resume_pdf_path=str(resumes_dir / skipped_pdf))
    store.mark_status("job_skip_1", JobStatus.SKIPPED)
    return resumes_dir, db_path, active_pdf, skipped_pdf


def test_drive_sync_uses_flat_resumes_folder_and_excludes_skipped_pdfs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resumes_dir, db_path, active_pdf, skipped_pdf = _seed_drive_fixture(tmp_path)
    captured_calls: list[list[str]] = []
    files_from_contents: list[str] = []

    def fake_rclone(args: list[str], timeout_sec: int = 120):
        captured_calls.append(args)
        if args[0] == "copy" and "--files-from" in args:
            lf = Path(args[args.index("--files-from") + 1])
            files_from_contents.extend(lf.read_text(encoding="utf-8").splitlines())
        if args[0] == "link":
            name = args[1].split("/")[-1]
            return subprocess.CompletedProcess(["rclone", *args], 0, f"https://drive.google.com/file/{name}\n", "")
        return subprocess.CompletedProcess(["rclone", *args], 0, "", "")

    monkeypatch.setattr("modules.sheets_sync.drive_sync._run_rclone", fake_rclone)
    cache_path = tmp_path / "sync" / "drive_link_cache.json"
    feed_path = tmp_path / "sync" / "daily_jobs_feed.json"

    res = sync_radar_to_drive(
        db_path=db_path,
        resumes_dir=resumes_dir,
        feed_out_path=feed_path,
        link_cache_path=cache_path,
        date_str="2026-12-21",
        suggestion_mode=False,
        link_retries=0,
    )
    assert res["remote_folder"] == "gdrive:Career_Autopilot_Resumes/Resumes"
    assert res["feed_uploaded"] is True
    assert active_pdf in files_from_contents
    assert skipped_pdf not in files_from_contents
    for base in BASE_RESUME_FILENAMES:
        assert base in files_from_contents
    copy_call = [c for c in captured_calls if c[0] == "copy"][0]
    assert "--ignore-existing" in copy_call
    assert cache_path.is_file()


def test_drive_sync_second_run_hits_link_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resumes_dir, db_path, _, _ = _seed_drive_fixture(tmp_path)
    link_calls: list[str] = []

    def fake_rclone(args: list[str], timeout_sec: int = 120):
        if args[0] == "link":
            link_calls.append(args[1])
            return subprocess.CompletedProcess(["rclone", *args], 0, f"https://drive.google.com/id/{len(link_calls)}\n", "")
        return subprocess.CompletedProcess(["rclone", *args], 0, "", "")

    monkeypatch.setattr("modules.sheets_sync.drive_sync._run_rclone", fake_rclone)
    cache_path = tmp_path / "sync" / "drive_link_cache.json"
    feed_path = tmp_path / "sync" / "daily_jobs_feed.json"

    res1 = sync_radar_to_drive(db_path=db_path, resumes_dir=resumes_dir, feed_out_path=feed_path, link_cache_path=cache_path, date_str="2026-12-21", suggestion_mode=False, link_retries=0)
    assert res1["fresh_links_fetched"] == 5
    assert res1["cache_hits"] == 0
    link_calls.clear()

    res2 = sync_radar_to_drive(db_path=db_path, resumes_dir=resumes_dir, feed_out_path=feed_path, link_cache_path=cache_path, date_str="2026-12-21", suggestion_mode=False, link_retries=0)
    assert res2["fresh_links_fetched"] == 0
    assert res2["cache_hits"] == 5
    assert len(link_calls) == 0


def test_drive_sync_partial_link_timeout_still_uploads_daily_feed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resumes_dir, db_path, active_pdf, _ = _seed_drive_fixture(tmp_path)
    uploaded_feed = False

    def fake_rclone(args: list[str], timeout_sec: int = 120):
        nonlocal uploaded_feed
        if args[0] == "link" and active_pdf in args[1]:
            raise subprocess.TimeoutExpired(cmd=["rclone", *args], timeout=timeout_sec)
        if args[0] == "link":
            return subprocess.CompletedProcess(["rclone", *args], 0, "https://drive.google.com/ok\n", "")
        if args[0] == "copyto" and args[2].endswith("Sync/daily_jobs_feed.json"):
            uploaded_feed = True
        return subprocess.CompletedProcess(["rclone", *args], 0, "", "")

    monkeypatch.setattr("modules.sheets_sync.drive_sync._run_rclone", fake_rclone)
    cache_path = tmp_path / "sync" / "drive_link_cache.json"
    feed_path = tmp_path / "sync" / "daily_jobs_feed.json"

    res = sync_radar_to_drive(db_path=db_path, resumes_dir=resumes_dir, feed_out_path=feed_path, link_cache_path=cache_path, date_str="2026-12-21", suggestion_mode=False, link_retries=0)
    assert res["link_errors_count"] == 1
    assert active_pdf in res["link_errors"]
    assert res["feed_uploaded"] is True
    assert uploaded_feed is True
    assert feed_path.is_file()


def test_drive_sync_copy_timeout_still_writes_and_uploads_daily_feed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resumes_dir, db_path, _, _ = _seed_drive_fixture(tmp_path)

    def fake_rclone(args: list[str], timeout_sec: int = 120):
        if args[0] == "copy":
            raise subprocess.TimeoutExpired(cmd=["rclone", *args], timeout=timeout_sec)
        if args[0] == "link":
            return subprocess.CompletedProcess(["rclone", *args], 0, "https://drive.google.com/ok\n", "")
        return subprocess.CompletedProcess(["rclone", *args], 0, "", "")

    monkeypatch.setattr("modules.sheets_sync.drive_sync._run_rclone", fake_rclone)
    monkeypatch.setattr("modules.sheets_sync.drive_sync.time.sleep", lambda _: None)
    feed_path = tmp_path / "sync" / "daily_jobs_feed.json"
    res = sync_radar_to_drive(
        db_path=db_path,
        resumes_dir=resumes_dir,
        feed_out_path=feed_path,
        link_cache_path=tmp_path / "cache.json",
        date_str="2026-12-21",
        link_retries=0,
    )
    assert res["upload_error"] is not None
    assert res["feed_uploaded"] is True
    assert feed_path.is_file()


def test_drive_sync_retry_recovers_transient_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resumes_dir, db_path, active_pdf, _ = _seed_drive_fixture(tmp_path)
    attempts: dict[str, int] = {}

    def fake_rclone(args: list[str], timeout_sec: int = 120):
        if args[0] == "link" and active_pdf in args[1]:
            attempts["k"] = attempts.get("k", 0) + 1
            if attempts["k"] == 1:
                raise subprocess.TimeoutExpired(cmd=["rclone", *args], timeout=timeout_sec)
            return subprocess.CompletedProcess(["rclone", *args], 0, "https://drive.google.com/recovered\n", "")
        if args[0] == "link":
            return subprocess.CompletedProcess(["rclone", *args], 0, "https://drive.google.com/base\n", "")
        return subprocess.CompletedProcess(["rclone", *args], 0, "", "")

    monkeypatch.setattr("modules.sheets_sync.drive_sync._run_rclone", fake_rclone)
    monkeypatch.setattr("modules.sheets_sync.drive_sync.time.sleep", lambda _: None)
    res = sync_radar_to_drive(
        db_path=db_path,
        resumes_dir=resumes_dir,
        feed_out_path=tmp_path / "feed.json",
        link_cache_path=tmp_path / "cache.json",
        date_str="2026-12-21",
        suggestion_mode=False,
        link_retries=1,
    )
    assert res["drive_links"][active_pdf] == "https://drive.google.com/recovered"
    assert res["link_errors_count"] == 0
    assert attempts["k"] == 2


def test_drive_sync_feed_includes_priority_field_and_skipped_for_history_routing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resumes_dir, db_path, _, _ = _seed_drive_fixture(tmp_path)

    def fake_rclone(args: list[str], timeout_sec: int = 120):
        if args[0] == "link":
            return subprocess.CompletedProcess(["rclone", *args], 0, "https://drive.google.com/x\n", "")
        return subprocess.CompletedProcess(["rclone", *args], 0, "", "")

    monkeypatch.setattr("modules.sheets_sync.drive_sync._run_rclone", fake_rclone)
    feed_path = tmp_path / "feed.json"
    sync_radar_to_drive(
        db_path=db_path,
        resumes_dir=resumes_dir,
        feed_out_path=feed_path,
        link_cache_path=tmp_path / "cache.json",
        date_str="2026-12-21",
        link_retries=0,
    )
    data = json.loads(feed_path.read_text(encoding="utf-8"))
    by_id = {j["job_id"]: j for j in data["jobs"]}
    assert by_id["job_active_1"]["priority"] == "TOP PICK"
    assert by_id["job_active_1"]["match_score"] == 90
    assert by_id["job_skip_1"]["status"] == "SKIPPED"


def test_drive_sync_cache_invalidated_when_remote_folder_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resumes_dir, db_path, _, _ = _seed_drive_fixture(tmp_path)
    cache_path = tmp_path / "cache.json"
    cache_path.write_text(
        json.dumps(
            {
                "remote_folder": "gdrive:Career_Autopilot_Resumes/2026-12-12",
                "links": {"Anish_Universal_Resume.pdf": "https://old-link"},
            }
        ),
        encoding="utf-8",
    )

    def fake_rclone(args: list[str], timeout_sec: int = 120):
        if args[0] == "link":
            return subprocess.CompletedProcess(["rclone", *args], 0, "https://new-flat-link\n", "")
        return subprocess.CompletedProcess(["rclone", *args], 0, "", "")

    monkeypatch.setattr("modules.sheets_sync.drive_sync._run_rclone", fake_rclone)
    res = sync_radar_to_drive(
        db_path=db_path,
        resumes_dir=resumes_dir,
        feed_out_path=tmp_path / "feed.json",
        link_cache_path=cache_path,
        date_str="2026-12-21",
        link_retries=0,
    )
    assert res["cache_hits"] == 0
    assert res["drive_links"]["Anish_Universal_Resume.pdf"] == "https://new-flat-link"


# ---------------------------------------------------------------------------
# 6. UnifiedCareerAutopilot.gs full end-to-end mock-runtime tests in Node.js
# ---------------------------------------------------------------------------
def test_unified_apps_script_syntax_safety_and_mocked_workflows() -> None:
    # 1. Syntax & safety check
    gs_text = UNIFIED_GS_PATH.read_text(encoding="utf-8")
    for forbidden in ("moveToTrash", "deleteMessage", "deleteThread", "sendEmail", "moveToArchive"):
        assert forbidden not in gs_text
    assert 'insertSheet("Job_Alerts_Inbox")' not in gs_text
    assert 'insertSheet("Daily_Job_Digest")' not in gs_text

    # 2. Full runtime simulation inside Node.js
    js_test = f"""
    const assert = require('assert');
    const fs = require('fs');
    const vm = require('vm');

    class MockSheet {{
      constructor(name, grid) {{
        this.name = name;
        this.grid = grid ? grid.map(r => r.slice()) : [];
      }}
      getName() {{ return this.name; }}
      getLastRow() {{ return this.grid.length; }}
      getLastColumn() {{ return this.grid.reduce((m, r) => Math.max(m, r.length), 0); }}
      getMaxRows() {{ return Math.max(this.grid.length + 10, 50); }}
      setFrozenRows() {{}}
      getRange(row, col, numRows = 1, numCols = 1) {{
        const sheet = this;
        return {{
          getSheet: () => sheet,
          getRow: () => row,
          getColumn: () => col,
          getNumRows: () => numRows,
          getNumColumns: () => numCols,
          setDataValidation: () => {{}},
          getValues: () => {{
            const out = [];
            for (let r = 0; r < numRows; r++) {{
              const src = sheet.grid[row - 1 + r] || [];
              const rowArr = [];
              for (let c = 0; c < numCols; c++) rowArr.push(src[col - 1 + c] !== undefined ? src[col - 1 + c] : '');
              out.push(rowArr);
            }}
            return out;
          }},
          setValues: (vals) => {{
            for (let r = 0; r < vals.length; r++) {{
              while (sheet.grid.length < row + r) sheet.grid.push([]);
              for (let c = 0; c < vals[r].length; c++) sheet.grid[row - 1 + r][col - 1 + c] = vals[r][c];
            }}
          }},
          setValue: (v) => {{
            while (sheet.grid.length < row) sheet.grid.push([]);
            sheet.grid[row - 1][col - 1] = v;
          }}
        }};
      }}
      deleteRow(row) {{ this.grid.splice(row - 1, 1); }}
    }}

    const sheets = {{}};
    const mockSS = {{
      getSheetByName: (n) => sheets[n] || null,
      insertSheet: (n) => {{ sheets[n] = new MockSheet(n, []); return sheets[n]; }}
    }};

    const driveFiles = {{
      'daily_jobs_feed.json': {{
        content: JSON.stringify({{
          jobs: [
            {{ date_found: '2026-12-21', status: 'NEW', score: 130, lane: 'ai-dev', role_title: 'AI Eng', company: 'GoodCo', remote_scope: 'Worldwide', key_specs: 'python, llm', apply_url: 'https://good.co/1', readable_resume_file: 'a.pdf', drive_resume_url: 'https://drive/a', job_id: 'job_p1' }},
            {{ date_found: '2026-12-21', status: 'SKIPPED', score: 80, lane: 'ai-dev', role_title: 'Sales', company: 'BadCo', remote_scope: 'USA', key_specs: 'sales', apply_url: 'https://bad.co/2', readable_resume_file: 'b.pdf', drive_resume_url: '', job_id: 'job_s1' }}
          ]
        }}),
        getBlob: function() {{ return {{ getDataAsString: () => this.content }}; }},
        setContent: function(c) {{ this.content = c; }}
      }}
    }};

    const mockSyncFolder = {{
      getFilesByName: (name) => ({{
        hasNext: () => !!driveFiles[name],
        next: () => driveFiles[name]
      }}),
      createFile: (name, content) => {{
        driveFiles[name] = {{ content, getBlob: () => ({{ getDataAsString: () => content }}), setContent: function(c) {{ this.content = c; }} }};
        return driveFiles[name];
      }}
    }};

    const registeredTriggers = [];
    const labels = {{}};
    const mockThreads = [
      {{
        getId: () => 't_naukri',
        getMessages: () => [{{ getId: () => 'm1', getSubject: () => 'How to make your job search safer', getFrom: () => 'info@naukri.com', getPlainBody: () => 'Watch for fake job offer scams.', getDate: () => new Date('2026-12-21T02:00:00Z') }}],
        addLabel: function(l) {{ this._label = l; }}
      }},
      {{
        getId: () => 't_wellfound',
        getMessages: () => [{{ getId: () => 'm2', getSubject: () => 'Application to Elvoro successfully submitted', getFrom: () => 'noreply@wellfound.com', getPlainBody: () => 'Application to Elvoro successfully submitted. https://wellfound.com/jobs/1', getDate: () => new Date('2026-12-21T03:00:00Z') }}],
        addLabel: function(l) {{ this._label = l; }}
      }}
    ];

    const sandbox = {{
      console, Date, JSON, Math, String, Number, Array, Object, RegExp, Error,
      module: {{ exports: {{}} }},
      SpreadsheetApp: {{
        getActiveSpreadsheet: () => mockSS,
        newDataValidation: () => ({{ requireValueInList() {{ return this; }}, setAllowInvalid() {{ return this; }}, build() {{ return {{}}; }} }}),
        getUi: () => ({{ createMenu: () => ({{ addItem() {{ return this; }}, addToUi() {{}} }}) }})
      }},
      DriveApp: {{
        getFoldersByName: () => ({{ hasNext: () => true, next: () => ({{ getFoldersByName: () => ({{ hasNext: () => true, next: () => mockSyncFolder }}) }}) }})
      }},
      GmailApp: {{
        getUserLabelByName: (n) => labels[n] || null,
        createLabel: (n) => {{ labels[n] = n; return n; }},
        search: () => mockThreads
      }},
      ScriptApp: {{
        getProjectTriggers: () => registeredTriggers.slice(),
        deleteTrigger: (t) => {{ const i = registeredTriggers.indexOf(t); if (i >= 0) registeredTriggers.splice(i, 1); }},
        newTrigger: (fn) => ({{
          timeBased() {{ return this; }},
          everyMinutes(m) {{ this._sched = m + 'm'; return this; }},
          everyHours(h) {{ this._sched = h + 'h'; return this; }},
          forSpreadsheet() {{ return this; }},
          onEdit() {{ this._sched = 'onEdit'; return this; }},
          create() {{ registeredTriggers.push({{ getHandlerFunction: () => fn, sched: this._sched }}); }}
        }})
      }},
      Logger: {{ log: () => {{}} }}
    }};

    vm.runInNewContext(fs.readFileSync({json.dumps(str(UNIFIED_GS_PATH))}, 'utf8'), sandbox);
    const mod = sandbox.module.exports;

    // A) Dynamic header detection: Row 1 / Col A AND shifted Row 6 / Col B
    const shifted = new MockSheet('Action_Queue', [
      [], [], [], [], [],
      ['', 'Date Found', 'Status', 'Priority', 'Match Score', 'Lane', 'Role Title', 'Company', 'Remote Scope', 'Key Specs', 'Direct Apply URL', 'Readable Resume File', 'Google Drive Resume Link', 'Job ID']
    ]);
    const shiftedLayout = mod.detectTableLayout_(shifted, mod.ACTION_QUEUE_HEADERS);
    assert.strictEqual(shiftedLayout.headerRow, 6);
    assert.strictEqual(shiftedLayout.startCol, 2);
    assert.strictEqual(shiftedLayout.colMap.status, 3);
    assert.strictEqual(shiftedLayout.colMap.job_id, 14);

    // B) Fresh syncDailyRadarFromDrive creates Row-1/Col-A Action_Queue & All_Jobs_History
    const syncRes1 = mod.syncDailyRadarFromDrive();
    assert.strictEqual(syncRes1.appendedAction, 1);
    assert.strictEqual(syncRes1.routedToHistory, 1);
    assert.strictEqual(sheets['Action_Queue'].getLastRow(), 2);
    assert.strictEqual(sheets['All_Jobs_History'].getLastRow(), 2);
    assert.strictEqual(sheets['Job_Alerts_Inbox'], undefined);
    assert.strictEqual(sheets['Daily_Job_Digest'], undefined);

    // C) Second sync does NOT duplicate PENDING row
    const syncRes2 = mod.syncDailyRadarFromDrive();
    assert.strictEqual(syncRes2.appendedAction, 0);
    assert.strictEqual(sheets['Action_Queue'].getLastRow(), 2);

    // D) handleRadarEdit moves row edited to APPLIED -> All_Jobs_History & exports decisions JSON
    sheets['Action_Queue'].getRange(2, 2).setValue('APPLIED');
    const moved = mod.handleRadarEdit({{ range: sheets['Action_Queue'].getRange(2, 2, 1, 1) }});
    assert.strictEqual(moved, true);
    assert.strictEqual(sheets['Action_Queue'].getLastRow(), 1);
    assert.strictEqual(sheets['All_Jobs_History'].getLastRow(), 3);
    const exported = JSON.parse(driveFiles['sheet_decisions.json'].content);
    assert.strictEqual(exported.count, 2);
    assert.ok(exported.decisions.some(d => d.job_id === 'job_p1' && d.status === 'APPLIED'));
    assert.ok(exported.decisions.some(d => d.job_id === 'job_s1' && d.status === 'SKIPPED'));

    // E) syncCareerEmails logs ONLY Wellfound APPLIED to Applications_Tracker, blocks Naukri, no Job_Alerts_Inbox
    const emailRes = mod.syncCareerEmails();
    assert.strictEqual(emailRes.scanned, 2);
    assert.strictEqual(emailRes.logged, 1);
    assert.strictEqual(sheets['Applications_Tracker'].getLastRow(), 2);
    assert.strictEqual(sheets['Applications_Tracker'].getRange(2, 6).getValues()[0][0], 'APPLIED');
    assert.strictEqual(sheets['Job_Alerts_Inbox'], undefined);
    assert.strictEqual(sheets['Daily_Job_Digest'], undefined);

    // F) setupAllTriggers registers all 3 triggers in one click
    mod.setupAllTriggers();
    assert.strictEqual(registeredTriggers.length, 3);
    const fns = registeredTriggers.map(t => t.getHandlerFunction() + ':' + t.sched).sort();
    assert.deepStrictEqual(fns, ['handleRadarEdit:onEdit', 'syncCareerEmails:15m', 'syncDailyRadarFromDrive:1h']);

    console.log('UNIFIED_GS_WORKFLOW_OK');
    """
    proc = subprocess.run(["node", "-e", js_test], capture_output=True, text=True, timeout=20)
    assert proc.returncode == 0, proc.stderr
    assert "UNIFIED_GS_WORKFLOW_OK" in proc.stdout


@pytest.mark.parametrize(
    "raw_status,expected_norm,expected_is_history",
    [
        ("", "PENDING", False),
        ("NEW", "PENDING", False),
        ("PENDING", "PENDING", False),
        ("SHORTLISTED", "PENDING", False),
        ("applied", "APPLIED", True),
        ("REJECTED", "REJECTED", True),
        ("IGNORED", "REJECTED", True),
        ("SKIP", "SKIPPED", True),
        ("SKIPPED", "SKIPPED", True),
        ("INTERVIEW", "INTERVIEW", True),
        ("ASSESSMENT", "ASSESSMENT", True),
        ("OFFER", "OFFER", True),
    ],
)
def test_unified_gs_status_normalization_matrix(
    raw_status: str, expected_norm: str, expected_is_history: bool
) -> None:
    js = f"""
    const assert = require('assert');
    const unified = require({json.dumps(str(UNIFIED_GS_PATH))});
    const norm = unified.normalizeStatus_({json.dumps(raw_status)});
    assert.strictEqual(norm, {json.dumps(expected_norm)});
    assert.strictEqual(unified.isHistoryStatus_(norm), {json.dumps(expected_is_history)});
    console.log('STATUS_OK');
    """
    proc = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=10)
    assert proc.returncode == 0, proc.stderr
    assert "STATUS_OK" in proc.stdout

