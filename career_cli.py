"""Unified 4-stage Career Autopilot cockpit CLI."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from modules.gmail_apps_script.sync_bridge import get_last_gmail_sync, sync_gmail_exports
from modules.job_radar.pipeline import run_radar_pipeline
from modules.job_radar.store import JobStore
from modules.linkedin_publisher.auth import check_token_status
from modules.linkedin_publisher.store import LinkedInStore
from modules.resume_engine.canva_bridge import generate_canva_bundle
from modules.sheets_sync.drive_sync import (
    pull_sheet_decisions_from_drive,
    sync_radar_to_drive,
)


def collect_unified_status(
    *,
    db_path: str | Path = "data/applied_history.sqlite",
    linkedin_db_path: str | Path = "data/linkedin_history.sqlite",
    resumes_dir: str | Path = "outputs/resumes",
    digests_dir: str | Path = "outputs/daily_digests",
    linkedin_drafts_dir: str | Path = "outputs/linkedin_drafts",
    env_file: str | Path = ".env",
) -> dict[str, Any]:
    """Collect unified status across Stages 1-4."""
    univ_pdf = Path(resumes_dir) / "Anish_Universal_Resume.pdf"

    job_stats = JobStore(db_path=db_path).get_stats()
    digest_files = sorted(Path(digests_dir).glob("*_digest.json")) if Path(digests_dir).is_dir() else []
    latest_digest = str(digest_files[-1]) if digest_files else None

    li_status = check_token_status(env_path=env_file)
    li_hist = LinkedInStore(db_path=linkedin_db_path).list_history(limit=500)
    li_published = sum(1 for r in li_hist if r.get("status") == "PUBLISHED")
    li_draft_files = (
        len(list(Path(linkedin_drafts_dir).glob("*_draft.json")))
        if Path(linkedin_drafts_dir).is_dir()
        else 0
    )

    last_gmail_sync = get_last_gmail_sync(db_path=db_path)

    return {
        "stage_1_resume_engine": {
            "universal_pdf_exists": univ_pdf.is_file(),
            "universal_pdf_path": str(univ_pdf),
        },
        "stage_2_job_radar": {
            "sqlite_total_jobs": job_stats["total"],
            "by_status": job_stats["by_status"],
            "latest_digest": latest_digest,
        },
        "stage_3_linkedin_publisher": {
            "token_state": li_status.state,
            "days_remaining": li_status.days_remaining,
            "draft_files_count": li_draft_files,
            "sqlite_published_count": li_published,
        },
        "stage_4_gmail_sync": {
            "last_sync_at": last_gmail_sync,
        },
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python career_cli.py",
        description="Career Autopilot Unified V1 Cockpit (Stages 1-4)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_status = sub.add_parser("status", help="Print unified status across Stages 1-4.")
    p_status.add_argument("--db-path", default="data/applied_history.sqlite")
    p_status.add_argument("--linkedin-db", default="data/linkedin_history.sqlite")
    p_status.add_argument("--resumes-dir", default="outputs/resumes")
    p_status.add_argument("--digests-dir", default="outputs/daily_digests")
    p_status.add_argument("--linkedin-drafts-dir", default="outputs/linkedin_drafts")
    p_status.add_argument("--env-file", default=".env")

    p_morning = sub.add_parser("morning", help="Run full morning autopilot routine.")
    p_morning.add_argument("--top", type=int, default=10)
    p_morning.add_argument("--max-tailor", type=int, default=3)
    p_morning.add_argument("--sources", default="feeds,ats")
    p_morning.add_argument("--alerts-file", default=None)
    p_morning.add_argument("--statuses-file", default=None)
    p_morning.add_argument("--offline-sample", action="store_true")
    p_morning.add_argument("--no-pdf", action="store_true")
    p_morning.add_argument(
        "--tailor-pdfs",
        action="store_true",
        help="Opt into per-job Edge Headless PDF tailoring (default is fast Suggestion Mode).",
    )
    p_morning.add_argument("--no-drive-sync", action="store_true")
    p_morning.add_argument("--db-path", default="data/applied_history.sqlite")
    p_morning.add_argument("--profile", default="data/career_profile.json")
    p_morning.add_argument("--boards", default="data/company_boards.json")
    p_morning.add_argument("--digests-dir", default="outputs/daily_digests")
    p_morning.add_argument("--resumes-dir", default="outputs/resumes")
    p_morning.add_argument("--env-file", default=".env")

    p_sync = sub.add_parser("sync-gmail", help="Ingest Gmail Apps Script CSV/JSON exports.")
    p_sync.add_argument("--statuses", default=None, help="Applications_Tracker CSV/JSON path.")
    p_sync.add_argument("--alerts", default=None, help="Job_Alerts_Inbox CSV/JSON path.")
    p_sync.add_argument("--db-path", default="data/applied_history.sqlite")
    p_sync.add_argument("--profile", default="data/career_profile.json")

    p_canva = sub.add_parser("canva-prep", help="Generate privacy-safe Canva-ready bundle.")
    grp = p_canva.add_mutually_exclusive_group(required=True)
    grp.add_argument("--universal", action="store_true")
    grp.add_argument("--jd", type=str, default=None)
    grp.add_argument("--job-id", type=str, default=None)
    p_canva.add_argument("--profile", default="data/career_profile.json")
    p_canva.add_argument("--db-path", default="data/applied_history.sqlite")
    p_canva.add_argument("--out-root", default="outputs/canva_ready")

    p_radar_sync = sub.add_parser(
        "sync-radar",
        help="Upload PDFs to Google Drive via rclone and export daily_jobs_feed.json.",
    )
    p_radar_sync.add_argument("--db-path", default="data/applied_history.sqlite")
    p_radar_sync.add_argument("--resumes-dir", default="outputs/resumes")
    p_radar_sync.add_argument("--feed-out", default="outputs/sheets_sync/daily_jobs_feed.json")
    p_radar_sync.add_argument("--link-cache", default="outputs/sheets_sync/drive_link_cache.json")
    p_radar_sync.add_argument("--remote-name", default="gdrive")
    p_radar_sync.add_argument("--remote-root", default="Career_Autopilot_Resumes")
    p_radar_sync.add_argument("--date", default=None)
    p_radar_sync.add_argument("--limit", type=int, default=50)
    p_radar_sync.add_argument(
        "--tailor-pdfs",
        action="store_true",
        help="Upload per-job tailored PDFs too (default uploads only the 4 base resumes).",
    )

    p_pull_decisions = sub.add_parser(
        "pull-decisions",
        help="Pull sheet_decisions.json from Google Drive via rclone and update SQLite.",
    )
    p_pull_decisions.add_argument("--db-path", default="data/applied_history.sqlite")
    p_pull_decisions.add_argument(
        "--decisions-out", default="outputs/sheets_sync/sheet_decisions.json"
    )
    p_pull_decisions.add_argument("--remote-name", default="gdrive")
    p_pull_decisions.add_argument("--remote-root", default="Career_Autopilot_Resumes")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "status":
        summary = collect_unified_status(
            db_path=args.db_path,
            linkedin_db_path=args.linkedin_db,
            resumes_dir=args.resumes_dir,
            digests_dir=args.digests_dir,
            linkedin_drafts_dir=args.linkedin_drafts_dir,
            env_file=args.env_file,
        )
        print(json.dumps(summary, indent=2))
        return 0

    if args.command == "sync-gmail":
        if not args.statuses and not args.alerts:
            print("Error: provide at least one of --statuses or --alerts.", file=sys.stderr)
            return 2
        try:
            res = sync_gmail_exports(
                statuses_path=args.statuses,
                alerts_path=args.alerts,
                db_path=args.db_path,
                profile_path=args.profile,
            )
            print(json.dumps(res.model_dump(), indent=2))
            return 0
        except (FileNotFoundError, ValueError) as exc:
            print(f"Sync error: {exc}", file=sys.stderr)
            return 2

    if args.command == "canva-prep":
        try:
            bundle = generate_canva_bundle(
                universal=args.universal,
                jd_path=args.jd,
                job_id=args.job_id,
                profile_path=args.profile,
                db_path=args.db_path,
                out_root=args.out_root,
            )
            print(
                json.dumps(
                    {
                        "slug": bundle.slug,
                        "bundle_dir": str(bundle.bundle_dir),
                        "pdf_path": str(bundle.pdf_path),
                        "html_path": str(bundle.html_path),
                        "payload_json_path": str(bundle.payload_json_path),
                        "gemini_prompt_path": str(bundle.gemini_prompt_path),
                        "page_count": bundle.page_count,
                        "target_lane": bundle.target_lane,
                    },
                    indent=2,
                )
            )
            return 0
        except (FileNotFoundError, ValueError, RuntimeError) as exc:
            print(f"Canva prep error: {exc}", file=sys.stderr)
            return 2

    if args.command == "sync-radar":
        try:
            sync_res = sync_radar_to_drive(
                db_path=args.db_path,
                resumes_dir=args.resumes_dir,
                feed_out_path=args.feed_out,
                link_cache_path=args.link_cache,
                remote_name=args.remote_name,
                remote_root=args.remote_root,
                date_str=args.date,
                limit=args.limit,
                suggestion_mode=not args.tailor_pdfs,
            )
            print(json.dumps(sync_res, indent=2))
            return 0
        except (FileNotFoundError, RuntimeError) as exc:
            print(f"Radar Drive sync error: {exc}", file=sys.stderr)
            return 2

    if args.command == "pull-decisions":
        try:
            pull_res = pull_sheet_decisions_from_drive(
                db_path=args.db_path,
                decisions_out_path=args.decisions_out,
                remote_name=args.remote_name,
                remote_root=args.remote_root,
            )
            print(json.dumps(pull_res, indent=2))
            return 0
        except (FileNotFoundError, RuntimeError, ValueError, json.JSONDecodeError) as exc:
            print(f"Pull decisions error: {exc}", file=sys.stderr)
            return 2

    if args.command == "morning":
        if args.top < 1 or args.max_tailor < 0:
            print("Error: --top must be >= 1 and --max-tailor >= 0.", file=sys.stderr)
            return 2

        gmail_summary = None
        if args.statuses_file or args.alerts_file:
            try:
                gmail_summary = sync_gmail_exports(
                    statuses_path=args.statuses_file,
                    alerts_path=args.alerts_file,
                    db_path=args.db_path,
                    profile_path=args.profile,
                ).model_dump()
            except (FileNotFoundError, ValueError) as exc:
                print(f"Morning Gmail sync error: {exc}", file=sys.stderr)
                return 2

        decisions_sync_summary = None
        if not args.offline_sample and not args.no_drive_sync:
            try:
                decisions_sync_summary = pull_sheet_decisions_from_drive(
                    db_path=args.db_path,
                )
            except (RuntimeError, ValueError, json.JSONDecodeError) as exc:
                print(f"Warning: Sheet decisions pull failed: {exc}", file=sys.stderr)
                decisions_sync_summary = {"found": False, "error": str(exc)}

        # Suggestion-Based Resume Mode is default (zero Edge Headless PDF rendering)
        effective_no_pdf = args.no_pdf or (not args.tailor_pdfs)
        raw_sources = {s.strip().lower() for s in args.sources.split(",") if s.strip()}
        digest, written = run_radar_pipeline(
            top_n=args.top,
            max_tailor=args.max_tailor if args.tailor_pdfs else 0,
            sources=raw_sources,
            offline_sample=args.offline_sample,
            no_pdf=effective_no_pdf,
            profile_path=args.profile,
            boards_path=args.boards,
            db_path=args.db_path,
            digests_dir=args.digests_dir,
            resumes_dir=args.resumes_dir,
        )
        li_status = check_token_status(env_path=args.env_file)

        drive_sync_summary = None
        if not args.offline_sample and not args.no_drive_sync:
            drive_sync_summary = sync_radar_to_drive(
                db_path=args.db_path,
                resumes_dir=args.resumes_dir,
                date_str=digest.date_str,
                suggestion_mode=not args.tailor_pdfs,
            )

        action_summary = {
            "gmail_sync": gmail_summary,
            "sheet_decisions_sync": decisions_sync_summary,
            "radar": {
                "fetched": digest.total_fetched,
                "after_dedup": digest.total_after_dedup,
                "after_filter": digest.total_after_filter,
                "top_selected": len(digest.jobs),
                "tailored_pdfs": digest.tailored_count,
                "digest_md": str(written["md"]),
            },
            "drive_sync": drive_sync_summary,
            "linkedin_token": {
                "state": li_status.state,
                "days_remaining": li_status.days_remaining,
            },
        }
        print(json.dumps(action_summary, indent=2))
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
