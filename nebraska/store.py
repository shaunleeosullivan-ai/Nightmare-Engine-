"""SQLite persistence. One table per record kind, each record stored as JSON."""

from __future__ import annotations

import sqlite3
import threading
from typing import TypeVar

from pydantic import BaseModel

from .domain import Build, utcnow
from .handshake import Audit

T = TypeVar("T", bound=BaseModel)
TABLES = ("builds", "audits")


class _Table:
    def __init__(self, db: sqlite3.Connection, lock: threading.Lock, name: str, model: type[T]):
        self._db, self._lock, self._name, self._model = db, lock, name, model
        db.execute(
            f"CREATE TABLE IF NOT EXISTS {name} ("
            "id TEXT PRIMARY KEY, owner TEXT NOT NULL, data TEXT NOT NULL, updated_at TEXT NOT NULL)"
        )
        db.execute(f"CREATE INDEX IF NOT EXISTS {name}_owner ON {name}(owner, updated_at)")

    def save(self, obj: T) -> T:
        obj.updated_at = utcnow()
        with self._lock:
            self._db.execute(
                f"INSERT INTO {self._name}(id, owner, data, updated_at) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET data=excluded.data, updated_at=excluded.updated_at",
                (obj.id, obj.owner, obj.model_dump_json(), obj.updated_at.isoformat()),
            )
            self._db.commit()
        return obj

    def get(self, owner: str, obj_id: str) -> T | None:
        with self._lock:
            row = self._db.execute(
                f"SELECT data FROM {self._name} WHERE id = ? AND owner = ?", (obj_id, owner)
            ).fetchone()
        return self._model.model_validate_json(row[0]) if row else None

    def list(self, owner: str, limit: int, offset: int) -> list[T]:
        with self._lock:
            rows = self._db.execute(
                f"SELECT data FROM {self._name} WHERE owner = ? ORDER BY updated_at DESC LIMIT ? OFFSET ?",
                (owner, limit, offset),
            ).fetchall()
        return [self._model.model_validate_json(r[0]) for r in rows]

    def delete(self, owner: str, obj_id: str) -> bool:
        with self._lock:
            cur = self._db.execute(f"DELETE FROM {self._name} WHERE id = ? AND owner = ?", (obj_id, owner))
            self._db.commit()
        return cur.rowcount > 0


class Store:
    def __init__(self, path: str):
        lock = threading.Lock()
        db = sqlite3.connect(path, check_same_thread=False)
        if path != ":memory:":
            db.execute("PRAGMA journal_mode=WAL")
        self.builds: _Table = _Table(db, lock, "builds", Build)
        self.audits: _Table = _Table(db, lock, "audits", Audit)
        db.commit()
