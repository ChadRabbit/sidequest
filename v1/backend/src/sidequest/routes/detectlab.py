"""FastAPI routes for the bot-detection transparency lab."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from ..agents.detectlab import (
    BrowserChecks,
    HeaderEcho,
    ReportCard,
    record_headers,
    record_report,
    render_page,
    report_cards,
)
from ..pipeline import open_db

router = APIRouter(prefix="/api/detectlab", tags=["detectlab"])


@router.get("/page", response_class=HTMLResponse)
def page(label: str = "browser") -> HTMLResponse:
    return HTMLResponse(render_page(label))


@router.post("/report", response_model=ReportCard)
def report(checks: BrowserChecks, request: Request) -> ReportCard:
    db, _ = open_db()
    if not checks.user_agent:
        checks.user_agent = request.headers.get("user-agent", "")
    return record_report(db, checks)


@router.get("/echo", response_model=HeaderEcho)
@router.post("/echo", response_model=HeaderEcho)
def echo(request: Request, label: str = "default") -> HeaderEcho:
    db, _ = open_db()
    return record_headers(db, label, request.method, dict(request.headers))


@router.get("/cards")
def cards(label: str | None = None) -> dict[str, list[dict]]:
    db, _ = open_db()
    return {"cards": report_cards(db, label=label)}
