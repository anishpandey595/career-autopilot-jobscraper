"""ATS-safe HTML/CSS renderer, headless Microsoft Edge PDF export, and pypdf verifier."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape
from pypdf import PdfReader

from modules.resume_engine.schema import TailoredResume

_TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"

_COMPACT_PRESETS: dict[int, dict[str, str]] = {
    0: {
        "page_margin": "0.38in 0.45in",
        "base_font_size": "9.6pt",
        "line_height": "1.30",
        "header_pad_bottom": "6px",
        "section_gap": "8px",
        "h1_size": "16.5pt",
        "contact_size": "8.6pt",
        "h2_size": "10pt",
        "h2_margin_bottom": "4px",
        "item_gap": "6px",
        "meta_size": "8.5pt",
        "bullet_gap": "2px",
        "skill_gap": "2px",
    },
    1: {
        "page_margin": "0.30in 0.40in",
        "base_font_size": "9.1pt",
        "line_height": "1.24",
        "header_pad_bottom": "4px",
        "section_gap": "6px",
        "h1_size": "15.5pt",
        "contact_size": "8.3pt",
        "h2_size": "9.5pt",
        "h2_margin_bottom": "3px",
        "item_gap": "4px",
        "meta_size": "8.2pt",
        "bullet_gap": "1.5px",
        "skill_gap": "1.5px",
    },
    2: {
        "page_margin": "0.24in 0.36in",
        "base_font_size": "8.6pt",
        "line_height": "1.18",
        "header_pad_bottom": "3px",
        "section_gap": "5px",
        "h1_size": "14.5pt",
        "contact_size": "8.0pt",
        "h2_size": "9.0pt",
        "h2_margin_bottom": "2px",
        "item_gap": "3px",
        "meta_size": "8.0pt",
        "bullet_gap": "1px",
        "skill_gap": "1px",
    },
    3: {
        "page_margin": "0.20in 0.32in",
        "base_font_size": "8.2pt",
        "line_height": "1.14",
        "header_pad_bottom": "2px",
        "section_gap": "4px",
        "h1_size": "14.0pt",
        "contact_size": "7.8pt",
        "h2_size": "8.8pt",
        "h2_margin_bottom": "2px",
        "item_gap": "2px",
        "meta_size": "7.8pt",
        "bullet_gap": "1px",
        "skill_gap": "1px",
    },
}


@dataclass(frozen=True)
class RenderResult:
    """Verified PDF + HTML render artifact summary."""

    html_path: Path
    pdf_path: Path
    page_count: int
    compact_level: int
    trimmed_bullets: int
    extracted_text: str


def find_msedge_executable() -> str:
    """Locate local Microsoft Edge executable."""
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    for path in candidates:
        if os.path.isfile(path):
            return path
    found = shutil.which("msedge") or shutil.which("msedge.exe")
    if found:
        return found
    raise FileNotFoundError("Microsoft Edge (msedge.exe) not found on this machine.")


def render_html(resume: TailoredResume, compact_level: int = 0) -> str:
    """Render TailoredResume to ATS-safe HTML with Jinja2 autoescaping."""
    env = Environment(
        loader=FileSystemLoader(str(_TEMPLATES_DIR)),
        autoescape=select_autoescape(["html", "xml"]),
    )
    template = env.get_template("ats_classic.html")
    preset = _COMPACT_PRESETS.get(compact_level, _COMPACT_PRESETS[3])
    return template.render(resume=resume, **preset)


def _trim_lowest_priority_bullet(resume: TailoredResume) -> bool:
    """Trim one bullet from the lowest-priority project/experience that has >1 bullet."""
    for proj in reversed(resume.projects):
        if len(proj.bullets) > 1:
            proj.bullets.pop()
            return True
    for exp in reversed(resume.experience):
        if len(exp.bullets) > 1:
            exp.bullets.pop()
            return True
    for proj in reversed(resume.projects):
        if proj.bullets:
            proj.bullets.pop()
            return True
    return False


def _run_edge_print_to_pdf(
    html_path: Path,
    pdf_path: Path,
    edge_exe: str,
    timeout_sec: int = 35,
) -> None:
    """Run a single sequential short-lived headless Edge process to print HTML -> PDF."""
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    if pdf_path.exists():
        pdf_path.unlink()

    with tempfile.TemporaryDirectory(prefix="edge_pdf_") as user_data_dir:
        cmd = [
            edge_exe,
            "--headless=new",
            "--disable-gpu",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-extensions",
            "--no-pdf-header-footer",
            f"--user-data-dir={user_data_dir}",
            f"--print-to-pdf={str(pdf_path.resolve())}",
            html_path.resolve().as_uri(),
        ]
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            _, stderr = proc.communicate(timeout=timeout_sec)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            raise TimeoutError(f"Headless Edge PDF render timed out after {timeout_sec}s.")

        if proc.returncode != 0 or not pdf_path.exists() or pdf_path.stat().st_size == 0:
            raise RuntimeError(
                f"Headless Edge PDF render failed (rc={proc.returncode}): {stderr.strip()}"
            )


def verify_pdf_one_page(pdf_path: Path) -> tuple[int, str]:
    """Verify PDF page count and return (page_count, extracted_text_page1)."""
    reader = PdfReader(str(pdf_path))
    page_count = len(reader.pages)
    extracted = "\n".join(page.extract_text() or "" for page in reader.pages)
    return page_count, extracted


def render_verified_pdf(
    resume: TailoredResume,
    html_out_path: str | Path,
    pdf_out_path: str | Path,
    edge_exe: str | None = None,
    max_trim_attempts: int = 24,
) -> RenderResult:
    """Render HTML + PDF and enforce page_count == 1 via compact CSS & bullet trimming."""
    html_path = Path(html_out_path)
    pdf_path = Path(pdf_out_path)
    html_path.parent.mkdir(parents=True, exist_ok=True)
    pdf_path.parent.mkdir(parents=True, exist_ok=True)

    resolved_edge = edge_exe or find_msedge_executable()
    working = TailoredResume.model_validate(resume.model_dump())

    compact_level = 0
    trimmed_bullets = 0

    for level in range(0, 4):
        compact_level = level
        working.compact_level = level
        html_content = render_html(working, compact_level=level)
        html_path.write_text(html_content, encoding="utf-8")
        _run_edge_print_to_pdf(html_path, pdf_path, resolved_edge)
        page_count, extracted = verify_pdf_one_page(pdf_path)
        if page_count == 1:
            return RenderResult(
                html_path=html_path,
                pdf_path=pdf_path,
                page_count=page_count,
                compact_level=compact_level,
                trimmed_bullets=trimmed_bullets,
                extracted_text=extracted,
            )

    # Still > 1 page at compact_level=3: trim lowest-priority overflow bullets
    for _ in range(max_trim_attempts):
        if not _trim_lowest_priority_bullet(working):
            break
        trimmed_bullets += 1
        html_content = render_html(working, compact_level=3)
        html_path.write_text(html_content, encoding="utf-8")
        _run_edge_print_to_pdf(html_path, pdf_path, resolved_edge)
        page_count, extracted = verify_pdf_one_page(pdf_path)
        if page_count == 1:
            return RenderResult(
                html_path=html_path,
                pdf_path=pdf_path,
                page_count=page_count,
                compact_level=3,
                trimmed_bullets=trimmed_bullets,
                extracted_text=extracted,
            )

    raise RuntimeError(
        f"Failed to compact resume to 1 page (final page_count={page_count}, "
        f"trimmed_bullets={trimmed_bullets})."
    )
