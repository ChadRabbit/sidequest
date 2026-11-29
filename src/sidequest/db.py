"""SQLite document store. One table per kind (id, JSON data, updated_at). Single local user, small data."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)

KINDS = (
    "profile", "posting", "market_posting", "skill", "skill_state", "gap", "resource", "module", "block",
    "plan", "attempt", "weakness", "job", "kv",
    "watch_source", "watch_item", "signal", "proposal", "brief", "application", "advisory", "skill_test",
)


def home() -> Path:
    p = Path(os.environ.get("SIDEQUEST_HOME", Path.home() / ".sidequest"))
    p.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        p.chmod(0o700)  # holds the resume, API session files and the tag salt: owner-only
    except OSError:
        pass
    return p


def now() -> datetime:
    return datetime.now(UTC)


class Store:
    def __init__(self, path: Path | None = None):
        self.path = path or home() / "sidequest-v2.db"
        self._lock = threading.Lock()
        self.conn = sqlite3.connect(self.path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        for kind in KINDS:
            self.conn.execute(f"CREATE TABLE IF NOT EXISTS {kind} (id TEXT PRIMARY KEY, data TEXT NOT NULL, updated_at TEXT NOT NULL)")
        self.conn.commit()

    @staticmethod
    def _kind(kind: str) -> str:
        if kind not in KINDS:
            raise ValueError(f"unknown kind {kind}")
        return kind

    def put(self, kind: str, id: str, obj: BaseModel | dict) -> None:
        data = obj.model_dump_json() if isinstance(obj, BaseModel) else json.dumps(obj, default=str)
        with self._lock:
            self.conn.execute(
                f"INSERT INTO {self._kind(kind)}(id,data,updated_at) VALUES(?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET data=excluded.data, updated_at=excluded.updated_at",
                (id, data, now().isoformat()),
            )
            self.conn.commit()

    def get(self, kind: str, id: str, model: type[T]) -> T | None:
        row = self.conn.execute(f"SELECT data FROM {self._kind(kind)} WHERE id=?", (id,)).fetchone()
        return model.model_validate_json(row["data"]) if row else None

    def all(self, kind: str, model: type[T]) -> list[T]:
        rows = self.conn.execute(f"SELECT data FROM {self._kind(kind)} ORDER BY rowid").fetchall()
        return [model.model_validate_json(r["data"]) for r in rows]

    def delete(self, kind: str, id: str) -> None:
        with self._lock:
            self.conn.execute(f"DELETE FROM {self._kind(kind)} WHERE id=?", (id,))
            self.conn.commit()

    def clear(self, kind: str) -> None:
        with self._lock:
            self.conn.execute(f"DELETE FROM {self._kind(kind)}")
            self.conn.commit()

    # small key/value helpers (provider choice, settings)
    def kv_get(self, key: str, default=None):
        row = self.conn.execute("SELECT data FROM kv WHERE id=?", (key,)).fetchone()
        return json.loads(row["data"])["v"] if row else default

    def kv_set(self, key: str, value) -> None:
        self.put("kv", key, {"v": value})

    def raw(self, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
        """For module-owned extra tables (llm_cache, http_cache). Modules create their own tables with IF NOT EXISTS."""
        with self._lock:
            cur = self.conn.execute(sql, params)
            self.conn.commit()
            return cur.fetchall()
