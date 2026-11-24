import json
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sidequest.agents import taxonomy
from sidequest.config import Settings
from sidequest.db import DB, now
from sidequest.routes import taxonomy as taxonomy_routes


@pytest.fixture
def db(tmp_path):
    d = DB(tmp_path / "test_tax.db")
    taxonomy.ensure_schema(d)
    return d


@pytest.fixture
def settings():
    return Settings({
        "ollama_url": "http://127.0.0.1:11434",
        "embed_model": "nomic-embed-text",
        "taxonomy_esco": False,
    })


def test_rule_normalisation():
    # Lowercase, punctuation stripping, version stripping
    assert taxonomy.normalise_rule("Python 3.12") == "python"
    assert taxonomy.normalise_rule("python 3") == "python"
    assert taxonomy.normalise_rule("Vue.js 3") == "vue.js"
    assert taxonomy.normalise_rule("  TypeScript  ") == "typescript"
    assert taxonomy.normalise_rule("C++!") == "c++"
    assert taxonomy.normalise_rule("C# .NET") == "c# .net"
    assert taxonomy.normalise_rule("CI/CD") == "ci/cd"

    # Common abbreviations
    assert taxonomy.normalise_rule("k8s") == "kubernetes"
    assert taxonomy.normalise_rule("py") == "python"
    assert taxonomy.normalise_rule("ts") == "typescript"
    assert taxonomy.normalise_rule("js") == "javascript"
    assert taxonomy.normalise_rule("fde") == "forward deployed engineering"

    # Simple plurals vs exempt words
    assert taxonomy.normalise_rule("evals") == "eval"
    assert taxonomy.normalise_rule("microservices") == "microservice"
    assert taxonomy.normalise_rule("databases") == "database"
    assert taxonomy.normalise_rule("agents") == "agent"
    assert taxonomy.normalise_rule("redis") == "redis"
    assert taxonomy.normalise_rule("postgres") == "postgresql"
    assert taxonomy.normalise_rule("express") == "express"


def test_ensure_schema_and_seed_idempotency(db):
    # Ensure idempotency by calling ensure_schema again
    taxonomy.ensure_schema(db)
    taxonomy.ensure_schema(db)

    canons = db.all("SELECT * FROM skill_canon")
    assert len(canons) >= 120

    canon_names = {c["name"] for c in canons}
    required = [
        "Python", "SQL", "RAG", "LLM evals", "Agents", "MCP",
        "Prompt engineering", "Fine-tuning", "Kubernetes", "AWS",
        "System design", "Customer-facing communication",
        "Stakeholder management", "Technical writing",
    ]
    for req in required:
        assert req in canon_names, f"Expected {req} to be seeded in canonical skills"


def test_alias_fast_path(db, settings):
    # Built-in aliases should hit without needing embeddings or network
    assert taxonomy.canonical(db, "k8s", settings) == "Kubernetes"
    assert taxonomy.canonical(db, "py", settings) == "Python"
    assert taxonomy.canonical(db, "python3", settings) == "Python"
    assert taxonomy.canonical(db, "LLM evaluation", settings) == "LLM evals"
    assert taxonomy.canonical(db, "evaluating llms", settings) == "LLM evals"
    assert taxonomy.canonical(db, "dockerfile", settings) == "Docker"
    assert taxonomy.canonical(db, "postgres", settings) == "PostgreSQL"
    assert taxonomy.canonical(db, "retrieval augmented generation", settings) == "RAG"
    assert taxonomy.canonical(db, "fde", settings) == "Forward deployed engineering"


def test_embedding_close_vs_pending_vs_far(db, settings, monkeypatch):
    # Mock embeddings to test the 3 cosine ranges:
    # 1. cos >= 0.86: alias immediately
    # 2. 0.78 <= cos < 0.86: pending list, then create new canon
    # 3. cos < 0.78: create new canon directly
    vectors = {
        # Existing canon "Python"
        "python": [1.0, 0.0, 0.0],
        # Close candidate: cos = 0.96 (>= 0.86) -> alias to Python
        "pythoneer": [0.96, 0.28, 0.0],
        # Pending candidate: cos = 0.82 (0.78 <= cos < 0.86) -> pending list
        "pythonic-scripting": [0.82, 0.572, 0.0],
        # Far candidate: cos = 0.0 (< 0.78) -> new canon
        "quantum-computing": [0.0, 1.0, 0.0],
    }

    def fake_embed(text: str, s: Settings | None = None) -> list[float] | None:
        low = text.lower().strip()
        return vectors.get(low, [0.0, 0.0, 1.0])

    monkeypatch.setattr(taxonomy, "embed_text", fake_embed)

    # 1. Close candidate (pythoneer)
    res_close = taxonomy.canonical(db, "pythoneer", settings)
    assert res_close == "Python"
    alias_row = db.one("SELECT * FROM skill_alias WHERE alias = 'pythoneer'")
    assert alias_row is not None
    assert alias_row["method"] == "embedding"
    assert alias_row["score"] >= 0.86

    # 2. Pending candidate (pythonic-scripting)
    res_pending = taxonomy.canonical(db, "pythonic-scripting", settings)
    # Falls through to new canon
    assert res_pending.lower() == "pythonic-scripting"
    # But recorded in skill_pending
    pending_row = db.one("SELECT * FROM skill_pending WHERE alias = 'pythonic-scripting'")
    assert pending_row is not None
    assert 0.78 <= pending_row["score"] < 0.86
    # Suggested canon points to Python
    python_row = db.one("SELECT id FROM skill_canon WHERE name = 'Python'")
    assert pending_row["suggested_canon_id"] == python_row["id"]

    # 3. Far candidate (quantum-computing)
    res_far = taxonomy.canonical(db, "quantum-computing", settings)
    assert res_far.lower() == "quantum-computing"
    pending_far = db.one("SELECT * FROM skill_pending WHERE alias = 'quantum-computing'")
    assert pending_far is None


def test_graceful_no_ollama(db, monkeypatch):
    # When Ollama is unreachable, embed_text returns None
    monkeypatch.setattr(taxonomy, "embed_text", lambda text, s: None)

    settings = Settings({"ollama_url": "http://127.0.0.1:99999", "embed_model": "missing"})
    res = taxonomy.canonical(db, "BrandNewSkill404", settings)
    assert res == "BrandNewSkill404"

    canon = db.one("SELECT * FROM skill_canon WHERE name = 'BrandNewSkill404'")
    assert canon is not None


def test_merge_endpoint(db, monkeypatch):
    app = FastAPI()
    app.include_router(taxonomy_routes.router)
    monkeypatch.setattr(taxonomy_routes, "open_db", lambda: (db, Settings({})))

    client = TestClient(app)

    # GET /canon
    r_canon = client.get("/api/taxonomy/canon")
    assert r_canon.status_code == 200
    data_canon = r_canon.json()
    assert len(data_canon) >= 120

    # Insert a pending item
    py_canon = db.one("SELECT id FROM skill_canon WHERE name = 'Python'")
    db.run(
        "INSERT INTO skill_pending(alias, suggested_canon_id, score, created_at) VALUES(?,?,?,?)",
        "py-scripting", py_canon["id"], 0.81, now(),
    )

    # GET /pending
    r_pending = client.get("/api/taxonomy/pending")
    assert r_pending.status_code == 200
    pending_items = r_pending.json()
    assert any(p["alias"] == "py-scripting" for p in pending_items)

    # POST /merge
    r_merge = client.post("/api/taxonomy/merge", json={"alias": "py-scripting", "canon": "Python"})
    assert r_merge.status_code == 200
    assert r_merge.json()["ok"] is True

    # Pending removed
    r_pending_after = client.get("/api/taxonomy/pending")
    assert not any(p["alias"] == "py-scripting" for p in r_pending_after.json())

    # Now canonical returns Python for py-scripting
    assert taxonomy.canonical(db, "py-scripting") == "Python"

    # Validation errors
    bad_req = client.post("/api/taxonomy/merge", json={"alias": "", "canon": "Python"})
    assert bad_req.status_code in (400, 422)


def test_normalise_all_does_not_modify_postings(db, settings):
    # Seed raw postings
    raw_postings_skills = {"must_have": ["k8s", "py"], "nice_to_have": ["RAG"]}
    raw_json_str = json.dumps(raw_postings_skills)
    db.run(
        "INSERT INTO postings(id, board, company, title, url, location, text, skills, fetched_at) "
        "VALUES(?,?,?,?,?,?,?,?,?)",
        "post-1", "greenhouse", "AI Co", "FDE", "https://x/1", "Remote", "desc", raw_json_str, now(),
    )

    # Seed user skills and gaps
    db.run("INSERT INTO skills(skill, level, evidence, source_ref, updated_at) VALUES(?,?,?,?,?)",
           "python3", "strong", "repo", "ref1", now())
    db.run("INSERT INTO gaps(skill, demand, have, priority, why, updated_at) VALUES(?,?,?,?,?,?)",
           "evaluating llms", 0.9, "exposure", 0.8, "critical", now())

    # Run normalise_all
    report = taxonomy.normalise_all(db, settings)

    # Check report mapping
    assert report["k8s"] == "Kubernetes"
    assert report["py"] == "Python"
    assert report["python3"] == "Python"
    assert report["evaluating llms"] == "LLM evals"
    assert "mapping" in report

    # Verify postings table raw JSON was NOT modified
    row = db.one("SELECT skills FROM postings WHERE id = 'post-1'")
    assert row["skills"] == raw_json_str


def test_run_stage_summary(db, settings):
    summary = taxonomy.run(db, settings)
    assert summary.startswith("taxonomy:")
    assert "skills mapped" in summary


def test_esco_lookup(db, monkeypatch):
    esco_data = {
        "_embedded": {
            "results": [
                {
                    "title": "Python",
                    "uri": "http://data.europa.eu/esco/skill/python-uuid",
                }
            ]
        }
    }

    class FakeResponse:
        status_code = 200
        def json(self):
            return esco_data

    monkeypatch.setattr(taxonomy, "safe_get", lambda url, timeout=10.0: (FakeResponse(), url))

    settings_esco = Settings({"taxonomy_esco": True, "ollama_url": "http://127.0.0.1:11434"})
    res = taxonomy.canonical(db, "Python", settings_esco)
    assert res == "Python"

    canon = db.one("SELECT esco_uri FROM skill_canon WHERE name = 'Python'")
    assert canon["esco_uri"] == "http://data.europa.eu/esco/skill/python-uuid"
