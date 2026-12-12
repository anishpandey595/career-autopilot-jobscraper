"""Tests for Stage 3 repo_scanner, anti-slop drafter, URL extraction, and secret-leak blocker."""

from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import requests

from modules.linkedin_publisher.drafter import (
    SecretLeakError,
    count_emojis,
    create_post_draft,
    has_slop_opener,
    validate_public_draft,
)
from modules.linkedin_publisher.models import PostDraft, ProjectContext
from modules.linkedin_publisher.repo_scanner import (
    scan_career_profile_project,
    scan_local_repo,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
PROFILE_PATH = REPO_ROOT / "data" / "career_profile.json"


@pytest.mark.parametrize(
    "project_id",
    [
        "proj-expenseflow",
        "proj-askjimmy",
        "proj-abstention-rag",
        "proj-windows-utilities",
    ],
)
def test_scan_career_profile_project_extracts_verified_data(project_id: str) -> None:
    ctx = scan_career_profile_project(project_id, profile_path=PROFILE_PATH)
    assert ctx.project_id == project_id
    assert ctx.source_type == "career_profile"
    assert len(ctx.bullets) >= 2
    assert ctx.github_url is not None


def test_scan_career_profile_unknown_project_raises() -> None:
    with pytest.raises(ValueError):
        scan_career_profile_project("proj-does-not-exist", profile_path=PROFILE_PATH)


def test_scan_local_repo_non_git_with_readme(tmp_path: Path) -> None:
    repo = tmp_path / "my-tool"
    repo.mkdir()
    (repo / "requirements.txt").write_text("pydantic\nrequests\n", encoding="utf-8")
    (repo / "README.md").write_text(
        "# My Tool\nAutomates local PDF verification cleanly.\nDemo: https://mytool.example.com\n",
        encoding="utf-8",
    )
    ctx = scan_local_repo(repo)
    assert ctx.project_id == "repo-my-tool"
    assert "Python" in ctx.stack
    assert ctx.live_url == "https://mytool.example.com"
    assert ctx.repo_path is None  # local path never exposed


def test_scan_local_repo_without_readme_or_git(tmp_path: Path) -> None:
    repo = tmp_path / "bare-flutter"
    repo.mkdir()
    (repo / "pubspec.yaml").write_text("name: bare_flutter\n", encoding="utf-8")
    ctx = scan_local_repo(repo)
    assert "Flutter" in ctx.stack
    assert len(ctx.bullets) >= 1


def test_scan_local_repo_with_git_commits_and_ssh_remote(tmp_path: Path) -> None:
    repo = tmp_path / "git-proj"
    repo.mkdir()
    (repo / "main.py").write_text("print('hi')\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "init"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@example.com"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-m", "feat: initial cli"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "remote", "add", "origin", "git@github.com:anishpandey595/demo.git"], check=True, capture_output=True)

    ctx = scan_local_repo(repo)
    assert ctx.github_url == "https://github.com/anishpandey595/demo"
    assert "feat: initial cli" in ctx.recent_commits


def test_scan_local_repo_missing_dir_raises(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        scan_local_repo(tmp_path / "nope")


@pytest.mark.parametrize(
    "secret_payload",
    [
        "Key is " + "AIza" + "SyDummyKey1234567890abcdefghij",
        "Groq token " + "gsk_" + "DummyGroqToken1234567890abcdef",
        "OpenAI key " + "sk-" + "proj1234567890abcdefghijklmnop",
        "GitHub PAT " + "ghp_" + "1234567890abcdefghijklmnopqrstuv",
        "NVIDIA " + "nvapi-" + "1234567890abcdefghijklmnop",
        "Header Authorization: " + "Bearer " + "abcdefghijklmnopqrstuvwxyz1234",
        "-----BEGIN RSA " + "PRIVATE KEY-----\nMIIE...",
        r"Saved file at C:\Users\anish\Desktop\secret.txt",
        "Path C:/Users/anish/Documents/resume.pdf",
        "Call me at +91-9876543210 anytime.",
        "Phone: 9876543210",
    ],
)
def test_secret_leak_blocker_rejects_sensitive_content(secret_payload: str) -> None:
    with pytest.raises(SecretLeakError):
        validate_public_draft(secret_payload, "")
    with pytest.raises(SecretLeakError):
        validate_public_draft("Clean post body", secret_payload)


@pytest.mark.parametrize(
    "safe_text",
    [
        "Built ExpenseFlow V2.2 with Flutter and Firebase.",
        "CGPA 7.04 at University of Delhi, graduating 2027.",
        "Zero-secret backup strips API keys before Google Drive sync.",
        "Live demo: https://askjimmy.me",
    ],
)
def test_secret_leak_blocker_allows_clean_builder_text(safe_text: str) -> None:
    validate_public_draft(safe_text, "https://github.com/anishpandey595")


@pytest.mark.parametrize(
    "slop_text",
    [
        "I am thrilled to announce my new project!",
        "I'm thrilled to announce ExpenseFlow!",
        "Delighted to share our latest release.",
        "Excited to share what I built this weekend.",
        "I am humbled to present AskJimmy.",
        "Honored to announce a new tool.",
    ],
)
def test_has_slop_opener_detects_cliches(slop_text: str) -> None:
    assert has_slop_opener(slop_text) is True


def test_create_post_draft_moves_urls_to_first_comment() -> None:
    ctx = scan_career_profile_project("proj-askjimmy", profile_path=PROFILE_PATH)
    draft = create_post_draft(ctx)
    assert "http://" not in draft.post_text
    assert "https://" not in draft.post_text
    assert "askjimmy.me" in draft.first_comment_text
    assert len(draft.post_text) <= 3000
    assert len(draft.first_comment_text) <= 1250
    assert len(draft.hashtags) <= 5
    assert count_emojis(draft.post_text) <= 6
    assert not has_slop_opener(draft.post_text)


def test_create_post_draft_llm_slop_or_secret_falls_back_to_deterministic(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "dummy-key")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)

    # Mock LLM returning a secret leak + slop
    resp = MagicMock()
    resp.raise_for_status.return_value = None
    resp.json.return_value = {
        "candidates": [
            {
                "content": {
                    "parts": [
                        {
                            "text": r"I am thrilled to announce C:\Users\anish\secret " + "AIza" + "SyDummyKey1234567890abcdefghij"
                        }
                    ]
                }
            }
        ]
    }
    monkeypatch.setattr("modules.linkedin_publisher.drafter.requests.post", lambda *a, **kw: resp)

    ctx = scan_career_profile_project("proj-expenseflow", profile_path=PROFILE_PATH)
    draft = create_post_draft(ctx, use_llm=True)
    assert draft.llm_used is False
    assert "AIza" not in draft.post_text
    assert "C:\\Users" not in draft.post_text


def test_create_post_draft_llm_429_falls_back_to_offline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "dummy-key")
    monkeypatch.setenv("GROQ_API_KEY", "dummy-groq")

    def boom(*a, **kw):
        raise requests.HTTPError("429 Too Many Requests")

    monkeypatch.setattr("modules.linkedin_publisher.drafter.requests.post", boom)
    ctx = scan_career_profile_project("proj-abstention-rag", profile_path=PROFILE_PATH)
    draft = create_post_draft(ctx, use_llm=True)
    assert draft.llm_used is False
    assert draft.fallback_reason is not None


def test_post_draft_model_enforces_3000_char_and_5_hashtag_limits() -> None:
    with pytest.raises(ValueError):
        PostDraft(
            project_id="p1",
            project_name="P1",
            post_text="x" * 3001,
            content_hash="a" * 32,
        )
    with pytest.raises(ValueError):
        PostDraft(
            project_id="p1",
            project_name="P1",
            post_text="hello",
            hashtags=["#1", "#2", "#3", "#4", "#5", "#6"],
            content_hash="a" * 32,
        )


@pytest.mark.parametrize(
    "raw_remote,expected",
    [
        ("git@github.com:anishpandey595/askjimmy.git", "https://github.com/anishpandey595/askjimmy"),
        ("https://github.com/anishpandey595/expenseflow.git", "https://github.com/anishpandey595/expenseflow"),
        ("https://github.com/anishpandey595/unmute", "https://github.com/anishpandey595/unmute"),
        ("", None),
    ],
)
def test_normalize_github_remote_variants(raw_remote: str, expected: str | None) -> None:
    from modules.linkedin_publisher.repo_scanner import _normalize_github_remote

    assert _normalize_github_remote(raw_remote) == expected


@pytest.mark.parametrize(
    "text,expected_count",
    [
        ("Plain builder post with zero emojis", 0),
        ("Shipped 🚀", 1),
        ("🚀🔥⚡✅🛠️📦", 6),
        ("🚀🔥⚡✅🛠️📦🎯", 7),
    ],
)
def test_count_emojis_accuracy(text: str, expected_count: int) -> None:
    assert count_emojis(text) == expected_count


def test_create_post_draft_rejects_more_than_6_emojis() -> None:
    from modules.linkedin_publisher.drafter import AntiSlopError

    ctx = ProjectContext(
        project_id="p-emoji",
        name="EmojiProj",
        source_type="career_profile",
        bullets=["🚀🔥⚡✅🛠️📦🎯 too many emojis"],
    )
    with pytest.raises(AntiSlopError):
        create_post_draft(ctx)


@pytest.mark.parametrize(
    "stack_list,expected_tag",
    [
        (["Flutter", "Dart"], "#Flutter"),
        (["RAG", "LLM", "Python"], "#LLM"),
        (["Python", "pytest"], "#SoftwareEngineering"),
    ],
)
def test_create_post_draft_selects_stack_hashtags(
    stack_list: list[str], expected_tag: str
) -> None:
    ctx = ProjectContext(
        project_id="p-tags",
        name="TagProj",
        source_type="career_profile",
        stack=stack_list,
        bullets=["Built deterministic pipeline."],
    )
    draft = create_post_draft(ctx)
    assert expected_tag in draft.hashtags
    assert len(draft.hashtags) <= 5
