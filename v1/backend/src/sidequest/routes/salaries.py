"""FastAPI routes for salary benchmarks & disclosures."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from ..agents.salaries import (
    aggregate_salaries,
    ensure_schema,
    query_salary_rows,
    run,
    summarize_by_group,
)
from ..llm import LLMError
from ..net import UnsafeURL
from ..pipeline import open_db

router = APIRouter(prefix="/api/salaries", tags=["salaries"])


@router.get("/summary")
def get_summary(
    source: str | None = None,
    company: str | None = None,
    title: str | None = None,
    state: str | None = None,
):
    db, _ = open_db()
    ensure_schema(db)
    return aggregate_salaries(
        db,
        source=source,
        company=company,
        title_query=title,
        state=state,
    )


@router.get("/groups")
def get_groups(
    by: str = "company",
    source: str | None = None,
    title: str | None = None,
    min_n: int = 1,
):
    db, _ = open_db()
    ensure_schema(db)
    try:
        return summarize_by_group(
            db,
            group_by=by,
            source=source,
            title_query=title,
            min_n=min_n,
        )
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@router.get("/records")
def get_records(
    source: str | None = None,
    company: str | None = None,
    title: str | None = None,
    state: str | None = None,
    limit: int = 100,
):
    db, _ = open_db()
    ensure_schema(db)
    rows = query_salary_rows(
        db,
        source=source,
        company=company,
        title_query=title,
        state=state,
        limit=limit,
    )
    return {"n": len(rows), "items": rows}


@router.get("/bls")
def get_bls(soc: str = "15-1252"):
    db, _ = open_db()
    ensure_schema(db)
    benchmark = db.one("SELECT * FROM salaries_bls WHERE soc_code = ?", soc)
    return {"soc_code": soc, "benchmark": benchmark}


@router.post("/refresh")
def post_refresh():
    db, settings = open_db()
    ensure_schema(db)
    try:
        summary = run(db, settings)
        return {"summary": summary, **aggregate_salaries(db)}
    except LLMError as e:
        raise HTTPException(502, str(e)) from e
    except UnsafeURL as e:
        raise HTTPException(400, str(e)) from e
