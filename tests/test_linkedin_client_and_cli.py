"""Tests for Stage 3 Official LinkedIn REST API client and CLI safety gates."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import requests

from modules.linkedin_publisher import cli
from modules.linkedin_publisher.client import (
    MAX_IMAGE_BYTES,
    LinkedInAPIError,
    LinkedInClient,
)
from modules.linkedin_publisher.models import PostDraft, PublishStatus
from modules.linkedin_publisher.store import LinkedInStore

REPO_ROOT = Path(__file__).resolve().parent.parent
PROFILE_PATH = REPO_ROOT / "data" / "career_profile.json"


def _make_client() -> LinkedInClient:
    return LinkedInClient(
        access_token="test_token_123",
        person_urn="urn:li:person:anish123",
        api_version="202605",
    )


def _sample_draft(image_path: str | None = None) -> PostDraft:
    return PostDraft(
        project_id="proj-expenseflow",
        project_name="ExpenseFlow V2.2",
        post_text="Built ExpenseFlow V2.2 with deterministic SMS parsing.\n\n#BuildInPublic #Python",
        first_comment_text="Live demo: https://expenseflow.askjimmy.me",
        hashtags=["#BuildInPublic", "#Python"],
        image_path=image_path,
        content_hash="b" * 64,
    )


def test_client_headers_include_required_rest_headers() -> None:
    client = _make_client()
    h = client._headers()
    assert h["Authorization"] == "Bearer test_token_123"
    assert h["LinkedIn-Version"] == "202605"
    assert h["X-Restli-Protocol-Version"] == "2.0.0"


def test_client_create_post_text_only_success(monkeypatch: pytest.MonkeyPatch) -> None:
    resp = MagicMock()
    resp.status_code = 201
    resp.headers = {"x-restli-id": "urn:li:share:777888"}
    resp.text = ""
    monkeypatch.setattr("modules.linkedin_publisher.client.requests.post", lambda *a, **kw: resp)

    client = _make_client()
    urn = client.create_post("Hello builder world")
    assert urn == "urn:li:share:777888"


def test_client_upload_image_two_step_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    img = tmp_path / "shot.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 128)

    init_resp = MagicMock()
    init_resp.status_code = 200
    init_resp.json.return_value = {
        "value": {
            "uploadUrl": "https://api.linkedin.com/mediaUpload/xyz",
            "image": "urn:li:image:img999",
        }
    }
    put_resp = MagicMock()
    put_resp.status_code = 201

    monkeypatch.setattr("modules.linkedin_publisher.client.requests.post", lambda *a, **kw: init_resp)
    monkeypatch.setattr("modules.linkedin_publisher.client.requests.put", lambda *a, **kw: put_resp)

    client = _make_client()
    image_urn = client.upload_image(img)
    assert image_urn == "urn:li:image:img999"


@pytest.mark.parametrize("bad_name", ["doc.pdf", "anim.gif", "script.exe"])
def test_client_upload_image_rejects_bad_mime(tmp_path: Path, bad_name: str) -> None:
    bad_file = tmp_path / bad_name
    bad_file.write_bytes(b"1234")
    client = _make_client()
    with pytest.raises(ValueError):
        client.upload_image(bad_file)


def test_client_upload_image_rejects_oversized_file(tmp_path: Path) -> None:
    big = tmp_path / "huge.png"
    big.write_bytes(b"0" * (MAX_IMAGE_BYTES + 1))
    client = _make_client()
    with pytest.raises(ValueError):
        client.upload_image(big)


def test_client_upload_image_missing_file_raises(tmp_path: Path) -> None:
    client = _make_client()
    with pytest.raises(ValueError):
        client.upload_image(tmp_path / "missing.png")


def test_client_publish_draft_with_image_and_first_comment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    img = tmp_path / "cover.jpg"
    img.write_bytes(b"\xff\xd8\xff" + b"0" * 100)

    def fake_post(url: str, *a, **kw):
        resp = MagicMock()
        resp.text = ""
        if "initializeUpload" in url:
            resp.status_code = 200
            resp.json.return_value = {
                "value": {"uploadUrl": "https://upload.test/1", "image": "urn:li:image:1"}
            }
        elif url.endswith("/rest/posts"):
            resp.status_code = 201
            resp.headers = {"x-restli-id": "urn:li:share:post1"}
        else:
            resp.status_code = 201
            resp.headers = {"x-restli-id": "urn:li:comment:c1"}
        return resp

    put_resp = MagicMock()
    put_resp.status_code = 201
    monkeypatch.setattr("modules.linkedin_publisher.client.requests.post", fake_post)
    monkeypatch.setattr("modules.linkedin_publisher.client.requests.put", lambda *a, **kw: put_resp)

    res = _make_client().publish_draft(_sample_draft(image_path=str(img)))
    assert res.post_published is True
    assert res.post_urn == "urn:li:share:post1"
    assert res.image_urn == "urn:li:image:1"
    assert res.comment_posted is True
    assert res.comment_urn == "urn:li:comment:c1"


@pytest.mark.parametrize("comment_status", [403, 429, 500])
def test_client_first_comment_failure_degrades_gracefully(
    monkeypatch: pytest.MonkeyPatch, comment_status: int
) -> None:
    def fake_post(url: str, *a, **kw):
        resp = MagicMock()
        resp.text = "error"
        if url.endswith("/rest/posts"):
            resp.status_code = 201
            resp.headers = {"x-restli-id": "urn:li:share:post_ok"}
        else:
            resp.status_code = comment_status
            resp.headers = {}
        return resp

    monkeypatch.setattr("modules.linkedin_publisher.client.requests.post", fake_post)
    draft = _sample_draft()
    res = _make_client().publish_draft(draft)
    assert res.post_published is True
    assert res.post_urn == "urn:li:share:post_ok"
    assert res.comment_posted is False
    assert res.comment_warning is not None
    assert res.ready_to_paste_comment == draft.first_comment_text
    assert res.status == PublishStatus.PUBLISHED


@pytest.mark.parametrize("http_code", [401, 403, 426, 429, 500, 503])
def test_client_maps_http_error_codes(
    monkeypatch: pytest.MonkeyPatch, http_code: int
) -> None:
    resp = MagicMock()
    resp.status_code = http_code
    resp.text = "error body"
    monkeypatch.setattr("modules.linkedin_publisher.client.requests.post", lambda *a, **kw: resp)

    with pytest.raises(LinkedInAPIError) as exc_info:
        _make_client().create_post("hello")
    assert exc_info.value.status_code == http_code


def test_client_network_exception_raises_api_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "modules.linkedin_publisher.client.requests.post",
        MagicMock(side_effect=requests.Timeout("timed out")),
    )
    with pytest.raises(LinkedInAPIError):
        _make_client().create_post("hello")


def test_cli_backlog_generates_4_clean_drafts(tmp_path: Path) -> None:
    out_dir = tmp_path / "drafts"
    db = tmp_path / "li.sqlite"
    rc = cli.main(
        [
            "backlog",
            "--profile",
            str(PROFILE_PATH),
            "--out-dir",
            str(out_dir),
            "--db-path",
            str(db),
        ]
    )
    assert rc == 0
    json_files = sorted(out_dir.glob("*_draft.json"))
    md_files = sorted(out_dir.glob("*_draft.md"))
    assert len(json_files) == 4
    assert len(md_files) == 4


def test_cli_publish_defaults_to_dry_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    out_dir = tmp_path / "drafts"
    db = tmp_path / "li.sqlite"
    cli.main(["backlog", "--profile", str(PROFILE_PATH), "--out-dir", str(out_dir), "--db-path", str(db)])
    draft_json = out_dir / "proj_expenseflow_draft.json"

    # Ensure no HTTP calls happen in dry-run
    monkeypatch.setattr(
        "modules.linkedin_publisher.client.requests.post",
        MagicMock(side_effect=AssertionError("Should never call network in dry-run!")),
    )
    rc = cli.main(["publish", "--draft", str(draft_json), "--db-path", str(db)])
    assert rc == 0


def test_cli_publish_live_without_yes_publish_blocked_non_tty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out_dir = tmp_path / "drafts"
    db = tmp_path / "li.sqlite"
    cli.main(["backlog", "--profile", str(PROFILE_PATH), "--out-dir", str(out_dir), "--db-path", str(db)])
    draft_json = out_dir / "proj_expenseflow_draft.json"

    fake_stdin = MagicMock()
    fake_stdin.isatty.return_value = False
    monkeypatch.setattr("modules.linkedin_publisher.cli.sys.stdin", fake_stdin)

    rc = cli.main(["publish", "--draft", str(draft_json), "--live", "--db-path", str(db)])
    assert rc != 0


def test_cli_publish_live_with_yes_publish_and_duplicate_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out_dir = tmp_path / "drafts"
    db = tmp_path / "li.sqlite"
    env_file = tmp_path / ".env"
    env_file.write_text(
        "LINKEDIN_ACCESS_TOKEN=tok123\nLINKEDIN_PERSON_URN=urn:li:person:123\nLINKEDIN_API_VERSION=202605\n",
        encoding="utf-8",
    )
    cli.main(["backlog", "--profile", str(PROFILE_PATH), "--out-dir", str(out_dir), "--db-path", str(db)])
    draft_json = out_dir / "proj_expenseflow_draft.json"

    def fake_post(url: str, *a, **kw):
        resp = MagicMock()
        resp.status_code = 201
        resp.text = ""
        resp.headers = {"x-restli-id": "urn:li:share:live1"}
        return resp

    monkeypatch.setattr("modules.linkedin_publisher.client.requests.post", fake_post)

    rc1 = cli.main(
        [
            "publish",
            "--draft",
            str(draft_json),
            "--live",
            "--yes-publish",
            "--env-file",
            str(env_file),
            "--db-path",
            str(db),
        ]
    )
    assert rc1 == 0

    # Second live publish within 14 days MUST be blocked unless --force
    rc2 = cli.main(
        [
            "publish",
            "--draft",
            str(draft_json),
            "--live",
            "--yes-publish",
            "--env-file",
            str(env_file),
            "--db-path",
            str(db),
        ]
    )
    assert rc2 != 0

    # With --force it proceeds
    rc3 = cli.main(
        [
            "publish",
            "--draft",
            str(draft_json),
            "--live",
            "--yes-publish",
            "--force",
            "--env-file",
            str(env_file),
            "--db-path",
            str(db),
        ]
    )
    assert rc3 == 0


def test_cli_publish_blocks_draft_with_secret_leak(tmp_path: Path) -> None:
    bad_draft = tmp_path / "bad.json"
    bad_draft.write_text(
        json.dumps(
            {
                "project_id": "p1",
                "project_name": "P1",
                "post_text": "My key is " + "AIza" + "SyDummyKey1234567890abcdefghij",
                "first_comment_text": "",
                "hashtags": ["#Python"],
                "content_hash": "c" * 64,
            }
        ),
        encoding="utf-8",
    )
    rc = cli.main(["publish", "--draft", str(bad_draft), "--db-path", str(tmp_path / "li.sqlite")])
    assert rc != 0


def test_cli_history_and_token_status_and_bad_args(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LINKEDIN_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("LINKEDIN_PERSON_URN", raising=False)
    db = tmp_path / "li.sqlite"
    assert cli.main(["history", "--db-path", str(db)]) == 0
    assert cli.main(["token-status", "--env-file", str(tmp_path / "missing.env")]) == 1
    assert cli.main(["publish", "--draft", str(tmp_path / "missing.json"), "--db-path", str(db)]) != 0
    assert cli.main(["draft", "--project-id", "nope", "--profile", str(PROFILE_PATH), "--db-path", str(db)]) != 0


@pytest.mark.parametrize("bad_token,bad_urn", [("", "urn:li:person:1"), ("tok", "")])
def test_client_init_requires_token_and_urn(bad_token: str, bad_urn: str) -> None:
    with pytest.raises(ValueError):
        LinkedInClient(access_token=bad_token, person_urn=bad_urn)


def test_client_create_post_reads_urn_from_json_body_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resp = MagicMock()
    resp.status_code = 201
    resp.headers = {}
    resp.text = '{"id": "urn:li:share:from_body"}'
    resp.json.return_value = {"id": "urn:li:share:from_body"}
    monkeypatch.setattr("modules.linkedin_publisher.client.requests.post", lambda *a, **kw: resp)
    assert _make_client().create_post("Body URN test") == "urn:li:share:from_body"


def test_client_create_first_comment_url_encodes_post_urn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured_urls: list[str] = []

    def fake_post(url: str, *a, **kw):
        captured_urls.append(url)
        resp = MagicMock()
        resp.status_code = 201
        resp.headers = {"x-restli-id": "urn:li:comment:c99"}
        resp.text = ""
        return resp

    monkeypatch.setattr("modules.linkedin_publisher.client.requests.post", fake_post)
    urn = _make_client().create_first_comment("urn:li:share:12345", "Repo link")
    assert urn == "urn:li:comment:c99"
    assert "urn%3Ali%3Ashare%3A12345" in captured_urls[0]


def test_cli_draft_from_local_repo_end_to_end(tmp_path: Path) -> None:
    repo = tmp_path / "demo-cli-repo"
    repo.mkdir()
    (repo / "README.md").write_text("# Demo\nA fast Python CLI tool.\n", encoding="utf-8")
    (repo / "requirements.txt").write_text("requests\n", encoding="utf-8")
    out_dir = tmp_path / "drafts"
    db = tmp_path / "li.sqlite"

    rc = cli.main(["draft", "--repo", str(repo), "--out-dir", str(out_dir), "--db-path", str(db)])
    assert rc == 0
    assert (out_dir / "repo_demo_cli_repo_draft.json").is_file()
    assert (out_dir / "repo_demo_cli_repo_draft.md").is_file()


@pytest.mark.parametrize(
    "days_offset,expected_rc",
    [
        (30, 0),
        (5, 0),
        (-1, 1),
    ],
)
def test_cli_token_status_exit_codes(
    tmp_path: Path, days_offset: int, expected_rc: int
) -> None:
    from datetime import datetime, timedelta, timezone

    exp = (datetime.now(timezone.utc) + timedelta(days=days_offset)).isoformat()
    env_file = tmp_path / ".env"
    env_file.write_text(
        f"LINKEDIN_ACCESS_TOKEN=tok\nLINKEDIN_PERSON_URN=urn:li:person:1\nLINKEDIN_TOKEN_EXPIRES_AT={exp}\n",
        encoding="utf-8",
    )
    assert cli.main(["token-status", "--env-file", str(env_file)]) == expected_rc


@pytest.mark.parametrize(
    "bad_argv",
    [
        ["publish"],  # missing --draft
        ["draft"],  # missing --project-id or --repo
        ["unknown-cmd"],
    ],
)
def test_cli_missing_required_flags_exits_nonzero(bad_argv: list[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        cli.main(bad_argv)
    assert exc_info.value.code != 0
