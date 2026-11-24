"""REST routes for AI news."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..agents import news
from ..llm import LLMError
from ..pipeline import open_db

router = APIRouter(prefix="/api/news", tags=["news"])

VALID_STATUSES = {"new", "saved", "read", "dismissed"}


class StatusUpdate(BaseModel):
    status: str


@router.get("")
def get_news() -> dict:
    db, _ = open_db()
    news.ensure_schema(db)
    items = news.get_picks(db, limit=10)
    errors = db.get_json("news_errors") or []
    return {"items": items, "errors": errors}


@router.patch("/{item_id}")
def update_item_status(item_id: str, body: StatusUpdate) -> dict:
    if body.status not in VALID_STATUSES:
        raise HTTPException(
            status_code=400,
            detail=f"invalid status {body.status}; must be one of {sorted(VALID_STATUSES)}",
        )
    db, _ = open_db()
    news.ensure_schema(db)
    item = db.one("SELECT * FROM news_items WHERE id=?", item_id)
    if not item:
        raise HTTPException(status_code=404, detail=f"news item {item_id} not found")
    db.run("UPDATE news_items SET status=? WHERE id=?", body.status, item_id)
    updated = db.one("SELECT * FROM news_items WHERE id=?", item_id)
    return updated


@router.post("/refresh")
def refresh() -> dict:
    db, settings = open_db()
    news.ensure_schema(db)
    try:
        summary = news.run(db, settings)
        items = news.get_picks(db, limit=10)
        errors = db.get_json("news_errors") or []
        return {"summary": summary, "items": items, "errors": errors}
    except LLMError as e:
        raise HTTPException(status_code=502, detail=str(e)) from e
