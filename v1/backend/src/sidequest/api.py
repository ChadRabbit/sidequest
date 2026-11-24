"""REST API for the web UI. Local only (binds to 127.0.0.1)."""

from __future__ import annotations

import importlib
import io
import threading

from pathlib import Path

from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from pypdf import PdfReader

from .agents import core
from .db import now
from .llm import LLMError, for_agent
from .pipeline import FEATURES, open_db, run_daily

ALLOWED_ORIGINS = {"http://localhost:3000", "http://127.0.0.1:3000"}

app = FastAPI(title="Sidequest")
app.add_middleware(CORSMiddleware, allow_origins=sorted(ALLOWED_ORIGINS), allow_methods=["*"], allow_headers=["*"])
# Local-only API: reject other Host headers (DNS rebinding) ...
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
db, settings = open_db()

for _name in FEATURES:
    try:
        app.include_router(importlib.import_module(f"sidequest.routes.{_name}").router)
    except ImportError:
        pass


@app.middleware("http")
async def same_origin_writes(request: Request, call_next):
    # ... and cross-site form posts: a write from a browser must come from the Sidequest UI.
    origin = request.headers.get("origin")
    if request.method not in ("GET", "HEAD", "OPTIONS") and origin and origin not in ALLOWED_ORIGINS:
        return JSONResponse({"detail": "origin not allowed"}, status_code=403)
    return await call_next(request)
_run_lock = threading.Lock()


def _llm(agent: str):
    return for_agent(settings, agent)


def _guard(fn, *args):
    try:
        return fn(*args)
    except LLMError as e:
        raise HTTPException(502, str(e)) from e


def _daily():
    if not _run_lock.acquire(blocking=False):
        return
    try:
        db.set_json("pipeline", {"running": True, "started_at": now()})
        log = run_daily(db, settings)
        db.set_json("pipeline", {"running": False, "finished_at": now(), "log": log})
    finally:
        _run_lock.release()


@app.get("/api/state")
def state():
    import json
    tasks = db.all("SELECT * FROM tasks ORDER BY id DESC")
    for t in tasks:
        t["done_checks"] = json.loads(t["done_checks"])
    return {
        "onboarded": bool(db.get_json("goal")),
        "profile": db.get_json("profile"),
        "goal": db.get_json("goal"),
        "questions": db.all("SELECT id,question,answer FROM qa ORDER BY id"),
        "daily_note": db.get_json("daily_note"),
        "pipeline": db.get_json("pipeline", {"running": False}),
        "active_task": db.active_task(),
        "tasks": tasks,
        "gaps": db.all("SELECT * FROM gaps ORDER BY priority DESC"),
        "skills": db.all("SELECT * FROM skills ORDER BY skill"),
        "postings": db.one("SELECT count(*) AS n FROM postings WHERE skills IS NOT NULL")["n"],
        "runs": db.all("SELECT stage,status,detail,started_at FROM runs ORDER BY id DESC LIMIT 12"),
    }


@app.post("/api/onboarding/resume")
async def resume(file: UploadFile | None = File(None), text: str | None = Form(None)):
    if file is not None:
        raw = await file.read()
        if file.filename and file.filename.lower().endswith(".pdf"):
            text = "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(raw)).pages)
        else:
            text = raw.decode(errors="ignore")
    if not text or len(text.strip()) < 50:
        raise HTTPException(400, "resume text is empty; upload a PDF/text file or paste it")
    return _guard(core.onboard_resume, db, _llm("onboarding"), text)


class Answers(BaseModel):
    answers: dict[int, str]


@app.post("/api/onboarding/answers")
def answers(body: Answers):
    core.save_answers(db, body.answers)
    return {"ok": True}


class GoalIn(BaseModel):
    text: str


@app.post("/api/onboarding/goal")
def goal(body: GoalIn, bg: BackgroundTasks):
    g = _guard(core.set_goal, db, _llm("onboarding"), body.text)
    _guard(core.assess_from_onboarding, db, _llm("onboarding"))
    bg.add_task(_daily)
    return {"goal": g, "pipeline": "started"}


@app.post("/api/run")
def run(bg: BackgroundTasks):
    bg.add_task(_daily)
    return {"pipeline": "started"}


def _task(task_id: int) -> dict:
    import json
    t = db.one("SELECT * FROM tasks WHERE id=?", task_id)
    if not t:
        raise HTTPException(404, "no such task")
    t["done_checks"] = json.loads(t["done_checks"])
    return t


class StartIn(BaseModel):
    repo_path: str | None = None


@app.post("/api/tasks/{task_id}/start")
def start(task_id: int, body: StartIn):
    t = _task(task_id)
    if body.repo_path and not core.within_roots(Path(body.repo_path), settings):
        raise HTTPException(400, f"repo path must be inside {settings['repo_roots']}")
    db.run("UPDATE tasks SET status='doing', started_at=COALESCE(started_at,?), repo_path=COALESCE(?,repo_path) WHERE id=?",
           now(), body.repo_path, task_id)
    db.task_event(task_id, "started", body.repo_path or t["repo_path"] or "")
    return _task(task_id)


class VerifyIn(BaseModel):
    url: str | None = None


@app.post("/api/tasks/{task_id}/verify")
def verify(task_id: int, body: VerifyIn):
    if body.url:
        db.run("UPDATE tasks SET url=? WHERE id=?", body.url, task_id)
    return core.verify_task(db, _task(task_id))


class SelfReportIn(BaseModel):
    yes: bool


@app.post("/api/tasks/{task_id}/self_report")
def self_report(task_id: int, body: SelfReportIn):
    _task(task_id)
    db.task_event(task_id, "self_report_yes" if body.yes else "self_report_no")
    return {"ok": True}


class NoteIn(BaseModel):
    note: str


@app.post("/api/tasks/{task_id}/note")
def note(task_id: int, body: NoteIn):
    _task(task_id)
    db.task_event(task_id, "note", body.note)
    return {"ok": True}


@app.post("/api/tasks/{task_id}/skip")
def skip(task_id: int, bg: BackgroundTasks):
    _task(task_id)
    db.run("UPDATE tasks SET status='skipped' WHERE id=?", task_id)
    db.task_event(task_id, "skipped")
    bg.add_task(_daily)
    return {"ok": True}


@app.get("/api/tasks/{task_id}/events")
def events(task_id: int):
    return db.all("SELECT kind,detail,at FROM task_events WHERE task_id=? ORDER BY id", task_id)


@app.get("/api/market/salaries")
def salaries():
    """Pay ranges stated in the collected postings (yearly)."""
    from .agents.market import posting_salaries
    return posting_salaries(db)


@app.get("/api/chat")
def chat_history():
    return db.all("SELECT role,content,at FROM chat ORDER BY id")


class ChatIn(BaseModel):
    message: str


@app.post("/api/chat")
def chat(body: ChatIn):
    return {"reply": _guard(core.chat, db, _llm("advisor"), body.message)}
