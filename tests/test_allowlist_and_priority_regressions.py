"""115+ regression tests for allowlist geo-filtering, role/company kills, score floor, Priority tiers, and auto-archiving."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from modules.job_radar.filters import (
    MIN_MATCH_SCORE,
    evaluate_job,
    passes_min_score_gate,
)
from modules.job_radar.models import JobPosting
from modules.resume_engine.matcher import detect_red_flags, match_jd
from modules.resume_engine.schema import RoutingDecision, load_career_profile
from modules.sheets_sync.drive_sync import _compute_priority

REPO_ROOT = Path(__file__).resolve().parent.parent
PROFILE_PATH = REPO_ROOT / "data" / "career_profile.json"
UNIFIED_GS_PATH = REPO_ROOT / "modules" / "sheets_sync" / "UnifiedCareerAutopilot.gs"


@pytest.fixture(scope="module")
def profile():
    return load_career_profile(PROFILE_PATH)


def _job(
    title: str = "Junior AI & Python Engineer",
    company: str = "GoodTech",
    location: str = "Anywhere in the World",
    remote_scope: str = "Worldwide / Global Remote",
    description: str = "Build Python LLM and RAG workflows. Worldwide applicants welcome.",
) -> JobPosting:
    return JobPosting(
        job_id="job_allow_test",
        title=title,
        company=company,
        source="remotive",
        apply_url="https://example.com/jobs/allow",
        canonical_url="https://example.com/jobs/allow",
        location=location,
        remote_scope=remote_scope,
        description=description,
    )


# ---------------------------------------------------------------------------
# 1. Explicit India / Worldwide / APAC Allowlist vs Non-India Rejection (44 cases)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "loc,expected_pass",
    [
        # Allowed: India, Indian cities, IST/GMT+5:30, Worldwide/Global/Anywhere, APAC/Asia, unspecified remote
        ("", True),
        ("Remote", True),
        ("Fully Remote", True),
        ("Worldwide", True),
        ("Global Remote", True),
        ("Anywhere in the World", True),
        ("Work from anywhere", True),
        ("International Remote", True),
        ("India", True),
        ("India Remote", True),
        ("Bengaluru", True),
        ("Bangalore, India", True),
        ("Mumbai", True),
        ("Delhi NCR", True),
        ("Hyderabad", True),
        ("Pune", True),
        ("APAC", True),
        ("APAC / India Remote", True),
        ("Asia", True),
        ("GMT+5:30", True),
        ("IST", True),
        # Rejected: non-India countries, cities, and regions EVEN with "(Remote)" or "worldwide" in JD body
        ("Kuwait City, Kuwait", False),
        ("Kuwait", False),
        ("Belgrade", False),
        ("Belgrade (Remote)", False),
        ("Serbia", False),
        ("Lithuania", False),
        ("Vilnius", False),
        ("Berlin Remote", False),
        ("London", False),
        ("United Kingdom", False),
        ("UK", False),
        ("Spain", False),
        ("Netherlands", False),
        ("Philippines", False),
        ("Germany", False),
        ("Poland, UK, USA", False),
        ("EMEA, LATAM, Canada, USA", False),
        ("LATAM", False),
        ("Europe", False),
        ("USA", False),
        ("New York, NY; San Francisco, CA", False),
        ("Canada (Remote)", False),
        ("Singapore", False),
        ("Unknownistan", False),
    ],
)
def test_allowlist_geo_filter_matrix(loc: str, expected_pass: bool) -> None:
    desc = "We are a worldwide global remote company accepting applications from anywhere."
    fd = evaluate_job(
        _job(location=loc, remote_scope="Worldwide / Global Remote", description=desc)
    )
    assert fd.passed is expected_pass, (
        f"loc={loc!r}: expected passed={expected_pass}, got {fd.passed} (reasons={fd.kill_reasons})"
    )


# ---------------------------------------------------------------------------
# 2. Expanded role / company kill matrix vs valid roles (34 cases)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "title,company,expected_pass",
    [
        ("Ads Quality Rater - Lithuanian (Lithuania)", "Welo Global", False),
        ("Search Quality Rater", "Telus", False),
        ("Quality Rater", "Appen", False),
        ("Remote Office Assistant", "Acme", False),
        ("Office Assistant", "BizCo", False),
        ("Virtual Assistant", "AssistCo", False),
        ("Administrative Assistant", "AdminCo", False),
        ("Executive Assistant", "ExecCo", False),
        ("Freelance Writer", "MediaCo", False),
        ("Content Writer", "BlogCo", False),
        ("Technical Writer", "DocsCo", False),
        ("Smart Contract Engineer", "Ritual", False),
        ("Solidity Developer", "ChainCo", False),
        ("Blockchain Engineer", "LedgerCo", False),
        ("Web3 Developer", "TokenCo", False),
        ("DeFi Protocol Engineer", "SwapCo", False),
        ("Junior Python Developer", "IAPWE", False),
        ("AI Automation Intern", "Coalition Technologies", False),
        ("Enterprise Account Executive", "Scaleai", False),
        ("Inside Sales Representative 2 - Own Quota", "Adobe", False),
        ("Product Marketing - Agents", "Elevenlabs", False),
        ("Partner Marketing Manager", "Wellhub", False),
        ("Marketing Copywriter", "Foundry for Good", False),
        ("Deal Operations Strategist", "Elevenlabs", False),
        ("Billing Operations Manager", "Elevenlabs", False),
        ("Marketplace Operations", "Elevenlabs", False),
        ("Service Desk Engineer", "RFA", False),
        ("Network Administrator (Remote)", "ITS", False),
        ("IAM Engineer", "YipitData", False),
        # Valid target roles must pass
        ("Machine Learning Engineer, Assistance Engineering", "Airbnb", True),
        ("Machine Learning Engineer", "Ritual", True),
        ("Frontend Engineer", "Ritual", True),
        ("Junior Python & AI Automation Engineer", "GlobalStack AI", True),
        ("AI Video Automation Engineer", "ClipForge Studio", True),
    ],
)
def test_role_and_company_kill_matrix(
    title: str, company: str, expected_pass: bool
) -> None:
    fd = evaluate_job(_job(title=title, company=company))
    assert fd.passed is expected_pass, (
        f"title={title!r}, company={company!r}: expected {expected_pass}, got {fd.passed} ({fd.kill_reasons})"
    )


@pytest.mark.parametrize(
    "snippet",
    [
        "Ads Quality Rater for search results",
        "Search Quality Rater flexible hours",
        "Remote Office Assistant role",
        "Virtual Assistant scheduling",
        "Administrative Assistant duties",
        "Executive Assistant to CEO",
        "Freelance Writer articles",
        "Content Writer SEO",
        "Technical Writer docs",
        "Smart Contract auditing",
        "Solidity ERC20 engineer",
        "Blockchain infrastructure",
        "Web3 wallet SDK",
        "DeFi liquidity pool",
        "IAPWE contributor program",
        "Coalition Technologies remote team",
    ],
)
def test_matcher_red_flags_block_new_noise_terms(profile, snippet: str) -> None:
    assert detect_red_flags(snippet), f"Expected red flag for {snippet!r}"
    res = match_jd(f"{snippet}\nPython LLM RAG API", profile)
    assert res.decision == RoutingDecision.SKIP_RED_FLAG


# ---------------------------------------------------------------------------
# 3. Minimum match_score >= 65 floor & Priority tier boundaries (20 cases)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "score,expected_pass,expected_priority",
    [
        (0, False, "LOW"),
        (26, False, "LOW"),
        (32, False, "LOW"),
        (41, False, "LOW"),
        (42, False, "LOW"),
        (49, False, "LOW"),
        (51, False, "LOW"),
        (57, False, "LOW"),
        (61, False, "LOW"),
        (63, False, "LOW"),
        (64, False, "LOW"),
        (65, True, "NORMAL"),
        (69, True, "NORMAL"),
        (70, True, "HIGH"),
        (74, True, "HIGH"),
        (79, True, "HIGH"),
        (80, True, "TOP PICK"),
        (86, True, "TOP PICK"),
        (90, True, "TOP PICK"),
        (92, True, "TOP PICK"),
    ],
)
def test_score_floor_and_priority_tier_boundaries(
    score: int, expected_pass: bool, expected_priority: str
) -> None:
    assert MIN_MATCH_SCORE == 65
    assert passes_min_score_gate(score) is expected_pass
    assert _compute_priority(score) == expected_priority


# ---------------------------------------------------------------------------
# 4. Node.js UnifiedCareerAutopilot.gs priority & auto-archive tests (16 cases)
# ---------------------------------------------------------------------------
def test_node_unified_gs_priority_and_auto_archive_preserves_user_decisions() -> None:
    js = f"""
    const assert = require('assert');
    const fs = require('fs');
    const vm = require('vm');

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
          setDataValidation: () => {{}},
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

    const aqHeaders = ['Date Found','Status','Priority','Match Score','Lane','Role Title','Company','Remote Scope','Key Specs','Direct Apply URL','Readable Resume File','Google Drive Resume Link','Job ID'];
    const hiHeaders = ['Date Found','Decision Date','Status','Priority','Match Score','Lane','Role Title','Company','Remote Scope','Key Specs','Direct Apply URL','Readable Resume File','Google Drive Resume Link','Job ID'];
    const sheets = {{
      Action_Queue: new MockSheet('Action_Queue', [
        aqHeaders,
        ['2026-12-21','PENDING','NORMAL',125,'ai-dev','ML Eng','Airbnb','Worldwide','python','https://a','a.pdf','https://d/a','job_keep_top'],
        ['2026-12-21','PENDING','NORMAL',92,'ai-dev','Applied AI','Scaleai','Kuwait','python','https://b','b.pdf','https://d/b','job_skip_kuwait'],
        ['2026-12-21','PENDING','NORMAL',41,'ai-dev','Freelance Writer','IAPWE','Worldwide','writing','https://c','c.pdf','https://d/c','job_skip_iapwe'],
        ['2026-12-21','APPLIED','TOP PICK',127,'ai-dev','AI Creative','Elvoro','Worldwide','ai','https://e','e.pdf','https://d/e','job_user_applied'],
        ['2026-12-21','REJECTED','TOP PICK',145,'ai-dev','CS Systems','TRM Labs','USA','sql','https://f','f.pdf','https://d/f','job_user_rejected']
      ]),
      All_Jobs_History: new MockSheet('All_Jobs_History', [
        hiHeaders,
        ['2026-12-12','2026-12-21','APPLIED','TOP PICK',122,'ai-dev','IT Eng','Elevenlabs','Remote','it','https://g','g.pdf','https://d/g','job_hist_applied']
      ])
    }};

    const mockSS = {{
      getSheetByName: (n) => sheets[n] || null,
      insertSheet: (n) => {{ sheets[n] = new MockSheet(n, []); return sheets[n]; }}
    }};

    const feedJobs = [
      {{ date_found: '2026-12-21', status: 'NEW', score: 125, match_score: 90, lane: 'ai-dev', role_title: 'ML Eng', company: 'Airbnb', remote_scope: 'Worldwide', job_id: 'job_keep_top' }},
      {{ date_found: '2026-12-21', status: 'SKIPPED', score: 92, match_score: 80, lane: 'ai-dev', role_title: 'Applied AI', company: 'Scaleai', remote_scope: 'Kuwait', job_id: 'job_skip_kuwait' }},
      {{ date_found: '2026-12-21', status: 'SKIPPED', score: 41, match_score: 26, lane: 'ai-dev', role_title: 'Freelance Writer', company: 'IAPWE', remote_scope: 'Worldwide', job_id: 'job_skip_iapwe' }},
      {{ date_found: '2026-12-21', status: 'SKIPPED', score: 127, match_score: 100, lane: 'ai-dev', role_title: 'AI Creative', company: 'Elvoro', remote_scope: 'Worldwide', job_id: 'job_user_applied' }},
      {{ date_found: '2026-12-21', status: 'SKIPPED', score: 145, match_score: 100, lane: 'ai-dev', role_title: 'CS Systems', company: 'TRM Labs', remote_scope: 'USA', job_id: 'job_user_rejected' }},
      {{ date_found: '2026-12-21', status: 'SKIPPED', score: 122, match_score: 95, lane: 'ai-dev', role_title: 'IT Eng', company: 'Elevenlabs', remote_scope: 'Remote', job_id: 'job_hist_applied' }},
      {{ date_found: '2026-12-21', status: 'NEW', score: 107, match_score: 74, lane: 'ai-dev', role_title: 'Azure Cloud', company: 'Rackspace', remote_scope: 'Asia', job_id: 'job_new_high' }},
      {{ date_found: '2026-12-21', status: 'NEW', score: 75, match_score: 66, lane: 'ai-dev', role_title: 'Data Analyst', company: 'DataCo', remote_scope: 'Worldwide', job_id: 'job_new_normal' }},
      {{ date_found: '2026-12-21', status: 'NEW', score: 74, match_score: 51, lane: 'ai-dev', role_title: 'ML Eng', company: 'Ritual', remote_scope: 'Worldwide', job_id: 'job_new_low' }}
    ];

    const driveFiles = {{
      'daily_jobs_feed.json': {{
        content: JSON.stringify({{ jobs: feedJobs }}),
        getBlob: function() {{ return {{ getDataAsString: () => this.content }}; }},
        setContent: function(c) {{ this.content = c; }}
      }}
    }};
    const mockSyncFolder = {{
      getFilesByName: (n) => ({{ hasNext: () => !!driveFiles[n], next: () => driveFiles[n] }}),
      createFile: (n, c) => {{ driveFiles[n] = {{ content: c, getBlob: () => ({{ getDataAsString: () => c }}), setContent: function(x) {{ this.content = x; }} }}; return driveFiles[n]; }}
    }};
    const sandbox = {{
      console, Date, JSON, Math, String, Number, Array, Object, RegExp, Error,
      module: {{ exports: {{}} }},
      SpreadsheetApp: {{
        getActiveSpreadsheet: () => mockSS,
        newDataValidation: () => ({{ requireValueInList() {{ return this; }}, setAllowInvalid() {{ return this; }}, build() {{ return {{}}; }} }}),
        getUi: () => ({{ createMenu: () => ({{ addItem() {{ return this; }}, addToUi() {{}} }}) }})
      }},
      DriveApp: {{ getFoldersByName: () => ({{ hasNext: () => true, next: () => ({{ getFoldersByName: () => ({{ hasNext: () => true, next: () => mockSyncFolder }}) }}) }}) }},
      Logger: {{ log: () => {{}} }}
    }};

    vm.runInNewContext(fs.readFileSync({json.dumps(str(UNIFIED_GS_PATH))}, 'utf8'), sandbox);
    const mod = sandbox.module.exports;

    // Priority tier assertions (10 cases)
    const tiers = [
      [32, 'LOW'], [41, 'LOW'], [57, 'LOW'], [64, 'LOW'],
      [65, 'NORMAL'], [69, 'NORMAL'],
      [70, 'HIGH'], [79, 'HIGH'],
      [80, 'TOP PICK'], [92, 'TOP PICK']
    ];
    for (const [s, exp] of tiers) {{
      assert.strictEqual(mod.computePriority_(s), exp, 'Priority mismatch for ' + s);
    }}

    // Run syncDailyRadarFromDrive: auto-archives SKIPPED PENDING rows without touching APPLIED/REJECTED
    const res = mod.syncDailyRadarFromDrive();
    assert.strictEqual(res.sweptToHistory, 2); // Elvoro APPLIED + TRM REJECTED swept safely
    assert.strictEqual(res.routedToHistory, 2); // Kuwait + IAPWE auto-archived from Action_Queue
    assert.strictEqual(res.appendedAction, 3); // Rackspace HIGH, DataCo NORMAL, Ritual LOW

    // Verify Action_Queue contains ONLY the 4 clean active rows with refreshed Priority tiers
    const aqRows = sheets.Action_Queue.grid.slice(1);
    const aqById = Object.fromEntries(aqRows.map(r => [r[12], r]));
    assert.strictEqual(Object.keys(aqById).length, 4);
    assert.strictEqual(aqById['job_keep_top'][2], 'TOP PICK');
    assert.strictEqual(aqById['job_new_high'][2], 'HIGH');
    assert.strictEqual(aqById['job_new_normal'][2], 'NORMAL');
    assert.strictEqual(aqById['job_new_low'][2], 'LOW');
    assert.strictEqual(aqById['job_skip_kuwait'], undefined);
    assert.strictEqual(aqById['job_skip_iapwe'], undefined);

    // Verify All_Jobs_History preserves APPLIED/REJECTED (never overwritten by SKIPPED!) & archived SKIPPED with Decision Date
    const hiRows = sheets.All_Jobs_History.grid.slice(1);
    const hiById = Object.fromEntries(hiRows.map(r => [r[13], r]));
    assert.strictEqual(hiById['job_user_applied'][2], 'APPLIED');
    assert.strictEqual(hiById['job_user_rejected'][2], 'REJECTED');
    assert.strictEqual(hiById['job_hist_applied'][2], 'APPLIED');
    assert.strictEqual(hiById['job_skip_kuwait'][2], 'SKIPPED');
    assert.strictEqual(hiById['job_skip_iapwe'][2], 'SKIPPED');
    assert.strictEqual(hiById['job_skip_kuwait'][3], 'Filtered');
    assert.strictEqual(hiById['job_skip_iapwe'][3], 'Filtered');
    assert.match(String(hiById['job_skip_kuwait'][1]), /^\\d{{4}}-\\d{{2}}-\\d{{2}}$/);
    assert.match(String(hiById['job_skip_iapwe'][1]), /^\\d{{4}}-\\d{{2}}-\\d{{2}}$/);

    console.log('NODE_ALLOWLIST_AND_AUTO_ARCHIVE_OK');
    """
    proc = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=20)
    assert proc.returncode == 0, proc.stderr
    assert "NODE_ALLOWLIST_AND_AUTO_ARCHIVE_OK" in proc.stdout
