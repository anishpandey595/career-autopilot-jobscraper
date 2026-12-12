"""Official LinkedIn OAuth 2.0 helper with local callback listener and 60-day expiry tracking."""

from __future__ import annotations

import os
import secrets
import threading
import webbrowser
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

import requests
from dotenv import dotenv_values

from modules.linkedin_publisher.models import TokenStatus

LINKEDIN_AUTH_URL = "https://www.linkedin.com/oauth/v2/authorization"
LINKEDIN_TOKEN_URL = "https://www.linkedin.com/oauth/v2/accessToken"
LINKEDIN_USERINFO_URL = "https://api.linkedin.com/v2/userinfo"
DEFAULT_SCOPES = ("openid", "profile", "w_member_social")
DEFAULT_REDIRECT_URI = "http://localhost:8765/callback"


class LinkedInAuthError(RuntimeError):
    """Raised when LinkedIn OAuth authorization or token exchange fails."""


def build_auth_url(
    client_id: str,
    redirect_uri: str = DEFAULT_REDIRECT_URI,
    state: str | None = None,
    scopes: tuple[str, ...] = DEFAULT_SCOPES,
) -> tuple[str, str]:
    """Build LinkedIn OAuth 2.0 authorization URL with cryptographically random CSRF state."""
    if not client_id or not client_id.strip():
        raise LinkedInAuthError("LINKEDIN_CLIENT_ID is missing.")
    csrf_state = state or secrets.token_urlsafe(24)
    params = {
        "response_type": "code",
        "client_id": client_id.strip(),
        "redirect_uri": redirect_uri.strip(),
        "state": csrf_state,
        "scope": " ".join(scopes),
    }
    return f"{LINKEDIN_AUTH_URL}?{urlencode(params)}", csrf_state


def exchange_code_for_token(
    code: str,
    client_id: str,
    client_secret: str,
    redirect_uri: str = DEFAULT_REDIRECT_URI,
    timeout: float = 15.0,
) -> dict[str, Any]:
    """Exchange OAuth authorization code for a 60-day access token."""
    if not code or not client_id or not client_secret:
        raise LinkedInAuthError("Missing code, client_id, or client_secret for token exchange.")
    try:
        resp = requests.post(
            LINKEDIN_TOKEN_URL,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
                "client_id": client_id,
                "client_secret": client_secret,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=timeout,
        )
        resp.raise_for_status()
        payload = resp.json()
    except (requests.RequestException, ValueError) as exc:
        raise LinkedInAuthError(f"Token exchange failed: {exc}") from exc

    if not isinstance(payload, dict) or not payload.get("access_token"):
        raise LinkedInAuthError("Token exchange response missing access_token.")
    return payload


def fetch_person_urn(access_token: str, timeout: float = 15.0) -> str:
    """Fetch member 'sub' from OpenID userinfo endpoint and build urn:li:person:{sub}."""
    if not access_token:
        raise LinkedInAuthError("Missing access_token for userinfo lookup.")
    try:
        resp = requests.get(
            LINKEDIN_USERINFO_URL,
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=timeout,
        )
        resp.raise_for_status()
        payload = resp.json()
    except (requests.RequestException, ValueError) as exc:
        raise LinkedInAuthError(f"Failed to fetch LinkedIn userinfo: {exc}") from exc

    sub = str(payload.get("sub") or "").strip() if isinstance(payload, dict) else ""
    if not sub:
        raise LinkedInAuthError("LinkedIn userinfo response missing 'sub' field.")
    return f"urn:li:person:{sub}"


def upsert_env_vars(env_path: str | Path, updates: dict[str, str]) -> None:
    """Safely upsert key=value pairs in .env while preserving all existing keys and comments."""
    path = Path(env_path)
    existing_lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    remaining = dict(updates)
    new_lines: list[str] = []

    for line in existing_lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in line:
            new_lines.append(line)
            continue
        key = line.split("=", 1)[0].strip()
        if key in remaining:
            new_lines.append(f"{key}={remaining.pop(key)}")
        else:
            new_lines.append(line)

    for key, value in remaining.items():
        new_lines.append(f"{key}={value}")

    path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


def check_token_status(
    env_path: str | Path = ".env",
    now: datetime | None = None,
) -> TokenStatus:
    """Inspect LinkedIn OAuth token & expiry from .env or process environment."""
    path = Path(env_path)
    file_vals = dotenv_values(str(path)) if path.is_file() else {}

    token = (file_vals.get("LINKEDIN_ACCESS_TOKEN") or os.getenv("LINKEDIN_ACCESS_TOKEN") or "").strip()
    urn = (file_vals.get("LINKEDIN_PERSON_URN") or os.getenv("LINKEDIN_PERSON_URN") or "").strip()
    expires_raw = (file_vals.get("LINKEDIN_TOKEN_EXPIRES_AT") or os.getenv("LINKEDIN_TOKEN_EXPIRES_AT") or "").strip()

    if not token or not urn:
        return TokenStatus(
            state="missing",
            has_token=bool(token),
            has_person_urn=bool(urn),
            expires_at=expires_raw or None,
            days_remaining=None,
            message="LinkedIn token or person URN is missing. Run 'auth' to connect.",
        )

    if not expires_raw:
        return TokenStatus(
            state="expired",
            has_token=True,
            has_person_urn=True,
            expires_at=None,
            days_remaining=None,
            message="LINKEDIN_TOKEN_EXPIRES_AT is missing; re-authenticate to refresh expiry.",
        )

    try:
        exp_dt = datetime.fromisoformat(expires_raw.replace("Z", "+00:00"))
        if exp_dt.tzinfo is None:
            exp_dt = exp_dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return TokenStatus(
            state="expired",
            has_token=True,
            has_person_urn=True,
            expires_at=expires_raw,
            days_remaining=None,
            message="LINKEDIN_TOKEN_EXPIRES_AT is malformed; re-authenticate.",
        )

    ref_now = now or datetime.now(timezone.utc)
    delta = exp_dt - ref_now
    days_remaining = int(delta.total_seconds() // 86400)

    if delta.total_seconds() <= 0:
        return TokenStatus(
            state="expired",
            has_token=True,
            has_person_urn=True,
            expires_at=expires_raw,
            days_remaining=0,
            message="LinkedIn access token has expired. Run 'auth' to renew.",
        )

    if days_remaining < 10:
        return TokenStatus(
            state="expiring_soon",
            has_token=True,
            has_person_urn=True,
            expires_at=expires_raw,
            days_remaining=days_remaining,
            message=f"LinkedIn token expires in {days_remaining} day(s). Renew soon.",
        )

    return TokenStatus(
        state="valid",
        has_token=True,
        has_person_urn=True,
        expires_at=expires_raw,
        days_remaining=days_remaining,
        message=f"LinkedIn token is valid ({days_remaining} days remaining).",
    )


def run_local_oauth_flow(
    env_path: str | Path = ".env",
    timeout_sec: int = 180,
    open_browser: bool = True,
) -> TokenStatus:
    """Run local HTTP callback server to complete LinkedIn OAuth 2.0 and save token to .env."""
    path = Path(env_path)
    file_vals = dotenv_values(str(path)) if path.is_file() else {}
    client_id = (file_vals.get("LINKEDIN_CLIENT_ID") or os.getenv("LINKEDIN_CLIENT_ID") or "").strip()
    client_secret = (file_vals.get("LINKEDIN_CLIENT_SECRET") or os.getenv("LINKEDIN_CLIENT_SECRET") or "").strip()
    redirect_uri = (
        file_vals.get("LINKEDIN_REDIRECT_URI")
        or os.getenv("LINKEDIN_REDIRECT_URI")
        or DEFAULT_REDIRECT_URI
    ).strip()

    if not client_id or not client_secret:
        raise LinkedInAuthError(
            "LINKEDIN_CLIENT_ID and LINKEDIN_CLIENT_SECRET must be set in .env before running auth."
        )

    auth_url, expected_state = build_auth_url(client_id=client_id, redirect_uri=redirect_uri)
    parsed_redir = urlparse(redirect_uri)
    host = parsed_redir.hostname or "localhost"
    port = parsed_redir.port or 8765

    captured: dict[str, str] = {}
    done_event = threading.Event()

    class _CallbackHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            qs = parse_qs(urlparse(self.path).query)
            if "error" in qs:
                captured["error"] = qs["error"][0]
                body = b"<h1>LinkedIn Auth Failed</h1><p>You may close this tab.</p>"
            elif qs.get("state", [""])[0] != expected_state:
                captured["error"] = "CSRF state mismatch"
                body = b"<h1>Invalid CSRF State</h1><p>Authorization rejected.</p>"
            elif "code" in qs:
                captured["code"] = qs["code"][0]
                body = b"<h1>LinkedIn Connected</h1><p>You may close this tab and return to terminal.</p>"
            else:
                captured["error"] = "Missing authorization code"
                body = b"<h1>Missing Code</h1>"

            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            done_event.set()

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

    server = HTTPServer((host, port), _CallbackHandler)
    server.timeout = 1.0

    def _serve() -> None:
        while not done_event.is_set():
            server.handle_request()

    thread = threading.Thread(target=_serve, daemon=True)
    thread.start()

    print(f"Open this URL to authorize LinkedIn:\n{auth_url}")
    if open_browser:
        webbrowser.open(auth_url)

    try:
        if not done_event.wait(timeout=timeout_sec):
            raise LinkedInAuthError(f"OAuth callback timed out after {timeout_sec}s.")
    finally:
        done_event.set()
        server.server_close()

    if "error" in captured:
        raise LinkedInAuthError(f"OAuth callback error: {captured['error']}")

    token_data = exchange_code_for_token(
        code=captured["code"],
        client_id=client_id,
        client_secret=client_secret,
        redirect_uri=redirect_uri,
    )
    access_token = str(token_data["access_token"])
    expires_in = int(token_data.get("expires_in") or 60 * 86400)
    expires_at = (datetime.now(timezone.utc) + timedelta(seconds=expires_in)).isoformat()
    person_urn = fetch_person_urn(access_token)

    upsert_env_vars(
        path,
        {
            "LINKEDIN_ACCESS_TOKEN": access_token,
            "LINKEDIN_PERSON_URN": person_urn,
            "LINKEDIN_TOKEN_EXPIRES_AT": expires_at,
        },
    )
    return check_token_status(path)
