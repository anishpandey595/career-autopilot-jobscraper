"""Tests for Stage 3 LinkedIn OAuth 2.0 helper, token expiry tracking, and SQLite store."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock
from urllib.parse import parse_qs, urlparse

import pytest
import requests

from modules.linkedin_publisher.auth import (
    LinkedInAuthError,
    build_auth_url,
    check_token_status,
    exchange_code_for_token,
    fetch_person_urn,
    upsert_env_vars,
)
from modules.linkedin_publisher.models import PostDraft, PublishStatus
from modules.linkedin_publisher.store import LinkedInStore


def _sample_draft(project_id: str = "proj-expenseflow", content_hash: str = "a" * 64) -> PostDraft:
    return PostDraft(
        project_id=project_id,
        project_name="ExpenseFlow V2.2",
        post_text="Built an offline-first SMS parser.\n\n#BuildInPublic #Python",
        first_comment_text="Live demo: https://expenseflow.askjimmy.me",
        hashtags=["#BuildInPublic", "#Python"],
        content_hash=content_hash,
    )


def test_build_auth_url_contains_scopes_and_random_state() -> None:
    url1, st1 = build_auth_url("client123", "http://localhost:8765/callback")
    url2, st2 = build_auth_url("client123", "http://localhost:8765/callback")
    assert st1 != st2
    assert len(st1) >= 20
    qs = parse_qs(urlparse(url1).query)
    assert qs["client_id"] == ["client123"]
    assert qs["response_type"] == ["code"]
    assert qs["state"] == [st1]
    assert set(qs["scope"][0].split()) == {"openid", "profile", "w_member_social"}


def test_build_auth_url_missing_client_id_raises() -> None:
    with pytest.raises(LinkedInAuthError):
        build_auth_url("")


def test_exchange_code_for_token_success(monkeypatch: pytest.MonkeyPatch) -> None:
    resp = MagicMock()
    resp.raise_for_status.return_value = None
    resp.json.return_value = {"access_token": "tok_abc", "expires_in": 5184000}
    monkeypatch.setattr("modules.linkedin_publisher.auth.requests.post", lambda *a, **kw: resp)

    data = exchange_code_for_token("code1", "cid", "csec")
    assert data["access_token"] == "tok_abc"
    assert data["expires_in"] == 5184000


@pytest.mark.parametrize(
    "exc",
    [
        requests.HTTPError("400 Bad Request"),
        requests.Timeout("timeout"),
        ValueError("bad json"),
    ],
)
def test_exchange_code_for_token_errors(
    monkeypatch: pytest.MonkeyPatch, exc: Exception
) -> None:
    def boom(*a, **kw):
        raise exc

    monkeypatch.setattr("modules.linkedin_publisher.auth.requests.post", boom)
    with pytest.raises(LinkedInAuthError):
        exchange_code_for_token("code1", "cid", "csec")


def test_exchange_code_missing_token_in_body_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resp = MagicMock()
    resp.raise_for_status.return_value = None
    resp.json.return_value = {"error": "invalid_grant"}
    monkeypatch.setattr("modules.linkedin_publisher.auth.requests.post", lambda *a, **kw: resp)
    with pytest.raises(LinkedInAuthError):
        exchange_code_for_token("code1", "cid", "csec")


def test_fetch_person_urn_success(monkeypatch: pytest.MonkeyPatch) -> None:
    resp = MagicMock()
    resp.raise_for_status.return_value = None
    resp.json.return_value = {"sub": "Anish123XYZ", "name": "Anish"}
    monkeypatch.setattr("modules.linkedin_publisher.auth.requests.get", lambda *a, **kw: resp)
    assert fetch_person_urn("tok_abc") == "urn:li:person:Anish123XYZ"


def test_fetch_person_urn_missing_sub_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    resp = MagicMock()
    resp.raise_for_status.return_value = None
    resp.json.return_value = {"name": "NoSub"}
    monkeypatch.setattr("modules.linkedin_publisher.auth.requests.get", lambda *a, **kw: resp)
    with pytest.raises(LinkedInAuthError):
        fetch_person_urn("tok_abc")


def test_upsert_env_vars_preserves_comments_and_existing_keys(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# Keep this comment\nGEMINI_API_KEY=keep_me\nLINKEDIN_ACCESS_TOKEN=old_tok\n",
        encoding="utf-8",
    )
    upsert_env_vars(
        env_file,
        {
            "LINKEDIN_ACCESS_TOKEN": "new_tok",
            "LINKEDIN_PERSON_URN": "urn:li:person:999",
        },
    )
    text = env_file.read_text(encoding="utf-8")
    assert "# Keep this comment" in text
    assert "GEMINI_API_KEY=keep_me" in text
    assert "LINKEDIN_ACCESS_TOKEN=new_tok" in text
    assert "old_tok" not in text
    assert "LINKEDIN_PERSON_URN=urn:li:person:999" in text


@pytest.mark.parametrize(
    "days_offset,expected_state",
    [
        (45, "valid"),
        (10, "valid"),
        (9, "expiring_soon"),
        (1, "expiring_soon"),
        (0, "expired"),
        (-5, "expired"),
    ],
)
def test_check_token_status_expiry_boundaries(
    tmp_path: Path, days_offset: int, expected_state: str
) -> None:
    now = datetime(2026, 12, 12, 12, 0, 0, tzinfo=timezone.utc)
    exp = (now + timedelta(days=days_offset)).isoformat()
    env_file = tmp_path / ".env"
    env_file.write_text(
        f"LINKEDIN_ACCESS_TOKEN=tok\nLINKEDIN_PERSON_URN=urn:li:person:1\nLINKEDIN_TOKEN_EXPIRES_AT={exp}\n",
        encoding="utf-8",
    )
    status = check_token_status(env_file, now=now)
    assert status.state == expected_state


def test_check_token_status_missing_and_malformed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("LINKEDIN_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("LINKEDIN_PERSON_URN", raising=False)
    monkeypatch.delenv("LINKEDIN_TOKEN_EXPIRES_AT", raising=False)

    empty_env = tmp_path / "empty.env"
    empty_env.write_text("", encoding="utf-8")
    assert check_token_status(empty_env).state == "missing"

    bad_exp = tmp_path / "bad.env"
    bad_exp.write_text(
        "LINKEDIN_ACCESS_TOKEN=tok\nLINKEDIN_PERSON_URN=urn:li:person:1\nLINKEDIN_TOKEN_EXPIRES_AT=not-a-date\n",
        encoding="utf-8",
    )
    assert check_token_status(bad_exp).state == "expired"

    no_exp = tmp_path / "noexp.env"
    no_exp.write_text(
        "LINKEDIN_ACCESS_TOKEN=tok\nLINKEDIN_PERSON_URN=urn:li:person:1\n",
        encoding="utf-8",
    )
    assert check_token_status(no_exp).state == "expired"


def test_store_save_draft_and_history(tmp_path: Path) -> None:
    store = LinkedInStore(tmp_path / "li.sqlite")
    d = _sample_draft()
    row_id = store.save_draft(d)
    assert row_id >= 1
    hist = store.list_history()
    assert len(hist) == 1
    assert hist[0]["status"] == "DRAFT"


def test_store_duplicate_publish_within_14_days_detected(tmp_path: Path) -> None:
    store = LinkedInStore(tmp_path / "li.sqlite")
    d = _sample_draft()
    assert store.has_recent_publish(d.content_hash, project_id=d.project_id) is None

    store.record_publish_result(
        d,
        status=PublishStatus.PUBLISHED,
        post_urn="urn:li:share:12345",
    )
    recent = store.has_recent_publish(d.content_hash, project_id=d.project_id, window_days=14)
    assert recent is not None
    assert recent["post_urn"] == "urn:li:share:12345"


def test_store_failed_publish_does_not_block_retry(tmp_path: Path) -> None:
    store = LinkedInStore(tmp_path / "li.sqlite")
    d = _sample_draft()
    store.record_publish_result(d, status=PublishStatus.FAILED, error_message="HTTP 500")
    assert store.has_recent_publish(d.content_hash, project_id=d.project_id) is None


def test_store_old_publish_outside_14_days_allowed(tmp_path: Path) -> None:
    store = LinkedInStore(tmp_path / "li.sqlite")
    d = _sample_draft()
    row_id = store.record_publish_result(d, status=PublishStatus.PUBLISHED, post_urn="urn:li:share:old")
    old_ts = (datetime.now(timezone.utc) - timedelta(days=20)).isoformat()
    with store._connect() as conn:
        conn.execute("UPDATE linkedin_posts SET published_at = ? WHERE id = ?", (old_ts, row_id))
    assert store.has_recent_publish(d.content_hash, project_id=d.project_id, window_days=14) is None
