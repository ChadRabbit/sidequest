"""Planner brief rubric: deterministic pass/fail checks on every task the planner produced. No LLM."""

from __future__ import annotations

import json
import re
import shlex
from typing import Any

from ..agents.core import ALLOWED_COMMANDS
from ..db import DB

REPO_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
LIST_LINE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+\S", re.MULTILINE)
DEFAULT_HOURS_PER_WEEK = 6.0  # same default the goal extractor assumes
CHECKS = (
    "has_machine_check",
    "self_report_at_most_once",
    "hours_fit",
    "targets_top_gap",
    "brief_has_steps",
    "repo_name_valid",
    "command_allowlisted",
)


def _done_checks(task: dict) -> list[dict]:
    raw = task.get("done_checks") or []
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return []
    return [c for c in raw if isinstance(c, dict)] if isinstance(raw, list) else []


def _top_gaps(gaps: list[dict], k: int = 3) -> set[str]:
    def _priority(g: dict) -> float:
        try:
            return float(g.get("priority") or 0.0)
        except (ValueError, TypeError):
            return 0.0

    ranked = sorted(gaps, key=_priority, reverse=True)
    return {str(g.get("skill", "")).strip().lower() for g in ranked[:k] if g.get("skill")}


def _allowlisted(target: str) -> bool:
    try:
        argv = tuple(shlex.split(target))
        return bool(argv and argv in ALLOWED_COMMANDS)
    except (ValueError, TypeError):
        return False


def check_brief(task: dict, goal: dict, gaps: list[dict]) -> dict[str, bool]:
    checks = _done_checks(task)
    kinds = [c.get("kind") for c in checks if isinstance(c, dict)]

    try:
        hours_per_week = float((goal or {}).get("hours_per_week") or DEFAULT_HOURS_PER_WEEK)
    except (ValueError, TypeError):
        hours_per_week = DEFAULT_HOURS_PER_WEEK

    raw_hours = task.get("hours")
    try:
        hours = float(raw_hours) if raw_hours is not None else None
    except (ValueError, TypeError):
        hours = None

    gap_skill = str(task.get("gap_skill") or "").strip().lower()

    return {
        "has_machine_check": any(bool(k and k != "self_report") for k in kinds),
        "self_report_at_most_once": kinds.count("self_report") <= 1,
        "hours_fit": hours is not None and hours <= 2 * hours_per_week,
        "targets_top_gap": bool(gap_skill and gap_skill in _top_gaps(gaps)),
        "brief_has_steps": bool(LIST_LINE.search(task.get("brief_md") or "")),
        "repo_name_valid": bool(REPO_NAME.match(task.get("repo_name") or "")),
        "command_allowlisted": all(
            _allowlisted(str(c.get("target") or "")) for c in checks if c.get("kind") == "command_passes"
        ),
    }


def score_all(db: DB) -> dict:
    tasks = db.all("SELECT * FROM tasks ORDER BY id")
    goal = db.get_json("goal", {})
    if not isinstance(goal, dict):
        goal = {}
    gaps = db.all("SELECT skill, priority FROM gaps")
    passes = {name: 0 for name in CHECKS}
    failures = []
    for t in tasks:
        result = check_brief(t, goal, gaps)
        for name, ok in result.items():
            passes[name] += int(ok)
        failed = [name for name, ok in result.items() if not ok]
        if failed:
            failures.append({"task_id": t.get("id"), "title": t.get("title"), "failed": failed})
    n = len(tasks)
    return {
        "tasks": n,
        "pass_rate": {name: round(passes[name] / n, 4) if n else None for name in CHECKS},
        "failures": failures,
    }
