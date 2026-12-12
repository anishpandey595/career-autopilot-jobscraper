"""SQLite store for LinkedIn draft & publish history with 14-day duplicate-post guard."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from modules.linkedin_publisher.models import PostDraft, PublishStatus


class LinkedInStore:
    """SQLite persistence at data/linkedin_history.sqlite."""

    def __init__(self, db_path: str | Path = "data/linkedin_history.sqlite") -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS linkedin_posts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id TEXT NOT NULL,
                    project_name TEXT NOT NULL,
                    content_hash TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'DRAFT',
                    post_urn TEXT DEFAULT '',
                    comment_urn TEXT DEFAULT '',
                    image_urn TEXT DEFAULT '',
                    post_text TEXT NOT NULL,
                    first_comment_text TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    published_at TEXT DEFAULT '',
                    error_message TEXT DEFAULT ''
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_li_hash ON linkedin_posts(content_hash)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_li_project ON linkedin_posts(project_id)"
            )

    def save_draft(self, draft: PostDraft) -> int:
        """Persist a DRAFT record and return its row ID."""
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO linkedin_posts (
                    project_id, project_name, content_hash, status,
                    post_text, first_comment_text, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    draft.project_id,
                    draft.project_name,
                    draft.content_hash,
                    PublishStatus.DRAFT.value,
                    draft.post_text,
                    draft.first_comment_text,
                    draft.created_at or now,
                ),
            )
            return int(cur.lastrowid)

    def has_recent_publish(
        self,
        content_hash: str,
        project_id: str | None = None,
        window_days: int = 14,
    ) -> dict[str, Any] | None:
        """Check if content_hash (or project_id) was PUBLISHED within the last window_days."""
        cutoff = (datetime.now(timezone.utc) - timedelta(days=window_days)).isoformat()
        with self._connect() as conn:
            if project_id:
                row = conn.execute(
                    """
                    SELECT * FROM linkedin_posts
                    WHERE status = 'PUBLISHED'
                      AND published_at >= ?
                      AND (content_hash = ? OR project_id = ?)
                    ORDER BY published_at DESC
                    LIMIT 1
                    """,
                    (cutoff, content_hash, project_id),
                ).fetchone()
            else:
                row = conn.execute(
                    """
                    SELECT * FROM linkedin_posts
                    WHERE status = 'PUBLISHED'
                      AND published_at >= ?
                      AND content_hash = ?
                    ORDER BY published_at DESC
                    LIMIT 1
                    """,
                    (cutoff, content_hash),
                ).fetchone()
        return dict(row) if row is not None else None

    def record_publish_result(
        self,
        draft: PostDraft,
        status: PublishStatus,
        post_urn: str = "",
        comment_urn: str = "",
        image_urn: str = "",
        error_message: str = "",
    ) -> int:
        """Insert a PUBLISHED or FAILED record and return its row ID."""
        now = datetime.now(timezone.utc).isoformat()
        published_at = now if status == PublishStatus.PUBLISHED else ""
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO linkedin_posts (
                    project_id, project_name, content_hash, status,
                    post_urn, comment_urn, image_urn, post_text,
                    first_comment_text, created_at, published_at, error_message
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    draft.project_id,
                    draft.project_name,
                    draft.content_hash,
                    status.value,
                    post_urn,
                    comment_urn,
                    image_urn,
                    draft.post_text,
                    draft.first_comment_text,
                    draft.created_at or now,
                    published_at,
                    error_message,
                ),
            )
            return int(cur.lastrowid)

    def list_history(self, limit: int = 20) -> list[dict[str, Any]]:
        """Return recent LinkedIn post history ordered newest first."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM linkedin_posts ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]
