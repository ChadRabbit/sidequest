"""FastAPI routes for the doctor self-health and bug-tracking system."""

from __future__ import annotations

from typing import Literal
from fastapi import APIRouter, HTTPException

from ..agents.doctor import (
    BugOut,
    HealthReport,
    check_health,
    close_bug,
    ensure_schema,
    list_bugs,
    sync_bugs,
)
from ..pipeline import open_db

router = APIRouter(prefix="/api/doctor", tags=["doctor"])


@router.get("/health", response_model=HealthReport)
def health() -> HealthReport:
    db, settings = open_db()
    ensure_schema(db)
    sync_bugs(db, settings)
    return check_health(db, settings)


@router.get("/bugs", response_model=list[BugOut])
def bugs(status: Literal["open", "fixed"] | None = None) -> list[dict]:
    db, settings = open_db()
    ensure_schema(db)
    sync_bugs(db, settings)
    return list_bugs(db, status=status)


@router.post("/bugs/{bug_id}/close", response_model=BugOut)
def close(bug_id: int) -> dict:
    db, _ = open_db()
    ensure_schema(db)
    bug = close_bug(db, bug_id)
    if bug is None:
        raise HTTPException(status_code=404, detail="Bug not found")
    return bug
