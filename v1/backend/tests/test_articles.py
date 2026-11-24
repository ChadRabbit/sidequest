import json
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sidequest.agents import articles
from sidequest.config import Settings
from sidequest.db import DB, now
from sidequest.llm import LLMError
from sidequest.routes.articles import router


class FakeLLM:
    def __init__(self, outputs=None):
        self.outputs = list(outputs or [])
        self.prompts = []

    def structured(self, system, prompt, schema, effort="medium"):
        self.prompts.append(prompt)
        if not self.outputs:
            raise LLMError("FakeLLM ran out of outputs")
        val = self.outputs.pop(0)
        if isinstance(val, Exception):
            raise val
        return schema.model_validate(val)

    def chat(self, system, messages, effort="medium"):
        return "ok"


@pytest.fixture
def db(tmp_path):
    return DB(tmp_path / "t.db")


def _insert_task(db, title="Build Eval Harness", gap_skill="LLM evals", status="todo"):
    tid = db.run(
        "INSERT INTO tasks(title, kind, gap_skill, why_now, hours, brief_md, repo_name, repo_path, done_checks, status, created_at) "
        "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        title,
        "project",
        gap_skill,
        "High market demand",
        8.0,
        "Build an eval harness",
        "eval-harness",
        "/tmp/eval-harness",
        json.dumps([]),
        status,
        now(),
    )
    task = db.one("SELECT * FROM tasks WHERE id=?", tid)
    task["done_checks"] = json.loads(task["done_checks"])
    return task


def test_write_primer_verifies_links_and_stores_live_only(db, monkeypatch):
    sample_article_data = {
        "title": "Primer: Building an LLM Eval Harness",
        "reading_minutes": 10,
        "body_md": "## Why it matters\nEssential for AI engineering.",
        "further_reading": [
            {
                "title": "Official OpenAI Eval Docs",
                "url": "https://example.com/live-eval-docs",
                "why": "Official canonical reference",
            },
            {
                "title": "Old Discontinued Blog",
                "url": "https://example.com/dead-link-404",
                "why": "Interesting historical perspective",
            },
        ],
    }

    fake_llm = FakeLLM(outputs=[sample_article_data])

    def fake_url_is_live(url: str):
        if "dead" in url or "404" in url:
            return False, f"{url} returned 404"
        return True, f"{url} is live"

    monkeypatch.setattr("sidequest.agents.articles.url_is_live", fake_url_is_live)

    # Insert gap and skill evidence to test context assembly
    db.run(
        "INSERT INTO skills(skill, level, evidence, source_ref, updated_at) VALUES(?, ?, ?, ?, ?)",
        "LLM evals",
        "exposure",
        "Read articles on prompt testing",
        "onboarding",
        now(),
    )
    db.run(
        "INSERT INTO gaps(skill, demand, have, priority, why, updated_at) VALUES(?, ?, ?, ?, ?, ?)",
        "LLM evals",
        0.75,
        "exposure",
        0.8,
        "75% of job postings require it",
        now(),
    )
    db.set_json("goal", {"target_role": "AI Engineer", "hours_per_week": 8})

    task = _insert_task(db)

    result = articles.write_primer(db, fake_llm, task)

    # Assert returned dict has only the live link with verified: True
    assert result["title"] == "Primer: Building an LLM Eval Harness"
    assert len(result["sources"]) == 1
    assert result["sources"][0]["title"] == "Official OpenAI Eval Docs"
    assert result["sources"][0]["url"] == "https://example.com/live-eval-docs"
    assert result["sources"][0]["verified"] is True

    # Assert stored in DB correctly
    stored = articles.get_for_task(db, task["id"])
    assert stored is not None
    assert stored["id"] == result["id"]
    assert stored["title"] == result["title"]
    assert len(stored["sources"]) == 1
    assert stored["sources"][0]["url"] == "https://example.com/live-eval-docs"
    assert stored["sources"][0]["verified"] is True

    # Verify context passed to LLM
    assert len(fake_llm.prompts) == 1
    prompt_json = json.loads(fake_llm.prompts[0])
    assert prompt_json["task"]["title"] == "Build Eval Harness"
    assert prompt_json["user_skill_level"] == "exposure"
    assert prompt_json["demand"] == 0.75


def test_run_writes_article_once_and_is_noop_second_time(db, monkeypatch):
    monkeypatch.setattr("sidequest.agents.articles.url_is_live", lambda u: (True, "live"))

    sample_article_data = {
        "title": "Primer: Building an LLM Eval Harness",
        "reading_minutes": 8,
        "body_md": "## Core concepts\nPrimer content.",
        "further_reading": [],
    }

    fake_llm = FakeLLM(outputs=[sample_article_data])
    monkeypatch.setattr("sidequest.agents.articles.for_agent", lambda s, name: fake_llm)

    settings = Settings()

    # 1. When no active task exists
    res_no_task = articles.run(db, settings)
    assert res_no_task == "no task"

    # 2. When active task exists
    _insert_task(db, status="todo")
    res1 = articles.run(db, settings)
    assert res1 == "article written: Primer: Building an LLM Eval Harness"

    # Verify article is present in DB
    all_articles = articles.list_articles(db)
    assert len(all_articles) == 1

    # 3. Second run: article already exists, should be no-op
    res2 = articles.run(db, settings)
    assert res2 == "article exists"
    assert len(articles.list_articles(db)) == 1


def test_routes_list_get_and_regenerate(db, monkeypatch):
    monkeypatch.setattr("sidequest.agents.articles.url_is_live", lambda u: (True, "live"))
    settings = Settings()
    monkeypatch.setattr("sidequest.routes.articles.open_db", lambda: (db, settings))

    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)

    task1 = _insert_task(db, title="Task 1", gap_skill="RAG")
    task2 = _insert_task(db, title="Task 2", gap_skill="Agents")

    # Initially empty
    resp = client.get("/api/articles")
    assert resp.status_code == 200
    assert resp.json() == []

    # Insert an article directly for task1
    sample1 = {
        "title": "Article 1",
        "reading_minutes": 7,
        "body_md": "Markdown content 1",
        "further_reading": [{"title": "Doc 1", "url": "https://example.com/1", "why": "ref"}],
    }
    fake_llm1 = FakeLLM(outputs=[sample1])
    art1 = articles.write_primer(db, fake_llm1, task1)

    # Insert an article directly for task2
    sample2 = {
        "title": "Article 2",
        "reading_minutes": 12,
        "body_md": "Markdown content 2",
        "further_reading": [],
    }
    fake_llm2 = FakeLLM(outputs=[sample2])
    art2 = articles.write_primer(db, fake_llm2, task2)

    # Test GET /api/articles (returns all, newest first)
    resp = client.get("/api/articles")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 2
    assert data[0]["id"] == art2["id"]
    assert data[1]["id"] == art1["id"]
    assert isinstance(data[1]["sources"], list)
    assert data[1]["sources"][0]["verified"] is True

    # Test GET /api/articles?task_id={task_id}
    resp_t1 = client.get(f"/api/articles?task_id={task1['id']}")
    assert resp_t1.status_code == 200
    t1_articles = resp_t1.json()
    assert len(t1_articles) == 1
    assert t1_articles[0]["id"] == art1["id"]

    # Test GET /api/articles/{article_id}
    resp_get = client.get(f"/api/articles/{art1['id']}")
    assert resp_get.status_code == 200
    assert resp_get.json()["id"] == art1["id"]
    assert resp_get.json()["title"] == "Article 1"

    # Test GET /api/articles/{non_existent} -> 404
    resp_404 = client.get("/api/articles/999999")
    assert resp_404.status_code == 404

    # Test POST /api/articles/task/{task_id} (regenerate)
    regen_sample = {
        "title": "Regenerated Article 1",
        "reading_minutes": 9,
        "body_md": "Regenerated content",
        "further_reading": [],
    }
    fake_llm_regen = FakeLLM(outputs=[regen_sample])
    monkeypatch.setattr("sidequest.routes.articles.for_agent", lambda s, name: fake_llm_regen)

    resp_regen = client.post(f"/api/articles/task/{task1['id']}")
    assert resp_regen.status_code == 200
    regen_data = resp_regen.json()
    assert regen_data["title"] == "Regenerated Article 1"
    assert regen_data["task_id"] == task1["id"]

    # Test POST /api/articles/task/{missing_id} -> 404
    resp_missing_task = client.post("/api/articles/task/888888")
    assert resp_missing_task.status_code == 404

    # Test POST /api/articles/task/{task_id} with LLMError -> 502
    err_llm = FakeLLM(outputs=[LLMError("LLM quota exceeded")])
    monkeypatch.setattr("sidequest.routes.articles.for_agent", lambda s, name: err_llm)
    resp_502 = client.post(f"/api/articles/task/{task1['id']}")
    assert resp_502.status_code == 502
    assert "LLM quota exceeded" in resp_502.json()["detail"]
