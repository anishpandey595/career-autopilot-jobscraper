"""Generate high-resolution (22x14 in, 180 DPI) Career Autopilot Architecture Mind Map."""

from __future__ import annotations

from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch


def _draw_box(
    ax: plt.Axes,
    cx: float,
    cy: float,
    w: float,
    h: float,
    title: str,
    body_lines: list[str],
    *,
    facecolor: str,
    edgecolor: str,
    header_color: str,
    badge: str | None = None,
    badge_color: str = "#B45309",
    title_size: float = 10.2,
    body_size: float = 8.1,
) -> None:
    x0 = cx - w / 2
    y0 = cy - h / 2

    # Subtle drop shadow
    shadow = FancyBboxPatch(
        (x0 + 0.08, y0 - 0.08),
        w,
        h,
        boxstyle="round,pad=0.06,rounding_size=0.22",
        facecolor="#CBD5E1",
        edgecolor="none",
        alpha=0.45,
        zorder=1,
    )
    ax.add_patch(shadow)

    card = FancyBboxPatch(
        (x0, y0),
        w,
        h,
        boxstyle="round,pad=0.06,rounding_size=0.22",
        facecolor=facecolor,
        edgecolor=edgecolor,
        linewidth=2.0,
        zorder=2,
    )
    ax.add_patch(card)

    # Header bar
    hh = 0.56
    header = FancyBboxPatch(
        (x0 + 0.02, y0 + h - hh),
        w - 0.04,
        hh - 0.02,
        boxstyle="round,pad=0.04,rounding_size=0.16",
        facecolor=header_color,
        edgecolor="none",
        zorder=3,
    )
    ax.add_patch(header)

    ax.text(
        cx,
        y0 + h - hh / 2 - 0.01,
        title,
        ha="center",
        va="center",
        fontsize=title_size,
        fontweight="bold",
        color="#FFFFFF",
        family="DejaVu Sans",
        zorder=4,
    )

    if badge:
        bw = min(w * 0.62, max(1.8, len(badge) * 0.095))
        bh = 0.30
        bpatch = FancyBboxPatch(
            (cx - bw / 2, y0 + h + 0.06),
            bw,
            bh,
            boxstyle="round,pad=0.03,rounding_size=0.12",
            facecolor=badge_color,
            edgecolor="#FFFFFF",
            linewidth=1.2,
            zorder=5,
        )
        ax.add_patch(bpatch)
        ax.text(
            cx,
            y0 + h + 0.06 + bh / 2,
            badge,
            ha="center",
            va="center",
            fontsize=7.4,
            fontweight="bold",
            color="#FFFFFF",
            family="DejaVu Sans",
            zorder=6,
        )

    body_text = "\n".join(body_lines)
    ax.text(
        x0 + 0.18,
        y0 + h - hh - 0.14,
        body_text,
        ha="left",
        va="top",
        fontsize=body_size,
        color="#1E293B",
        family="DejaVu Sans",
        linespacing=1.32,
        zorder=4,
    )


def _draw_connector(
    ax: plt.Axes,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    *,
    color: str,
    rad: float = 0.08,
    lw: float = 2.1,
    style: str = "-",
) -> None:
    arr = FancyArrowPatch(
        (x1, y1),
        (x2, y2),
        connectionstyle=f"arc3,rad={rad}",
        arrowstyle="-|>,head_length=7,head_width=4.5",
        linewidth=lw,
        linestyle=style,
        color=color,
        zorder=1.5,
    )
    ax.add_patch(arr)


def build_mindmap(out_path: Path) -> Path:
    fig = plt.figure(figsize=(22, 14), dpi=180, facecolor="#F8FAFC")
    ax = fig.add_axes([0.01, 0.01, 0.98, 0.98])
    ax.set_xlim(0, 22)
    ax.set_ylim(0, 14)
    ax.axis("off")
    ax.set_facecolor("#F8FAFC")

    # Title banner
    ax.text(
        11.0,
        13.52,
        "Career Autopilot — JobScraper & AI Resume Engine (System Architecture Mind Map)",
        ha="center",
        va="center",
        fontsize=18.5,
        fontweight="bold",
        color="#0F172A",
        family="DejaVu Sans",
    )
    ax.text(
        11.0,
        13.10,
        "90% Autonomous Prep + 10% Human Apply  |  Local-First Python 3.13 + SQLite + rclone + Google Apps Script + LinkedIn REST API + Windows Task Scheduler",
        ha="center",
        va="center",
        fontsize=10.2,
        color="#475569",
        family="DejaVu Sans",
    )

    # Center Orchestrator Node
    cx, cy = 11.0, 7.25
    cw, ch = 4.6, 2.55
    _draw_box(
        ax,
        cx,
        cy,
        cw,
        ch,
        "CORE ORCHESTRATOR\nCareer Autopilot — JobScraper CLI",
        [
            "• Entry: career_cli.py (status | morning | sync-radar",
            "  | pull-decisions | sync-gmail | canva-prep)",
            "• State: data/applied_history.sqlite + fingerprint dedup",
            "• Philosophy: 90% Auto Prep, 10% Human Apply Review",
            "• Zero-Cost / Low-Spec: i3-5005U (8GB RAM), no heavy GPU",
        ],
        facecolor="#EFF6FF",
        edgecolor="#1D4ED8",
        header_color="#1E3A8A",
        badge="LOCAL-FIRST PYTHON 3.13 + SQLITE",
        badge_color="#1D4ED8",
        title_size=10.5,
        body_size=8.3,
    )

    # 8 Clockwise Step Nodes around the center
    # Positions carefully chosen on a 22x14 canvas to avoid all overlap
    steps = [
        # (x, y, w, h, title, lines, face, edge, header, badge, bcolor, rad)
        (
            3.1,
            11.05,
            5.2,
            2.35,
            "STEP 1: Profile Lock & 3-Tier ATS PDFs",
            [
                "• data/career_profile.json -> Frozen LockedFacts",
                "• Smart Router: SKIP_RED_FLAG / USE_UNIVERSAL / SPECIFIC",
                "• Edge Headless + pypdf 1-page clamp + Canva MCP bridge",
                "• FIX: Switched to monochrome A4 layout; 0 msedge leaks",
            ],
            "#F0FDF4",
            "#15803D",
            "#166534",
            "STAGE 1: RESUME ENGINE",
            "#15803D",
            0.08,
        ),
        (
            11.0,
            11.25,
            5.4,
            2.20,
            "STEP 2: Multi-Source JobScraper & Ranking",
            [
                "• Remotive, RemoteOK, Jobicy, WWR RSS, Greenhouse/Lever/Ashby",
                "• Optional python-jobspy adapter (capped <= 10 results)",
                "• Precision Filter: Kills US-only/Mac-only/BPO; boosts AI/Video",
                "• Deduplicates by canonical URL + (company, title) hash",
            ],
            "#F0FDF4",
            "#0D9488",
            "#115E59",
            "STAGE 2: JOB RADAR",
            "#0F766E",
            0.0,
        ),
        (
            18.9,
            11.05,
            5.2,
            2.35,
            "STEP 3: Readable Naming & rclone Drive Sync",
            [
                "• naming.py -> Anish_Resume__<Co>__<Role>__<Date>.pdf",
                "• drive_sync.py: rclone copy + drive.google.com share links",
                "• Exports Career_Autopilot_Resumes/Sync/daily_jobs_feed.json",
                "• FIX: Replaced opaque hash filenames with readable slugs",
            ],
            "#ECFEFF",
            "#0284C7",
            "#0369A1",
            "DRIVE SYNC BRIDGE",
            "#0284C7",
            -0.08,
        ),
        (
            18.9,
            7.25,
            5.2,
            2.50,
            "STEP 4: 2-Way Google Sheets Queue & History",
            [
                "• DailyRadarSync.gs: Action_Queue + All_Jobs_History tabs",
                "• Installable handleRadarEdit(e) moves APPLIED/REJECTED/SKIP",
                "• Exports sheet_decisions.json; pulled BEFORE morning fetch",
                "• FIX: Installable onEdit (DriveApp auth) + no stale re-surface",
            ],
            "#FFFBEB",
            "#D97706",
            "#B45309",
            "CHECKPOINT #2: PASTE DailyRadarSync.gs",
            "#B45309",
            0.0,
        ),
        (
            18.9,
            3.35,
            5.2,
            2.45,
            "STEP 5: 24/7 Cloud Gmail Tracker & Spam Guards",
            [
                "• Code.gs 15-min trigger -> Applications_Tracker + Alerts",
                "• Strict precedence: NEW < APPLIED < ASSESSMENT < INTERVIEW",
                "• FIX: Noise guards stop self-sent, Groww, SBI, Internshala,",
                "  and Uptricks spam; Node.js parity suite (170+ tests)",
            ],
            "#FFF7ED",
            "#EA580C",
            "#C2410C",
            "CHECKPOINT #1: PASTE Code.gs",
            "#C2410C",
            0.08,
        ),
        (
            11.0,
            3.15,
            5.4,
            2.35,
            "STEP 6: LinkedIn Dev App & Company Auto-Publisher",
            [
                "• Official OAuth 2.0 (openid, profile, w_member_social)",
                "• Anti-slop linter + public secret-leak blocker + URL 1st comment",
                "• Supports personal profile & Company Page URN + --live gate",
                "• 60-day token expiry tracker surfaced in career_cli status",
            ],
            "#FAF5FF",
            "#7E22CE",
            "#6B21A8",
            "CHECKPOINT #3: LINKEDIN APP + AUTH",
            "#7E22CE",
            0.0,
        ),
        (
            3.1,
            3.35,
            5.2,
            2.45,
            "STEP 7: 8:00 AM + Laptop Wake .bat Scheduler",
            [
                "• Task 'CareerAutopilotMorning8AM' (StartWhenAvailable=True)",
                "• run_morning_autopilot.bat: ran_YYYY-MM-DD.flag lockfile",
                "• Waits up to 60s for internet via ping; kills headless msedge",
                "• FIX: Plain .bat (no Defender .exe false positive; no timeout bug)",
            ],
            "#FDF2F8",
            "#BE185D",
            "#9D174D",
            "CHECKPOINT #4: install_morning_scheduler.ps1",
            "#BE185D",
            -0.08,
        ),
        (
            3.1,
            7.25,
            5.2,
            2.50,
            "STEP 8: Sanitize, PDF Guide & GitHub Publish",
            [
                "• Hardened .gitignore + .env.example + career_profile.example.json",
                "• CONFIG.USER_EMAIL via Session.getActiveUser().getEmail()",
                "• verify_public_repo.py: 0 secrets, 0 personal PII, 0 .sqlite",
                "• Edge Headless PDF Guide + gh repo create -> GitHub main",
            ],
            "#F1F5F9",
            "#334155",
            "#1E293B",
            "PUBLIC RELEASE AUDIT",
            "#334155",
            0.0,
        ),
    ]

    for (sx, sy, sw, sh, title, lines, face, edge, header, badge, bcolor, rad) in steps:
        _draw_box(
            ax,
            sx,
            sy,
            sw,
            sh,
            title,
            lines,
            facecolor=face,
            edgecolor=edge,
            header_color=header,
            badge=badge,
            badge_color=bcolor,
            title_size=9.9,
            body_size=7.9,
        )

    # Connect center orchestrator to each step edge cleanly
    connectors = [
        (cx - cw / 2 + 0.2, cy + ch / 2 - 0.1, 3.1 + 2.3, 11.05 - 1.15, "#15803D", 0.08),
        (cx, cy + ch / 2, 11.0, 11.25 - 1.10, "#0D9488", 0.0),
        (cx + cw / 2 - 0.2, cy + ch / 2 - 0.1, 18.9 - 2.3, 11.05 - 1.15, "#0284C7", -0.08),
        (cx + cw / 2, cy, 18.9 - 2.6, 7.25, "#D97706", 0.0),
        (cx + cw / 2 - 0.2, cy - ch / 2 + 0.1, 18.9 - 2.3, 3.35 + 1.20, "#EA580C", 0.08),
        (cx, cy - ch / 2, 11.0, 3.15 + 1.18, "#7E22CE", 0.0),
        (cx - cw / 2 + 0.2, cy - ch / 2 + 0.1, 3.1 + 2.3, 3.35 + 1.20, "#BE185D", -0.08),
        (cx - cw / 2, cy, 3.1 + 2.6, 7.25, "#334155", 0.0),
    ]
    for x1, y1, x2, y2, col, rad in connectors:
        _draw_connector(ax, x1, y1, x2, y2, color=col, rad=rad, lw=2.2)

    # Clockwise flow arrows between consecutive steps (dashed subtle guide)
    flow_links = [
        (5.7, 11.25, 8.3, 11.25),   # 1 -> 2
        (13.7, 11.25, 16.3, 11.25), # 2 -> 3
        (18.9, 9.85, 18.9, 8.55),   # 3 -> 4
        (18.9, 5.95, 18.9, 4.65),   # 4 -> 5
        (16.3, 3.15, 13.7, 3.15),   # 5 -> 6
        (8.3, 3.15, 5.7, 3.15),     # 6 -> 7
        (3.1, 4.65, 3.1, 5.95),     # 7 -> 8
    ]
    for x1, y1, x2, y2 in flow_links:
        _draw_connector(ax, x1, y1, x2, y2, color="#64748B", rad=0.0, lw=1.6, style="--")

    # Bottom Legend: 4 One-Time Human Checkpoints + Key Bug Fixes
    legend_box = FancyBboxPatch(
        (0.5, 0.28),
        21.0,
        1.25,
        boxstyle="round,pad=0.06,rounding_size=0.18",
        facecolor="#0F172A",
        edgecolor="#334155",
        linewidth=1.5,
        zorder=2,
    )
    ax.add_patch(legend_box)
    ax.text(
        0.8,
        1.24,
        "4 ONE-TIME HUMAN SETUP CHECKPOINTS  (Everything else runs unattended)",
        ha="left",
        va="center",
        fontsize=9.6,
        fontweight="bold",
        color="#F8FAFC",
        family="DejaVu Sans",
        zorder=3,
    )
    ax.text(
        0.8,
        0.85,
        "[1] Paste modules/gmail_apps_script/Code.gs into Gmail Tracker Sheet -> run setupTriggers()    "
        "[2] Paste modules/sheets_sync/DailyRadarSync.gs into Daily Job Radar Sheet -> run setupRadarTrigger()",
        ha="left",
        va="center",
        fontsize=8.5,
        color="#E2E8F0",
        family="DejaVu Sans",
        zorder=3,
    )
    ax.text(
        0.8,
        0.52,
        "[3] Create LinkedIn Dev App + Company Page -> set .env & run linkedin_publisher.cli auth    "
        "[4] Run scripts/install_morning_scheduler.ps1 once -> daily 08:00 AM + laptop wake catch-up",
        ha="left",
        va="center",
        fontsize=8.5,
        color="#E2E8F0",
        family="DejaVu Sans",
        zorder=3,
    )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=180)
    plt.close(fig)
    return out_path


if __name__ == "__main__":
    repo_root = Path(__file__).resolve().parent.parent
    target = repo_root / "docs" / "architecture_mindmap.png"
    written = build_mindmap(target)
    print(f"Generated mind map: {written} ({written.stat().st_size} bytes)")
