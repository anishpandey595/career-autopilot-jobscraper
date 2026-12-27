# Career Autopilot — JobScraper & ATS Resume Engine

A local-first career automation cockpit in Python 3.13, SQLite, Google Apps Script, `rclone`, and Windows Task Scheduler — built for 8 GB RAM laptops around a **90% autonomous prep, 10% human apply** workflow.

![Career Autopilot Architecture](./docs/architecture_mindmap.png)

## What It Actually Solves

- **Clean job discovery** — Pulls free-to-apply remote and ATS roles from Himalayas, Remotive, Jobicy, Working Nomads, Arbeitnow, and 24 direct Greenhouse/Lever/Ashby JSON boards while filtering paywalled boards.
- **Deterministic 1-page ATS PDFs** — Uses frozen Pydantic v2 `LockedFacts` (`modules/resume_engine/schema.py`) so dates, university, and contact info are never fabricated, then renders and verifies single-page PDFs with headless Edge and `pypdf`.
- **Two-way Sheets, Drive & Gmail sync** — Single 4-tab master sheet (`Action_Queue`, `All_Jobs_History`, `Applications_Tracker`, `Resumes_Vault`) paired with `modules/sheets_sync/UnifiedCareerAutopilot.gs` to track recruiter replies and sync status edits.

## Quickstart (Windows PowerShell)

```powershell
git clone https://github.com/anishpandey595/career-autopilot-jobscraper.git
cd career-autopilot-jobscraper

python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

Copy-Item .env.example .env
Copy-Item data\career_profile.example.json data\career_profile.json

# Check status and run an offline smoke pass
.\.venv\Scripts\python.exe career_cli.py status
.\.venv\Scripts\python.exe career_cli.py morning --offline-sample --no-pdf

# Run tests
.\.venv\Scripts\pytest.exe -q
```

## Optional Integrations

- **Google Sheets / Gmail (`modules/sheets_sync/UnifiedCareerAutopilot.gs`):** Paste into Extensions -> Apps Script in your tracker sheet and run `setupAllTriggers()` once.
- **LinkedIn Publisher (`modules/linkedin_publisher/cli.py`):** Draft locally and publish only with explicit `--live --yes-publish` confirmation (blocks leaked API keys, local paths, and phone numbers).
- **Windows Morning Scheduler:** `powershell -ExecutionPolicy Bypass -File .\scripts\install_morning_scheduler.ps1`.

---

<p align="center">
  <sub>Part of <a href="https://github.com/anishpandey595">Anish Kumar Pandey's</a> workshop · Also see:
  <a href="https://github.com/anishpandey595/jimmy-website-chatbot">AskJimmy</a> ·
  <a href="https://github.com/anishpandey595/expenseflow-slm-finetune">ExpenseFlow SLM</a> ·
  <a href="https://github.com/anishpandey595/hybrid-abstention-rag">Hybrid Abstention RAG</a> ·
  <a href="https://github.com/anishpandey595/career-autopilot-jobscraper">Career Autopilot</a> ·
  <a href="https://github.com/anishpandey595/quick-shot">QuickShot</a></sub>
</p>
