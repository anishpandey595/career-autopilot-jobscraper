# Stage 3: Official LinkedIn Publisher (`modules/linkedin_publisher`)

Publishes anti-slop Builder-Style LinkedIn posts from `data/career_profile.json` or local git repos using the **Official LinkedIn REST API** (zero browser bots, zero unofficial cookies).

## 2-Minute LinkedIn Developer App Setup
1. Go to the [LinkedIn Developer Portal](https://www.linkedin.com/developers/apps) and click **Create app** (link it to a LinkedIn Company Page you own/verify).
2. Under **Products**, request & enable:
   - **Share on LinkedIn** (`w_member_social`)
   - **Sign In with LinkedIn using OpenID Connect** (`openid`, `profile`)
3. Under **Auth -> OAuth 2.0 settings**, add Authorized Redirect URL:
   - `http://localhost:8765/callback`
4. Copy **Client ID** and **Client Secret** into `.env`:
   ```env
   LINKEDIN_CLIENT_ID=your_client_id
   LINKEDIN_CLIENT_SECRET=your_client_secret
   LINKEDIN_REDIRECT_URI=http://localhost:8765/callback
   LINKEDIN_API_VERSION=202605
   ```
5. Run the 1-click local OAuth helper:
   ```powershell
   .\scripts\run_linkedin.ps1 -Command auth
   .\scripts\run_linkedin.ps1 -Command token-status
   ```

## Usage (PowerShell 5.1)
```powershell
# Generate 4 launch drafts (dry-run, zero network calls)
.\scripts\run_linkedin.ps1 -Command backlog

# Dry-run preview a draft
.\scripts\run_linkedin.ps1 -Command publish -DraftPath .\outputs\linkedin_drafts\proj_expenseflow_draft.json

# Live publish (requires explicit -Live and -YesPublish)
.\scripts\run_linkedin.ps1 -Command publish -DraftPath .\outputs\linkedin_drafts\proj_expenseflow_draft.json -Live -YesPublish
```
