# Stage 4: Zero-RAM Gmail Apps Script Setup Guide (3 Minutes)

This Google Apps Script runs 24/7 on Google's servers (0 local RAM/CPU) to track application replies and extract login-walled job alerts (Wellfound, Internshala, LinkedIn Job Alerts, Cutshort, Instahyre, Himalayas) into a private Google Sheet.

> **Safety Guarantee**: `Code.gs` is strictly non-destructive. It only reads message metadata/bodies, applies `CareerAutopilot/Processed` labels, and writes to your Google Sheet. It **never** deletes, trashes, archives, or sends emails.

## 3-Minute Setup Steps
1. **Create a Private Google Sheet**:
   - Go to [sheets.new](https://sheets.new) and name it `Career_Autopilot_Tracker`.
2. **Open Apps Script**:
   - In the Sheet menu, click **Extensions -> Apps Script**.
   - Replace the default `Code.gs` content with the full contents of `modules/gmail_apps_script/Code.gs`.
   - (Optional) In **Project Settings**, check *Show "appsscript.json" manifest file in editor* and paste `modules/gmail_apps_script/appsscript.json`.
3. **Enable the 15-Minute Trigger**:
   - Save (`Ctrl+S`), select `setupTriggers` in the function dropdown, and click **Run**.
   - Approve the Gmail (`gmail.modify`) + Sheets (`spreadsheets`) permissions once.
   - Run `syncCareerEmails` once to verify `Applications_Tracker` and `Job_Alerts_Inbox` tabs populate cleanly.
4. **Sync Locally Anytime**:
   - Export either tab as CSV (**File -> Download -> CSV**) or use **Career Autopilot -> Export Tabs as JSON**, then run:
   ```powershell
   python career_cli.py sync-gmail --statuses path\to\Applications_Tracker.csv --alerts path\to\Job_Alerts_Inbox.csv
   ```
