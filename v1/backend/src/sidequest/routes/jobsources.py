"""FastAPI routes for free job sources and ATS detection."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..agents import jobsources
from ..llm import LLMError
from ..pipeline import open_db

router = APIRouter(prefix="/api/jobsources", tags=["jobsources"])


class CompanyBody(BaseModel):
    company: str = Field(min_length=1, description="Company name to detect or add")


@router.get("/status")
def status() -> dict[str, Any]:
    """Get last run counts plus job source attribution links."""
    db, settings = open_db()
    jobsources.ensure_schema(db)
    attribution = jobsources.get_attribution(db)
    last_run = db.get_json("jobsources_last_run") or {}
    counts = last_run.get("counts", {})
    inserted = last_run.get("inserted", 0)
    return {
        "status": "ok",
        "attribution": attribution,
        "last_run": last_run,
        "counts": counts,
        "inserted": inserted,
    }


@router.post("/refresh")
def refresh() -> dict[str, Any]:
    """Run job sources aggregation immediately."""
    db, settings = open_db()
    jobsources.ensure_schema(db)
    try:
        summary = jobsources.run(db, settings)
    except LLMError as e:
        raise HTTPException(status_code=502, detail=str(e)) from e
    return {"status": "ok", "summary": summary}


@router.post("/detect")
def detect(body: CompanyBody) -> dict[str, Any]:
    """Detect ATS used by a company."""
    db, settings = open_db()
    jobsources.ensure_schema(db)
    try:
        result = jobsources.detect_ats(db, body.company, settings)
    except LLMError as e:
        raise HTTPException(status_code=502, detail=str(e)) from e
    if result is None:
        return {"detected": None, "board": None, "slug": None, "jobs": 0}
    return {"detected": result, **result}


@router.post("/add")
def add(body: CompanyBody) -> dict[str, Any]:
    """Detect ATS and add to config if greenhouse/lever/ashby."""
    db, settings = open_db()
    jobsources.ensure_schema(db)
    try:
        result = jobsources.add_company(db, body.company, settings)
    except LLMError as e:
        raise HTTPException(status_code=502, detail=str(e)) from e
    if result is None:
        return {"added": None, "board": None, "slug": None, "jobs": 0}
    return {"added": result, **result}
