"""Audit all git-tracked files for leaked API keys, tokens, personal PII, or binary DBs."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

FORBIDDEN_PATHS = (
    ".env",
    "data/career_profile.json",
)

FORBIDDEN_PREFIXES = (
    "outputs/",
    "logs/",
    ".venv/",
    "venv/",
)

FORBIDDEN_EXTENSIONS = {".sqlite", ".sqlite3", ".db", ".flag", ".log", ".pyc"}

SECRET_REGEXES: list[tuple[str, re.Pattern[str]]] = [
    ("Google/Gemini API Key", re.compile(r"AIza[0-9A-Za-z\-_]{16,}")),
    ("Groq API Key", re.compile(r"gsk_[0-9A-Za-z]{16,}")),
    ("OpenAI/sk- Key", re.compile(r"\bsk-[0-9A-Za-z\-_]{20,}")),
    ("GitHub PAT", re.compile(r"\b(?:ghp|gho|ghu|ghs)_[0-9A-Za-z]{20,}")),
    ("NVIDIA API Key", re.compile(r"\bnvapi-[0-9A-Za-z\-_]{20,}")),
    ("Bearer Token", re.compile(r"\bBearer\s+[A-Za-z0-9\-._~+/]{16,}=*", re.IGNORECASE)),
    ("Private Key Block", re.compile(r"-----BEGIN\s+[A-Z\s]*PRIVATE KEY-----")),
    (
        "Hardcoded Secret/Token Assignment",
        re.compile(
            r"(?i)\b(?:api_key|client_secret|access_token|secret_key|auth_token)\b\s*[:=]\s*['\"]?(?!your_|placeholder|example)[A-Za-z0-9\-._~+/]{20,}"
        ),
    ),
]


def _get_candidate_files() -> list[Path]:
    proc = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "ls-files", "--cached", "--others", "--exclude-standard"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode == 0:
        rels = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
        return [REPO_ROOT / rel for rel in rels if (REPO_ROOT / rel).is_file()]
    return [p for p in REPO_ROOT.rglob("*") if p.is_file()]


# SHA-256 hashes of private phone/email identifiers (so zero raw PII lives in this audit script)
_PRIVATE_SHA256_PREFIXES = {
    "32436c7130d7cf74",
    "0b95de1a933220be",
}


def _load_private_pii_tokens() -> list[str]:
    tokens: list[str] = []
    local_profile = REPO_ROOT / "data" / "career_profile.json"
    if local_profile.is_file():
        try:
            data = json.loads(local_profile.read_text(encoding="utf-8"))
            lf = data.get("locked_facts", {})
            for key in ("email", "phone"):
                val = str(lf.get(key) or "").strip()
                if val and val not in tokens:
                    tokens.append(val)
                digits = re.sub(r"\D+", "", val)
                if key == "phone" and len(digits) >= 10:
                    last10 = digits[-10:]
                    if last10 not in tokens:
                        tokens.append(last10)
        except (OSError, json.JSONDecodeError):
            pass
    return tokens


def _check_hashed_pii(text: str) -> list[str]:
    hits: list[str] = []
    for cand in set(re.findall(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}|\b\d{10}\b", text)):
        digest = hashlib.sha256(cand.strip().lower().encode("utf-8")).hexdigest()[:16]
        if digest in _PRIVATE_SHA256_PREFIXES:
            hits.append(digest)
    return hits


def audit_public_repo() -> list[str]:
    findings: list[str] = []
    pii_tokens = _load_private_pii_tokens()
    files = _get_candidate_files()

    for path in files:
        rel = path.relative_to(REPO_ROOT).as_posix()
        if rel in FORBIDDEN_PATHS or any(rel.startswith(pref) for pref in FORBIDDEN_PREFIXES):
            findings.append(f"Forbidden private path tracked/unignored: {rel}")
            continue
        if path.suffix.lower() in FORBIDDEN_EXTENSIONS:
            findings.append(f"Forbidden binary/log/db/flag file tracked/unignored: {rel}")
            continue

        raw_bytes = path.read_bytes()
        if raw_bytes.startswith(b"SQLite format 3\x00"):
            findings.append(f"SQLite binary database detected: {rel}")
            continue

        if path.suffix.lower() in {".png", ".jpg", ".jpeg", ".pdf", ".ico"}:
            continue

        text = raw_bytes.decode("utf-8", errors="replace")
        for label, regex in SECRET_REGEXES:
            if regex.search(text):
                findings.append(f"{label} detected in {rel}")

        text_lower = text.lower()
        for pii in pii_tokens:
            if pii.lower() in text_lower:
                findings.append(f"Personal PII token ({pii[:4]}...) detected in {rel}")
        for digest in _check_hashed_pii(text):
            findings.append(f"Hashed personal PII match ({digest}) detected in {rel}")

    return findings


def main() -> int:
    findings = audit_public_repo()
    if findings:
        print("PUBLIC REPO AUDIT FAILED:", file=sys.stderr)
        for item in findings:
            print(f"  - {item}", file=sys.stderr)
        return 1
    files = _get_candidate_files()
    print(f"PUBLIC_REPO_AUDIT_OK: scanned {len(files)} file(s) with 0 secret/PII/DB hits.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
