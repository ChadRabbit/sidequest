"""FastAPI routes for DOM jobs extraction."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from ..agents import domjobs
from ..llm import LLMError
from ..pipeline import open_db

router = APIRouter(prefix="/api/domjobs", tags=["domjobs"])


@router.get("/runs")
def get_runs() -> dict[str, Any]:
    db, settings = open_db()
    domjobs.ensure_schema(db)
    return {"runs": db.all("SELECT * FROM domjobs_runs ORDER BY id DESC LIMIT 50")}


@router.get("/recipes")
def get_recipes() -> dict[str, Any]:
    db, settings = open_db()
    domjobs.ensure_schema(db)
    return {"recipes": db.all("SELECT * FROM domjobs_recipes ORDER BY host")}


@router.delete("/recipes/{host}")
def delete_recipe(host: str) -> dict[str, Any]:
    db, settings = open_db()
    domjobs.ensure_schema(db)
    db.run("DELETE FROM domjobs_recipes WHERE host=?", host)
    return {"deleted": host}


@router.post("/run")
def run_extractor() -> dict[str, Any]:
    db, settings = open_db()
    domjobs.ensure_schema(db)
    try:
        summary = domjobs.run(db, settings)
    except LLMError as e:
        raise HTTPException(status_code=502, detail=str(e)) from e
    return {"summary": summary}
