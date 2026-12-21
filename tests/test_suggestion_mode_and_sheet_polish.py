"""105+ regression tests for Suggestion-Based Resume Mode, tightened non-tech filters, and Apps Script polish."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

import career_cli
from modules.job_radar.filters import evaluate_job
from modules.job_radar.models import JobPosting, JobStatus
from modules.job_radar.store import JobStore
from modules.resume_engine.matcher import detect_red_flags, match_jd
from modules.resume_engine.naming import BASE_RESUME_FILENAMES, recommend_resume_for_job
from modules.resume_engine.schema import RoutingDecision, load_career_profile
from modules.sheets_sync.drive_sync import _compute_priority, sync_radar_to_drive

REPO_ROOT = Path(__file__).resolve().parent.parent
PROFILE_PATH = REPO_ROOT / "data" / "career_profile.json"
UNIFIED_GS_PATH = REPO_ROOT / "modules" / "sheets_sync" / "UnifiedCareerAutopilot.gs"


@pytest.fixture(scope="module")
def profile():
    return load_career_profile(PROFILE_PATH)


def _job(title: str, company: str = "GoodTech", location: str = "Worldwide") -> JobPosting:
    return JobPosting(
        job_id="job_sugg_test",
        title=title,
        company=company,
        source="himalayas",
        apply_url="https://himalayas.app/companies/goodtech/jobs/1",
        canonical_url="https://himalayas.app/companies/goodtech/jobs/1",
        location=location,
        remote_scope=location,
        description="Remote Python AI role.",
    )


# ---------------------------------------------------------------------------
# 1. recommend_resume_for_job mapping matrix (36 cases)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "title,desc,lane,expected_label,expected_file",
    [
        # AI Automation Resume (12)
        ("Python Coding Specialist - AI Trainer", "", "ai-dev", "AI Automation Resume", "Anish_Tailored_ai_automation.pdf"),
        ("AI Automation Engineer", "", "ai-dev", "AI Automation Resume", "Anish_Tailored_ai_automation.pdf"),
        ("LLM Application Developer", "", "ai-dev", "AI Automation Resume", "Anish_Tailored_ai_automation.pdf"),
        ("RAG Systems Engineer", "", "ai-dev", "AI Automation Resume", "Anish_Tailored_ai_automation.pdf"),
        ("AI Agent Builder", "", "ai-dev", "AI Automation Resume", "Anish_Tailored_ai_automation.pdf"),
        ("AI Orchestrator (AI Product Builder)", "", "ai-dev", "AI Automation Resume", "Anish_Tailored_ai_automation.pdf"),
        ("Machine Learning Engineer", "", "ai-dev", "AI Automation Resume", "Anish_Tailored_ai_automation.pdf"),
        ("Workflow Automation Specialist (n8n / Zapier)", "", "ai-dev", "AI Automation Resume", "Anish_Tailored_ai_automation.pdf"),
        ("Python Engineer", "", "ai-dev", "AI Automation Resume", "Anish_Tailored_ai_automation.pdf"),
        ("Prompt Engineer", "", "ai-dev", "AI Automation Resume", "Anish_Tailored_ai_automation.pdf"),
        ("LangChain Developer", "", "ai-dev", "AI Automation Resume", "Anish_Tailored_ai_automation.pdf"),
        ("Software Engineer", "Build Gemini and Groq LLM agent workflows in Python", "ai-dev", "AI Automation Resume", "Anish_Tailored_ai_automation.pdf"),
        # AI Video Automation Resume (9)
        ("AI Video Automation Engineer", "", "ai-dev", "AI Video Automation Resume", "Anish_Tailored_ai_video_automation.pdf"),
        ("Video Editor (Shorts / Reels)", "", "ai-dev", "AI Video Automation Resume", "Anish_Tailored_ai_video_automation.pdf"),
        ("Dubbing Specialist", "", "video-tech", "AI Video Automation Resume", "Anish_Tailored_ai_video_automation.pdf"),
        ("Subtitling & Captions Engineer", "", "ai-dev", "AI Video Automation Resume", "Anish_Tailored_ai_video_automation.pdf"),
        ("FFmpeg Media Pipeline Developer", "", "ai-dev", "AI Video Automation Resume", "Anish_Tailored_ai_video_automation.pdf"),
        ("Remotion Video Developer", "", "ai-dev", "AI Video Automation Resume", "Anish_Tailored_ai_video_automation.pdf"),
        ("Whisper Transcription Engineer", "", "ai-dev", "AI Video Automation Resume", "Anish_Tailored_ai_video_automation.pdf"),
        ("YouTube Automation Specialist", "", "ai-dev", "AI Video Automation Resume", "Anish_Tailored_ai_video_automation.pdf"),
        ("Creative Technologist", "Remotion, FFmpeg, faster-whisper video clipping pipeline", "video-tech", "AI Video Automation Resume", "Anish_Tailored_ai_video_automation.pdf"),
        # Data & LLM Analyst Resume (9)
        ("Data Analyst", "", "ai-dev", "Data & LLM Analyst Resume", "Anish_Tailored_data_llm_analyst.pdf"),
        ("Data Scientist", "", "ai-dev", "Data & LLM Analyst Resume", "Anish_Tailored_data_llm_analyst.pdf"),
        ("Data Engineer", "", "ai-dev", "Data & LLM Analyst Resume", "Anish_Tailored_data_llm_analyst.pdf"),
        ("LLM Evaluation Analyst", "", "data-ops", "Data & LLM Analyst Resume", "Anish_Tailored_data_llm_analyst.pdf"),
        ("SQL & Analytics Engineer", "", "ai-dev", "Data & LLM Analyst Resume", "Anish_Tailored_data_llm_analyst.pdf"),
        ("Abstention Benchmarking Researcher", "", "data-ops", "Data & LLM Analyst Resume", "Anish_Tailored_data_llm_analyst.pdf"),
        ("ETL & Data Warehouse Developer", "", "ai-dev", "Data & LLM Analyst Resume", "Anish_Tailored_data_llm_analyst.pdf"),
        ("Reporting Analyst (Power BI)", "", "ai-dev", "Data & LLM Analyst Resume", "Anish_Tailored_data_llm_analyst.pdf"),
        ("Associate Analyst", "Run SQL queries, Pandas datasets, and LLM evaluation benchmarks", "data-ops", "Data & LLM Analyst Resume", "Anish_Tailored_data_llm_analyst.pdf"),
        # Universal ATS Resume (6)
        ("Frontend Engineer", "", "ai-dev", "Universal ATS Resume", "Anish_Universal_Resume.pdf"),
        ("React Developer", "", "ai-dev", "Universal ATS Resume", "Anish_Universal_Resume.pdf"),
        ("Flutter Mobile Developer", "", "flutter", "Universal ATS Resume", "Anish_Universal_Resume.pdf"),
        ("iOS / Android Engineer", "", "ai-dev", "Universal ATS Resume", "Anish_Universal_Resume.pdf"),
        ("Junior Software Developer", "Maintain general web UI components and docs.", "ai-dev", "Universal ATS Resume", "Anish_Universal_Resume.pdf"),
        ("Full-Stack Web Developer", "HTML, CSS, REST endpoints, PostgreSQL.", "ai-dev", "Universal ATS Resume", "Anish_Universal_Resume.pdf"),
    ],
)
def test_recommend_resume_for_job_matrix(
    title: str, desc: str, lane: str, expected_label: str, expected_file: str
) -> None:
    label, fname = recommend_resume_for_job(title, desc, lane)
    assert label == expected_label
    assert fname == expected_file
    assert fname in BASE_RESUME_FILENAMES


# ---------------------------------------------------------------------------
# 2. Tightened non-target title & title-geo-tag kill matrix (36 cases)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "title,expected_pass",
    [
        ("Community & Belonging Partner", False),
        ("Community and Belonging Lead", False),
        ("Community Partner", False),
        ("Candidate Experience Specialist, Team Lead (APJ)", False),
        ("Candidate Experience Coordinator", False),
        ("People Partner", False),
        ("Talent Partner", False),
        ("AI Social Media Manager (Remote, LATAM)", False),
        ("Social Media Manager", False),
        ("Product Manager, Observability", False),
        ("Project Manager", False),
        ("Program Manager", False),
        ("Welsh Audio Specialist - Freelance AI Trainer Project", False),
        ("Language Specialist (Spanish)", False),
        ("Audio Specialist (German)", False),
        ("Python Engineer (Remote, LATAM)", False),
        ("AI Engineer - LATAM", False),
        ("Backend Developer (EMEA)", False),
        ("Frontend Engineer (Remote, EMEA)", False),
        ("Full-Stack Engineer (Europe Only)", False),
        ("ML Engineer (US Only)", False),
        ("Data Engineer (USA Only)", False),
        ("Python Dev (UK Only)", False),
        ("Software Engineer (Canada Only)", False),
        ("AI Developer (Remote, US)", False),
        ("AI Developer (Remote, UK)", False),
        ("AI Developer (Remote, EU)", False),
        ("AI Developer (Remote, Europe)", False),
        ("AI Developer (Remote, Canada)", False),
        # Valid roles MUST pass
        ("Python Coding Specialist - AI Trainer", True),
        ("SWE Infrastructure Specialist (JS/TS/Python)", True),
        ("Canonical Python Engineer", True),
        ("AI Training Specialist - Python/Typescript Engineer", True),
        ("AI Orchestrator (AI Product Builder)", True),
        ("AI Creative Engineer (Social Media)", True),
        ("Junior AI & Python Automation Engineer", True),
    ],
)
def test_tightened_non_tech_and_title_geo_tags(title: str, expected_pass: bool) -> None:
    fd = evaluate_job(_job(title=title))
    assert fd.passed is expected_pass, f"{title!r}: expected {expected_pass}, got {fd.passed} ({fd.kill_reasons})"


@pytest.mark.parametrize(
    "snippet",
    [
        "Community & Belonging Partner",
        "Candidate Experience Specialist",
        "People Partner remote",
        "Talent Partner team",
        "Social Media Manager",
        "Product Manager role",
        "Project Manager role",
        "Program Manager role",
        "Welsh translator needed",
        "Language Specialist Hindi",
        "Audio Specialist French",
        "Developer (Remote, LATAM)",
    ],
)
def test_matcher_red_flags_block_new_non_tech_roles(profile, snippet: str) -> None:
    assert detect_red_flags(snippet), f"Expected red flag for {snippet!r}"
    res = match_jd(f"{snippet}\nPython LLM RAG", profile)
    assert res.decision == RoutingDecision.SKIP_RED_FLAG


# ---------------------------------------------------------------------------
# 3. Suggestion-Mode zero-PDF-render, 4-base-resume upload & SKIPPED/Filtered (15 cases)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "match_score,status,expected_priority",
    [
        (95, "SKIPPED", "Filtered"),
        (80, "SKIP", "Filtered"),
        (74, "SKIPPED", "Filtered"),
        (51, "SKIPPED", "Filtered"),
        (26, "SKIPPED", "Filtered"),
        (90, "NEW", "TOP PICK"),
        (80, "NEW", "TOP PICK"),
        (79, "NEW", "HIGH"),
        (70, "NEW", "HIGH"),
        (69, "NEW", "NORMAL"),
        (65, "NEW", "NORMAL"),
        (64, "NEW", "LOW"),
        (90, "APPLIED", "TOP PICK"),
    ],
)
def test_priority_marks_skipped_as_filtered(
    match_score: int, status: str, expected_priority: str
) -> None:
    assert _compute_priority(match_score, status) == expected_priority


def test_suggestion_mode_uploads_only_4_base_resumes_and_exports_labels(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resumes_dir = tmp_path / "resumes"
    resumes_dir.mkdir()
    for base in BASE_RESUME_FILENAMES:
        (resumes_dir / base).write_bytes(b"%PDF-1.4 base")
    # Extra per-job PDF that MUST NOT be uploaded in Suggestion Mode
    (resumes_dir / "Anish_Resume__OldCo__OldRole__2026-12-12.pdf").write_bytes(b"%PDF-1.4 old")

    db_path = tmp_path / "hist.sqlite"
    store = JobStore(db_path=db_path)
    j_ai = _job("Python AI Automation Engineer")
    j_ai.job_id = "job_ai_1"
    j_vid = _job("AI Video Clipping Engineer")
    j_vid.job_id = "job_vid_1"
    j_vid.canonical_url = "https://himalayas.app/jobs/vid"
    j_skip = _job("Product Manager")
    j_skip.job_id = "job_skip_1"
    j_skip.canonical_url = "https://himalayas.app/jobs/pm"

    store.upsert_job(j_ai, composite_score=115.0, match_score=86, lane="ai-dev")
    store.upsert_job(j_vid, composite_score=112.0, match_score=82, lane="video-tech")
    store.upsert_job(j_skip, composite_score=95.0, match_score=78, lane="ai-dev")
    store.mark_status("job_skip_1", JobStatus.SKIPPED)

    uploaded_files: list[str] = []

    def fake_rclone(args: list[str], timeout_sec: int = 120):
        if args[0] == "copy" and "--files-from" in args:
            lf = Path(args[args.index("--files-from") + 1])
            uploaded_files.extend(lf.read_text(encoding="utf-8").splitlines())
        if args[0] == "link":
            name = args[1].split("/")[-1]
            return subprocess.CompletedProcess(["rclone", *args], 0, f"https://drive.google.com/base/{name}\n", "")
        return subprocess.CompletedProcess(["rclone", *args], 0, "", "")

    monkeypatch.setattr("modules.sheets_sync.drive_sync._run_rclone", fake_rclone)
    feed_path = tmp_path / "daily_jobs_feed.json"
    cache_path = tmp_path / "drive_link_cache.json"

    res = sync_radar_to_drive(
        db_path=db_path,
        resumes_dir=resumes_dir,
        feed_out_path=feed_path,
        link_cache_path=cache_path,
        date_str="2026-12-21",
        link_retries=0,
    )
    assert res["uploaded_pdfs_count"] == 4
    assert set(uploaded_files) == set(BASE_RESUME_FILENAMES)
    assert "Anish_Resume__OldCo__OldRole__2026-12-12.pdf" not in uploaded_files

    feed = json.loads(feed_path.read_text(encoding="utf-8"))
    by_id = {j["job_id"]: j for j in feed["jobs"]}
    assert by_id["job_ai_1"]["recommended_resume"] == "AI Automation Resume"
    assert by_id["job_ai_1"]["readable_resume_file"] == "Anish_Tailored_ai_automation.pdf"
    assert by_id["job_vid_1"]["recommended_resume"] == "AI Video Automation Resume"
    assert by_id["job_skip_1"]["status"] == "SKIPPED"
    assert by_id["job_skip_1"]["priority"] == "Filtered"


def test_morning_cli_defaults_to_suggestion_mode_zero_pdf_render(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: dict[str, object] = {}

    def fake_pipeline(**kw):
        captured.update(kw)
        from modules.job_radar.models import DailyDigest
        d = DailyDigest(date_str="2026-12-21", generated_at="2026-12-21T00:00:00Z", total_fetched=0, total_after_dedup=0, total_after_filter=0, tailored_count=0)
        md = tmp_path / "d.md"
        md.write_text("ok", encoding="utf-8")
        return d, {"md": md}

    monkeypatch.setattr(career_cli, "run_radar_pipeline", fake_pipeline)
    monkeypatch.setattr(career_cli, "check_token_status", lambda env_path=".env": type("S", (), {"state": "valid", "days_remaining": 50})())

    rc = career_cli.main(["morning", "--offline-sample", "--no-drive-sync", "--db-path", str(tmp_path / "h.sqlite")])
    assert rc == 0
    assert captured["no_pdf"] is True
    assert captured["max_tailor"] == 0


# ---------------------------------------------------------------------------
# 4. Node.js UnifiedCareerAutopilot.gs: Recommended Resume, SKIPPED/Filtered, formatting, Option A (20 checks)
# ---------------------------------------------------------------------------
def test_node_unified_gs_polish_formatting_and_option_a_guarantees() -> None:
    js = f"""
    const assert = require('assert');
    const fs = require('fs');
    const vm = require('vm');

    const formatEvents = [];
    class MockSheet {{
      constructor(name, grid) {{ this.name = name; this.grid = grid ? grid.map(r => r.slice()) : []; }}
      getName() {{ return this.name; }}
      getLastRow() {{ return this.grid.length; }}
      getLastColumn() {{ return this.grid.reduce((m, r) => Math.max(m, r.length), 0); }}
      getMaxRows() {{ return Math.max(this.grid.length + 10, 50); }}
      setFrozenRows() {{}}
      getRange(row, col, numRows = 1, numCols = 1) {{
        const sheet = this;
        return {{
          getSheet: () => sheet, getRow: () => row, getColumn: () => col,
          getNumRows: () => numRows, getNumColumns: () => numCols,
          setDataValidation: () => formatEvents.push({{ op: 'validation', sheet: sheet.name, row, col }}),
          setBorder: (t, l, b, r, v, h, color) => formatEvents.push({{ op: 'border', sheet: sheet.name, row, col, numCols, color }}),
          setVerticalAlignment: (a) => formatEvents.push({{ op: 'valign', sheet: sheet.name, row, a }}),
          setFontFamily: (f) => formatEvents.push({{ op: 'font', sheet: sheet.name, row, f }}),
          setFontSize: (s) => formatEvents.push({{ op: 'size', sheet: sheet.name, row, s }}),
          setBackground: (bg) => formatEvents.push({{ op: 'bg', sheet: sheet.name, row, bg }}),
          setNumberFormat: (fmt) => formatEvents.push({{ op: 'numfmt', sheet: sheet.name, row, col, fmt }}),
          getValues: () => {{
            const out = [];
            for (let r = 0; r < numRows; r++) {{
              const src = sheet.grid[row - 1 + r] || [];
              const arr = [];
              for (let c = 0; c < numCols; c++) arr.push(src[col - 1 + c] !== undefined ? src[col - 1 + c] : '');
              out.push(arr);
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

    // Use "Recommended Resume" header (not legacy "Readable Resume File")
    const aqHeaders = ['Date Found','Status','Priority','Match Score','Lane','Role Title','Company','Remote Scope','Key Specs','Direct Apply URL','Recommended Resume','Google Drive Resume Link','Job ID'];
    const hiHeaders = ['Date Found','Decision Date','Status','Priority','Match Score','Lane','Role Title','Company','Remote Scope','Key Specs','Direct Apply URL','Recommended Resume','Google Drive Resume Link','Job ID'];
    const sheets = {{
      Action_Queue: new MockSheet('Action_Queue', [aqHeaders]),
      All_Jobs_History: new MockSheet('All_Jobs_History', [hiHeaders])
    }};
    const mockSS = {{
      getSheetByName: (n) => sheets[n] || null,
      insertSheet: (n) => {{ sheets[n] = new MockSheet(n, []); return sheets[n]; }}
    }};
    const driveFiles = {{
      'daily_jobs_feed.json': {{
        content: JSON.stringify({{
          jobs: [
            {{ date_found: '2026-12-21', status: 'NEW', score: 111, match_score: 84, lane: 'ai-dev', role_title: 'Python AI Trainer', company: 'InvTech', remote_scope: 'Worldwide', recommended_resume: 'AI Automation Resume', readable_resume_file: 'Anish_Tailored_ai_automation.pdf', drive_resume_url: 'https://d/ai', job_id: 'j_ai' }},
            {{ date_found: '2026-12-21', status: 'SKIP', score: 95, match_score: 78, lane: 'ai-dev', role_title: 'Product Manager', company: 'PmCo', remote_scope: 'Remote', recommended_resume: 'Universal ATS Resume', readable_resume_file: 'Anish_Universal_Resume.pdf', drive_resume_url: 'https://d/u', job_id: 'j_pm' }}
          ]
        }}),
        getBlob: function() {{ return {{ getDataAsString: () => this.content }}; }},
        setContent: function(c) {{ this.content = c; }}
      }}
    }};
    const mockSyncFolder = {{
      getFilesByName: (n) => ({{ hasNext: () => !!driveFiles[n], next: () => driveFiles[n] }}),
      createFile: (n, c) => {{ driveFiles[n] = {{ content: c, getBlob: () => ({{ getDataAsString: () => c }}), setContent: function(x) {{ this.content = x; }} }}; return driveFiles[n]; }}
    }};
    const labels = {{}};
    const sandbox = {{
      console, Date, JSON, Math, String, Number, Array, Object, RegExp, Error,
      module: {{ exports: {{}} }},
      SpreadsheetApp: {{
        BorderStyle: {{ SOLID: 'SOLID' }},
        getActiveSpreadsheet: () => mockSS,
        newDataValidation: () => ({{ requireValueInList() {{ return this; }}, setAllowInvalid() {{ return this; }}, build() {{ return {{}}; }} }}),
        getUi: () => ({{ createMenu: () => ({{ addItem() {{ return this; }}, addToUi() {{}} }}) }})
      }},
      DriveApp: {{ getFoldersByName: () => ({{ hasNext: () => true, next: () => ({{ getFoldersByName: () => ({{ hasNext: () => true, next: () => mockSyncFolder }}) }}) }}) }},
      GmailApp: {{
        getUserLabelByName: (n) => labels[n] || null,
        createLabel: (n) => {{ labels[n] = n; return n; }},
        search: () => [{{
          getId: () => 't_li',
          getMessages: () => [{{ getId: () => 'm1', getSubject: () => 'Thank you for applying to Acme', getFrom: () => 'jobs-noreply@linkedin.com', getPlainBody: () => 'We received your application.', getDate: () => new Date('2026-12-21T04:00:00Z') }}],
          addLabel: () => {{}}
        }}]
      }},
      Logger: {{ log: () => {{}} }}
    }};

    vm.runInNewContext(fs.readFileSync({json.dumps(str(UNIFIED_GS_PATH))}, 'utf8'), sandbox);
    const mod = sandbox.module.exports;

    // 1. Recommended Resume header detected cleanly
    const aqLayout = mod.detectTableLayout_(sheets.Action_Queue, mod.ACTION_QUEUE_HEADERS);
    assert.strictEqual(aqLayout.colMap.readable_resume_file, 11);

    // 2. normalizeStatus_ NEVER returns bare SKIP
    assert.strictEqual(mod.normalizeStatus_('SKIP'), 'SKIPPED');
    assert.strictEqual(mod.normalizeStatus_('SKIPPED'), 'SKIPPED');

    // 3. computePriority_ forces Filtered on SKIPPED even for score 95
    assert.strictEqual(mod.computePriority_(95, 'HIGH', 'SKIPPED'), 'Filtered');
    assert.strictEqual(mod.computePriority_(95, 'TOP PICK', 'SKIP'), 'Filtered');

    // 4. syncDailyRadarFromDrive writes Recommended Resume label + SKIPPED/Filtered + applies borders & YYYY-MM-DD
    const r = mod.syncDailyRadarFromDrive();
    assert.strictEqual(r.appendedAction, 1);
    assert.strictEqual(r.routedToHistory, 1);
    assert.strictEqual(sheets.Action_Queue.grid[1][10], 'AI Automation Resume');
    assert.strictEqual(sheets.All_Jobs_History.grid[1][2], 'SKIPPED');
    assert.strictEqual(sheets.All_Jobs_History.grid[1][3], 'Filtered');
    assert.ok(formatEvents.some(e => e.op === 'border' && e.sheet === 'Action_Queue' && e.color === '#D1D5DB'));
    assert.ok(formatEvents.some(e => e.op === 'border' && e.sheet === 'All_Jobs_History' && e.color === '#D1D5DB'));
    assert.ok(formatEvents.some(e => e.op === 'numfmt' && e.sheet === 'Action_Queue' && e.col === 1 && e.fmt === 'yyyy-mm-dd'));
    assert.ok(formatEvents.some(e => e.op === 'numfmt' && e.sheet === 'All_Jobs_History' && e.col === 2 && e.fmt === 'yyyy-mm-dd'));
    assert.ok(formatEvents.some(e => e.op === 'font' && e.f === 'Roboto'));
    assert.ok(formatEvents.some(e => e.op === 'size' && e.s === 10));
    assert.ok(formatEvents.some(e => e.op === 'valign' && e.a === 'middle'));
    assert.ok(formatEvents.some(e => e.op === 'bg' && (e.bg === '#FFFFFF' || e.bg === '#F8FAFC')));

    // 5. syncCareerEmails logs real LinkedIn application into Applications_Tracker, formats row, NEVER creates Job_Alerts_Inbox
    const er = mod.syncCareerEmails();
    assert.strictEqual(er.logged, 1);
    assert.strictEqual(sheets.Applications_Tracker.grid[1][5], 'APPLIED');
    assert.ok(formatEvents.some(e => e.op === 'border' && e.sheet === 'Applications_Tracker'));
    assert.strictEqual(sheets.Job_Alerts_Inbox, undefined);
    assert.strictEqual(sheets.Daily_Job_Digest, undefined);

    console.log('SUGGESTION_MODE_AND_POLISH_OK');
    """
    proc = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=20)
    assert proc.returncode == 0, proc.stderr
    assert "SUGGESTION_MODE_AND_POLISH_OK" in proc.stdout
