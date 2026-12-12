"""Daily Top-N Action Digest renderer (.md, XSS-escaped .html, and .json)."""

from __future__ import annotations

import html
from pathlib import Path

from modules.job_radar.models import DailyDigest


def render_digest_markdown(digest: DailyDigest) -> str:
    """Render DailyDigest to clean Markdown."""
    lines: list[str] = [
        f"# Daily Job Radar Digest — {digest.date_str}",
        "",
        f"- **Generated At**: {digest.generated_at}",
        f"- **Fetched**: {digest.total_fetched} | **After Dedup**: {digest.total_after_dedup} | **After Filter**: {digest.total_after_filter} | **Top Selected**: {len(digest.jobs)} | **Tailored PDFs**: {digest.tailored_count}",
    ]
    if digest.source_counts:
        counts_str = ", ".join(f"{k}={v}" for k, v in sorted(digest.source_counts.items()))
        lines.append(f"- **Sources**: {counts_str}")
    if digest.source_errors:
        lines.append(f"- **Source Warnings**: {len(digest.source_errors)} source(s) had isolated fetch errors")
    lines.append("")

    if not digest.jobs:
        lines.append("_No matching jobs passed filters today._")
        return "\n".join(lines) + "\n"

    for rj in digest.jobs:
        j = rj.job
        mr = rj.match_result
        fd = rj.filter_decision
        matched_kw = ", ".join(mr.matched_keywords[:10]) or "None"
        missing_kw = ", ".join(mr.missing_keywords[:8]) or "None"
        lines.extend(
            [
                f"## #{rj.rank} — {j.title} @ {j.company}",
                f"- **Job ID**: `{j.job_id}`",
                f"- **Scores**: Composite `{rj.composite_score}` | Stage 1 Match `{mr.score}/100` | Boosts: Foreign `+{fd.foreign_remote_boost}`, AI `+{fd.ai_boost}`, Freshness `+{fd.freshness_boost}`",
                f"- **Lane**: `{mr.target_lane}` | **Source**: `{j.source}`",
                f"- **Remote Scope**: {fd.remote_scope} | **Salary/Stipend**: {fd.salary_normalized}",
                f"- **Apply URL**: {j.apply_url}",
                f"- **Resume Decision**: `{rj.resume_decision.value}`",
                f"- **Resume PDF**: `{rj.resume_pdf_path or 'N/A'}`",
                f"- **Resume HTML**: `{rj.resume_html_path or 'N/A'}`",
                f"- **Matched Keywords**: {matched_kw}",
                f"- **Missing Keywords**: {missing_kw}",
                "",
            ]
        )
    return "\n".join(lines)


def render_digest_html(digest: DailyDigest) -> str:
    """Render DailyDigest to standalone XSS-escaped HTML."""
    esc = html.escape
    cards: list[str] = []
    for rj in digest.jobs:
        j = rj.job
        mr = rj.match_result
        fd = rj.filter_decision
        matched_kw = esc(", ".join(mr.matched_keywords[:10]) or "None")
        missing_kw = esc(", ".join(mr.missing_keywords[:8]) or "None")
        pdf_disp = esc(rj.resume_pdf_path or "N/A")
        html_disp = esc(rj.resume_html_path or "N/A")
        apply_href = esc(j.apply_url, quote=True)

        cards.append(
            f"""
        <article class="job-card">
          <h2>#{rj.rank} — {esc(j.title)} <span class="company">@ {esc(j.company)}</span></h2>
          <div class="meta">
            <span><strong>Job ID:</strong> <code>{esc(j.job_id)}</code></span> |
            <span><strong>Composite:</strong> {rj.composite_score}</span> |
            <span><strong>Match:</strong> {mr.score}/100</span> |
            <span><strong>Lane:</strong> <code>{esc(mr.target_lane)}</code></span> |
            <span><strong>Source:</strong> {esc(j.source)}</span>
          </div>
          <div class="meta">
            <span><strong>Remote Scope:</strong> {esc(fd.remote_scope)}</span> |
            <span><strong>Salary:</strong> {esc(fd.salary_normalized)}</span> |
            <span><strong>Decision:</strong> <code>{esc(rj.resume_decision.value)}</code></span>
          </div>
          <p><strong>Apply:</strong> <a href="{apply_href}" target="_blank" rel="noopener noreferrer">{esc(j.apply_url)}</a></p>
          <p><strong>Resume PDF:</strong> <code>{pdf_disp}</code> | <strong>HTML:</strong> <code>{html_disp}</code></p>
          <p><strong>Matched Keywords:</strong> {matched_kw}</p>
          <p><strong>Missing Keywords:</strong> {missing_kw}</p>
        </article>"""
        )

    cards_html = "\n".join(cards) if cards else "<p><em>No matching jobs passed filters today.</em></p>"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <title>Daily Job Radar Digest — {esc(digest.date_str)}</title>
  <style>
    body {{ font-family: "Segoe UI", Arial, sans-serif; max-width: 960px; margin: 24px auto; padding: 0 16px; color: #111827; background: #f8fafc; }}
    header {{ border-bottom: 2px solid #0f172a; padding-bottom: 12px; margin-bottom: 20px; }}
    .summary {{ color: #334155; font-size: 14px; }}
    .job-card {{ background: #ffffff; border: 1px solid #cbd5e1; border-radius: 8px; padding: 14px 18px; margin-bottom: 14px; }}
    .job-card h2 {{ font-size: 17px; margin: 0 0 6px 0; color: #0f172a; }}
    .company {{ color: #475569; font-weight: 500; }}
    .meta {{ font-size: 13px; color: #334155; margin-bottom: 4px; }}
    code {{ background: #f1f5f9; padding: 1px 5px; border-radius: 4px; font-size: 12px; }}
    a {{ color: #1d4ed8; word-break: break-all; }}
    p {{ margin: 5px 0; font-size: 13.5px; }}
  </style>
</head>
<body>
  <header>
    <h1>Daily Job Radar Digest — {esc(digest.date_str)}</h1>
    <div class="summary">
      Fetched: {digest.total_fetched} |
      After Dedup: {digest.total_after_dedup} |
      After Filter: {digest.total_after_filter} |
      Top Selected: {len(digest.jobs)} |
      Tailored PDFs: {digest.tailored_count}
    </div>
  </header>
  {cards_html}
</body>
</html>
"""


def write_digest_files(
    digest: DailyDigest,
    out_dir: str | Path = "outputs/daily_digests",
) -> dict[str, Path]:
    """Write YYYY-MM-DD_digest.md, .html, and .json to out_dir."""
    target_dir = Path(out_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{digest.date_str}_digest"

    md_path = target_dir / f"{stem}.md"
    html_path = target_dir / f"{stem}.html"
    json_path = target_dir / f"{stem}.json"

    md_path.write_text(render_digest_markdown(digest), encoding="utf-8")
    html_path.write_text(render_digest_html(digest), encoding="utf-8")
    json_path.write_text(digest.model_dump_json(indent=2), encoding="utf-8")

    return {"md": md_path, "html": html_path, "json": json_path}
