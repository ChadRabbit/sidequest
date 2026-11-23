"""REST routes for the preparation strategy engine (catalog, plan, readiness, progress, weekly review)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..agents import prep
from ..llm import LLMError, for_agent
from ..pipeline import open_db

router = APIRouter(prefix="/api/prep", tags=["prep"])


class ProgressIn(BaseModel):
    resource_id: int
    kind: str
    hours: float | None = Field(default=None, ge=0)
    score: float | None = None
    note: str = ""


@router.get("/plan")
def get_plan() -> dict:
    db, _ = open_db()
    prep.ensure_schema(db)
    plan = prep.latest_plan(db)
    return {"plan": plan, "this_week": prep.this_week(plan) if plan else None, "history": prep.plan_history(db)}


@router.post("/plan")
def replan() -> dict:
    db, settings = open_db()
    prep.ensure_schema(db)
    try:
        plan = prep.make_plan(db, for_agent(settings, "prep"), reason="requested")
    except LLMError as e:
        raise HTTPException(502, str(e)) from e
    return {"plan": plan, "this_week": prep.this_week(plan)}


@router.get("/readiness")
def get_readiness() -> dict:
    db, _ = open_db()
    prep.ensure_schema(db)
    return prep.readiness(db)


@router.get("/resources")
def get_resources(skill: str | None = None) -> list[dict]:
    db, _ = open_db()
    return prep.list_resources(db, skill)


@router.post("/progress")
def post_progress(body: ProgressIn) -> dict:
    db, _ = open_db()
    try:
        pid = prep.log_progress(db, body.resource_id, body.kind, body.hours, body.score, body.note)
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return {"id": pid}


@router.post("/review")
def post_review() -> dict:
    db, settings = open_db()
    prep.ensure_schema(db)
    try:
        return prep.weekly_review(db, for_agent(settings, "prep"))
    except LLMError as e:
        raise HTTPException(502, str(e)) from e
