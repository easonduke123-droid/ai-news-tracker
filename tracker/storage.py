from __future__ import annotations

import os
import sqlite3
from datetime import datetime
from pathlib import Path

from tracker.models import Activity


class Storage:
    def __init__(self, sqlite_path: str):
        self.sqlite_path = self._normalize_sqlite_path(sqlite_path)
        self._ensure_tables()

    def _normalize_sqlite_path(self, sqlite_path: str) -> str:
        raw = (sqlite_path or "").strip() or "./tracker_state.db"
        candidate = Path(raw).expanduser()

        if candidate.is_dir():
            candidate = candidate / "tracker_state.db"

        if not candidate.is_absolute():
            candidate = (Path.cwd() / candidate).resolve()

        # First try requested path.
        try:
            candidate.parent.mkdir(parents=True, exist_ok=True)
            test_conn = sqlite3.connect(str(candidate))
            test_conn.close()
            return str(candidate)
        except Exception:
            pass

        # Fallback to LOCALAPPDATA (writable for current user).
        base = os.getenv("LOCALAPPDATA") or str(Path.home())
        fallback = Path(base) / "AI-News-Tracker" / "data" / "tracker_state.db"
        fallback.parent.mkdir(parents=True, exist_ok=True)
        return str(fallback)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.sqlite_path)
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _ensure_tables(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS seen_activities (
                    activity_id TEXT PRIMARY KEY,
                    platform TEXT NOT NULL,
                    author TEXT NOT NULL,
                    published_at TEXT NOT NULL,
                    url TEXT NOT NULL,
                    seen_at TEXT NOT NULL
                )
                """
            )

    def filter_new(self, items: list[Activity]) -> list[Activity]:
        if not items:
            return []

        ids = [i.activity_id for i in items]
        placeholders = ",".join("?" for _ in ids)

        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT activity_id FROM seen_activities WHERE activity_id IN ({placeholders})", ids
            ).fetchall()

        seen = {r[0] for r in rows}
        return [item for item in items if item.activity_id not in seen]

    def mark_seen(self, items: list[Activity]) -> None:
        if not items:
            return

        now = datetime.now().isoformat(timespec="seconds")
        with self._connect() as conn:
            conn.executemany(
                """
                INSERT OR IGNORE INTO seen_activities
                (activity_id, platform, author, published_at, url, seen_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        i.activity_id,
                        i.platform,
                        i.author,
                        i.published_at.isoformat(timespec="seconds"),
                        i.url,
                        now,
                    )
                    for i in items
                ],
            )
