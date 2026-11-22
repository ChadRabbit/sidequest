"""MCP server so any coding agent (Claude Code, Cursor, Codex...) can talk to Sidequest from the editor.

Register with Claude Code:
  claude mcp add sidequest -- uv --directory ~/workplace/sidequest/backend run sidequest mcp
"""

from __future__ import annotations

import json

from mcp.server.mcpserver import MCPServer

from .agents import core
from .llm import for_agent
from .pipeline import open_db

server = MCPServer(
    name="sidequest",
    instructions="Sidequest tracks the user's current learning project. Call get_current_task when they ask "
    "what to work on; call log_progress after meaningful progress; call submit_for_verification when they say it's done.",
)


@server.tool()
def get_current_task() -> str:
    """The user's active Sidequest task: brief, why it was picked, and the checks that decide it's done."""
    db, _ = open_db()
    t = db.active_task()
    if not t:
        return "No active task. Open the Sidequest UI or run `sidequest daily` to get one."
    return json.dumps({k: t[k] for k in ("id", "title", "status", "why_now", "hours", "repo_path", "brief_md", "done_checks")},
                      indent=1)


@server.tool()
def log_progress(note: str) -> str:
    """Append a short progress note to the active task (what was built, what broke, what's next)."""
    db, _ = open_db()
    t = db.active_task()
    if not t:
        return "No active task."
    if t["status"] == "todo":
        db.run("UPDATE tasks SET status='doing', started_at=datetime('now') WHERE id=?", t["id"])
    db.task_event(t["id"], "note", note)
    return f"Logged on task {t['id']}."


@server.tool()
def submit_for_verification(url: str | None = None) -> str:
    """Run the Verifier on the active task now. Pass the deployed URL if the task needs one."""
    db, _ = open_db()
    t = db.active_task()
    if not t:
        return "No active task."
    if url:
        db.run("UPDATE tasks SET url=? WHERE id=?", url, t["id"])
        t = db.active_task()
    return json.dumps(core.verify_task(db, t), indent=1)


@server.tool()
def get_skill_gaps() -> str:
    """The user's ranked skill gaps against job postings for their target role."""
    db, _ = open_db()
    return json.dumps(db.all("SELECT skill,demand,have,why FROM gaps ORDER BY priority DESC"), indent=1)


@server.tool()
def ask_advisor(question: str) -> str:
    """Ask the Sidequest advisor a question about the plan, the task or the target role."""
    db, settings = open_db()
    return core.chat(db, for_agent(settings, "advisor"), question)


@server.tool()
def get_reading() -> str:
    """The "read first" primer Sidequest wrote for the active task (markdown), if any."""
    db, _ = open_db()
    t = db.active_task()
    if not t:
        return "No active task."
    row = db.one("SELECT title, body_md, sources FROM articles WHERE task_id=? ORDER BY id DESC LIMIT 1", t["id"]) \
        if db.one("SELECT 1 FROM sqlite_master WHERE name='articles'") else None
    return f"# {row['title']}\n\n{row['body_md']}" if row else "No primer yet for this task."


@server.tool()
def get_job_matches(verdict: str = "apply", limit: int = 10) -> str:
    """Job postings matched to the user (verdict: apply | stretch | skip). Sidequest never applies on their behalf."""
    db, _ = open_db()
    if not db.one("SELECT 1 FROM sqlite_master WHERE name='job_matches'"):
        return "Job matching is not set up yet."
    rows = db.all("SELECT p.company, p.title, p.location, p.url, m.fit, m.verdict, m.missing FROM job_matches m "
                  "JOIN postings p ON p.id=m.posting_id WHERE m.verdict=? ORDER BY m.fit DESC LIMIT ?", verdict, limit)
    return json.dumps(rows, indent=1)


@server.tool()
def get_learning_plan() -> str:
    """Recommended courses, certifications and exams, ranked by impact on the user's goal."""
    db, _ = open_db()
    if not db.one("SELECT 1 FROM sqlite_master WHERE name='learning_recs'"):
        return "No learning plan yet."
    recs = db.all("SELECT kind, title, provider, cost, hours, impact, why, status FROM learning_recs "
                  "WHERE status != 'dismissed' ORDER BY impact DESC")
    return json.dumps({"summary": (db.get_json("learning_summary") or {}).get("summary", ""), "recs": recs}, indent=1)


def main() -> None:
    server.run()
