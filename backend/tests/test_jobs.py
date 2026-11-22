import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sidequest.agents import jobs
from sidequest.db import DB, now
from sidequest.llm import LLMError


class FakeLLM:
    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.prompts = []

    def structured(self, system, prompt, schema, effort="medium"):
        self.prompts.append(prompt)
        out = self.outputs.pop(0)
        if isinstance(out, Exception):
            raise out
        return schema.model_validate(out)

    def chat(self, system, messages, effort="medium"):
        return "ok"


SKILLS = {"must_have": ["python"], "nice_to_have": [], "certifications": [], "seniority": "mid", "remote_ok": True}
KIT = {"resume_bullets_md": "- built X", "cover_note_md": "Hi.", "talking_points_md": "- gap: Y"}


def add_posting(db, pid, fetched="2026-01-01", skills=SKILLS):
    db.run(
        "INSERT INTO postings(id,board,company,title,url,location,text,skills,fetched_at) VALUES(?,?,?,?,?,?,?,?,?)",
        pid, "greenhouse", f"Co {pid}", f"FDE {pid}", f"https://x/{pid}", "Remote", "text " * 1000,
        json.dumps(skills) if skills is not None else None, fetched,
    )


def match(pid, fit=0.5, verdict="stretch"):
    return {"posting_id": pid, "fit": fit, "verdict": verdict, "reasons": ["r"], "missing": ["m"]}


@pytest.fixture
def db(tmp_path):
    d = DB(tmp_path / "t.db")
    jobs.ensure_schema(d)
    jobs.ensure_schema(d)  # idempotent
    d.set_json("profile", {"name": "A", "years_experience": 3, "skills": ["python"]})
    d.set_json("goal", {"target_role": "Forward Deployed Engineer", "notes": "remote only"})
    return d


def test_scoring_ignores_unknown_ids_and_skips_scored(db):
    for i, pid in enumerate(["a", "b", "c"]):
        add_posting(db, pid, fetched=f"2026-01-0{i + 1}")
    add_posting(db, "unparsed", skills=None)
    llm = FakeLLM([
        {"matches": [match("c", 0.9, "apply"), match("b"), match("ghost", 1.0, "apply")]},
        {"matches": [match("a", 0.2, "skip")]},
    ])
    assert jobs.score_postings(db, llm, batch=2) == 3
    assert db.one("SELECT * FROM job_matches WHERE posting_id='ghost'") is None
    assert "unparsed" not in "".join(llm.prompts)
    assert len(json.loads(llm.prompts[0])["postings"][0]["text"]) == jobs.TEXT_CHARS
    assert jobs.score_postings(db, FakeLLM([]), batch=2) == 0  # nothing left to score, no LLM call


def test_list_jobs_ordered_by_fit_with_status(db):
    for pid in ["a", "b", "c"]:
        add_posting(db, pid)
    jobs.score_postings(db, FakeLLM([{"matches": [match("a", 0.3), match("b", 0.9, "apply"), match("c", 0.6)]}]))
    jobs.set_status(db, "c", "saved")
    rows = jobs.list_jobs(db)
    assert [r["posting_id"] for r in rows] == ["b", "c", "a"]
    assert rows[1]["application_status"] == "saved" and rows[0]["application_status"] is None
    assert rows[0]["reasons"] == ["r"] and rows[0]["url"] == "https://x/b"
    assert [r["posting_id"] for r in jobs.list_jobs(db, verdict="apply")] == ["b"]


def test_prepare_kit_keeps_applied_status(db):
    add_posting(db, "a")
    db.run("INSERT INTO skills VALUES(?,?,?,?,?)", "python", "strong", "shipped svc", "repo", now())
    jobs.set_status(db, "a", "applied")
    row = jobs.prepare_kit(db, FakeLLM([KIT]), "a")
    assert row["status"] == "applied" and row["cover_note_md"] == "Hi."


def test_prepare_kit_new_row_is_preparing(db):
    add_posting(db, "a")
    llm = FakeLLM([KIT])
    assert jobs.prepare_kit(db, llm, "a")["status"] == "preparing"
    assert "shipped" not in llm.prompts[0]
    with pytest.raises(KeyError):
        jobs.prepare_kit(db, FakeLLM([KIT]), "missing")


def test_set_status(db):
    row = jobs.set_status(db, "a", "saved", notes="later")
    assert row["applied_at"] is None
    row = jobs.set_status(db, "a", "applied")
    assert row["applied_at"] and row["notes"] == "later"
    with pytest.raises(ValueError):
        jobs.set_status(db, "a", "ghosted")


def test_routes(db, monkeypatch):
    from sidequest.routes import jobs as routes

    add_posting(db, "a")
    llm = FakeLLM([{"matches": [match("a", 0.8, "apply")]}, KIT, LLMError("down")])
    monkeypatch.setattr(routes, "open_db", lambda: (db, {}))
    monkeypatch.setattr(routes, "for_agent", lambda settings, name: llm)
    app = FastAPI()
    app.include_router(routes.router)
    c = TestClient(app)
    assert c.post("/api/jobs/score").json() == {"scored": 1}
    assert c.get("/api/jobs", params={"verdict": "apply"}).json()[0]["posting_id"] == "a"
    assert c.post("/api/jobs/missing/kit").status_code == 404
    assert c.post("/api/jobs/a/kit").json()["status"] == "preparing"
    assert c.patch("/api/jobs/a/application", json={"status": "nope"}).status_code == 400
    assert c.patch("/api/jobs/a/application", json={"status": "applied"}).json()["applied_at"]
    apps = c.get("/api/jobs/applications").json()
    assert apps[0]["company"] == "Co a" and apps[0]["url"] == "https://x/a"
    add_posting(db, "b")
    assert c.post("/api/jobs/b/kit").status_code == 502
