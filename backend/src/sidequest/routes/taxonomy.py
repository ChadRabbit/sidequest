"""REST routes for skill taxonomy and normalisation."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..agents import taxonomy
from ..llm import LLMError
from ..pipeline import open_db

router = APIRouter(prefix="/api/taxonomy", tags=["taxonomy"])


class MergeBody(BaseModel):
    alias: str = Field(min_length=1, description="Raw alias or skill name to merge")
    canon: str = Field(min_length=1, description="Canonical skill name target")


@router.get("/canon")
def list_canon(kind: str | None = None) -> list[dict]:
    """List canonical skills, optionally filtered by kind (tech|practice|soft|domain)."""
    db, _ = open_db()
    return taxonomy.list_canons(db, kind=kind)


@router.get("/pending")
def list_pending() -> list[dict]:
    """List pending alias suggestions awaiting review."""
    db, _ = open_db()
    return taxonomy.list_pending(db)


@router.post("/merge")
def merge(body: MergeBody) -> dict:
    """Merge an alias into a canonical skill."""
    db, _ = open_db()
    alias = body.alias.strip()
    canon = body.canon.strip()
    if not alias or not canon:
        raise HTTPException(400, "alias and canon must not be empty")
    try:
        return taxonomy.merge_skills(db, alias, canon)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except LLMError as e:
        raise HTTPException(502, str(e)) from e
