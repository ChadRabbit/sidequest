"""Jobs: fit scoring, tailored application kits and an application tracker.

Never submits anything anywhere: the user opens the apply URL and applies themselves.
"""

from __future__ import annotations

import json
from typing import Literal

from pydantic import BaseModel, Field

from ..config import Settings
from ..db import DB, now
from ..llm import LLM, for_agent

SCHEMA = """
CREATE TABLE IF NOT EXISTS job_matches (
  posting_id TEXT PRIMARY KEY, fit REAL NOT NULL, verdict TEXT NOT NULL,
  reasons TEXT NOT NULL, missing TEXT NOT NULL, scored_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS applications (
  id INTEGER PRIMARY KEY, posting_id TEXT NOT NULL UNIQUE, status TEXT NOT NULL,
  resume_bullets_md TEXT, cover_note_md TEXT, talking_points_md TEXT, notes TEXT,
  applied_at TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
"""

STATUSES = ("saved", "preparing", "applied", "interview", "offer", "rejected", "withdrawn")
VERDICTS = ("apply", "stretch", "skip")
TEXT_CHARS = 1500


def ensure_schema(db: DB) -> None:
    with db.conn() as c:
        c.executescript(SCHEMA)


class Match(BaseModel):
    posting_id: str
    fit: float = Field(description="0..1, how well the user fits this posting today")
    verdict: Literal["apply", "stretch", "skip"]
    reasons: list[str] = Field(description="at most 4 concrete reasons tied to the input")
    missing: list[str] = Field(description="at most 5 required skills the user lacks")


class Matches(BaseModel):
    matches: list[Match]


class Kit(BaseModel):
    resume_bullets_md: str
    cover_note_md: str = Field(description="max 150 words, plain and specific, no cliches")
    talking_points_md: str


SCORE_SYSTEM = """You score job postings for one person. Use only the profile, goal, skills and postings given.
For each posting return: fit (0..1), verdict (apply = qualified now, stretch = reachable with a gap or one level up,
skip = poor fit), up to 4 concrete reasons citing their real skills or the posting, and up to 5 required skills they lack.
Be strict and realistic about seniority: a staff/principal/lead role for someone with ~3 years of experience is a
"stretch" or "skip", not "apply". If the goal notes give location or remote limits, a posting that breaks them is "skip".
Only return posting_ids from the input. If you are unsure about a skill, list it as missing rather than assuming it."""

KIT_SYSTEM = """You prepare an application kit for one job posting. The user will apply themselves.
Tailor everything to this posting. The profile, the skills with their evidence and the verified projects are the ONLY
allowed source of claims. NEVER invent experience, employers, titles, numbers, metrics or skills that are not in the input.
When the posting asks for something the input doesn't show, say what the user should add or build instead of faking it.
resume_bullets_md: 4-6 markdown bullets. cover_note_md: at most 150 words, plain and specific, no cliches
("passionate", "rockstar", "I am writing to"). talking_points_md: markdown bullets for an interview, including how to
address the gaps honestly."""


def _profile_context(db: DB) -> dict:
    goal = db.get_json("goal", {}) or {}
    return {
        "profile": db.get_json("profile", {}) or {},
        "goal": {"target_role": goal.get("target_role"), "notes": goal.get("notes")},
        "skills": db.all("SELECT skill, level FROM skills ORDER BY skill"),
    }


def _posting_brief(p: dict) -> dict:
    return {
        "id": p["id"],
        "company": p["company"],
        "title": p["title"],
        "location": p["location"],
        "skills": json.loads(p["skills"]) if p.get("skills") else {},
        "text": (p.get("text") or "")[:TEXT_CHARS],
    }


def _upsert_match(db: DB, m: Match) -> None:
    db.run(
        "INSERT INTO job_matches(posting_id,fit,verdict,reasons,missing,scored_at) VALUES(?,?,?,?,?,?) "
        "ON CONFLICT(posting_id) DO UPDATE SET fit=excluded.fit, verdict=excluded.verdict, "
        "reasons=excluded.reasons, missing=excluded.missing, scored_at=excluded.scored_at",
        m.posting_id,
        min(1.0, max(0.0, m.fit)),
        m.verdict,
        json.dumps(m.reasons[:4]),
        json.dumps(m.missing[:5]),
        now(),
    )


def score_postings(db: DB, llm: LLM, limit: int = 20, batch: int = 5) -> int:
    ensure_schema(db)
    postings = db.all(
        "SELECT p.* FROM postings p LEFT JOIN job_matches m ON m.posting_id = p.id "
        "WHERE p.skills IS NOT NULL AND m.posting_id IS NULL ORDER BY p.fetched_at DESC LIMIT ?",
        limit,
    )
    ctx = _profile_context(db)
    scored = 0
    for i in range(0, len(postings), max(1, batch)):
        chunk = postings[i : i + max(1, batch)]
        ids = {p["id"] for p in chunk}
        prompt = json.dumps({**ctx, "postings": [_posting_brief(p) for p in chunk]}, indent=1)
        out = llm.structured(SCORE_SYSTEM, prompt, Matches)
        seen: set[str] = set()
        for m in out.matches:
            if m.posting_id in ids and m.posting_id not in seen:
                _upsert_match(db, m)
                seen.add(m.posting_id)
        scored += len(seen)
    return scored


def list_jobs(db: DB, verdict: str | None = None, limit: int = 50) -> list[dict]:
    ensure_schema(db)
    sql = (
        "SELECT p.id AS posting_id, p.board, p.company, p.title, p.url, p.location, "
        "m.fit, m.verdict, m.reasons, m.missing, m.scored_at, a.status AS application_status "
        "FROM job_matches m JOIN postings p ON p.id = m.posting_id "
        "LEFT JOIN applications a ON a.posting_id = p.id"
    )
    args: list = []
    if verdict:
        sql += " WHERE m.verdict = ?"
        args.append(verdict)
    sql += " ORDER BY m.fit DESC, p.fetched_at DESC LIMIT ?"
    args.append(limit)
    rows = db.all(sql, *args)
    for r in rows:
        r["reasons"] = json.loads(r["reasons"] or "[]")
        r["missing"] = json.loads(r["missing"] or "[]")
    return rows


def get_application(db: DB, posting_id: str) -> dict | None:
    ensure_schema(db)
    return db.one("SELECT * FROM applications WHERE posting_id=?", posting_id)


def list_applications(db: DB) -> list[dict]:
    ensure_schema(db)
    return db.all(
        "SELECT a.*, p.title, p.company, p.url FROM applications a "
        "LEFT JOIN postings p ON p.id = a.posting_id ORDER BY a.updated_at DESC, a.id DESC"
    )


def prepare_kit(db: DB, llm: LLM, posting_id: str) -> dict:
    ensure_schema(db)
    posting = db.one("SELECT * FROM postings WHERE id=?", posting_id)
    if not posting:
        raise KeyError(posting_id)
    verified = db.all(
        "SELECT title, gap_skill, url, repo_name, brief_md FROM tasks WHERE status='verified' ORDER BY id"
    )
    prompt = json.dumps(
        {
            "profile": db.get_json("profile", {}) or {},
            "skills_with_evidence": db.all("SELECT skill, level, evidence FROM skills ORDER BY skill"),
            "verified_projects": verified,
            "posting": {**_posting_brief(posting), "text": (posting.get("text") or "")[:4000]},
        },
        indent=1,
    )
    kit = llm.structured(KIT_SYSTEM, prompt, Kit)
    existing = get_application(db, posting_id)
    ts = now()
    if existing:
        status = existing["status"] if existing["status"] not in ("saved", "preparing") else "preparing"
        db.run(
            "UPDATE applications SET status=?, resume_bullets_md=?, cover_note_md=?, talking_points_md=?, "
            "updated_at=? WHERE posting_id=?",
            status, kit.resume_bullets_md, kit.cover_note_md, kit.talking_points_md, ts, posting_id,
        )
    else:
        db.run(
            "INSERT INTO applications(posting_id,status,resume_bullets_md,cover_note_md,talking_points_md,"
            "created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
            posting_id, "preparing", kit.resume_bullets_md, kit.cover_note_md, kit.talking_points_md, ts, ts,
        )
    return get_application(db, posting_id) or {}


def set_status(db: DB, posting_id: str, status: str, notes: str | None = None) -> dict:
    if status not in STATUSES:
        raise ValueError(f"invalid status {status!r}; expected one of {', '.join(STATUSES)}")
    ensure_schema(db)
    ts = now()
    existing = get_application(db, posting_id)
    if not existing:
        db.run(
            "INSERT INTO applications(posting_id,status,notes,applied_at,created_at,updated_at) VALUES(?,?,?,?,?,?)",
            posting_id, status, notes, ts if status == "applied" else None, ts, ts,
        )
    else:
        applied_at = existing["applied_at"]
        if status == "applied" and existing["status"] != "applied":
            applied_at = ts
        db.run(
            "UPDATE applications SET status=?, notes=COALESCE(?, notes), applied_at=?, updated_at=? WHERE posting_id=?",
            status, notes, applied_at, ts, posting_id,
        )
    return get_application(db, posting_id) or {}


def run(db: DB, settings: Settings) -> str:
    n = score_postings(db, for_agent(settings, "jobs"))
    counts = {v: 0 for v in VERDICTS}
    for r in db.all("SELECT verdict, COUNT(*) AS n FROM job_matches GROUP BY verdict"):
        counts[r["verdict"]] = r["n"]
    return f"scored {n} postings; {counts['apply']} apply, {counts['stretch']} stretch"
