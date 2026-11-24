"""SQLite store. Typed columns for querying, raw JSON kept for replay."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS qa (
  id INTEGER PRIMARY KEY, question TEXT NOT NULL, answer TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS evidence (
  id INTEGER PRIMARY KEY, source TEXT NOT NULL, ref TEXT NOT NULL UNIQUE,
  summary TEXT NOT NULL, raw TEXT, collected_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS skills (
  skill TEXT PRIMARY KEY, level TEXT NOT NULL, evidence TEXT NOT NULL,
  source_ref TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS postings (
  id TEXT PRIMARY KEY, board TEXT NOT NULL, company TEXT NOT NULL, title TEXT NOT NULL,
  url TEXT, location TEXT, text TEXT, skills TEXT, fetched_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS gaps (
  skill TEXT PRIMARY KEY, demand REAL, have TEXT, priority REAL, why TEXT, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tasks (
  id INTEGER PRIMARY KEY, title TEXT NOT NULL, kind TEXT NOT NULL, gap_skill TEXT,
  why_now TEXT, hours REAL, brief_md TEXT, repo_name TEXT, repo_path TEXT, url TEXT,
  done_checks TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'todo',
  created_at TEXT NOT NULL, started_at TEXT, verified_at TEXT);
CREATE TABLE IF NOT EXISTS task_events (
  id INTEGER PRIMARY KEY, task_id INTEGER NOT NULL, kind TEXT NOT NULL, detail TEXT, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS chat (
  id INTEGER PRIMARY KEY, role TEXT NOT NULL, content TEXT NOT NULL, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS runs (
  id INTEGER PRIMARY KEY, stage TEXT NOT NULL, status TEXT NOT NULL, detail TEXT,
  started_at TEXT NOT NULL, finished_at TEXT);
"""

TASK_STATUSES = ("todo", "doing", "verified", "skipped")


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class DB:
    def __init__(self, path: Path | str):
        self.path = str(path)
        with self.conn() as c:
            c.executescript(SCHEMA)

    @contextmanager
    def conn(self):
        c = sqlite3.connect(self.path)
        c.row_factory = sqlite3.Row
        try:
            yield c
            c.commit()
        finally:
            c.close()

    def all(self, sql: str, *args) -> list[dict]:
        with self.conn() as c:
            return [dict(r) for r in c.execute(sql, args).fetchall()]

    def one(self, sql: str, *args) -> dict | None:
        rows = self.all(sql, *args)
        return rows[0] if rows else None

    def run(self, sql: str, *args) -> int:
        with self.conn() as c:
            cur = c.execute(sql, args)
            return cur.lastrowid

    # ----- key/value (profile, goal, daily note) -----
    def get_json(self, key: str, default=None):
        row = self.one("SELECT value FROM kv WHERE key=?", key)
        return json.loads(row["value"]) if row else default

    def set_json(self, key: str, value) -> None:
        self.run(
            "INSERT INTO kv(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            key,
            json.dumps(value),
        )

    # ----- runs log -----
    def start_run(self, stage: str) -> int:
        return self.run("INSERT INTO runs(stage,status,started_at) VALUES(?,?,?)", stage, "running", now())

    def end_run(self, run_id: int, status: str, detail: str = "") -> None:
        self.run("UPDATE runs SET status=?, detail=?, finished_at=? WHERE id=?", status, detail[:4000], now(), run_id)

    # ----- tasks -----
    def active_task(self) -> dict | None:
        row = self.one("SELECT * FROM tasks WHERE status IN ('todo','doing') ORDER BY id DESC LIMIT 1")
        if row:
            row["done_checks"] = json.loads(row["done_checks"])
        return row

    def task_event(self, task_id: int, kind: str, detail: str = "") -> None:
        self.run("INSERT INTO task_events(task_id,kind,detail,at) VALUES(?,?,?,?)", task_id, kind, detail, now())
