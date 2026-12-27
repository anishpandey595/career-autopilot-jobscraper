<picture>
  <source media="(prefers-color-scheme: dark)" srcset="./assets/header-dark.svg" />
  <source media="(prefers-color-scheme: light)" srcset="./assets/header-light.svg" />
  <img alt="Career Autopilot" src="./assets/header-light.svg" width="100%" />
</picture>

A local-first career automation cockpit in Python, SQLite, Google Apps Script, and `rclone`—designed for 8 GB RAM laptops around a simple rule: **automate 90% of the daily prep, keep 100% of final applications human.**

![Career Autopilot Architecture](./docs/architecture_mindmap.png)

## Why I Built This

- **Reckless auto-apply bots burn bridges** — Instead of blasting spam resumes, Career Autopilot scrapes free-to-apply remote and direct ATS boards (Himalayas, Remotive, Jobicy, Working Nomads, Arbeitnow, plus 24 Greenhouse/Lever/Ashby feeds) and filters out paywalled boards automatically.
- **Locked facts, 1-page ATS PDFs** — Personal facts live in a frozen Pydantic v2 `LockedFacts` schema (`modules/resume_engine/schema.py`) so nothing is invented; headless Edge + `pypdf` verify single-page output whenever you opt into `--tailor-pdfs`.
- **Zero-RAM 24/7 tracking** — A unified Google Apps Script (`modules/sheets_sync/UnifiedCareerAutopilot.gs`) keeps a clean 4-tab master sheet (`Action_Queue`, `All_Jobs_History`, `Applications_Tracker`, `Resumes_Vault`) synced with Drive and Gmail recruiter replies.

## Quickstart (Windows PowerShell)

```powershell
git clone https://github.com/anishpandey595/career-autopilot-jobscraper.git
cd career-autopilot-jobscraper

python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

Copy-Item .env.example .env
Copy-Item data\career_profile.example.json data\career_profile.json

# Inspect status & run an offline smoke test (no network or rclone needed)
.\.venv\Scripts\python.exe career_cli.py status
.\.venv\Scripts\python.exe career_cli.py morning --offline-sample --no-pdf
```

Optional integrations live in `modules/sheets_sync/UnifiedCareerAutopilot.gs` (Sheets + Gmail triggers), `modules/linkedin_publisher/cli.py` (draft-first LinkedIn publishing), and `scripts/install_morning_scheduler.ps1` (Windows Task Scheduler).

## Tradeoffs & Current Limits

- **Windows-centric PDF & scheduler tooling:** Headless PDF rendering expects Microsoft Edge and the morning wake script targets Windows Task Scheduler (core scraping and SQLite logic run anywhere Python 3.11+ runs).
- **Requires one-time `rclone` + Apps Script setup** if you want live two-way Google Drive and Sheets syncing.

---

<p align="center">
  <sub>Built by <a href="https://github.com/anishpandey595">Anish Kumar Pandey</a> ·
  <a href="https://github.com/anishpandey595/jimmy-website-chatbot">AskJimmy</a> ·
  <a href="https://github.com/anishpandey595/mia-desktop">Mia Desktop</a> ·
  <a href="https://github.com/anishpandey595/hybrid-abstention-rag">Hybrid Abstention RAG</a> ·
  <a href="https://github.com/anishpandey595/expenseflow-slm-finetune">ExpenseFlow SLM</a> ·
  <a href="https://github.com/anishpandey595/career-autopilot-jobscraper">Career Autopilot</a> ·
  <a href="https://github.com/anishpandey595/quick-shot">QuickShot</a></sub>
</p>
