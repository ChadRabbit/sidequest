"""FastAPI router for read-first articles."""

from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException

from ..agents import articles
from ..llm import LLMError, for_agent
from ..pipeline import open_db

router = APIRouter(prefix="/api/articles", tags=["articles"])


@router.get("")
def list_articles(task_id: int | None = None):
    db, _ = open_db()
    return articles.list_articles(db, task_id=task_id)


@router.post("/task/{task_id}")
def regenerate_article_for_task(task_id: int):
    db, settings = open_db()
    task = db.one("SELECT * FROM tasks WHERE id=?", task_id)
    if not task:
        raise HTTPException(status_code=404, detail=f"task {task_id} not found")
    if isinstance(task.get("done_checks"), str):
        try:
            task["done_checks"] = json.loads(task["done_checks"])
        except Exception:
            pass
    llm = for_agent(settings, "articles")
    try:
        return articles.write_primer(db, llm, task)
    except LLMError as e:
        raise HTTPException(status_code=502, detail=str(e)) from e


@router.get("/{article_id}")
def get_article(article_id: int):
    db, _ = open_db()
    art = articles.get_article(db, article_id)
    if not art:
        raise HTTPException(status_code=404, detail=f"article {article_id} not found")
    return art
