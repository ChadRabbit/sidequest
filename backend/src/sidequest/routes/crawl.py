"""FastAPI router for polite crawler stats and host control."""

from __future__ import annotations

from fastapi import APIRouter

from ..agents import crawl
from ..pipeline import open_db

router = APIRouter(prefix="/api/crawl", tags=["crawl"])


@router.get("/stats")
def get_stats(days: int = 7) -> dict[str, dict]:
    db, _ = open_db()
    crawl.ensure_schema(db)
    return crawl.stats(db, days=days)


@router.post("/unblock/{host}")
def unblock_host(host: str) -> dict:
    db, _ = open_db()
    crawl.ensure_schema(db)
    return crawl.unblock(db, host)
