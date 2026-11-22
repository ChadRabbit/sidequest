"""REST routes for learning recommendations."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..agents import learning
from ..llm import LLMError, for_agent
from ..pipeline import open_db

router = APIRouter(prefix="/api/learning", tags=["learning"])


class StatusUpdate(BaseModel):
    status: str


@router.get("")
def get_learning() -> dict:
    db, _ = open_db()
    learning.ensure_schema(db)
    summary_data = db.get_json("learning_summary") or {}
    summary = summary_data.get("summary", "") if isinstance(summary_data, dict) else ""
    recs = db.all(
        "SELECT * FROM learning_recs ORDER BY "
        "CASE status "
        "WHEN 'in_progress' THEN 1 "
        "WHEN 'planned' THEN 2 "
        "WHEN 'suggested' THEN 3 "
        "WHEN 'done' THEN 4 "
        "WHEN 'dismissed' THEN 5 "
        "ELSE 6 END, "
        "impact DESC, id ASC"
    )
    return {"summary": summary, "recs": recs}


@router.patch("/{rec_id}")
def update_status(rec_id: int, body: StatusUpdate) -> dict:
    db, _ = open_db()
    learning.ensure_schema(db)
    try:
        rec = learning.set_status(db, rec_id, body.status)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    if not rec:
        raise HTTPException(404, f"learning recommendation {rec_id} not found")
    return rec


@router.post("/refresh")
def refresh() -> dict:
    db, settings = open_db()
    try:
        return learning.recommend(db, for_agent(settings, "learning"))
    except LLMError as e:
        raise HTTPException(502, str(e)) from e
