"""The "Read first" articles agent.

Writes a practical, grounded primer for a task before the engineer starts building,
so they can dive straight in without scouring documentation and search engines.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field, field_validator

from ..config import Settings
from ..db import DB, now
from ..llm import LLM, for_agent
from .core import url_is_live

SCHEMA = """
CREATE TABLE IF NOT EXISTS articles (
  id INTEGER PRIMARY KEY,
  task_id INTEGER,
  title TEXT,
  reading_minutes INTEGER,
  body_md TEXT,
  sources TEXT,
  created_at TEXT
);
"""


def ensure_schema(db: DB) -> None:
    with db.conn() as c:
        c.executescript(SCHEMA)


class Source(BaseModel):
    title: str
    url: str
    why: str


class Article(BaseModel):
    title: str
    reading_minutes: int = Field(default=10, ge=5, le=15)
    body_md: str
    further_reading: list[Source] = Field(default_factory=list, max_length=5)

    @field_validator("reading_minutes", mode="before")
    @classmethod
    def _clamp_reading_minutes(cls, v: Any) -> Any:
        try:
            val = int(v)
            return max(5, min(15, val))
        except (ValueError, TypeError):
            return v

    @field_validator("further_reading", mode="before")
    @classmethod
    def _slice_further_reading(cls, v: Any) -> Any:
        if isinstance(v, list) and len(v) > 5:
            return v[:5]
        return v


def write_primer(db: DB, llm: LLM, task: dict) -> dict:
    ensure_schema(db)
    gap_skill = task.get("gap_skill") or ""
    goal = db.get_json("goal")

    skill_row = (
        db.one("SELECT level, evidence FROM skills WHERE lower(skill)=lower(?)", gap_skill)
        if gap_skill
        else None
    )
    user_skill_level = skill_row.get("level", "none") if skill_row else "none"

    gap_row = (
        db.one("SELECT demand, have, priority, why FROM gaps WHERE lower(skill)=lower(?)", gap_skill)
        if gap_skill
        else None
    )
    demand = gap_row.get("demand") if gap_row else None

    context = {
        "task": {
            "id": task.get("id"),
            "title": task.get("title"),
            "gap_skill": gap_skill,
            "why_now": task.get("why_now"),
            "brief_md": task.get("brief_md"),
            "hours": task.get("hours"),
        },
        "goal": goal,
        "user_skill_level": user_skill_level,
        "demand": demand,
        "gap": gap_row,
    }

    system_prompt = (
        "You are a technical mentor writing a practical primer (800-1500 words, markdown) for an experienced software engineer:\n"
        "1) why this skill matters for the target role (use the demand number if given),\n"
        "2) the core concepts in plain words,\n"
        "3) one small worked example (code where it helps),\n"
        "4) common mistakes,\n"
        "5) how it maps onto the task's steps,\n"
        "6) a short 'before you start' checklist.\n"
        "No fluff, no motivational filler. "
        "further_reading: only official documentation or well-known canonical pages it is confident exist; empty list if unsure."
    )

    prompt = json.dumps(context, indent=2)
    article_obj = llm.structured(system_prompt, prompt, Article, effort="medium")

    verified_sources: list[dict[str, Any]] = []
    for s in article_obj.further_reading:
        ok, _ = url_is_live(s.url)
        if ok:
            src_data = s.model_dump()
            src_data["verified"] = True
            verified_sources.append(src_data)

    created_at = now()
    sources_json = json.dumps(verified_sources)
    article_id = db.run(
        "INSERT INTO articles(task_id, title, reading_minutes, body_md, sources, created_at) "
        "VALUES(?, ?, ?, ?, ?, ?)",
        task.get("id"),
        article_obj.title,
        article_obj.reading_minutes,
        article_obj.body_md,
        sources_json,
        created_at,
    )

    return {
        "id": article_id,
        "task_id": task.get("id"),
        "title": article_obj.title,
        "reading_minutes": article_obj.reading_minutes,
        "body_md": article_obj.body_md,
        "sources": verified_sources,
        "created_at": created_at,
    }


def get_for_task(db: DB, task_id: int) -> dict | None:
    ensure_schema(db)
    row = db.one("SELECT * FROM articles WHERE task_id=? ORDER BY id DESC LIMIT 1", task_id)
    if not row:
        return None
    res = dict(row)
    if isinstance(res.get("sources"), str):
        try:
            res["sources"] = json.loads(res["sources"])
        except Exception:
            res["sources"] = []
    elif res.get("sources") is None:
        res["sources"] = []
    return res


def get_article(db: DB, article_id: int) -> dict | None:
    ensure_schema(db)
    row = db.one("SELECT * FROM articles WHERE id=?", article_id)
    if not row:
        return None
    res = dict(row)
    if isinstance(res.get("sources"), str):
        try:
            res["sources"] = json.loads(res["sources"])
        except Exception:
            res["sources"] = []
    elif res.get("sources") is None:
        res["sources"] = []
    return res


def list_articles(db: DB, task_id: int | None = None) -> list[dict]:
    ensure_schema(db)
    if task_id is not None:
        rows = db.all("SELECT * FROM articles WHERE task_id=? ORDER BY id DESC", task_id)
    else:
        rows = db.all("SELECT * FROM articles ORDER BY id DESC")
    out = []
    for r in rows:
        item = dict(r)
        if isinstance(item.get("sources"), str):
            try:
                item["sources"] = json.loads(item["sources"])
            except Exception:
                item["sources"] = []
        elif item.get("sources") is None:
            item["sources"] = []
        out.append(item)
    return out


def run(db: DB, settings: Settings, llm: LLM | None = None) -> str:
    ensure_schema(db)
    task = db.active_task()
    if not task:
        return "no task"
    if get_for_task(db, task["id"]):
        return "article exists"
    llm_instance = llm or for_agent(settings, "articles")
    article = write_primer(db, llm_instance, task)
    return f"article written: {article['title']}"
