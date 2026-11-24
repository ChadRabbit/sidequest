"""Tests for doctor agent and routes."""

from __future__ import annotations

import collections
import os
import shutil
import sqlite3
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sidequest.agents import doctor
from sidequest.agents.doctor import (
    check_health,
    close_bug,
    ensure_schema,
    list_bugs,
    run,
    signature,
    sync_bugs,
    triage_bug,
)
from sidequest.db import DB, now
from sidequest.routes import doctor as doctor_routes


class FakeLLM:
    def __init__(self, outputs: list[str] | None = None, provider: str = "ollama") -> None:
        self.outputs = list(outputs or [])
        self.prompts: list[str] = []
        self.provider = provider

    def structured(self, system: str, prompt: str, schema: Any, effort: str = "medium") -> Any:
        self.prompts.append(prompt)
        return schema.model_validate(self.outputs.pop(0))

    def chat(self, system: str, messages: list[dict[str, str]], effort: str = "medium") -> str:
        self.prompts.append(messages[0]["content"])
        if self.outputs:
            return self.outputs.pop(0)
        return "root cause: fake error"


@pytest.fixture(autouse=True)
def mock_httpx_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ensure tests never make real network calls by providing a safe default mock."""
    class MockResp:
        status_code = 200

        def json(self) -> dict[str, Any]:
            return {"models": [], "response": "ok"}

    monkeypatch.setattr("httpx.get", lambda *a, **kw: MockResp())
    monkeypatch.setattr("httpx.post", lambda *a, **kw: MockResp())


def _make_client(db: DB, settings: Any = None, monkeypatch: pytest.MonkeyPatch | None = None) -> TestClient:
    if monkeypatch:
        monkeypatch.setattr(doctor_routes, "open_db", lambda: (db, settings or {}))
    app = FastAPI()
    app.include_router(doctor_routes.router)
    return TestClient(app)


def test_signature_extraction() -> None:
    assert signature(None) == "unknown error"
    assert signature("") == "unknown error"
    assert signature("   \n\n  \t  ") == "unknown error"
    assert signature("ConnectionError: failed\nTraceback ...") == "ConnectionError: failed"
    long_line = "E" * 300
    assert len(signature(long_line)) == 200
    assert signature(f"\n\n  {long_line}  \nmore") == "E" * 200


def test_deduplication_and_idempotency(tmp_path: Path) -> None:
    db = DB(tmp_path / "t.db")
    ensure_schema(db)

    # Insert two failed runs for stage "crawl" with the same first error line and different tracebacks
    r1 = db.start_run("crawl")
    db.end_run(r1, "error", "httpx.ConnectTimeout: timed out\nTraceback (most recent call last):\n  File a.py line 10")
    r2 = db.start_run("crawl")
    db.end_run(r2, "failed", "httpx.ConnectTimeout: timed out\nTraceback (most recent call last):\n  File b.py line 20")

    bugs = sync_bugs(db)
    assert len(bugs) == 1
    bug = bugs[0]
    assert bug["stage"] == "crawl"
    assert bug["signature"] == "httpx.ConnectTimeout: timed out"
    assert bug["occurrences"] == 2
    assert bug["status"] == "open"
    assert bug["last_run_id"] == r2

    # Calling sync_bugs a second time keeps occurrences == 2
    bugs_again = sync_bugs(db)
    assert len(bugs_again) == 1
    assert bugs_again[0]["occurrences"] == 2
    assert bugs_again[0]["status"] == "open"


def test_auto_fix_and_regression(tmp_path: Path) -> None:
    db = DB(tmp_path / "t.db")
    ensure_schema(db)

    # Failed run
    r1 = db.start_run("crawl")
    db.end_run(r1, "error", "ValueError: parse error\nTraceback...")
    sync_bugs(db)
    open_bugs = list_bugs(db, status="open")
    assert len(open_bugs) == 1
    assert open_bugs[0]["occurrences"] == 1
    assert open_bugs[0]["status"] == "open"

    # Subsequent "ok" run for "crawl" flips status to "fixed"
    r2 = db.start_run("crawl")
    db.end_run(r2, "ok", "crawled 10 pages")
    sync_bugs(db)

    all_bugs = list_bugs(db)
    assert len(all_bugs) == 1
    assert all_bugs[0]["status"] == "fixed"
    assert all_bugs[0]["last_run_id"] == r2
    assert len(list_bugs(db, status="open")) == 0

    # Another failed run reopens it with occurrences == 2 (then another brings it to 3)
    r3 = db.start_run("crawl")
    db.end_run(r3, "failed", "ValueError: parse error\nTraceback...")
    sync_bugs(db)
    reopened = list_bugs(db, status="open")
    assert len(reopened) == 1
    assert reopened[0]["status"] == "open"
    assert reopened[0]["occurrences"] == 2

    r4 = db.start_run("crawl")
    db.end_run(r4, "failed", "ValueError: parse error\nTraceback...")
    sync_bugs(db)
    reopened_again = list_bugs(db, status="open")
    assert len(reopened_again) == 1
    assert reopened_again[0]["occurrences"] == 3
    assert reopened_again[0]["status"] == "open"


def test_manual_close_and_routes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db = DB(tmp_path / "t.db")
    ensure_schema(db)

    # Insert a failed run
    r1 = db.start_run("taxonomy")
    db.end_run(r1, "error", "KeyError: 'python'\nline 12")
    sync_bugs(db)

    bugs = list_bugs(db, status="open")
    assert len(bugs) == 1
    bug_id = bugs[0]["id"]

    # Test routes via TestClient
    client = _make_client(db, monkeypatch=monkeypatch)

    # GET /bugs
    res_bugs = client.get("/api/doctor/bugs")
    assert res_bugs.status_code == 200
    assert len(res_bugs.json()) == 1
    assert res_bugs.json()[0]["id"] == bug_id

    # POST /bugs/99999/close -> 404
    res_404 = client.post("/api/doctor/bugs/99999/close")
    assert res_404.status_code == 404
    assert res_404.json()["detail"] == "Bug not found"

    # POST /bugs/{id}/close -> sets status == 'fixed'
    res_close = client.post(f"/api/doctor/bugs/{bug_id}/close")
    assert res_close.status_code == 200
    assert res_close.json()["status"] == "fixed"

    # Query with status filter
    res_open = client.get("/api/doctor/bugs", params={"status": "open"})
    assert res_open.status_code == 200
    assert len(res_open.json()) == 0

    res_fixed = client.get("/api/doctor/bugs", params={"status": "fixed"})
    assert res_fixed.status_code == 200
    assert len(res_fixed.json()) == 1
    assert res_fixed.json()[0]["id"] == bug_id

    # close_bug helper directly on unknown returns None
    assert close_bug(db, 8888) is None


def test_local_triage_and_failure_resilience(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db = DB(tmp_path / "t.db")
    ensure_schema(db)

    # 1. FakeLLM provides triage
    fake_llm = FakeLLM(outputs=["network unreachable due to DNS lookup failure"])
    r1 = db.start_run("jobsources")
    db.end_run(r1, "error", "DNSResolutionError: failed\nTraceback...")
    sync_bugs(db, llm=fake_llm)

    b1 = list_bugs(db)[0]
    assert b1["triage"] == "network unreachable due to DNS lookup failure"

    # 2. Cloud provider must NEVER be called
    cloud_llm = FakeLLM(outputs=["should not be used"], provider="anthropic")
    r2 = db.start_run("salaries")
    db.end_run(r2, "error", "CloudFailError: something\nTraceback...")
    sync_bugs(db, llm=cloud_llm)

    b2 = [b for b in list_bugs(db) if b["stage"] == "salaries"][0]
    assert b2["triage"] == ""
    assert len(cloud_llm.prompts) == 0

    # 3. Raising llm.chat leaves triage == "" without failing sync_bugs
    class ExplodingLLM:
        provider = "ollama"

        def chat(self, *args, **kwargs):
            raise RuntimeError("Ollama crashed!")

    r3 = db.start_run("prep")
    db.end_run(r3, "error", "PrepError: boom\nTraceback...")
    sync_bugs(db, llm=ExplodingLLM())

    b3 = [b for b in list_bugs(db) if b["stage"] == "prep"][0]
    assert b3["triage"] == ""

    # 4. Ollama direct HTTP POST triage when model is configured
    class MockResp:
        status_code = 200

        def json(self):
            return {"response": "Ollama direct answer: missing token\nsecond line"}

    monkeypatch.setattr("httpx.post", lambda *a, **kw: MockResp())
    r4 = db.start_run("news")
    db.end_run(r4, "error", "NewsError: 401 Unauthorized\nTraceback...")
    sync_bugs(db, settings={"ollama_model": "qwen2.5:14b", "ollama_url": "http://127.0.0.1:11434"})

    b4 = [b for b in list_bugs(db) if b["stage"] == "news"][0]
    assert b4["triage"] == "Ollama direct answer: missing token"

    # 5. Unreachable Ollama returns ""
    def mock_post_fail(*a, **kw):
        raise httpx.ConnectError("Connection refused")

    monkeypatch.setattr("httpx.post", mock_post_fail)
    r5 = db.start_run("detectlab")
    db.end_run(r5, "error", "LabError: failed\nTraceback...")
    sync_bugs(db, settings={"ollama_model": "qwen2.5:14b"})

    b5 = [b for b in list_bugs(db) if b["stage"] == "detectlab"][0]
    assert b5["triage"] == ""


def test_health_checks_edge_cases(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db = DB(tmp_path / "t.db")
    ensure_schema(db)

    # Clear environment variables
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(shutil, "which", lambda cmd: None)

    # Mock disk usage
    Usage = collections.namedtuple("Usage", ["total", "free"])
    monkeypatch.setattr(shutil, "disk_usage", lambda p: Usage(total=100 * (1024**3), free=10 * (1024**3)))

    # Mock Ollama unreachable
    def mock_get_fail(url, timeout=2.0):
        raise httpx.ConnectError("Ollama down")

    monkeypatch.setattr("httpx.get", mock_get_fail)

    # All providers down -> status should be fail on providers
    rep = check_health(db, settings={})
    prov_check = next(c for c in rep.checks if c.name == "providers")
    assert prov_check.status == "fail"
    assert rep.status == "fail"

    # Now make Anthropic key available, but Ollama unreachable -> providers status is warn
    rep_anthropic = check_health(db, settings={"anthropic_api_key": "sk-ant-test"})
    prov_check2 = next(c for c in rep_anthropic.checks if c.name == "providers")
    assert prov_check2.status == "warn"
    assert "ollama unreachable" in prov_check2.detail

    # Now make Ollama respond, but missing a configured model
    class MockOllamaTags:
        status_code = 200

        def json(self):
            return {"models": [{"name": "qwen2.5:14b:latest"}]}

    monkeypatch.setattr("httpx.get", lambda url, timeout=2.0: MockOllamaTags())
    rep_missing_m = check_health(db, settings={"ollama_models": ["llama3:latest", "qwen2.5:14b"]})
    prov_check3 = next(c for c in rep_missing_m.checks if c.name == "providers")
    assert prov_check3.status == "warn"
    assert "missing ollama models: llama3:latest" in prov_check3.detail

    # Ollama responds with all configured models (or none configured) -> providers status is ok
    rep_ok = check_health(db, settings={"ollama_models": ["qwen2.5:14b"]})
    prov_check4 = next(c for c in rep_ok.checks if c.name == "providers")
    assert prov_check4.status == "ok"

    # SQLite integrity check
    sqlite_check = next(c for c in rep_ok.checks if c.name == "sqlite")
    assert sqlite_check.status == "ok"

    # Blocked hosts check: missing table does not crash and returns ok
    bh_check = next(c for c in rep_ok.checks if c.name == "blocked_hosts")
    assert bh_check.status == "ok"
    assert bh_check.data["blocked"] == []

    # Create host_state table and insert a blocked host
    with db.conn() as c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS host_state (
                host TEXT PRIMARY KEY,
                next_allowed_at REAL,
                fail_streak INTEGER DEFAULT 0,
                blocked_until REAL,
                last_challenge TEXT
            );
            """
        )
    db.run(
        "INSERT INTO host_state (host, blocked_until, last_challenge) VALUES (?, ?, ?)",
        "cloudflare.com",
        time.time() + 3600,
        "cf-chl",
    )
    rep_blocked = check_health(db, settings={"ollama_models": ["qwen2.5:14b"]})
    bh_check2 = next(c for c in rep_blocked.checks if c.name == "blocked_hosts")
    assert bh_check2.status == "warn"
    assert "cloudflare.com" in bh_check2.detail

    # Freshness check: empty postings & runs -> status warn
    fresh_check = next(c for c in rep_blocked.checks if c.name == "freshness")
    assert fresh_check.status == "warn"

    # Insert old postings (>7d) and old runs (>36h)
    old_postings = (datetime.now(UTC) - timedelta(days=10)).isoformat()
    old_run = (datetime.now(UTC) - timedelta(hours=48)).isoformat()
    db.run(
        "INSERT INTO postings (id, board, company, title, fetched_at) VALUES (?, ?, ?, ?, ?)",
        "p1",
        "greenhouse",
        "Acme",
        "Engineer",
        old_postings,
    )
    r_old = db.start_run("test_stage")
    db.run("UPDATE runs SET status='ok', finished_at=? WHERE id=?", old_run, r_old)

    rep_stale = check_health(db, settings={"ollama_models": ["qwen2.5:14b"]})
    fresh_check2 = next(c for c in rep_stale.checks if c.name == "freshness")
    assert fresh_check2.status == "warn"

    # Update postings and runs to fresh timestamps (<1h)
    fresh_ts = datetime.now(UTC).isoformat()
    db.run("UPDATE postings SET fetched_at=? WHERE id='p1'", fresh_ts)
    db.run("UPDATE runs SET finished_at=? WHERE id=?", fresh_ts, r_old)

    rep_fresh = check_health(db, settings={"ollama_models": ["qwen2.5:14b"]})
    fresh_check3 = next(c for c in rep_fresh.checks if c.name == "freshness")
    assert fresh_check3.status == "ok"

    # Disk check: low disk space (<0.5 GB) yields fail and overall report fail
    monkeypatch.setattr(shutil, "disk_usage", lambda p: Usage(total=100 * (1024**3), free=int(0.2 * (1024**3))))
    rep_low_disk = check_health(db, settings={"ollama_models": ["qwen2.5:14b"]})
    disk_check = next(c for c in rep_low_disk.checks if c.name == "disk")
    assert disk_check.status == "fail"
    assert rep_low_disk.status == "fail"

    # Medium disk space (<2.0 GB) yields warn
    monkeypatch.setattr(shutil, "disk_usage", lambda p: Usage(total=100 * (1024**3), free=int(1.5 * (1024**3))))
    rep_med_disk = check_health(db, settings={"ollama_models": ["qwen2.5:14b"]})
    disk_check2 = next(c for c in rep_med_disk.checks if c.name == "disk")
    assert disk_check2.status == "warn"


def test_stages_check_and_run_pipeline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db = DB(tmp_path / "t.db")
    ensure_schema(db)

    # When runs table is empty, stages check gives warn
    rep_empty = check_health(db, settings={})
    stg_check = next(c for c in rep_empty.checks if c.name == "stages")
    assert stg_check.status == "warn"

    # Add a successful run
    r1 = db.start_run("evidence")
    db.end_run(r1, "ok", "collected 5 items")
    rep_ok = check_health(db, settings={})
    stg_check2 = next(c for c in rep_ok.checks if c.name == "stages")
    assert stg_check2.status == "ok"
    assert "evidence" in stg_check2.data

    # Add a failed run
    r2 = db.start_run("market")
    db.end_run(r2, "error", "API quota exceeded")
    rep_fail = check_health(db, settings={})
    stg_check3 = next(c for c in rep_fail.checks if c.name == "stages")
    assert stg_check3.status == "fail"
    assert "market" in stg_check3.detail

    # Test run(db, settings)
    summary = run(db, settings={"data_dir": str(tmp_path)})
    assert summary.startswith("doctor: status=")
    assert "checks=" in summary
    assert "open_bugs=" in summary


def test_routes_health(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db = DB(tmp_path / "t.db")
    ensure_schema(db)

    client = _make_client(db, monkeypatch=monkeypatch)
    res = client.get("/api/doctor/health")
    assert res.status_code == 200
    data = res.json()
    assert "status" in data
    assert "checked_at" in data
    assert "checks" in data
    assert "open_bugs" in data
    assert len(data["checks"]) == 6
