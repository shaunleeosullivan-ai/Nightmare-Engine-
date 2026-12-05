"""SQLite persistence for builds. One row per build, the build stored as JSON."""

from __future__ import annotations

import sqlite3
import threading

from .domain import Build, utcnow


class BuildStore:
    def __init__(self, path: str):
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        if path != ":memory:":
            self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute(
            """CREATE TABLE IF NOT EXISTS builds (
                   id TEXT PRIMARY KEY,
                   owner TEXT NOT NULL,
                   data TEXT NOT NULL,
                   updated_at TEXT NOT NULL
               )"""
        )
        self._db.execute("CREATE INDEX IF NOT EXISTS builds_owner ON builds(owner, updated_at)")
        self._db.commit()

    def save(self, build: Build) -> Build:
        build.updated_at = utcnow()
        with self._lock:
            self._db.execute(
                "INSERT INTO builds(id, owner, data, updated_at) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET data=excluded.data, updated_at=excluded.updated_at",
                (build.id, build.owner, build.model_dump_json(), build.updated_at.isoformat()),
            )
            self._db.commit()
        return build

    def get(self, owner: str, build_id: str) -> Build | None:
        with self._lock:
            row = self._db.execute(
                "SELECT data FROM builds WHERE id = ? AND owner = ?", (build_id, owner)
            ).fetchone()
        return Build.model_validate_json(row[0]) if row else None

    def list(self, owner: str, limit: int, offset: int) -> list[Build]:
        with self._lock:
            rows = self._db.execute(
                "SELECT data FROM builds WHERE owner = ? ORDER BY updated_at DESC LIMIT ? OFFSET ?",
                (owner, limit, offset),
            ).fetchall()
        return [Build.model_validate_json(r[0]) for r in rows]

    def delete(self, owner: str, build_id: str) -> bool:
        with self._lock:
            cur = self._db.execute("DELETE FROM builds WHERE id = ? AND owner = ?", (build_id, owner))
            self._db.commit()
        return cur.rowcount > 0
