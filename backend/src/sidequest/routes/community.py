"""REST routes for community intelligence from Reddit and Telegram."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from ..agents import community
from ..llm import LLMError, for_agent
from ..pipeline import open_db

router = APIRouter(prefix="/api/community", tags=["community"])


@router.get("/status")
def get_status() -> dict:
    db, settings = open_db()
    community.ensure_schema(db)
    reddit_ok = community.reddit_is_configured()
    tg_ok = community.telegram_is_configured(settings)
    last_run = db.one("SELECT * FROM runs WHERE stage='community' ORDER BY id DESC LIMIT 1")
    raw_counts = db.one(
        "SELECT COUNT(*) as total, SUM(CASE WHEN processed=0 THEN 1 ELSE 0 END) as unprocessed FROM community_raw"
    )
    facts_count = db.one("SELECT COUNT(*) as total FROM community_facts")
    return {
        "sources": {
            "reddit": reddit_ok,
            "telegram": tg_ok,
        },
        "configured": {
            "reddit": reddit_ok,
            "telegram": tg_ok,
        },
        "last_run": last_run,
        "counts": {
            "raw": (raw_counts["total"] if raw_counts else 0) or 0,
            "unprocessed": (raw_counts["unprocessed"] if raw_counts and raw_counts["unprocessed"] is not None else 0) or 0,
            "facts": (facts_count["total"] if facts_count else 0) or 0,
        },
    }


@router.get("/salaries")
def get_salaries(role: str | None = None) -> list[dict]:
    db, _ = open_db()
    return community.salaries(db, role_like=role)


@router.get("/courses")
def get_courses() -> list[dict]:
    db, _ = open_db()
    return community.courses(db)


@router.get("/interviews")
def get_interviews(company: str | None = None) -> list[dict]:
    db, _ = open_db()
    return community.interview_notes(db, company=company)


@router.get("/questions")
def get_questions() -> list[dict]:
    db, _ = open_db()
    return community.questions(db)


@router.post("/refresh")
def refresh() -> dict:
    db, settings = open_db()
    try:
        summary = community.run(db, settings, for_agent(settings, "community"))
        return {"status": "ok", "summary": summary}
    except LLMError as e:
        raise HTTPException(502, str(e)) from e
