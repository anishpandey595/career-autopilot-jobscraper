"""CLI entrypoint for Stage 1 Dual-Mode ATS Resume Engine."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from modules.resume_engine.matcher import match_jd
from modules.resume_engine.renderer import render_verified_pdf
from modules.resume_engine.schema import RoutingDecision, load_career_profile
from modules.resume_engine.tailor import build_tailored_resume, build_universal_resume


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m modules.resume_engine.cli",
        description="Career Autopilot Stage 1 Dual-Mode ATS Resume Engine",
    )
    parser.add_argument(
        "--mode",
        choices=["universal", "tailor"],
        required=True,
        help="Resume generation mode: 'universal' or 'tailor'.",
    )
    parser.add_argument(
        "--jd",
        type=str,
        default=None,
        help="Path to job description text file (required for --mode tailor).",
    )
    parser.add_argument(
        "--profile",
        type=str,
        default="data/career_profile.json",
        help="Path to career_profile.json.",
    )
    parser.add_argument(
        "--out-dir",
        type=str,
        default="outputs/resumes",
        help="Output directory for PDF, HTML, and _report.json.",
    )
    parser.add_argument(
        "--name",
        type=str,
        default=None,
        help="Optional output base filename (without extension).",
    )
    parser.add_argument(
        "--use-llm",
        action="store_true",
        help="Enable optional Gemini Flash / Groq bullet alignment with offline fallback.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Force rendering tailored PDF even if Smart Router advises SKIP_RED_FLAG or USE_UNIVERSAL.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    profile_path = Path(args.profile)
    if not profile_path.is_file():
        print(f"Error: profile file not found: {profile_path}", file=sys.stderr)
        return 2

    if args.mode == "tailor" and not args.jd:
        print("Error: --jd is required when --mode tailor is selected.", file=sys.stderr)
        return 2

    jd_text = ""
    jd_stem = "custom"
    if args.jd:
        jd_path = Path(args.jd)
        if not jd_path.is_file():
            print(f"Error: JD file not found: {jd_path}", file=sys.stderr)
            return 2
        jd_text = jd_path.read_text(encoding="utf-8", errors="replace")
        jd_stem = jd_path.stem

    profile = load_career_profile(profile_path)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.mode == "universal":
        base_name = args.name or "Anish_Universal_Resume"
        resume = build_universal_resume(profile)
        html_path = out_dir / f"{base_name}.html"
        pdf_path = out_dir / f"{base_name}.pdf"
        report_path = out_dir / f"{base_name}_report.json"

        render_res = render_verified_pdf(resume, html_path, pdf_path)
        report = {
            "mode": "universal",
            "decision": "UNIVERSAL",
            "pdf_path": str(render_res.pdf_path),
            "html_path": str(render_res.html_path),
            "page_count": render_res.page_count,
            "compact_level": render_res.compact_level,
            "trimmed_bullets": render_res.trimmed_bullets,
            "llm_used": False,
            "llm_provider": None,
            "fallback_reason": None,
            "selected_project_ids": [p.id for p in resume.projects],
        }
        report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(
            f"[universal] Generated {render_res.pdf_path} "
            f"(pages={render_res.page_count}, compact={render_res.compact_level})"
        )
        return 0

    # Tailor mode
    base_name = args.name or f"Anish_Tailored_{jd_stem}"
    match_result = match_jd(jd_text, profile)
    html_path = out_dir / f"{base_name}.html"
    pdf_path = out_dir / f"{base_name}.pdf"
    report_path = out_dir / f"{base_name}_report.json"

    if match_result.decision == RoutingDecision.SKIP_RED_FLAG and not args.force:
        report = {
            "mode": "tailor",
            "decision": match_result.decision.value,
            "skipped": True,
            "match_result": match_result.model_dump(),
            "pdf_path": None,
            "html_path": None,
            "page_count": 0,
        }
        report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(
            f"[tailor] SKIPPED due to red flag(s): {', '.join(match_result.red_flags)}. "
            f"Report: {report_path}"
        )
        return 0

    if match_result.decision == RoutingDecision.USE_UNIVERSAL and not args.force:
        resume = build_universal_resume(profile)
    else:
        resume = build_tailored_resume(
            profile=profile,
            match_result=match_result,
            jd_text=jd_text,
            use_llm=args.use_llm,
        )

    render_res = render_verified_pdf(resume, html_path, pdf_path)
    report = {
        "mode": "tailor",
        "decision": match_result.decision.value,
        "skipped": False,
        "match_result": match_result.model_dump(),
        "pdf_path": str(render_res.pdf_path),
        "html_path": str(render_res.html_path),
        "page_count": render_res.page_count,
        "compact_level": render_res.compact_level,
        "trimmed_bullets": render_res.trimmed_bullets,
        "llm_used": resume.llm_used,
        "llm_provider": resume.llm_provider,
        "fallback_reason": resume.fallback_reason,
        "selected_project_ids": [p.id for p in resume.projects],
    }
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(
        f"[tailor] decision={match_result.decision.value} score={match_result.score} "
        f"lane={match_result.target_lane} -> {render_res.pdf_path} "
        f"(pages={render_res.page_count}, compact={render_res.compact_level})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
