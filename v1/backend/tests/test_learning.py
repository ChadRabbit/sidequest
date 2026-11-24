from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sidequest.agents import learning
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


@pytest.fixture
def db(tmp_path):
    d = DB(tmp_path / "t.db")
    learning.ensure_schema(d)
    learning.ensure_schema(d)  # idempotent test
    d.set_json("profile", {"name": "Test User", "years_experience": 4, "skills": ["python", "docker"]})
    d.set_json("goal", {"target_role": "Forward Deployed Engineer", "hours_per_week": 8, "notes": "AI/LLM"})
    return d


def _add_posting(db: DB, pid: str, certs: list[str] | None):
    skills_json = json.dumps({"certifications": certs}) if certs is not None else None
    db.run(
        "INSERT INTO postings(id,board,company,title,url,location,text,skills,fetched_at) VALUES(?,?,?,?,?,?,?,?,?)",
        pid, "greenhouse", f"Company {pid}", f"Role {pid}", f"https://jobs/{pid}", "Remote", "Job description text",
        skills_json, now(),
    )


def test_cert_counts_counts_once_per_posting_and_is_case_insensitive(db):
    # Posting 1: duplicate AWS in different casing, plus CKA
    _add_posting(db, "p1", ["AWS Certified Solutions Architect", "aws certified solutions architect", "CKA"])
    # Posting 2: same AWS cert lowercase, plus Azure Fundamentals
    _add_posting(db, "p2", ["aws certified solutions architect", "Azure Fundamentals"])
    # Posting 3: duplicate CKA in different cases
    _add_posting(db, "p3", ["cka", "CKA"])
    # Posting 4: skills is None (unparsed)
    _add_posting(db, "p4", None)

    counts, n_parsed = learning.cert_counts(db)
    assert n_parsed == 3
    count_dict = dict(counts)

    # AWS cert appeared in p1 and p2 (deduped within p1)
    assert count_dict["AWS Certified Solutions Architect"] == 2
    # CKA appeared in p1 and p3 (deduped within p3)
    assert count_dict["CKA"] == 2
    # Azure Fundamentals appeared only in p2
    assert count_dict["Azure Fundamentals"] == 1


def test_recommend_keeps_non_suggested_rows_replaces_suggested_and_blanks_dead_urls(db, monkeypatch):
    # Pre-populate non-suggested and suggested rows
    db.run(
        "INSERT INTO learning_recs(kind,title,provider,url,url_verified,cost,hours,impact,why,gap_skill,status,created_at,updated_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,'planned',?,?)",
        "course", "Deep Learning Specialization", "Coursera", "https://deeplearning.ai", 1, "Subscription", 40.0, 0.9,
        "foundational", "Deep Learning", now(), now(),
    )
    db.run(
        "INSERT INTO learning_recs(kind,title,provider,url,url_verified,cost,hours,impact,why,gap_skill,status,created_at,updated_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,'in_progress',?,?)",
        "book", "Designing Data-Intensive Applications", "O'Reilly", "", 0, "$45", 25.0, 0.95,
        "industry standard", "Distributed Systems", now(), now(),
    )
    db.run(
        "INSERT INTO learning_recs(kind,title,provider,url,url_verified,cost,hours,impact,why,gap_skill,status,created_at,updated_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,'done',?,?)",
        "course", "Fast.ai Practical Deep Learning", "fast.ai", "", 0, "free", 30.0, 0.85,
        "practical", "PyTorch", now(), now(),
    )
    db.run(
        "INSERT INTO learning_recs(kind,title,provider,url,url_verified,cost,hours,impact,why,gap_skill,status,created_at,updated_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,'dismissed',?,?)",
        "certification", "CompTIA A+", "CompTIA", "", 0, "$250", 50.0, 0.1,
        "irrelevant for FDE", "Hardware", now(), now(),
    )
    db.run(
        "INSERT INTO learning_recs(kind,title,provider,url,url_verified,cost,hours,impact,why,gap_skill,status,created_at,updated_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,'suggested',?,?)",
        "course", "Old Suggestion to be replaced", "Provider", "", 0, "free", 5.0, 0.4,
        "old reason", "Old Gap", now(), now(),
    )

    # Monkeypatch url_is_live in sidequest.agents.learning
    def fake_url_is_live(url: str):
        if url == "https://valid.example.com/course":
            return True, "200 OK"
        return False, "404 Not Found"

    monkeypatch.setattr(learning, "url_is_live", fake_url_is_live)

    sample_output = {
        "summary": "Focus on RAG and LLM evals; skip cloud certs as few postings demand them.",
        "recs": [
            {
                "kind": "course",
                "title": "LLM Evaluation in Practice",
                "provider": "DeepLearning.AI",
                "url": "https://valid.example.com/course",
                "cost": "free",
                "hours": 10.0,
                "impact": 0.95,
                "why": "closes your top gap: LLM evals",
                "gap_skill": "LLM evals",
            },
            {
                "kind": "course",
                "title": "Dead Link Course",
                "provider": "Unknown",
                "url": "https://dead.example.com/missing",
                "cost": "$20",
                "hours": 5.0,
                "impact": 0.5,
                "why": "named in 1 posting",
                "gap_skill": "Docker",
            },
            {
                "kind": "book",
                "title": "Building LLM Applications",
                "provider": "O'Reilly",
                "url": "",
                "cost": "$40",
                "hours": 15.0,
                "impact": 0.8,
                "why": "closes gap: RAG",
                "gap_skill": "RAG",
            },
        ],
    }

    llm = FakeLLM([sample_output])
    res = learning.recommend(db, llm)

    assert res["summary"] == sample_output["summary"]
    assert len(res["recs"]) == 3

    # Check that previous non-suggested rows still exist
    all_rows = db.all("SELECT title, status FROM learning_recs")
    statuses = {r["title"]: r["status"] for r in all_rows}
    assert statuses.get("Deep Learning Specialization") == "planned"
    assert statuses.get("Designing Data-Intensive Applications") == "in_progress"
    assert statuses.get("Fast.ai Practical Deep Learning") == "done"
    assert statuses.get("CompTIA A+") == "dismissed"
    # Old suggestion should be deleted
    assert "Old Suggestion to be replaced" not in statuses

    # Check url verification and blanking
    live_rec = db.one("SELECT * FROM learning_recs WHERE title='LLM Evaluation in Practice'")
    assert live_rec["url"] == "https://valid.example.com/course"
    assert live_rec["url_verified"] == 1

    dead_rec = db.one("SELECT * FROM learning_recs WHERE title='Dead Link Course'")
    assert dead_rec["url"] == ""
    assert dead_rec["url_verified"] == 0

    # Check summary stored in kv
    summary_kv = db.get_json("learning_summary")
    assert summary_kv["summary"] == sample_output["summary"]
    assert "at" in summary_kv


def test_run_skips_when_summary_less_than_7_days_old(db, monkeypatch):
    # Pre-populate 1 suggested row
    db.run(
        "INSERT INTO learning_recs(kind,title,provider,url,url_verified,cost,hours,impact,why,gap_skill,status,created_at,updated_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,'suggested',?,?)",
        "course", "Existing Suggestion", "Provider", "", 0, "free", 5.0, 0.7, "why", "gap", now(), now(),
    )
    # Store summary with recent timestamp (1 day ago)
    recent_ts = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    db.set_json("learning_summary", {"summary": "Recent summary", "at": recent_ts})

    # Settings dummy
    settings = {}

    # LLM should NOT be called
    def fail_llm(*args, **kwargs):
        pytest.fail("LLM should not be called when summary is less than 7 days old")

    monkeypatch.setattr(learning, "for_agent", fail_llm)

    msg = learning.run(db, settings)
    assert "up to date" in msg
    assert "1 suggested" in msg

    # Now make the summary 8 days old
    old_ts = (datetime.now(UTC) - timedelta(days=8)).isoformat()
    db.set_json("learning_summary", {"summary": "Old summary", "at": old_ts})

    fake_output = {
        "summary": "Refreshed summary after 8 days",
        "recs": [{
            "kind": "practice",
            "title": "Build a RAG eval harness",
            "provider": "Self-directed",
            "url": "",
            "cost": "free",
            "hours": 12.0,
            "impact": 0.9,
            "why": "direct match for top gap",
            "gap_skill": "LLM evals",
        }],
    }
    llm = FakeLLM([fake_output])
    monkeypatch.setattr(learning, "for_agent", lambda s, name: llm)

    msg2 = learning.run(db, settings)
    assert "refreshed 1 recommendations" in msg2
    assert db.get_json("learning_summary")["summary"] == fake_output["summary"]


def test_routes(db, monkeypatch):
    from sidequest.routes import learning as routes

    monkeypatch.setattr(routes, "open_db", lambda: (db, {}))

    app = FastAPI()
    app.include_router(routes.router)
    client = TestClient(app)

    # Insert items with different statuses and impacts
    now_str = now()
    db.run(
        "INSERT INTO learning_recs(id,kind,title,provider,url,url_verified,cost,hours,impact,why,gap_skill,status,created_at,updated_at) "
        "VALUES(1,?,?,?,?,?,?,?,?,?,?,'suggested',?,?)",
        "course", "Rec A", "P", "", 0, "free", 5.0, 0.4, "why", "g", now_str, now_str,
    )
    db.run(
        "INSERT INTO learning_recs(id,kind,title,provider,url,url_verified,cost,hours,impact,why,gap_skill,status,created_at,updated_at) "
        "VALUES(2,?,?,?,?,?,?,?,?,?,?,'in_progress',?,?)",
        "course", "Rec B", "P", "", 0, "free", 10.0, 0.8, "why", "g", now_str, now_str,
    )
    db.run(
        "INSERT INTO learning_recs(id,kind,title,provider,url,url_verified,cost,hours,impact,why,gap_skill,status,created_at,updated_at) "
        "VALUES(3,?,?,?,?,?,?,?,?,?,?,'planned',?,?)",
        "course", "Rec C", "P", "", 0, "free", 8.0, 0.9, "why", "g", now_str, now_str,
    )
    db.set_json("learning_summary", {"summary": "Current learning advice", "at": now_str})

    # GET /api/learning
    resp = client.get("/api/learning")
    assert resp.status_code == 200
    data = resp.json()
    assert data["summary"] == "Current learning advice"
    titles = [r["title"] for r in data["recs"]]
    # in_progress (Rec B) -> planned (Rec C) -> suggested (Rec A)
    assert titles == ["Rec B", "Rec C", "Rec A"]

    # PATCH /api/learning/{rec_id} - valid status update
    patch_resp = client.patch("/api/learning/1", json={"status": "planned"})
    assert patch_resp.status_code == 200
    assert patch_resp.json()["status"] == "planned"

    # PATCH /api/learning/{rec_id} - invalid status rejection (HTTP 400)
    bad_resp = client.patch("/api/learning/1", json={"status": "not_a_real_status"})
    assert bad_resp.status_code == 400
    assert "invalid status" in bad_resp.json()["detail"]

    # PATCH /api/learning/{rec_id} - missing rec (HTTP 404)
    missing_resp = client.patch("/api/learning/9999", json={"status": "done"})
    assert missing_resp.status_code == 404

    # POST /api/learning/refresh - success
    fake_output = {
        "summary": "Newly refreshed summary",
        "recs": [{
            "kind": "exam",
            "title": "AWS SAA",
            "provider": "AWS",
            "url": "",
            "cost": "$150",
            "hours": 30.0,
            "impact": 0.6,
            "why": "named in 5 postings",
            "gap_skill": "AWS",
        }],
    }
    monkeypatch.setattr(routes, "for_agent", lambda s, name: FakeLLM([fake_output]))
    post_resp = client.post("/api/learning/refresh")
    assert post_resp.status_code == 200
    assert post_resp.json()["summary"] == "Newly refreshed summary"

    # POST /api/learning/refresh - LLMError -> 502
    class BrokenLLM:
        def structured(self, *args, **kwargs):
            raise LLMError("Provider timeout")

    monkeypatch.setattr(routes, "for_agent", lambda s, name: BrokenLLM())
    err_resp = client.post("/api/learning/refresh")
    assert err_resp.status_code == 502
    assert "Provider timeout" in err_resp.json()["detail"]
