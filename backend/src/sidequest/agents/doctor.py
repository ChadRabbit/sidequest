"""Sidequest doctor agent: health monitoring and self-bug tracking."""

from __future__ import annotations

import os
import shutil
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

import httpx
from pydantic import BaseModel, Field

from ..config import Settings
from ..db import DB, now

SCHEMA = """
CREATE TABLE IF NOT EXISTS bugs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    stage TEXT NOT NULL,
    signature TEXT NOT NULL,
    detail TEXT NOT NULL,
    triage TEXT NOT NULL DEFAULT '',
    occurrences INTEGER NOT NULL DEFAULT 1,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    last_run_id INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'fixed')),
    UNIQUE(stage, signature)
);
"""


def ensure_schema(db: DB) -> None:
    with db.conn() as c:
        c.executescript(SCHEMA)


class CheckResult(BaseModel):
    name: str
    status: Literal["ok", "warn", "fail"]
    detail: str
    data: dict[str, Any] = Field(default_factory=dict)


class HealthReport(BaseModel):
    status: Literal["ok", "warn", "fail"]
    checked_at: str
    checks: list[CheckResult]
    open_bugs: int


class BugOut(BaseModel):
    id: int
    stage: str
    signature: str
    detail: str
    triage: str
    occurrences: int
    first_seen: str
    last_seen: str
    status: Literal["open", "fixed"]


def _get_setting(settings: Any, key: str, default: Any = None) -> Any:
    if settings is None:
        return default
    if isinstance(settings, dict):
        val = settings.get(key)
        return val if val is not None else default
    try:
        val = settings[key]
        return val if val is not None else default
    except Exception:
        return default


def _parse_iso(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


def check_health(db: DB, settings: Settings | dict | None = None) -> HealthReport:
    """Run system readiness, freshness, crawler and disk checks."""
    ensure_schema(db)
    checks: list[CheckResult] = []

    # 1. providers check
    has_anthropic = bool(_get_setting(settings, "anthropic_api_key") or os.environ.get("ANTHROPIC_API_KEY"))
    has_agy = bool(shutil.which("agy"))
    has_claude = bool(shutil.which("claude"))

    base_url = _get_setting(settings, "ollama_url") or "http://127.0.0.1:11434"
    base_url = str(base_url).rstrip("/")
    configured_models = _get_setting(settings, "ollama_models") or []
    if isinstance(configured_models, str):
        configured_models = [configured_models]

    ollama_reachable = False
    available_models: list[str] = []
    missing_models: list[str] = []

    try:
        resp = httpx.get(f"{base_url}/api/tags", timeout=2.0)
        if resp.status_code == 200:
            ollama_reachable = True
            raw_models = resp.json().get("models", [])
            for m in raw_models:
                name = m.get("name", "") if isinstance(m, dict) else str(m)
                if name:
                    available_models.append(name)

            model_set = set()
            for name in available_models:
                model_set.add(name)
                if name.endswith(":latest"):
                    model_set.add(name[:-7])

            for req in configured_models:
                req_stripped = req[:-7] if req.endswith(":latest") else req
                if req not in model_set and req_stripped not in model_set:
                    missing_models.append(req)
    except Exception:
        ollama_reachable = False

    any_provider_usable = has_anthropic or has_agy or has_claude or ollama_reachable
    if not any_provider_usable:
        p_status: Literal["ok", "warn", "fail"] = "fail"
        p_detail = "no LLM provider usable (anthropic, agy, claude, or ollama)"
    elif ollama_reachable and not missing_models:
        p_status = "ok"
        avail = []
        if has_anthropic:
            avail.append("anthropic")
        if has_agy:
            avail.append("agy")
        if has_claude:
            avail.append("claude")
        avail.append("ollama")
        p_detail = f"providers ready: {', '.join(avail)}"
    else:
        p_status = "warn"
        reasons = []
        if missing_models:
            reasons.append(f"missing ollama models: {', '.join(missing_models)}")
        if not ollama_reachable:
            reasons.append("ollama unreachable")
        p_detail = f"providers reachable partially: {'; '.join(reasons)}"

    checks.append(
        CheckResult(
            name="providers",
            status=p_status,
            detail=p_detail,
            data={
                "anthropic": has_anthropic,
                "agy": has_agy,
                "claude": has_claude,
                "ollama": ollama_reachable,
                "ollama_models": available_models,
                "missing_models": missing_models,
            },
        )
    )

    # 2. sqlite integrity
    try:
        row = db.one("PRAGMA integrity_check")
        val = list(row.values())[0] if row else ""
        if str(val).lower() == "ok":
            s_status: Literal["ok", "warn", "fail"] = "ok"
            s_detail = "sqlite integrity ok"
        else:
            s_status = "fail"
            s_detail = f"sqlite integrity check failed: {val}"
        s_data = {"result": val}
    except Exception as e:
        s_status = "fail"
        s_detail = f"sqlite check error: {e}"
        s_data = {"error": str(e)}

    checks.append(CheckResult(name="sqlite", status=s_status, detail=s_detail, data=s_data))

    # 3. stages check
    try:
        rows = db.all("SELECT id, stage, status, detail, finished_at, started_at FROM runs ORDER BY id DESC")
        if not rows:
            stg_status: Literal["ok", "warn", "fail"] = "warn"
            stg_detail = "runs table is empty"
            stg_data = {}
        else:
            stages_data = {}
            failed_stages = []
            for r in rows:
                st = r["stage"]
                if st not in stages_data:
                    stages_data[st] = {
                        "status": r["status"],
                        "finished_at": r["finished_at"],
                        "detail": r["detail"],
                    }
                    if r["status"] in ("failed", "error"):
                        failed_stages.append(st)
            if failed_stages:
                stg_status = "fail"
                stg_detail = f"stages failed or in error: {', '.join(failed_stages)}"
            else:
                stg_status = "ok"
                stg_detail = f"all {len(stages_data)} tracked stages ok"
            stg_data = stages_data
    except Exception as e:
        stg_status = "fail"
        stg_detail = f"stages check error: {e}"
        stg_data = {"error": str(e)}

    checks.append(CheckResult(name="stages", status=stg_status, detail=stg_detail, data=stg_data))

    # 4. blocked_hosts
    try:
        now_epoch = time.time()
        b_rows = db.all("SELECT host, blocked_until, last_challenge FROM host_state WHERE blocked_until > ?", now_epoch)
        if b_rows:
            bh_status: Literal["ok", "warn", "fail"] = "warn"
            b_hosts = [r["host"] for r in b_rows]
            bh_detail = f"currently blocked hosts: {', '.join(b_hosts)}"
            bh_data = {"blocked": b_rows}
        else:
            bh_status = "ok"
            bh_detail = "no hosts blocked"
            bh_data = {"blocked": []}
    except sqlite3.OperationalError:
        bh_status = "ok"
        bh_detail = "host_state table does not exist"
        bh_data = {"blocked": []}
    except Exception as e:
        bh_status = "warn"
        bh_detail = f"error checking blocked hosts: {e}"
        bh_data = {"blocked": [], "error": str(e)}

    checks.append(CheckResult(name="blocked_hosts", status=bh_status, detail=bh_detail, data=bh_data))

    # 5. freshness
    try:
        now_dt = _parse_iso(now()) or datetime.now(timezone.utc)
        postings_row = db.one("SELECT MAX(fetched_at) AS last_fetched FROM postings")
        postings_ts = postings_row["last_fetched"] if postings_row else None
        postings_dt = _parse_iso(postings_ts)
        postings_stale = False
        postings_age_s = None
        if postings_dt is None:
            postings_stale = True
        else:
            postings_age_s = max(0.0, (now_dt - postings_dt).total_seconds())
            if postings_age_s > 7 * 86400:
                postings_stale = True

        runs_row = db.one("SELECT MAX(COALESCE(finished_at, started_at)) AS last_run FROM runs")
        runs_ts = runs_row["last_run"] if runs_row else None
        runs_dt = _parse_iso(runs_ts)
        runs_stale = False
        runs_age_s = None
        if runs_dt is None:
            runs_stale = True
        else:
            runs_age_s = max(0.0, (now_dt - runs_dt).total_seconds())
            if runs_age_s > 36 * 3600:
                runs_stale = True

        if postings_stale or runs_stale:
            fr_status: Literal["ok", "warn", "fail"] = "warn"
            reasons = []
            if postings_stale:
                reasons.append("postings stale or missing (>7d)")
            if runs_stale:
                reasons.append("runs stale or missing (>36h)")
            fr_detail = f"stale pipeline data: {'; '.join(reasons)}"
        else:
            fr_status = "ok"
            fr_detail = "pipeline data is fresh"

        fr_data = {
            "postings_last": postings_ts,
            "postings_age_hours": round(postings_age_s / 3600.0, 2) if postings_age_s is not None else None,
            "runs_last": runs_ts,
            "runs_age_hours": round(runs_age_s / 3600.0, 2) if runs_age_s is not None else None,
        }
    except Exception as e:
        fr_status = "warn"
        fr_detail = f"error checking freshness: {e}"
        fr_data = {"error": str(e)}

    checks.append(CheckResult(name="freshness", status=fr_status, detail=fr_detail, data=fr_data))

    # 6. disk check
    try:
        raw_dir = _get_setting(settings, "data_dir")
        target = Path(raw_dir or (Path.home() / ".sidequest")).expanduser()
        curr = target
        while not curr.exists() and curr != curr.parent:
            curr = curr.parent

        usage = shutil.disk_usage(curr)
        free_gb = usage.free / (1024**3)
        total_gb = usage.total / (1024**3)
        if free_gb < 0.5:
            d_status: Literal["ok", "warn", "fail"] = "fail"
        elif free_gb < 2.0:
            d_status = "warn"
        else:
            d_status = "ok"
        d_detail = f"{free_gb:.1f} GB free on {curr}"
        d_data = {
            "path": str(curr),
            "target": str(target),
            "free_gb": round(free_gb, 2),
            "total_gb": round(total_gb, 2),
        }
    except Exception as e:
        d_status = "fail"
        d_detail = f"error checking disk usage: {e}"
        d_data = {"error": str(e)}

    checks.append(CheckResult(name="disk", status=d_status, detail=d_detail, data=d_data))

    # Overall status and open bugs
    overall_status: Literal["ok", "warn", "fail"] = "ok"
    if any(c.status == "fail" for c in checks):
        overall_status = "fail"
    elif any(c.status == "warn" for c in checks):
        overall_status = "warn"

    try:
        cnt_row = db.one("SELECT COUNT(*) AS c FROM bugs WHERE status = 'open'")
        open_bugs = cnt_row["c"] if cnt_row else 0
    except Exception:
        open_bugs = 0

    return HealthReport(
        status=overall_status,
        checked_at=now(),
        checks=checks,
        open_bugs=open_bugs,
    )


def signature(detail: str | None) -> str:
    """Extract first non-empty stripped line of detail, truncated to 200 chars."""
    if not detail:
        return "unknown error"
    for line in detail.splitlines():
        s = line.strip()
        if s:
            return s[:200]
    return "unknown error"


def triage_bug(
    stage: str,
    sig: str,
    detail: str,
    settings: Settings | dict | None = None,
    llm: Any = None,
) -> str:
    """Generate local-only Ollama triage summary. Never calls cloud LLMs."""
    try:
        system = "You are a concise software debugger diagnosing a pipeline failure. State the probable root cause in one short sentence (max 120 chars)."
        prompt = f"Stage: {stage}\nError signature: {sig}\nDetail:\n{detail[:1000]}"

        if llm is not None:
            provider = getattr(llm, "provider", "ollama")
            if provider and str(provider).lower() in ("anthropic", "claude", "claude_cli", "agy", "openai", "bedrock", "gemini"):
                return ""
            if hasattr(llm, "chat"):
                res = llm.chat(system, [{"role": "user", "content": prompt}], effort="low")
                if isinstance(res, str):
                    for line in res.splitlines():
                        line = line.strip()
                        if line:
                            return line[:160]
            return ""

        model = _get_setting(settings, "doctor_ollama_model") or _get_setting(settings, "ollama_model")
        if not model:
            return ""

        base_url = _get_setting(settings, "ollama_url") or "http://127.0.0.1:11434"
        base_url = str(base_url).rstrip("/")
        resp = httpx.post(
            f"{base_url}/api/generate",
            json={"model": model, "prompt": f"{system}\n\n{prompt}", "stream": False},
            timeout=3.0,
        )
        if resp.status_code == 200:
            text = resp.json().get("response", "")
            for line in text.splitlines():
                line = line.strip()
                if line:
                    return line[:160]
        return ""
    except Exception:
        return ""


def sync_bugs(
    db: DB,
    settings: Settings | dict | None = None,
    llm: Any = None,
) -> list[dict]:
    """Scan runs and update deduplicated bug records idempotently."""
    ensure_schema(db)
    rows = db.all("SELECT id, stage, status, detail, COALESCE(finished_at, started_at) AS at FROM runs ORDER BY id ASC")
    for row in rows:
        st = row["status"]
        stage = row["stage"]
        run_id = row["id"]
        at = row["at"] or now()
        detail = row["detail"] or ""

        if st in ("failed", "error"):
            sig = signature(detail)
            bug = db.one("SELECT * FROM bugs WHERE stage = ? AND signature = ?", stage, sig)
            if not bug:
                triage = triage_bug(stage, sig, detail, settings=settings, llm=llm)
                db.run(
                    """INSERT INTO bugs (stage, signature, detail, triage, occurrences, first_seen, last_seen, last_run_id, status)
                       VALUES (?, ?, ?, ?, 1, ?, ?, ?, 'open')""",
                    stage,
                    sig,
                    detail,
                    triage,
                    at,
                    at,
                    run_id,
                )
            elif run_id > bug["last_run_id"]:
                db.run(
                    """UPDATE bugs
                       SET occurrences = occurrences + 1,
                           last_seen = ?,
                           detail = ?,
                           last_run_id = ?,
                           status = 'open'
                       WHERE id = ?""",
                    at,
                    detail,
                    run_id,
                    bug["id"],
                )
        elif st in ("ok", "success", "done"):
            db.run(
                """UPDATE bugs
                   SET status = 'fixed',
                       last_run_id = ?
                   WHERE stage = ? AND status = 'open' AND last_run_id < ?""",
                run_id,
                stage,
                run_id,
            )

    return list_bugs(db)


def list_bugs(db: DB, status: str | None = None) -> list[dict]:
    ensure_schema(db)
    if status is not None:
        return db.all("SELECT * FROM bugs WHERE status = ? ORDER BY status ASC, last_seen DESC, id DESC", status)
    return db.all("SELECT * FROM bugs ORDER BY status ASC, last_seen DESC, id DESC")


def close_bug(db: DB, bug_id: int) -> dict | None:
    ensure_schema(db)
    row = db.one("SELECT * FROM bugs WHERE id = ?", bug_id)
    if not row:
        return None
    db.run("UPDATE bugs SET status = 'fixed' WHERE id = ?", bug_id)
    return db.one("SELECT * FROM bugs WHERE id = ?", bug_id)


def run(db: DB, settings: Settings | dict | None = None, llm: Any = None) -> str:
    """Daily pipeline stage: syncs bugs, checks health, and returns a summary line."""
    ensure_schema(db)
    sync_bugs(db, settings, llm=llm)
    report = check_health(db, settings)
    ok_count = sum(1 for c in report.checks if c.status == "ok")
    total_count = len(report.checks)
    return f"doctor: status={report.status} checks={ok_count}/{total_count} open_bugs={report.open_bugs}"
