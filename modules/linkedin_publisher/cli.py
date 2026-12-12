"""CLI entrypoint for Stage 3 Official LinkedIn Publisher."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

from dotenv import dotenv_values

from modules.linkedin_publisher.auth import (
    LinkedInAuthError,
    check_token_status,
    run_local_oauth_flow,
)
from modules.linkedin_publisher.client import LinkedInAPIError, LinkedInClient
from modules.linkedin_publisher.drafter import (
    AntiSlopError,
    SecretLeakError,
    create_post_draft,
    validate_public_draft,
)
from modules.linkedin_publisher.models import PostDraft, PublishResult, PublishStatus
from modules.linkedin_publisher.repo_scanner import (
    scan_career_profile_project,
    scan_local_repo,
)
from modules.linkedin_publisher.store import LinkedInStore

BACKLOG_PROJECT_IDS: tuple[str, ...] = (
    "proj-expenseflow",
    "proj-askjimmy",
    "proj-abstention-rag",
    "proj-windows-utilities",
)


def _slugify(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_") or "draft"


def _write_draft_artifacts(draft: PostDraft, out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    slug = _slugify(draft.project_id)
    json_path = out_dir / f"{slug}_draft.json"
    md_path = out_dir / f"{slug}_draft.md"

    json_path.write_text(draft.model_dump_json(indent=2), encoding="utf-8")
    md_lines = [
        f"# LinkedIn Draft — {draft.project_name}",
        "",
        f"- **Project ID**: `{draft.project_id}`",
        f"- **Content Hash**: `{draft.content_hash[:16]}...`",
        f"- **LLM Used**: `{draft.llm_used}` ({draft.llm_provider or 'deterministic'})",
        f"- **Hashtags**: {' '.join(draft.hashtags)}",
        "",
        "## Post Body",
        "",
        draft.post_text,
        "",
        "## First Comment (Links)",
        "",
        draft.first_comment_text,
        "",
    ]
    md_path.write_text("\n".join(md_lines), encoding="utf-8")
    return json_path, md_path


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m modules.linkedin_publisher.cli",
        description="Career Autopilot Stage 3 Official LinkedIn Publisher",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_auth = sub.add_parser("auth", help="Run local OAuth 2.0 flow to obtain 60-day LinkedIn token.")
    p_auth.add_argument("--env-file", default=".env")
    p_auth.add_argument("--timeout", type=int, default=180)
    p_auth.add_argument("--no-browser", action="store_true")

    p_status = sub.add_parser("token-status", help="Check LinkedIn OAuth token & expiry status.")
    p_status.add_argument("--env-file", default=".env")

    p_draft = sub.add_parser("draft", help="Generate a Builder-Style LinkedIn draft.")
    src_grp = p_draft.add_mutually_exclusive_group(required=True)
    src_grp.add_argument("--project-id", type=str, help="Project ID from data/career_profile.json.")
    src_grp.add_argument("--repo", type=str, help="Local git repository path to scan.")
    p_draft.add_argument("--image", type=str, default=None, help="Optional PNG/JPG/WEBP image path.")
    p_draft.add_argument("--use-llm", action="store_true", help="Optional Gemini/Groq polish.")
    p_draft.add_argument("--profile", default="data/career_profile.json")
    p_draft.add_argument("--out-dir", default="outputs/linkedin_drafts")
    p_draft.add_argument("--db-path", default="data/linkedin_history.sqlite")

    p_backlog = sub.add_parser(
        "backlog",
        help="Generate 4 ready-to-review launch drafts (ExpenseFlow, AskJimmy, RAG, Windows Utilities).",
    )
    p_backlog.add_argument("--profile", default="data/career_profile.json")
    p_backlog.add_argument("--out-dir", default="outputs/linkedin_drafts")
    p_backlog.add_argument("--db-path", default="data/linkedin_history.sqlite")
    p_backlog.add_argument("--use-llm", action="store_true")

    p_pub = sub.add_parser("publish", help="Dry-run (default) or live publish a draft JSON.")
    p_pub.add_argument("--draft", required=True, help="Path to draft JSON file.")
    p_pub.add_argument("--live", action="store_true", help="Actually post to LinkedIn REST API.")
    p_pub.add_argument(
        "--yes-publish",
        action="store_true",
        help="Explicit non-interactive confirmation required alongside --live.",
    )
    p_pub.add_argument(
        "--force",
        action="store_true",
        help="Bypass 14-day duplicate-post guard.",
    )
    p_pub.add_argument("--env-file", default=".env")
    p_pub.add_argument("--db-path", default="data/linkedin_history.sqlite")

    p_hist = sub.add_parser("history", help="Show SQLite LinkedIn publish history.")
    p_hist.add_argument("--limit", type=int, default=20)
    p_hist.add_argument("--db-path", default="data/linkedin_history.sqlite")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "auth":
        try:
            status = run_local_oauth_flow(
                env_path=args.env_file,
                timeout_sec=args.timeout,
                open_browser=not args.no_browser,
            )
            print(json.dumps(status.model_dump(), indent=2))
            return 0
        except LinkedInAuthError as exc:
            print(f"Auth error: {exc}", file=sys.stderr)
            return 2

    if args.command == "token-status":
        status = check_token_status(env_path=args.env_file)
        print(json.dumps(status.model_dump(), indent=2))
        return 0 if status.state in {"valid", "expiring_soon"} else 1

    if args.command == "draft":
        try:
            if args.project_id:
                ctx = scan_career_profile_project(args.project_id, profile_path=args.profile)
            else:
                ctx = scan_local_repo(args.repo)
            draft = create_post_draft(ctx, image_path=args.image, use_llm=args.use_llm)
        except (ValueError, FileNotFoundError, SecretLeakError, AntiSlopError) as exc:
            print(f"Draft error: {exc}", file=sys.stderr)
            return 2

        out_dir = Path(args.out_dir)
        json_path, md_path = _write_draft_artifacts(draft, out_dir)
        store = LinkedInStore(args.db_path)
        store.save_draft(draft)
        print(f"[linkedin] Draft saved -> {json_path} & {md_path}")
        return 0

    if args.command == "backlog":
        out_dir = Path(args.out_dir)
        store = LinkedInStore(args.db_path)
        written_paths: list[str] = []
        for pid in BACKLOG_PROJECT_IDS:
            try:
                ctx = scan_career_profile_project(pid, profile_path=args.profile)
                draft = create_post_draft(ctx, use_llm=args.use_llm)
                json_path, md_path = _write_draft_artifacts(draft, out_dir)
                store.save_draft(draft)
                written_paths.append(str(json_path))
                print(f"[linkedin] Backlog draft: {json_path} ({len(draft.post_text)} chars)")
            except (ValueError, FileNotFoundError, SecretLeakError, AntiSlopError) as exc:
                print(f"Backlog error for {pid}: {exc}", file=sys.stderr)
                return 2
        print(f"[linkedin] Generated {len(written_paths)} backlog drafts in {out_dir}")
        return 0

    if args.command == "publish":
        draft_path = Path(args.draft)
        if not draft_path.is_file():
            print(f"Error: draft file not found: {draft_path}", file=sys.stderr)
            return 2

        try:
            draft = PostDraft.model_validate_json(draft_path.read_text(encoding="utf-8"))
            validate_public_draft(draft.post_text, draft.first_comment_text)
        except (ValueError, SecretLeakError) as exc:
            print(f"Error: draft validation/secret check failed: {exc}", file=sys.stderr)
            return 2

        store = LinkedInStore(args.db_path)
        recent = store.has_recent_publish(
            content_hash=draft.content_hash,
            project_id=draft.project_id,
            window_days=14,
        )
        if recent and not args.force:
            print(
                f"Blocked: project '{draft.project_id}' was already published within 14 days "
                f"(published_at={recent['published_at']}). Pass --force to override.",
                file=sys.stderr,
            )
            return 2

        if not args.live:
            dry_res = PublishResult(
                dry_run=True,
                post_published=False,
                ready_to_paste_comment=draft.first_comment_text or None,
                status=PublishStatus.DRAFT,
                message=f"DRY RUN ONLY — validated {draft.project_name} ({len(draft.post_text)} chars). Pass --live --yes-publish to post.",
            )
            print(json.dumps(dry_res.model_dump(), indent=2))
            return 0

        # Hard Anti-Accidental-Post Gate
        if not args.yes_publish:
            if sys.stdin is not None and sys.stdin.isatty():
                print(f"--- PREVIEW ({draft.project_name}) ---\n{draft.post_text}\n---")
                ans = input("Publish LIVE to LinkedIn? Type 'yes' to confirm: ").strip().lower()
                if ans not in {"y", "yes"}:
                    print("Aborted live publish.", file=sys.stderr)
                    return 2
            else:
                print(
                    "Refusing live publish without --yes-publish confirmation flag.",
                    file=sys.stderr,
                )
                return 2

        env_path = Path(args.env_file)
        file_vals = dotenv_values(str(env_path)) if env_path.is_file() else {}
        token = (file_vals.get("LINKEDIN_ACCESS_TOKEN") or os.getenv("LINKEDIN_ACCESS_TOKEN") or "").strip()
        urn = (file_vals.get("LINKEDIN_PERSON_URN") or os.getenv("LINKEDIN_PERSON_URN") or "").strip()
        api_ver = (file_vals.get("LINKEDIN_API_VERSION") or os.getenv("LINKEDIN_API_VERSION") or "202605").strip()

        if not token or not urn:
            print("Error: LINKEDIN_ACCESS_TOKEN or LINKEDIN_PERSON_URN missing. Run 'auth' first.", file=sys.stderr)
            return 2

        client = LinkedInClient(access_token=token, person_urn=urn, api_version=api_ver)
        try:
            res = client.publish_draft(draft)
            store.record_publish_result(
                draft=draft,
                status=res.status,
                post_urn=res.post_urn or "",
                comment_urn=res.comment_urn or "",
                image_urn=res.image_urn or "",
                error_message=res.comment_warning or "",
            )
            print(json.dumps(res.model_dump(), indent=2))
            return 0
        except (LinkedInAPIError, ValueError) as exc:
            store.record_publish_result(
                draft=draft,
                status=PublishStatus.FAILED,
                error_message=str(exc),
            )
            print(f"Publish error: {exc}", file=sys.stderr)
            return 1

    if args.command == "history":
        store = LinkedInStore(args.db_path)
        rows = store.list_history(limit=args.limit)
        print(json.dumps(rows, indent=2))
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
