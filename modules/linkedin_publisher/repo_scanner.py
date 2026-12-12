"""Project context scanner for local git repos and career_profile.json."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from modules.linkedin_publisher.models import ProjectContext
from modules.resume_engine.schema import load_career_profile

_URL_RE = re.compile(r"https?://[A-Za-z0-9\-._~:/?#\[\]@!$&'()*+,;=%]+")


def _normalize_github_remote(raw_url: str) -> str | None:
    raw = (raw_url or "").strip()
    if not raw:
        return None
    if raw.startswith("git@github.com:"):
        slug = raw.split("git@github.com:", 1)[1].removesuffix(".git")
        return f"https://github.com/{slug}"
    if "github.com" in raw:
        return raw.removesuffix(".git")
    return raw


def _run_git_cmd(repo_dir: Path, args: list[str], timeout: float = 5.0) -> str:
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo_dir), *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
        )
        if proc.returncode == 0:
            return proc.stdout.strip()
    except (subprocess.SubprocessError, OSError):
        pass
    return ""


def scan_career_profile_project(
    project_id: str,
    profile_path: str | Path = "data/career_profile.json",
) -> ProjectContext:
    """Load a verified project by ID from data/career_profile.json without fabricating metrics."""
    profile = load_career_profile(profile_path)
    proj = profile.project_by_id(project_id)
    if proj is None:
        # Friendly case-insensitive match by id or name slug
        target = project_id.strip().lower()
        for candidate in profile.projects:
            if candidate.id.lower() == target or candidate.name.lower() == target:
                proj = candidate
                break
    if proj is None:
        available = [p.id for p in profile.projects]
        raise ValueError(f"Project '{project_id}' not found in {profile_path}. Available: {available}")

    github_url = proj.url if "github.com" in proj.url.lower() else profile.locked_facts.github_url
    live_url = proj.url if proj.url and "github.com" not in proj.url.lower() else None

    stack = [kw for kw in proj.keywords[:8]]
    return ProjectContext(
        project_id=proj.id,
        name=proj.name,
        subtitle=proj.role_or_subtitle,
        source_type="career_profile",
        github_url=github_url,
        live_url=live_url,
        stack=stack,
        bullets=list(proj.bullets),
    )


def scan_local_repo(repo_path: str | Path) -> ProjectContext:
    """Scan a local project directory (README, top-level files, last 10 git commits)."""
    root = Path(repo_path)
    if not root.is_dir():
        raise ValueError(f"Repository path does not exist or is not a directory: {repo_path}")

    top_files = {p.name.lower() for p in root.iterdir() if p.is_file()}
    stack: list[str] = []
    if "pyproject.toml" in top_files or "requirements.txt" in top_files or any(root.glob("*.py")):
        stack.append("Python")
    if "pubspec.yaml" in top_files:
        stack.extend(["Flutter", "Dart"])
    if "package.json" in top_files:
        stack.append("TypeScript/JavaScript")
    if "firebase.json" in top_files:
        stack.append("Firebase")
    if not stack:
        stack.append("Software Engineering")

    readme_excerpt = ""
    live_url: str | None = None
    for readme_name in ("README.md", "readme.md", "README.txt"):
        rpath = root / readme_name
        if rpath.is_file():
            raw_readme = rpath.read_text(encoding="utf-8", errors="replace")
            lines = [
                ln.strip()
                for ln in raw_readme.splitlines()
                if ln.strip() and not ln.strip().startswith("#") and not ln.strip().startswith("![")
            ]
            readme_excerpt = " ".join(lines[:4])[:500]
            for match in _URL_RE.findall(raw_readme):
                low = match.lower()
                if (
                    "localhost" not in low
                    and "127.0.0.1" not in low
                    and "shields.io" not in low
                    and "github.com" not in low
                ):
                    live_url = match.rstrip(").,;")
                    break
            break

    commits_raw = _run_git_cmd(root, ["log", "-n", "10", "--pretty=format:%s"])
    recent_commits = [c.strip() for c in commits_raw.splitlines() if c.strip()]
    remote_raw = _run_git_cmd(root, ["remote", "get-url", "origin"])
    github_url = _normalize_github_remote(remote_raw)

    bullets: list[str] = []
    if readme_excerpt:
        bullets.append(readme_excerpt)
    for commit in recent_commits[:3]:
        bullets.append(f"Recent milestone: {commit}")
    if not bullets:
        bullets.append(f"Built {root.name} using {', '.join(stack)}.")

    slug = re.sub(r"[^a-z0-9]+", "-", root.name.lower()).strip("-") or "local-repo"
    return ProjectContext(
        project_id=f"repo-{slug}",
        name=root.name,
        subtitle=", ".join(stack),
        source_type="local_repo",
        repo_path=None,  # Never expose local filesystem path in public context
        github_url=github_url,
        live_url=live_url,
        stack=stack,
        bullets=bullets,
        recent_commits=recent_commits,
        readme_excerpt=readme_excerpt,
    )
