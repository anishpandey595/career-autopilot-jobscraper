"""Render docs/HOW_WE_BUILT_IT_AND_PROMPTS.md into a clean printable PDF via Edge Headless."""

from __future__ import annotations

import html
import re
import sys
import tempfile
from pathlib import Path

from pypdf import PdfReader

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from modules.resume_engine.renderer import _run_edge_print_to_pdf, find_msedge_executable


def _format_inline(text: str) -> str:
    escaped = html.escape(text)
    escaped = re.sub(
        r"!\[([^\]]*)\]\(([^)]+)\)",
        lambda m: f'<div class="img-wrap"><img src="{m.group(2)}" alt="{m.group(1)}" /></div>',
        escaped,
    )
    escaped = re.sub(
        r"\[([^\]]+)\]\(([^)]+)\)",
        r'<a href="\2">\1</a>',
        escaped,
    )
    escaped = re.sub(r"`([^`]+)`", r"<code>\1</code>", escaped)
    escaped = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", escaped)
    escaped = re.sub(r"\*([^*]+)\*", r"<em>\1</em>", escaped)
    return escaped


def markdown_to_html(md_text: str, docs_dir: Path) -> str:
    lines = md_text.splitlines()
    out: list[str] = []
    in_code = False
    code_lines: list[str] = []
    in_ul = False
    in_ol = False
    in_table = False
    table_rows: list[list[str]] = []

    def close_lists() -> None:
        nonlocal in_ul, in_ol
        if in_ul:
            out.append("</ul>")
            in_ul = False
        if in_ol:
            out.append("</ol>")
            in_ol = False

    def flush_table() -> None:
        nonlocal in_table, table_rows
        if not in_table:
            return
        out.append("<table>")
        for idx, row in enumerate(table_rows):
            if idx == 1 and all(re.fullmatch(r"[:\-\s]+", c) for c in row):
                continue
            tag = "th" if idx == 0 else "td"
            if idx == 0:
                out.append("<thead><tr>")
            elif idx == 2 or (idx == 1 and not all(re.fullmatch(r"[:\-\s]+", c) for c in table_rows[1])):
                if idx == 1:
                    out.append("<tbody>")
                elif idx == 2:
                    out.append("<tbody>")
                out.append("<tr>")
            else:
                out.append("<tr>")
            for cell in row:
                out.append(f"<{tag}>{_format_inline(cell.strip())}</{tag}>")
            out.append("</tr>")
            if idx == 0:
                out.append("</thead>")
        out.append("</tbody></table>")
        in_table = False
        table_rows = []

    for raw_line in lines:
        line = raw_line.rstrip()

        if line.strip().startswith("```"):
            close_lists()
            flush_table()
            if not in_code:
                in_code = True
                code_lines = []
            else:
                in_code = False
                out.append("<pre><code>" + html.escape("\n".join(code_lines)) + "</code></pre>")
            continue

        if in_code:
            code_lines.append(raw_line)
            continue

        if line.strip().startswith("|") and line.strip().endswith("|"):
            close_lists()
            in_table = True
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            table_rows.append(cells)
            continue
        else:
            flush_table()

        if not line.strip():
            close_lists()
            continue

        if line.strip() == "---":
            close_lists()
            out.append("<hr />")
            continue

        img_match = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)$", line.strip())
        if img_match:
            close_lists()
            alt, rel_src = img_match.group(1), img_match.group(2)
            src_path = (docs_dir / rel_src).resolve()
            src_uri = src_path.as_uri() if src_path.is_file() else html.escape(rel_src)
            out.append(
                f'<div class="diagram-box"><img src="{src_uri}" alt="{html.escape(alt)}" />'
                f'<div class="caption">{html.escape(alt)}</div></div>'
            )
            continue

        if line.startswith("# "):
            close_lists()
            out.append(f"<h1>{_format_inline(line[2:].strip())}</h1>")
            continue
        if line.startswith("## "):
            close_lists()
            out.append(f"<h2>{_format_inline(line[3:].strip())}</h2>")
            continue
        if line.startswith("### "):
            close_lists()
            out.append(f"<h3>{_format_inline(line[4:].strip())}</h3>")
            continue

        if line.startswith("> "):
            close_lists()
            out.append(f"<blockquote>{_format_inline(line[2:].strip())}</blockquote>")
            continue

        ul_m = re.match(r"^\s*[-*]\s+(.*)$", line)
        if ul_m:
            if in_ol:
                out.append("</ol>")
                in_ol = False
            if not in_ul:
                out.append("<ul>")
                in_ul = True
            out.append(f"<li>{_format_inline(ul_m.group(1))}</li>")
            continue

        ol_m = re.match(r"^\s*\d+\.\s+(.*)$", line)
        if ol_m:
            if in_ul:
                out.append("</ul>")
                in_ul = False
            if not in_ol:
                out.append("<ol>")
                in_ol = True
            out.append(f"<li>{_format_inline(ol_m.group(1))}</li>")
            continue

        close_lists()
        out.append(f"<p>{_format_inline(line)}</p>")

    close_lists()
    flush_table()
    if in_code:
        out.append("<pre><code>" + html.escape("\n".join(code_lines)) + "</code></pre>")

    body_html = "\n".join(out)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>Career Autopilot — Complete Engineering Guide &amp; Prompt Vault</title>
<style>
  @page {{
    size: A4;
    margin: 15mm 14mm;
  }}
  body {{
    font-family: "Segoe UI", Arial, Helvetica, sans-serif;
    font-size: 9.8pt;
    line-height: 1.48;
    color: #0F172A;
    margin: 0;
    padding: 0;
  }}
  h1 {{
    font-size: 18pt;
    color: #0F172A;
    border-bottom: 2px solid #1D4ED8;
    padding-bottom: 6px;
    margin-top: 0;
  }}
  h2 {{
    font-size: 13pt;
    color: #1E3A8A;
    border-bottom: 1px solid #CBD5E1;
    padding-bottom: 3px;
    margin-top: 18px;
    page-break-after: avoid;
  }}
  h3 {{
    font-size: 10.8pt;
    color: #0F172A;
    margin-top: 12px;
    margin-bottom: 4px;
    page-break-after: avoid;
  }}
  p, li {{
    margin: 4px 0;
  }}
  ul, ol {{
    padding-left: 20px;
    margin: 5px 0 8px 0;
  }}
  blockquote {{
    margin: 8px 0;
    padding: 8px 12px;
    background: #EFF6FF;
    border-left: 4px solid #1D4ED8;
    color: #1E293B;
  }}
  code {{
    font-family: Consolas, "Courier New", monospace;
    font-size: 8.6pt;
    background: #F1F5F9;
    padding: 1px 4px;
    border-radius: 3px;
  }}
  pre {{
    background: #0F172A;
    color: #F8FAFC;
    padding: 10px 12px;
    border-radius: 5px;
    white-space: pre-wrap;
    word-break: break-word;
    font-size: 8.2pt;
    line-height: 1.38;
    page-break-inside: avoid;
  }}
  pre code {{
    background: transparent;
    color: inherit;
    padding: 0;
  }}
  table {{
    width: 100%;
    border-collapse: collapse;
    margin: 10px 0;
    font-size: 8.5pt;
    page-break-inside: auto;
  }}
  th, td {{
    border: 1px solid #CBD5E1;
    padding: 6px 8px;
    text-align: left;
    vertical-align: top;
  }}
  th {{
    background: #1E3A8A;
    color: #FFFFFF;
  }}
  tr:nth-child(even) td {{
    background: #F8FAFC;
  }}
  hr {{
    border: none;
    border-top: 1px solid #CBD5E1;
    margin: 14px 0;
  }}
  .diagram-box {{
    margin: 10px 0 14px 0;
    text-align: center;
    page-break-inside: avoid;
  }}
  .diagram-box img {{
    max-width: 100%;
    height: auto;
    border: 1px solid #CBD5E1;
    border-radius: 6px;
  }}
  .caption {{
    font-size: 8.4pt;
    color: #475569;
    margin-top: 4px;
  }}
</style>
</head>
<body>
{body_html}
</body>
</html>
"""


def render_guide_pdf() -> tuple[Path, int, int]:
    docs_dir = REPO_ROOT / "docs"
    md_path = docs_dir / "HOW_WE_BUILT_IT_AND_PROMPTS.md"
    pdf_path = docs_dir / "Career_Autopilot_Complete_Guide.pdf"

    md_text = md_path.read_text(encoding="utf-8")
    html_text = markdown_to_html(md_text, docs_dir)

    edge_exe = find_msedge_executable()
    with tempfile.TemporaryDirectory(prefix="guide_html_") as tmpdir:
        html_path = Path(tmpdir) / "guide.html"
        html_path.write_text(html_text, encoding="utf-8")
        _run_edge_print_to_pdf(html_path, pdf_path, edge_exe, timeout_sec=60)

    reader = PdfReader(str(pdf_path))
    pages = len(reader.pages)
    extracted = "\n".join(p.extract_text() or "" for p in reader.pages)
    if pages < 2 or "Career Autopilot" not in extracted:
        raise RuntimeError(f"Generated guide PDF failed validation (pages={pages}).")

    return pdf_path, pages, len(extracted)


if __name__ == "__main__":
    out_pdf, page_count, text_len = render_guide_pdf()
    print(f"Rendered PDF: {out_pdf} | pages={page_count} | extracted_chars={text_len}")
