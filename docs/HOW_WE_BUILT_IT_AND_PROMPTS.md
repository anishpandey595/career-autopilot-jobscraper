# Career Autopilot — JobScraper & AI Resume Engine: Complete Engineering Blueprint & Prompt Vault

> **"How We Worked Till Now"** — Every architectural phase, verbatim master prompt, one-time cloud/OS setup checkpoint, and real production bug fixed from Phase 1 through Phase 8.

![Career Autopilot Architecture Mind Map](architecture_mindmap.png)

---

## 1. System Philosophy & Hardware Constraints

- **90% Autonomous Prep + 10% Human Apply**: The pipeline automates job scraping, spam/region filtering, deduplication, JD keyword matching, 1-page ATS PDF rendering, Google Drive uploads, two-way Google Sheets queue management, Gmail reply tracking, and project launch drafting—while keeping final submission and human judgment strictly manual.
- **Low-Spec Friendly**: Engineered and tested on Windows 10 Enterprise, PowerShell 5.1, Intel Core i3-5005U (2C/4T), 8 GB RAM, Python 3.13.5, and Microsoft Edge Headless (`--headless`). Zero heavy local models or GPU dependencies.
- **Deterministic First, Optional Free-Tier AI**: Works 100% offline with zero API keys; optionally enhances bullet alignment and LinkedIn drafts via Gemini / Groq free-tier APIs.

---

## 2. Verbatim Master Prompts (Phase 1 to Phase 8)

Use these exact prompts (or adapt them to your own workspace) to reproduce or extend every stage of Career Autopilot.

### Phase 1: Profile Lock & Dual-Mode 3-Tier ATS Resume Engine
```text
Build Stage 1 (modules/resume_engine) of Career Autopilot in Python 3.13:
1. Define a frozen Pydantic v2 schema (LockedFacts, Education, SkillGroup, Project, Experience, CareerProfile) loaded from data/career_profile.json so factual fields (name, CGPA, institution, dates, links) can never be hallucinated or mutated.
2. Implement matcher.py & tailor.py with a 3-tier Smart Router:
   - SKIP_RED_FLAG (US-only, senior 5+ yrs, Mac-only, unpaid, BPO)
   - USE_UNIVERSAL (general fit -> reuse Anish_Universal_Resume.pdf)
   - GENERATE_SPECIFIC (high-match JD -> select top 3 JD-aligned projects and align bullets without inventing facts)
3. Build renderer.py using single-column monochrome A4 HTML/CSS (ats_classic.html), headless Microsoft Edge (--headless --print-to-pdf), and pypdf verification enforcing page_count == 1 via progressive compact presets and bullet trimming. Always clean up any headless msedge.exe child processes.
4. Add canva_bridge.py to export privacy-safe JSON bundles + Gemini Canva prompts with [EMAIL_PLACEHOLDER] and [PHONE_PLACEHOLDER] instead of real contact info.
5. Add full pytest coverage for schema locks, routing, zero-hallucination guardrails, and 1-page PDF enforcement.
```

### Phase 2: Multi-Source JobScraper, Precision Filters & SQLite Deduplication
```text
Build Stage 2 (modules/job_radar) on top of Stage 1:
1. Create normalized source adapters in modules/job_radar/sources/ for Remotive, RemoteOK, Jobicy, WeWorkRemotely RSS, direct startup ATS boards (Greenhouse, Lever, Ashby via data/company_boards.json), and an optional python-jobspy adapter capped at <= 10 results with full error isolation.
2. Implement filters.py to hard-kill US-only, senior/staff/principal, Mac-only, unpaid, and BPO postings while boosting Worldwide/APAC remote, AI/LLM/RAG, Python automation, and AI video-tech roles.
3. Build store.py backed by SQLite (data/applied_history.sqlite) with canonical URL normalization (stripping utm_*, fbclid, gclid, trk) and deterministic (company, title) SHA-256 fingerprints so APPLIED, SKIPPED, INTERVIEW, and REJECTED jobs never re-surface.
4. Build pipeline.py + digest.py to rank Top N jobs, tailor up to --max-tailor PDFs, reuse Universal PDFs for lower tiers, and output daily Markdown, HTML, and JSON digests.
```

### Phase 3: Human-Readable PDF Naming & rclone Google Drive Sync
```text
Upgrade PDF naming and cloud sync:
1. Add modules/resume_engine/naming.py to generate deterministic human-readable PDF filenames: <First>_Resume__<Company>__<Role>__<YYYY-MM-DD>.pdf (replacing opaque hash filenames), while preserving base filenames like Anish_Universal_Resume.pdf.
2. Create modules/sheets_sync/drive_sync.py (sync_radar_to_drive) to copy outputs/resumes/*.pdf to gdrive:Career_Autopilot_Resumes/<DATE>/ via rclone, fetch Google Drive share links (rclone link), and upload outputs/sheets_sync/daily_jobs_feed.json to gdrive:Career_Autopilot_Resumes/Sync/daily_jobs_feed.json.
3. Wire `sync-radar` and automatic Drive upload at the end of `career_cli.py morning` (skipped when --offline-sample, --no-drive-sync, or --no-pdf is passed).
```

### Phase 4: Two-Way Google Sheets Action_Queue & All_Jobs_History Sync
```text
Upgrade modules/sheets_sync/drive_sync.py, career_cli.py, and modules/sheets_sync/DailyRadarSync.gs for true two-way sync:
1. In drive_sync.py, add pull_sheet_decisions_from_drive() to pull gdrive:Career_Autopilot_Resumes/Sync/sheet_decisions.json via rclone (handling missing remote file gracefully) and update SQLite statuses (APPLIED -> APPLIED, REJECTED/IGNORED -> REJECTED, SKIP/SKIPPED -> SKIPPED).
2. In career_cli.py morning, run pull_sheet_decisions_from_drive() BEFORE run_radar_pipeline() fetches new jobs so decided jobs never re-surface.
3. In DailyRadarSync.gs, maintain two tabs in "Career Autopilot - Daily Job Radar":
   - "Action_Queue": holds only actionable PENDING jobs, carrying forward untouched PENDING rows from previous days without job_id duplicates.
   - "All_Jobs_History": auto-moves any row edited to APPLIED, REJECTED, or SKIP via an installable onEdit trigger (handleRadarEdit(e), installed by setupRadarTrigger()), and exports current decisions to Career_Autopilot_Resumes/Sync/sheet_decisions.json on Drive.
```

### Phase 5: 24/7 Cloud Gmail Tracker & Anti-Spam Noise Guards
```text
Build and harden Stage 4 Gmail tracking (modules/gmail_apps_script/):
1. Write Code.gs (read-only on mail bodies; only adds CareerAutopilot/* labels and appends rows to Applications_Tracker and Job_Alerts_Inbox on a 15-minute trigger via setupTriggers()).
2. Extract pure-JS classification logic into classifier_core.js (mirrored in parser.py) and enforce strict status precedence in sync_bridge.py (NEW < SHORTLISTED < APPLIED < ASSESSMENT < INTERVIEW < OFFER/REJECTED).
3. Add pre-classification noise guards (detectNoiseReason / detect_noise_reason) to ignore self-sent emails (via CONFIG.USER_EMAIL), financial/stock digests (Groww, Sensex/Nifty), banking/phishing notices (SBI), Internshala Trainings ads, and unsolicited mass internship spam (Uptricks), plus strict Internshala promotional blast routing (never triggers OFFER/INTERVIEW/REJECTED).
4. Add 110+ parameterized regression tests and Node.js parity tests verifying Code.gs syntax and identical classification between Python and JavaScript.
```

### Phase 6: Official LinkedIn Developer App & Company Page Auto-Publisher
```text
Build Stage 3 (modules/linkedin_publisher) using ONLY the official LinkedIn REST API:
1. Implement auth.py for OAuth 2.0 (openid, profile, w_member_social, optional w_organization_social) with localhost:8765/callback listener, CSRF state check, and 60-day token expiry tracking surfaced in `career_cli.py status`.
2. Implement repo_scanner.py + drafter.py with an anti-slop opener linter (blocks "thrilled to announce", etc.), mandatory secret-leak blocker (API keys, Bearer tokens, C:\Users\ paths, phone numbers), and URL-to-first-comment separation.
3. Require explicit `--live --yes-publish` confirmation flags in cli.py before making any live POST to LinkedIn; otherwise save JSON drafts to outputs/linkedin_drafts/.
```

### Phase 7: Unattended 8:00 AM + Wake-from-Sleep .bat Scheduler
```text
Build unattended Windows 10 morning automation without creating .exe binaries:
1. Create scripts/run_morning_autopilot.bat that checks a once-per-day lockfile (logs/ran_YYYY-MM-DD.flag), waits up to 60 seconds for internet connectivity after laptop wake using non-interactive ping loops (never `timeout`), activates .venv, runs `career_cli.py morning --max-tailor 5` logged to logs/morning_autopilot.log, cleans up any leftover `--headless` msedge.exe processes, and writes the lockfile only on exit code 0.
2. Create scripts/install_morning_scheduler.ps1 (strict PowerShell 5.1 syntax, UTF-8 OutputEncoding, no && or ||) to register Windows Task Scheduler task "CareerAutopilotMorning8AM" daily at 08:00 with StartWhenAvailable, AllowStartIfOnBatteries, and DontStopIfGoingOnBatteries enabled.
```

### Phase 8: Public Sanitization, Mind Map, PDF Guide & GitHub Release
```text
Prepare Career Autopilot for public open-source release as `career-autopilot-jobscraper`:
1. Harden .gitignore (.env, data/career_profile.json, data/*.sqlite, outputs/, logs/, .venv/, *.flag), create .env.example and data/career_profile.example.json, and sanitize personal email literals in Code.gs and DailyRadarSync.gs via CONFIG.USER_EMAIL (Session.getActiveUser().getEmail()).
2. Generate a 22x14 in (180 DPI) architecture mind map PNG (docs/architecture_mindmap.png) with matplotlib.
3. Write README.md and docs/HOW_WE_BUILT_IT_AND_PROMPTS.md, then render docs/Career_Autopilot_Complete_Guide.pdf via Edge Headless and verify pages/text with pypdf (0 lingering msedge.exe processes).
4. Write scripts/verify_public_repo.py to scan all git-tracked files for leaked API keys, personal phone/email strings, or binary databases, run full pytest (0 failures), and publish to GitHub via `gh repo create career-autopilot-jobscraper --public --source=. --remote=origin --push`.
```

---

## 3. One-Time Human Setup Checkpoints

### Checkpoint #1: Paste `Code.gs` into Gmail Tracker Google Sheet
1. Create a Google Sheet titled **Career Autopilot - Gmail Tracker**.
2. Click **Extensions -> Apps Script**.
3. Delete the placeholder `myFunction()` and paste the entire contents of `modules/gmail_apps_script/Code.gs`.
4. Click **Save** (`Ctrl+S`).
5. In the top function dropdown, select `setupTriggers` and click **Run**.
6. Complete the Google OAuth consent screen (**Advanced -> Go to project** if unverified personal script) to authorize Gmail label/read and Sheets write access.
7. Optional manual test: select `syncCareerEmails` and click **Run** to verify `Applications_Tracker` and `Job_Alerts_Inbox` tabs populate cleanly.

### Checkpoint #2: Paste `DailyRadarSync.gs` into Daily Job Radar Google Sheet
1. Ensure `rclone` has an authenticated remote named `gdrive:` (`rclone lsd gdrive:`).
2. Create a Google Sheet titled **Career Autopilot - Daily Job Radar**.
3. Click **Extensions -> Apps Script**, delete any placeholder code, and paste `modules/sheets_sync/DailyRadarSync.gs`.
4. Click **Save** (`Ctrl+S`).
5. Select `setupRadarTrigger` in the function dropdown and click **Run**.
   - **Why `setupRadarTrigger()` is mandatory**: A simple `onEdit(e)` function in Google Apps Script lacks `DriveApp` authorization and silently fails when trying to write `sheet_decisions.json` to Google Drive. `setupRadarTrigger()` creates an **installable** `onEdit` trigger (`handleRadarEdit`) plus the daily 08:00 `syncDailyRadarFromDrive` trigger with full DriveApp permissions.
6. Run `syncDailyRadarFromDrive` once after your first `career_cli.py morning` run to see `Action_Queue` and `All_Jobs_History` populate.

### Checkpoint #3: LinkedIn Developer App, Company Page & OAuth 2.0 Auth
1. Go to `https://www.linkedin.com/developers/apps` and click **Create App**.
2. Enter an App Name (e.g., `Career Autopilot Publisher`) and link a **LinkedIn Company Page** (you can create a free personal studio/portfolio Company Page and click **Verify** under App Settings).
3. Under **Products**, add:
   - **Share on LinkedIn** (`w_member_social`)
   - **Sign In with LinkedIn using OpenID Connect** (`openid`, `profile`)
   - *(Optional for posting as the Company Page itself)* **Community Management API** (`w_organization_social`)
4. Under **Auth -> OAuth 2.0 settings**, add Authorized Redirect URL:
   - `http://localhost:8765/callback`
5. Copy **Client ID** and **Client Secret** into `.env`:
   ```env
   LINKEDIN_CLIENT_ID=your_client_id
   LINKEDIN_CLIENT_SECRET=your_client_secret
   LINKEDIN_REDIRECT_URI=http://localhost:8765/callback
   ```
6. Run the interactive OAuth flow once (writes `LINKEDIN_ACCESS_TOKEN`, `LINKEDIN_PERSON_URN`, and `LINKEDIN_TOKEN_EXPIRES_AT` into `.env`):
   ```powershell
   .\.venv\Scripts\python.exe -m modules.linkedin_publisher.cli auth
   ```
7. Inspect your project backlog and draft/publish:
   ```powershell
   .\.venv\Scripts\python.exe -m modules.linkedin_publisher.cli backlog
   .\.venv\Scripts\python.exe -m modules.linkedin_publisher.cli publish --draft outputs\linkedin_drafts\proj_askjimmy_draft.json
   ```

### Checkpoint #4: Windows 10 Task Scheduler (`08:00` + Wake-from-Sleep)
Run once from PowerShell:
```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\install_morning_scheduler.ps1
```
Verify registration:
```powershell
schtasks /Query /TN CareerAutopilotMorning8AM /V /FO LIST
```
Key reliability details inside `scripts/run_morning_autopilot.bat`:
- **Safe Date Lockfile**: Uses `powershell -NoProfile -Command "Get-Date -Format 'yyyy-MM-dd'"` instead of raw `%DATE%` (which contains `/` on many Windows locales and breaks file paths) to manage `logs\ran_YYYY-MM-DD.flag`.
- **Non-Interactive Wake Internet Wait**: Uses `ping -n 6 127.0.0.1 >nul` instead of `timeout /t 5` (which errors under non-interactive Task Scheduler input redirection) to poll `1.1.1.1` for up to 60 seconds after laptop wake.
- **Zero `.exe` Wrappers**: Plain `.bat` + native `schtasks` avoids Windows Defender false-positive quarantines.

---

## 4. Mistakes Made & How We Fixed Them (Engineering Log)

| Phase | Problem / Bug Encountered | Root Cause | Exact Fix / Guardrail Implemented |
| :--- | :--- | :--- | :--- |
| **Phase 1** | Colored badges & clickable styling cluttered ATS parsing; multi-page overflow risk | Early HTML resume template used pill badges and wide margins | Switched `ats_classic.html` to strict monochrome single-column A4 (`#FFFFFF` / `#111111`), plus `pypdf` 1-page enforcement loop with progressive compact presets |
| **Phase 1 / 7** | Orphaned `msedge.exe --headless` background processes | Interrupted or unguarded Edge PDF export left child processes consuming RAM | Added explicit cleanup + Windows CIM query filtering `Name='msedge.exe'` and `CommandLine LIKE '*--headless*'` (preserving normal Edge windows) |
| **Phase 2** | Duplicate job alerts across sources with tracking params (`?utm_source=...`) | Same role appeared on Remotive, ATS boards, and email alerts with different query strings | Added `canonicalize_url()` + deterministic `(company, title)` SHA-256 `fingerprint` in `store.py` |
| **Phase 3** | Generated PDFs had unreadable hash names (`65f2ab1e...pdf`) | Early pipeline named tailored resumes using short job hashes | Added `modules/resume_engine/naming.py` (`Anish_Resume__Company__Role__Date.pdf`) and updated `drive_sync.py` + existing PDFs/DB rows |
| **Phase 4** | Simple `onEdit(e)` in Google Sheets failed to update Drive JSON | Simple triggers cannot call `DriveApp` due to Apps Script permission model | Replaced simple trigger with installable `handleRadarEdit(e)` via `setupRadarTrigger()` |
| **Phase 4** | Already-decided jobs could re-appear if SQLite wasn't updated from Sheets | Sync was one-way (Local -> Drive -> Sheet) | Added `sheet_decisions.json` export in `DailyRadarSync.gs` and `pull_sheet_decisions_from_drive()` in `drive_sync.py` executed *before* morning scraping |
| **Phase 5** | Internshala promo blasts, Groww stock digests, SBI security notices, and self-sent emails triggered false `OFFER`/`REJECTED` statuses | Naive keyword regex matched `"compensation package"` / `"unfortunately"` / `"apply"` inside newsletters & HTML footers | Added pre-classification `detectNoiseReason()` + `isPromotionalJobAlert()` guards across `Code.gs`, `classifier_core.js`, and `parser.py` with 170+ Python + Node.js parity tests |
| **Phase 7** | Raw `%DATE%` in `.bat` breaks filenames; `timeout` fails in Task Scheduler | Windows `%DATE%` includes `/`; `timeout` fails when stdin is redirected | Used PowerShell `Get-Date -Format 'yyyy-MM-dd'` for `ran_YYYY-MM-DD.flag` and `ping -n 6 127.0.0.1` for 5s sleep intervals |
| **Phase 8** | Personal email/phone literals inside `Code.gs`, `classifier_core.js`, `parser.py`, and `tests/` | Hardcoded personal self-email check & test assertions risked leaking PII to public GitHub | Replaced hardcoded email with `CONFIG.USER_EMAIL` (`Session.getActiveUser().getEmail()`), created `.env.example` & `career_profile.example.json`, sanitized tests, and enforced `scripts/verify_public_repo.py` |
| **Phase 9 (Consolidation)** | Daily `rclone` timeouts kept `daily_jobs_feed.json` stuck on Dec 12; split 2-sheet Apps Script missed Row-6/Col-B edits; Naukri safety tips triggered `OFFER`; Wellfound confirmations leaked to `Job_Alerts_Inbox`; non-India/Sales/Marketing noise bypassed filters | Re-copying all growing PDFs to new `YYYY-MM-DD/` folders + uncached `rclone link` timed out before feed upload; hardcoded Row-1/Col-A indexes; bare `job offer` match & narrow `APPLIED` regex; `"worldwide"` in JD body overrode explicit non-India `location` | Flat `Resumes/` folder with `--ignore-existing` + `drive_link_cache.json` + decoupled `Sync/daily_jobs_feed.json` upload in `drive_sync.py`; single Master Sheet (**Career Autopilot Tracker**) + unified `UnifiedCareerAutopilot.gs` (`setupAllTriggers()`, dynamic header detection, `Applications_Tracker`-only Gmail sync, Naukri safety block, Wellfound regex); strict location precedence + Sales/Marketing/Ops/IT kill matrices in `filters.py` & `matcher.py` |
| **Phase 10 (100% Free-to-Apply Only)** | Active `NEW` queue surfaced paid/paywalled seeker boards (`weworkremotely.com`, `remoteok.com`) plus noisy non-India locations (`Kuwait`, `Belgrade`, `Lithuania`) and low-relevance roles (`Ads Quality Rater`, `IAPWE`, `Coalition`, `Smart Contract`) | Blacklist-only geo rules missed unlisted cities; WWR/RemoteOK were still active in `pipeline.py`; no paywalled-domain URL blocker | Replaced blacklist with explicit India/Worldwide/APAC allowlist + `is_free_to_apply_url()` paywall blocker in `filters.py`; removed WWR/RemoteOK from active morning scraping; added **Himalayas** (direct `applicationLink`), **Working Nomads**, **Arbeitnow** (`remote=True`), targeted **Remotive** categories (`software-dev` + `data`), and 24 direct Greenhouse/Lever/Ashby ATS boards; calibrated Priority tiers (`TOP PICK`/`HIGH`/`NORMAL`/`LOW`) and auto-archived newly `SKIPPED` rows in `UnifiedCareerAutopilot.gs` |
| **Phase 11 (Suggestion Mode & Sheet Polish)** | Per-job Edge Headless PDF generation slowed morning runs; appended sheet rows lacked borders/raw serial dates (`46377`) appeared; skipped history rows showed bare `SKIP` / `HIGH`; HR/PM/language roles slipped through | Default `morning` rendered per-job PDFs; Apps Script wrote raw values without styling; `normalizeStatus_` returned `SKIP` and kept old Priority | Switched `career_cli.py morning` + `run_morning_autopilot.bat` + `drive_sync.py` to fast **Suggestion-Based Resume Mode** (`recommend_resume_for_job()`, 4 base resumes only, `--tailor-pdfs` opt-in); enforced strict **Option A** 4-tab layout (`Action_Queue`, `All_Jobs_History`, `Applications_Tracker`, `Resumes_Vault`—no `Job_Alerts_Inbox`); added `formatTableRow_()` (thin `#D1D5DB` borders, `yyyy-mm-dd` dates, Roboto 10pt, zebra tint, dropdown validation), `"Recommended Resume"` alias mapping, and `SKIPPED`/`Filtered` normalization in `UnifiedCareerAutopilot.gs`; blocked Community/Candidate Experience/People/Talent Partner, Social Media Manager, PM/PgM, Welsh/Language/Audio Specialist, and title-embedded non-India geo tags |

---

## 5. Pre-Push Public Audit Checklist

Run both checks before every `git push`:
```powershell
.\.venv\Scripts\python.exe scripts\verify_public_repo.py
.\.venv\Scripts\pytest.exe -q
```
Both must exit `0` with zero secret hits, zero personal PII hits, zero binary database files tracked, and zero test failures.
