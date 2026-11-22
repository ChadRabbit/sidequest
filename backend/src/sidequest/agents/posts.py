"""LinkedIn post drafts for shipped, verified work.

When a task is verified, drafts a concrete, first-person LinkedIn post
grounded in what was actually built, real engineering decisions, and notes.
Never publishes: drafts only.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field, field_validator

from ..config import Settings
from ..db import DB, now
from ..llm import LLM, for_agent

SCHEMA = """
CREATE TABLE IF NOT EXISTS posts (
  id INTEGER PRIMARY KEY,
  task_id INTEGER UNIQUE,
  draft_md TEXT,
  hook_options TEXT,
  status TEXT DEFAULT 'draft',
  created_at TEXT,
  updated_at TEXT
);
"""

STATUSES = ("draft", "posted", "discarded")

SYSTEM_PROMPT = (
    "You draft LinkedIn posts for a software engineer pivoting careers to AI / Forward Deployed Engineering. "
    "Write as an engineer sharing real work, first person, concrete: what they built, "
    "one real engineering decision or problem they hit (only from the notes/checks; if none, "
    "leave a clearly marked [add the hard part here] placeholder rather than inventing one), "
    "and what they'd do next. "
    "No hashtags walls (max 3), no emoji, no 'I\\'m thrilled to announce', no made-up metrics. "
    "Provide 3 different opening hook options and a post body of 150-250 words in markdown."
)


def ensure_schema(db: DB) -> None:
    """Ensure the posts table exists."""
    with db.conn() as c:
        c.executescript(SCHEMA)


class Post(BaseModel):
    hook_options: list[str] = Field(
        default_factory=list,
        description="3 different opening lines for the LinkedIn post",
    )
    draft_md: str = Field(
        description="Markdown post body (150-250 words), concrete, first person",
    )

    @field_validator("hook_options", mode="before")
    @classmethod
    def _ensure_list_strings(cls, v: Any) -> list[str]:
        if isinstance(v, list):
            return [str(item) for item in v]
        if isinstance(v, str):
            try:
                parsed = json.loads(v)
                if isinstance(parsed, list):
                    return [str(item) for item in parsed]
            except Exception:
                pass
            return [v]
        return []


def _format_post(row: dict) -> dict:
    d = dict(row)
    hooks = d.get("hook_options")
    if isinstance(hooks, str):
        try:
            d["hook_options"] = json.loads(hooks)
        except Exception:
            d["hook_options"] = []
    elif not isinstance(hooks, list):
        d["hook_options"] = []
    return d


def get_post(db: DB, post_id: int) -> dict | None:
    ensure_schema(db)
    row = db.one(
        "SELECT p.*, t.title AS task_title "
        "FROM posts p LEFT JOIN tasks t ON p.task_id = t.id "
        "WHERE p.id=?",
        post_id,
    )
    return _format_post(row) if row else None


def list_posts(db: DB) -> list[dict]:
    ensure_schema(db)
    rows = db.all(
        "SELECT p.*, t.title AS task_title "
        "FROM posts p LEFT JOIN tasks t ON p.task_id = t.id "
        "ORDER BY p.id DESC"
    )
    return [_format_post(r) for r in rows]


def draft_for_task(db: DB, llm: LLM, task_id: int) -> dict:
    ensure_schema(db)
    task = db.one("SELECT * FROM tasks WHERE id=?", task_id)
    if not task:
        raise ValueError(f"task {task_id} not found")

    done_checks = task.get("done_checks")
    if isinstance(done_checks, str):
        try:
            done_checks = json.loads(done_checks)
        except Exception:
            done_checks = []

    notes_rows = db.all(
        "SELECT detail, at FROM task_events WHERE task_id=? AND kind='note' ORDER BY at ASC, id ASC",
        task_id,
    )
    notes = [r["detail"] for r in notes_rows if r.get("detail")]

    goal = db.get_json("goal", {})
    target_role = goal.get("target_role") if isinstance(goal, dict) else ""

    # Check if articles table exists in sqlite_master
    has_articles = db.one("SELECT name FROM sqlite_master WHERE type='table' AND name='articles'") is not None
    article_title = None
    if has_articles:
        art = db.one("SELECT title FROM articles WHERE task_id=?", task_id)
        if art:
            article_title = art.get("title")

    notes_text = (
        "\n".join(f"- {n}" for n in notes)
        if notes
        else "None (leave [add the hard part here] placeholder if no engineering challenge is documented)"
    )

    prompt = (
        f"Task #{task_id}: {task.get('title')}\n"
        f"Target Role: {target_role or 'Not specified'}\n"
        f"Gap Skill: {task.get('gap_skill') or 'None'}\n"
        f"Why Now: {task.get('why_now') or 'None'}\n"
        f"Brief:\n{task.get('brief_md') or 'None'}\n"
        f"Repository Path: {task.get('repo_path') or 'None'}\n"
        f"URL: {task.get('url') or 'None'}\n"
        f"Done Checks with Pass Details:\n{json.dumps(done_checks, indent=2)}\n"
        f"Engineering Notes / Problem Log:\n{notes_text}\n"
        f"Read-First Article Title: {article_title or 'None'}\n\n"
        "Draft a LinkedIn post matching all instructions in the system prompt."
    )

    out = llm.structured(system=SYSTEM_PROMPT, prompt=prompt, schema=Post)

    now_str = now()
    hooks_json = json.dumps(out.hook_options)

    db.run(
        "INSERT INTO posts(task_id, draft_md, hook_options, status, created_at, updated_at) "
        "VALUES(?, ?, ?, 'draft', ?, ?) "
        "ON CONFLICT(task_id) DO UPDATE SET "
        "draft_md=excluded.draft_md, "
        "hook_options=excluded.hook_options, "
        "status='draft', "
        "updated_at=excluded.updated_at",
        task_id,
        out.draft_md,
        hooks_json,
        now_str,
        now_str,
    )

    row = db.one(
        "SELECT p.*, t.title AS task_title "
        "FROM posts p LEFT JOIN tasks t ON p.task_id = t.id "
        "WHERE p.task_id=?",
        task_id,
    )
    return _format_post(row) if row else {}


def set_status(db: DB, post_id: int, status: str) -> dict | None:
    ensure_schema(db)
    if status not in STATUSES:
        raise ValueError(f"invalid status '{status}', must be one of {STATUSES}")
    row = db.one("SELECT * FROM posts WHERE id=?", post_id)
    if not row:
        return None
    db.run("UPDATE posts SET status=?, updated_at=? WHERE id=?", status, now(), post_id)
    return get_post(db, post_id)


def update_draft(db: DB, post_id: int, draft_md: str) -> dict | None:
    ensure_schema(db)
    row = db.one("SELECT * FROM posts WHERE id=?", post_id)
    if not row:
        return None
    db.run("UPDATE posts SET draft_md=?, updated_at=? WHERE id=?", draft_md, now(), post_id)
    return get_post(db, post_id)


def run(db: DB, settings: Settings, llm: LLM | None = None) -> str:
    """Draft posts for verified tasks that don't have one yet (max 3 per run)."""
    ensure_schema(db)
    tasks = db.all(
        "SELECT id, title FROM tasks "
        "WHERE status='verified' AND id NOT IN (SELECT task_id FROM posts) "
        "ORDER BY COALESCE(verified_at, created_at) DESC, id ASC "
        "LIMIT 3"
    )
    if not tasks:
        return "posts: no new verified tasks to draft"

    agent_llm = llm if llm is not None else for_agent(settings, "posts")
    drafted = 0
    for t in tasks:
        draft_for_task(db, agent_llm, t["id"])
        drafted += 1

    return f"posts: drafted {drafted} posts for verified tasks"
