# Career Autopilot — JobScraper & AI Resume Engine

A local-first, privacy-safe career automation cockpit built in Python 3.13, SQLite, Google Apps Script, `rclone`, and Windows Task Scheduler. Designed for low-spec hardware (runs smoothly on 8 GB RAM / dual-core CPUs with zero heavy local LLMs) and built around a strict **90% Autonomous Prep + 10% Human Apply** philosophy.

![Career Autopilot Architecture Mind Map](docs/architecture_mindmap.png)

---

## Why "90% Autonomous Prep + 10% Human Apply"?

Blasting generic resumes with reckless auto-apply bots gets candidates blacklisted and invites hallucinations. **Career Autopilot** automates the entire 90% grind—discovery, spam filtering, deduplication, JD matching, 1-page ATS PDF rendering, Google Drive/Sheets syncing, Gmail reply tracking, and project launch drafting—while keeping the final **10% human review and submission** cleanly in your hands.

### Core Guarantees
- **Zero-Hallucination Locked Facts**: `LockedFacts` in `modules/resume_engine/schema.py` is frozen via Pydantic v2; CGPA, university, dates, and contact details are never invented or mutated.
- **1-Page ATS PDF Enforcement**: Renders clean monochrome A4 HTML via headless Microsoft Edge (`--headless`) and verifies `page_count == 1` with `pypdf`, automatically compacting typography or trimming low-priority bullets if needed—and guarantees zero lingering `msedge.exe` processes.
- **100% Free-to-Apply Job Sources**: Strictly excludes paywalled seeker boards (`weworkremotely.com`, `remoteok.com`, `flexjobs.com`, `virtualvocations.com`, `remote.co`, `theladders.com`, `jobleads.com`, `dynamitejobs.com`, `nodesk.co`, `justremote.co`, `workingnotworking.com`) via `is_free_to_apply_url()`. Active scraping uses **Himalayas** (preferring direct `applicationLink`), **Remotive** (`software-dev` + `data`), **Jobicy**, **Working Nomads**, **Arbeitnow** (`remote=True`), and **24 direct employer ATS JSON boards** (Greenhouse, Lever, Ashby).
- **Suggestion-Based Resume Mode (Default)**: Morning runs skip per-job Edge Headless PDF rendering (opt in anytime with `--tailor-pdfs`), keeping 8 GB RAM laptops fast and recommending one of your 4 ready resumes (`AI Automation Resume`, `AI Video Automation Resume`, `Data & LLM Analyst Resume`, or `Universal ATS Resume`) paired with its cached Google Drive link.
- **Option A Clean 4-Tab Master Sheet**: One Google Sheet (**Career Autopilot Tracker**) with `Action_Queue`, `All_Jobs_History`, `Applications_Tracker` (Gmail status tracking only—never creates `Job_Alerts_Inbox` or `Daily_Job_Digest`), and `Resumes_Vault`. Every row written or moved gets thin `#D1D5DB` borders, `yyyy-mm-dd` dates, Roboto 10pt font, alternating row tint, and `SKIPPED`/`Filtered` normalization for archived noise rows.
- **Zero-RAM 24/7 Gmail Tracking**: Google Apps Script classifies recruiter replies (`APPLIED`, `ASSESSMENT`, `INTERVIEW`, `OFFER`, `REJECTED`) and filters out promotional newsletters/spam (`Internshala` blasts, financial digests, banking/phishing notices, self-sent notes).
- **Secret & PII Hygiene**: `.env`, `data/career_profile.json`, SQLite databases, logs, and generated outputs are strictly `.gitignore`d; Canva bundles strip private phone/email (`[EMAIL_PLACEHOLDER]`, `[PHONE_PLACEHOLDER]`); LinkedIn drafting hard-blocks leaked API keys, local paths, and phone numbers.

---

## 5-Minute Quickstart

### 1. Clone & Install Dependencies (Windows PowerShell 5.1)
```powershell
git clone https://github.com/anishpandey595/career-autopilot-jobscraper.git
cd career-autopilot-jobscraper

python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### 2. Configure Private Templates (Never Committed)
```powershell
Copy-Item .env.example .env
Copy-Item data\career_profile.example.json data\career_profile.json
```
Edit `data/career_profile.json` with your real `locked_facts`, education, skills, projects, and experience, and optionally add free-tier `GEMINI_API_KEY` / `GROQ_API_KEY` to `.env` (deterministic offline mode works without any LLM keys).

### 3. Smoke Test & Run Tests
```powershell
# Unified cockpit status
.\.venv\Scripts\python.exe career_cli.py status

# Offline morning pipeline smoke run (no network or rclone required)
.\.venv\Scripts\python.exe career_cli.py morning --offline-sample --no-pdf

# Full test suite
.\.venv\Scripts\pytest.exe -q
```

---

## Google Sheets + Unified Apps Script Setup (Single Master Sheet)

Use **one** Google Sheet (**Career Autopilot Tracker**) and **one** unified script ([`modules/sheets_sync/UnifiedCareerAutopilot.gs`](modules/sheets_sync/UnifiedCareerAutopilot.gs)) across 4 clean Row-1 / Column-A tabs:
- **`Action_Queue`** (`A..M`): active `PENDING` jobs only (`Date Found`, `Status`, `Priority`, `Match Score`, `Lane`, `Role Title`, `Company`, `Remote Scope`, `Key Specs`, `Direct Apply URL`, `Readable Resume File`, `Google Drive Resume Link`, `Job ID`).
- **`All_Jobs_History`** (`A..N`): archived `APPLIED`, `REJECTED`, `SKIP`/`SKIPPED`, `INTERVIEW`, `ASSESSMENT`, and `OFFER` rows with `Decision Date`.
- **`Applications_Tracker`** (`A..I`): 24/7 Gmail status tracking only (no noisy `Job_Alerts_Inbox` or `Daily_Job_Digest` tabs created).
- **`Resumes_Vault`**: left intact for manual reference.

1. Configure `rclone` with a Google Drive remote named `gdrive:` (`rclone config`).
2. Open **Extensions -> Apps Script** inside **Career Autopilot Tracker**, paste [`modules/sheets_sync/UnifiedCareerAutopilot.gs`](modules/sheets_sync/UnifiedCareerAutopilot.gs), and save.
3. Run `setupAllTriggers()` **once** to install all three triggers in one click:
   - Every **15 minutes** -> `syncCareerEmails()` (read-only Gmail status tracking; blocks Naukri/scam-awareness advisories, matches Wellfound `"Application to ... successfully submitted"` confirmations)
   - Every **1 hour** -> `syncDailyRadarFromDrive()` (pulls `Sync/daily_jobs_feed.json`, appends only new `PENDING` jobs without duplicates, routes `SKIPPED` rows directly to `All_Jobs_History`)
   - Installable **`onEdit`** -> `handleRadarEdit(e)` (moves rows edited to `APPLIED`, `REJECTED`, or `SKIP` into `All_Jobs_History` and exports `Sync/sheet_decisions.json` to Drive)
4. **Drive Sync Reliability (`drive_sync.py`)**: Uploads only active/new PDFs + 4 base resumes into a deduplicated flat `gdrive:Career_Autopilot_Resumes/Resumes/` folder (`--ignore-existing`), caches share links in `outputs/sheets_sync/drive_link_cache.json`, and decouples `Sync/daily_jobs_feed.json` uploads so individual PDF link timeouts never block the radar feed.

*(Legacy split scripts `modules/gmail_apps_script/Code.gs` and `modules/sheets_sync/DailyRadarSync.gs` remain aligned for backwards-compatible regression testing.)*

---

## LinkedIn Developer App & Company Page Setup (Checkpoint #3)

1. Visit the [LinkedIn Developer Portal](https://www.linkedin.com/developers/apps) -> **Create App**.
2. Associate the app with your **LinkedIn Company Page** (create a simple Creator/Studio Company Page if you don't have one) and verify it in **Settings**.
3. Under **Products**, request:
   - **Share on LinkedIn** (`w_member_social`)
   - **Sign In with LinkedIn using OpenID Connect** (`openid`, `profile`)
   - *(Optional for Company Page posting)* **Community Management API** (`w_organization_social`)
4. Under **Auth -> OAuth 2.0 settings**, add Authorized Redirect URL:
   ```text
   http://localhost:8765/callback
   ```
5. Put `LINKEDIN_CLIENT_ID` and `LINKEDIN_CLIENT_SECRET` into `.env`, then authorize locally:
   ```powershell
   .\.venv\Scripts\python.exe -m modules.linkedin_publisher.cli auth
   ```
6. Draft and publish safely (links automatically move to the first comment; secrets/phones/local paths are hard-blocked):
   ```powershell
   .\.venv\Scripts\python.exe -m modules.linkedin_publisher.cli backlog
   .\.venv\Scripts\python.exe -m modules.linkedin_publisher.cli publish --draft outputs\linkedin_drafts\proj_askjimmy_draft.json
   # Live publish requires explicit double confirmation:
   .\.venv\Scripts\python.exe -m modules.linkedin_publisher.cli publish --draft outputs\linkedin_drafts\proj_askjimmy_draft.json --live --yes-publish
   ```

---

## Canva MCP Resume Workflow

Generate a privacy-safe Canva bundle (replaces personal email/phone with `[EMAIL_PLACEHOLDER]` and `[PHONE_PLACEHOLDER]`):
```powershell
.\.venv\Scripts\python.exe career_cli.py canva-prep --universal
.\.venv\Scripts\python.exe career_cli.py canva-prep --jd data\sample_jds\ai_automation.txt
.\.venv\Scripts\python.exe career_cli.py canva-prep --job-id job_1234567890ab
```
Outputs go to `outputs/canva_ready/<slug>/` with a `gemini_canva_prompt.txt` you can paste into Canva / Gemini Canva MCP, then swap in your real contact details inside Canva.

---

## Windows 8:00 AM + Wake-from-Sleep Scheduler (Checkpoint #4)

Register the unattended morning runner (plain `.bat` + native Task Scheduler—no `.exe` wrappers that trigger antivirus false positives):
```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\install_morning_scheduler.ps1
```
What `scripts/run_morning_autopilot.bat` does every morning at **08:00** (or immediately upon laptop wake via `StartWhenAvailable`):
1. Checks `logs\ran_YYYY-MM-DD.flag` — exits immediately if today's run already succeeded.
2. Waits up to **60 seconds** (`ping` loop safe for non-interactive Task Scheduler sessions) for internet connectivity after wake.
3. Activates `.venv` and runs `career_cli.py morning --max-tailor 5`, appending logs to `logs\morning_autopilot.log`.
4. Cleans up any leftover `--headless` `msedge.exe` processes without touching normal browser windows.

Verify the scheduled task anytime:
```powershell
schtasks /Query /TN CareerAutopilotMorning8AM /V /FO LIST
```

---

## Daily CLI Cheatsheet

| Command | Purpose |
| :--- | :--- |
| `.\.venv\Scripts\python.exe career_cli.py status` | Unified health check across Stages 1–4 & LinkedIn token expiry |
| `.\.venv\Scripts\python.exe career_cli.py morning --max-tailor 5` | Pull sheet decisions -> scrape feeds/ATS -> filter/rank -> tailor PDFs -> upload Drive |
| `.\.venv\Scripts\python.exe career_cli.py pull-decisions` | Manually pull `sheet_decisions.json` from Drive into SQLite |
| `.\.venv\Scripts\python.exe career_cli.py sync-radar` | Manually upload `outputs/resumes/*.pdf` + `daily_jobs_feed.json` to Drive |
| `.\.venv\Scripts\python.exe career_cli.py sync-gmail --statuses ...` | Ingest Gmail Apps Script CSV/JSON exports into SQLite |
| `.\.venv\Scripts\python.exe career_cli.py canva-prep --universal` | Build privacy-safe Canva bundle & prompt |
| `.\.venv\Scripts\python.exe -m modules.job_radar.cli --mark-applied <JOB_ID>` | Mark a job applied locally |
| `.\.venv\Scripts\python.exe scripts\verify_public_repo.py` | Audit git-tracked files for zero leaked secrets, PII, or binary DBs |

---

## Complete Engineering Blueprint & Prompt Vault

- **Markdown Blueprint**: [`docs/HOW_WE_BUILT_IT_AND_PROMPTS.md`](docs/HOW_WE_BUILT_IT_AND_PROMPTS.md)
- **Printable PDF Guide**: [`docs/Career_Autopilot_Complete_Guide.pdf`](docs/Career_Autopilot_Complete_Guide.pdf)

Built by **Anish Kumar Pandey** ([`github.com/anishpandey595`](https://github.com/anishpandey595)).
