"""REST routes for job fit, application kits and the application tracker. Never submits anything."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..agents import jobs
from ..llm import LLMError, for_agent
from ..pipeline import open_db

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


class StatusBody(BaseModel):
    status: str
    notes: str | None = None


@router.get("")
def list_jobs(verdict: str | None = None, limit: int = 50) -> list[dict]:
    db, _ = open_db()
    return jobs.list_jobs(db, verdict=verdict or None, limit=limit)


@router.get("/applications")
def list_applications() -> list[dict]:
    db, _ = open_db()
    return jobs.list_applications(db)


@router.post("/score")
def score() -> dict:
    db, settings = open_db()
    try:
        n = jobs.score_postings(db, for_agent(settings, "jobs"))
    except LLMError as e:
        raise HTTPException(502, str(e)) from e
    return {"scored": n}


@router.post("/{posting_id}/kit")
def prepare_kit(posting_id: str) -> dict:
    db, settings = open_db()
    if not db.one("SELECT id FROM postings WHERE id=?", posting_id):
        raise HTTPException(404, f"posting {posting_id} not found")
    try:
        return jobs.prepare_kit(db, for_agent(settings, "jobs"), posting_id)
    except LLMError as e:
        raise HTTPException(502, str(e)) from e


@router.patch("/{posting_id}/application")
def set_status(posting_id: str, body: StatusBody) -> dict:
    db, _ = open_db()
    try:
        return jobs.set_status(db, posting_id, body.status, body.notes)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
