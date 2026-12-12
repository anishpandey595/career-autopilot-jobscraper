"""CLI entrypoint for Stage 2 Job Radar."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from modules.job_radar.models import JobStatus
from modules.job_radar.pipeline import run_radar_pipeline
from modules.job_radar.store import JobStore

_VALID_SOURCE_GROUPS = {"all", "feeds", "ats", "jobspy"}


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m modules.job_radar.cli",
        description="Career Autopilot Stage 2 Job Radar & Daily Digest",
    )
    parser.add_argument("--top", type=int, default=10, help="Top N jobs to select (default 10).")
    parser.add_argument(
        "--max-tailor",
        type=int,
        default=5,
        help="Max tailored PDFs to render sequentially per run (default 5).",
    )
    parser.add_argument(
        "--sources",
        type=str,
        default="feeds,ats",
        help="Comma-separated source groups: all, feeds, ats, jobspy (default feeds,ats).",
    )
    parser.add_argument(
        "--offline-sample",
        action="store_true",
        help="Run pipeline on deterministic offline sample postings (no network).",
    )
    parser.add_argument(
        "--no-pdf",
        action="store_true",
        help="Skip PDF rendering (digest + SQLite only).",
    )
    parser.add_argument("--mark-applied", type=str, default=None, help="Mark job_id as APPLIED.")
    parser.add_argument("--mark-skipped", type=str, default=None, help="Mark job_id as SKIPPED.")
    parser.add_argument("--stats", action="store_true", help="Print SQLite job tracking stats.")
    parser.add_argument("--db-path", type=str, default="data/applied_history.sqlite")
    parser.add_argument("--profile", type=str, default="data/career_profile.json")
    parser.add_argument("--boards", type=str, default="data/company_boards.json")
    parser.add_argument("--out-dir", type=str, default="outputs/daily_digests")
    parser.add_argument("--resumes-dir", type=str, default="outputs/resumes")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.top < 1:
        print("Error: --top must be >= 1.", file=sys.stderr)
        return 2
    if args.max_tailor < 0:
        print("Error: --max-tailor must be >= 0.", file=sys.stderr)
        return 2

    store = JobStore(db_path=args.db_path)

    if args.mark_applied:
        ok = store.mark_status(args.mark_applied, JobStatus.APPLIED)
        if not ok:
            print(f"Error: job_id not found: {args.mark_applied}", file=sys.stderr)
            return 2
        print(f"Marked {args.mark_applied} as APPLIED.")
        return 0

    if args.mark_skipped:
        ok = store.mark_status(args.mark_skipped, JobStatus.SKIPPED)
        if not ok:
            print(f"Error: job_id not found: {args.mark_skipped}", file=sys.stderr)
            return 2
        print(f"Marked {args.mark_skipped} as SKIPPED.")
        return 0

    if args.stats:
        print(json.dumps(store.get_stats(), indent=2))
        return 0

    if not Path(args.profile).is_file():
        print(f"Error: profile file not found: {args.profile}", file=sys.stderr)
        return 2

    raw_sources = {s.strip().lower() for s in args.sources.split(",") if s.strip()}
    if not raw_sources or not raw_sources.issubset(_VALID_SOURCE_GROUPS):
        print(
            f"Error: invalid --sources '{args.sources}'. Choose from {sorted(_VALID_SOURCE_GROUPS)}.",
            file=sys.stderr,
        )
        return 2

    digest, written = run_radar_pipeline(
        top_n=args.top,
        max_tailor=args.max_tailor,
        sources=raw_sources,
        offline_sample=args.offline_sample,
        no_pdf=args.no_pdf,
        profile_path=args.profile,
        boards_path=args.boards,
        db_path=args.db_path,
        digests_dir=args.out_dir,
        resumes_dir=args.resumes_dir,
    )
    print(
        f"[job_radar] fetched={digest.total_fetched} dedup={digest.total_after_dedup} "
        f"filtered={digest.total_after_filter} top={len(digest.jobs)} "
        f"tailored={digest.tailored_count} -> {written['md']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
