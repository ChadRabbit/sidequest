"""FastAPI router for LinkedIn post drafts."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..agents import posts
from ..llm import LLMError, for_agent
from ..pipeline import open_db

router = APIRouter(prefix="/api/posts", tags=["posts"])


class PostUpdate(BaseModel):
    status: str | None = None
    draft_md: str | None = None


@router.get("")
def list_posts():
    """List all posts joined with task title, newest first (hook_options parsed)."""
    db, _ = open_db()
    return posts.list_posts(db)


@router.post("/task/{task_id}")
def draft_post_for_task(task_id: int):
    """Draft a LinkedIn post for a task immediately."""
    db, settings = open_db()
    task = db.one("SELECT * FROM tasks WHERE id=?", task_id)
    if not task:
        raise HTTPException(status_code=404, detail=f"task {task_id} not found")
    llm = for_agent(settings, "posts")
    try:
        return posts.draft_for_task(db, llm, task_id)
    except LLMError as e:
        raise HTTPException(status_code=502, detail=str(e)) from e


@router.get("/{post_id}")
def get_post(post_id: int):
    """Get a single post by id."""
    db, _ = open_db()
    post = posts.get_post(db, post_id)
    if not post:
        raise HTTPException(status_code=404, detail=f"post {post_id} not found")
    return post


@router.patch("/{post_id}")
def update_post(post_id: int, body: PostUpdate):
    """Update a post's status and/or draft_md."""
    db, _ = open_db()
    posts.ensure_schema(db)
    existing = db.one("SELECT * FROM posts WHERE id=?", post_id)
    if not existing:
        raise HTTPException(status_code=404, detail=f"post {post_id} not found")

    if body.status is not None:
        try:
            posts.set_status(db, post_id, body.status)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

    if body.draft_md is not None:
        posts.update_draft(db, post_id, body.draft_md)

    return posts.get_post(db, post_id)
