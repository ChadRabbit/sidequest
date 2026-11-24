"""Tests for generic career-page DOM job extractor.

No real LLM, no real network requests, no real browser execution.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sidequest.agents import domjobs
from sidequest.agents.domjobs import (
    JobItem,
    Recipe,
    SnapshotPage,
    apply_recipe,
    derive_company,
    is_challenge_text,
    parse_snapshot_nodes,
)
from sidequest.config import Settings
from sidequest.db import DB
from sidequest.llm import LLMError
from sidequest.routes.domjobs import router


class FakeLLM:
    def __init__(self, outputs: list[Any] | None = None):
        self.outputs = list(outputs or [])
        self.prompts: list[str] = []

    def structured(
        self,
        system: str,
        prompt: str,
        schema: type[Any],
        effort: str = "medium",
    ) -> Any:
        self.prompts.append(prompt)
        if not self.outputs:
            raise RuntimeError("FakeLLM exhausted: no output available")
        out = self.outputs.pop(0)
        if isinstance(out, schema):
            return out
        return schema.model_validate(out)

    def chat(self, system: str, messages: list[dict[str, str]], effort: str = "medium") -> str:
        return "ok"


class FailingLLM(FakeLLM):
    def structured(
        self,
        system: str,
        prompt: str,
        schema: type[Any],
        effort: str = "medium",
    ) -> Any:
        raise LLMError("Local Ollama connection failed")


class MockBrowser:
    def __init__(self, snapshot_pages: list[str] | None = None, sid: str = "sq-test-session"):
        self.calls: list[list[str]] = []
        self.snapshot_pages = list(snapshot_pages or [])
        self.sid = sid

    def __call__(self, args: list[str], timeout: int = 30) -> str:
        self.calls.append(list(args))
        if len(args) >= 4 and args[:4] == ["session", "id", "--scope", "worktree"]:
            return f"{self.sid}\n"
        if len(args) >= 3 and args[2] == "snapshot":
            if self.snapshot_pages:
                return self.snapshot_pages.pop(0)
            return ""
        return ""


@pytest.fixture
def test_db(tmp_path: Path) -> DB:
    db = DB(tmp_path / "t.db")
    domjobs.ensure_schema(db)
    return db


def test_derive_company():
    assert derive_company("careers.acme.com") == "acme"
    assert derive_company("acme.com") == "acme"
    assert derive_company("jobs.google.co.uk") == "google"
    assert derive_company("localhost") == "localhost"
    assert derive_company("") == "unknown"


def test_parse_snapshot_nodes():
    snap = """
    - link "Senior AI Engineer" [ref=e12] url="/jobs/1"
    [e13] link "Staff Machine Learning Engineer" href="https://example.com/2" location="Remote"
    - button "Next page" [ref=e99]
    - heading "Engineering Jobs" [ref=e1]
    """
    nodes = parse_snapshot_nodes(snap)
    assert len(nodes) == 4
    assert nodes[0].role == "link"
    assert nodes[0].label == "Senior AI Engineer"
    assert nodes[0].ref == "e12"
    assert nodes[0].link == "/jobs/1"

    assert nodes[1].role == "link"
    assert nodes[1].label == "Staff Machine Learning Engineer"
    assert nodes[1].ref == "e13"
    assert nodes[1].link == "https://example.com/2"
    assert nodes[1].location == "Remote"

    assert nodes[2].role == "button"
    assert nodes[2].label == "Next page"
    assert nodes[2].ref == "e99"


def test_apply_recipe():
    snap = """
    - link "Senior AI Engineer" [ref=e12] url="/jobs/1"
    - link "Staff Machine Learning Engineer" [ref=e13] url="/jobs/2" location="Remote"
    - link "About Us" [ref=e14] url="/about"
    - button "Next" [ref=e99]
    """
    recipe = Recipe(
        role_names=["link"],
        link_prefix="/jobs/",
        title_pattern="Engineer",
        next_label="Next",
    )
    page = apply_recipe(snap, recipe)
    assert len(page.items) == 2
    assert page.items[0].title == "Senior AI Engineer"
    assert page.items[0].ref == "e12"
    assert page.items[1].title == "Staff Machine Learning Engineer"
    assert page.items[1].ref == "e13"
    assert page.next_ref == "e99"


def test_challenge_detection():
    assert is_challenge_text("Please complete captcha to proceed")
    assert is_challenge_text("Just a moment...")
    assert is_challenge_text("Verify you are human")
    assert is_challenge_text("datadome active")
    assert is_challenge_text("cf-chl-bypass")
    assert is_challenge_text("px-captcha error")
    assert is_challenge_text("Are you a human?")
    assert not is_challenge_text("Normal career page with 5 jobs")


# 1. Forbidden hosts refused: linkedin.com, jobs.naukri.com, indeed.com log status="refused" with zero browser or LLM calls.
def test_forbidden_hosts_refused(test_db: DB, monkeypatch: pytest.MonkeyPatch):
    mock_browser = MockBrowser()
    monkeypatch.setattr(domjobs, "run_browser", mock_browser)

    fake_llm = FakeLLM([])
    settings = Settings({
        "career_pages": [
            "https://www.linkedin.com/jobs/view/123",
            "https://jobs.naukri.com/fde-jobs",
            "https://indeed.com/viewjob?jk=abc",
        ]
    })

    summary = domjobs.run(test_db, settings, fake_llm)
    assert "0 postings from 3 sites" in summary
    assert len(mock_browser.calls) == 0
    assert len(fake_llm.prompts) == 0

    runs = test_db.all("SELECT * FROM domjobs_runs ORDER BY id ASC")
    assert len(runs) == 3
    for r in runs:
        assert r["status"] == "refused"
        assert r["note"] == "forbidden_host"

    postings = test_db.all("SELECT * FROM postings")
    assert len(postings) == 0


# 2. Robots disallow: when allowed() returns False, logs status="robots_disallowed" and never calls agent-browser.
def test_robots_disallowed(test_db: DB, monkeypatch: pytest.MonkeyPatch):
    mock_browser = MockBrowser()
    monkeypatch.setattr(domjobs, "run_browser", mock_browser)
    monkeypatch.setattr(domjobs.crawl, "allowed", lambda db, url: False)

    fake_llm = FakeLLM([])
    settings = Settings({
        "career_pages": ["https://careers.restricted.com/jobs"]
    })

    summary = domjobs.run(test_db, settings, fake_llm)
    assert "0 postings from 1 sites" in summary
    assert len(mock_browser.calls) == 0
    assert len(fake_llm.prompts) == 0

    runs = test_db.all("SELECT * FROM domjobs_runs WHERE host=?", "careers.restricted.com")
    assert len(runs) == 1
    assert runs[0]["status"] == "robots_disallowed"

    postings = test_db.all("SELECT * FROM postings")
    assert len(postings) == 0


# 3. First-run pagination & persistence: 2 pages with next_ref="e99", domjobs_max_pages=2;
# verifies session id --scope worktree --prefix sq, open, wait, snapshot -i, click e99, close,
# saves recipe, and inserts postings rows with board="dom" and skills is None.
def test_first_run_pagination_and_persistence(test_db: DB, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(domjobs.crawl, "allowed", lambda db, url: True)
    monkeypatch.setattr(domjobs.time, "sleep", lambda s: None)

    page1_snap = '- link "Forward Deployed Engineer" [ref=e1] url="/jobs/fde"\n- button "Next" [ref=e99]'
    page2_snap = '- link "AI Systems Architect" [ref=e2] url="/jobs/ai-arch"'

    mock_browser = MockBrowser(snapshot_pages=[page1_snap, page2_snap], sid="sq-w3")
    monkeypatch.setattr(domjobs, "run_browser", mock_browser)

    page1_out = SnapshotPage(
        items=[JobItem(title="Forward Deployed Engineer", ref="e1", link="/jobs/fde", location="San Francisco")],
        next_ref="e99",
        recipe=Recipe(role_names=["link"], link_prefix="/jobs/", title_pattern="", next_label="Next"),
    )
    page2_out = SnapshotPage(
        items=[JobItem(title="AI Systems Architect", ref="e2", link="/jobs/ai-arch", location="Remote")],
        next_ref=None,
    )
    fake_llm = FakeLLM([page1_out, page2_out])

    settings = Settings({
        "career_pages": ["https://careers.acme.com/openings"],
        "domjobs_max_pages": 2,
    })

    summary = domjobs.run(test_db, settings, fake_llm)
    assert "2 postings from 1 sites" in summary
    assert "0 healed" in summary

    # Verify browser interaction sequence
    expected_args = [
        ["session", "id", "--scope", "worktree", "--prefix", "sq"],
        ["--session", "sq-w3", "open", "https://careers.acme.com/openings"],
        ["--session", "sq-w3", "wait"],
        ["--session", "sq-w3", "snapshot", "-i"],
        ["--session", "sq-w3", "click", "e99"],
        ["--session", "sq-w3", "wait"],
        ["--session", "sq-w3", "snapshot", "-i"],
        ["--session", "sq-w3", "close"],
    ]
    assert mock_browser.calls == expected_args

    # Verify saved recipe in domjobs_recipes
    recipe_row = test_db.one("SELECT * FROM domjobs_recipes WHERE host=?", "careers.acme.com")
    assert recipe_row is not None
    assert recipe_row["company"] == "acme"
    assert recipe_row["last_count"] == 2
    saved_recipe = json.loads(recipe_row["recipe_json"])
    assert saved_recipe["link_prefix"] == "/jobs/"

    # Verify postings inserted with board='dom' and skills is None
    postings = test_db.all("SELECT * FROM postings ORDER BY id ASC")
    assert len(postings) == 2
    for p in postings:
        assert p["board"] == "dom"
        assert p["company"] == "acme"
        assert p["skills"] is None
        assert p["url"].startswith("https://careers.acme.com/jobs/")

    # Verify domjobs_runs log
    runs = test_db.all("SELECT * FROM domjobs_runs WHERE host=?", "careers.acme.com")
    assert len(runs) == 1
    assert runs[0]["status"] == "ok"
    assert runs[0]["items_count"] == 2
    assert runs[0]["pages"] == 2
    assert runs[0]["used_recipe"] == 0
    assert runs[0]["healed"] == 0
    assert runs[0]["note"] == "learned"


# 4. Recipe reuse (0 LLM calls): second run against matching snapshot uses stored recipe, leaves fake_llm.prompts == [], and logs used_recipe=1, healed=0.
def test_recipe_reuse_zero_llm_calls(test_db: DB, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(domjobs.crawl, "allowed", lambda db, url: True)
    monkeypatch.setattr(domjobs.time, "sleep", lambda s: None)

    # Pre-populate recipe
    existing_recipe = Recipe(role_names=["link"], link_prefix="/careers/", next_label="")
    test_db.run(
        """
        INSERT INTO domjobs_recipes (host, company, recipe_json, last_count, updated_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        "jobs.techcorp.io",
        "techcorp",
        existing_recipe.model_dump_json(),
        2,
        "2026-11-24T00:00:00Z",
    )

    page_snap = """
    - link "Staff AI Infrastructure Engineer" [ref=e10] url="/careers/ai-infra" location="Seattle"
    - link "Senior Agentic Engineer" [ref=e11] url="/careers/agentic-eng" location="Remote"
    """
    mock_browser = MockBrowser(snapshot_pages=[page_snap], sid="sq-reuse")
    monkeypatch.setattr(domjobs, "run_browser", mock_browser)

    fake_llm = FakeLLM([])  # Should NEVER be called
    settings = Settings({
        "career_pages": ["https://jobs.techcorp.io/all"],
        "domjobs_max_pages": 1,
    })

    summary = domjobs.run(test_db, settings, fake_llm)
    assert "2 postings from 1 sites" in summary
    assert fake_llm.prompts == []

    runs = test_db.all("SELECT * FROM domjobs_runs WHERE host=?", "jobs.techcorp.io")
    assert len(runs) == 1
    assert runs[0]["status"] == "ok"
    assert runs[0]["used_recipe"] == 1
    assert runs[0]["healed"] == 0
    assert runs[0]["note"] == "recipe"
    assert runs[0]["items_count"] == 2

    # Verify updated last_count in recipes
    r_row = test_db.one("SELECT * FROM domjobs_recipes WHERE host=?", "jobs.techcorp.io")
    assert r_row["last_count"] == 2


# 5. Self-healing trigger: with last_count=4, a mutated snapshot yielding 1 item (< 50%) triggers FakeLLM,
# updates domjobs_recipes, inserts the healed jobs, and logs healed=1, note="healed".
def test_self_healing_trigger(test_db: DB, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(domjobs.crawl, "allowed", lambda db, url: True)
    monkeypatch.setattr(domjobs.time, "sleep", lambda s: None)

    # Recipe previously found 4 items looking for link_prefix="/v1/jobs/"
    old_recipe = Recipe(role_names=["link"], link_prefix="/v1/jobs/", next_label="")
    test_db.run(
        """
        INSERT INTO domjobs_recipes (host, company, recipe_json, last_count, updated_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        "careers.startup.ai",
        "startup",
        old_recipe.model_dump_json(),
        4,
        "2026-11-24T00:00:00Z",
    )

    # Site restructured URLs to "/positions/": only 1 item matches old "/v1/jobs/"
    mutated_snap = """
    - link "Legacy Tech Writer" [ref=e1] url="/v1/jobs/writer"
    - link "Founding AI Engineer" [ref=e2] url="/positions/founding-ai" location="SF"
    - link "Lead Evaluation Engineer" [ref=e3] url="/positions/lead-eval" location="SF"
    - link "Forward Deployed Specialist" [ref=e4] url="/positions/fde-spec" location="Remote"
    """
    mock_browser = MockBrowser(snapshot_pages=[mutated_snap], sid="sq-heal")
    monkeypatch.setattr(domjobs, "run_browser", mock_browser)

    # FakeLLM re-parses snapshot to heal the recipe
    healed_page = SnapshotPage(
        items=[
            JobItem(title="Legacy Tech Writer", ref="e1", link="/v1/jobs/writer"),
            JobItem(title="Founding AI Engineer", ref="e2", link="/positions/founding-ai", location="SF"),
            JobItem(title="Lead Evaluation Engineer", ref="e3", link="/positions/lead-eval", location="SF"),
            JobItem(title="Forward Deployed Specialist", ref="e4", link="/positions/fde-spec", location="Remote"),
        ],
        recipe=Recipe(role_names=["link"], link_prefix="", next_label=""),
    )
    fake_llm = FakeLLM([healed_page])

    settings = Settings({
        "career_pages": ["https://careers.startup.ai/jobs"],
        "domjobs_max_pages": 1,
    })

    summary = domjobs.run(test_db, settings, fake_llm)
    assert "4 postings from 1 sites (1 healed, 0 challenges)" in summary
    assert len(fake_llm.prompts) == 1

    # Verify domjobs_runs row has healed=1, note="healed", used_recipe=1
    runs = test_db.all("SELECT * FROM domjobs_runs WHERE host=?", "careers.startup.ai")
    assert len(runs) == 1
    assert runs[0]["status"] == "ok"
    assert runs[0]["used_recipe"] == 1
    assert runs[0]["healed"] == 1
    assert runs[0]["note"] == "healed"
    assert runs[0]["items_count"] == 4

    # Verify domjobs_recipes updated last_count
    rec = test_db.one("SELECT * FROM domjobs_recipes WHERE host=?", "careers.startup.ai")
    assert rec["last_count"] == 4


# 6. Challenge stop: snapshot containing "Verify you are human" aborts pagination, logs status="challenge", inserts 0 postings, and still calls close.
def test_challenge_stop(test_db: DB, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(domjobs.crawl, "allowed", lambda db, url: True)
    monkeypatch.setattr(domjobs.time, "sleep", lambda s: None)

    challenge_snap = "<html><body>Please Verify you are human before accessing careers.</body></html>"
    mock_browser = MockBrowser(snapshot_pages=[challenge_snap], sid="sq-cf")
    monkeypatch.setattr(domjobs, "run_browser", mock_browser)

    fake_llm = FakeLLM([])
    settings = Settings({
        "career_pages": ["https://careers.clouddefense.io/jobs"],
        "domjobs_max_pages": 3,
    })

    summary = domjobs.run(test_db, settings, fake_llm)
    assert "0 postings from 1 sites (0 healed, 1 challenges)" in summary

    # Browser must still be closed in finally
    assert ["--session", "sq-cf", "close"] in mock_browser.calls

    # Run row must be challenge
    runs = test_db.all("SELECT * FROM domjobs_runs WHERE host=?", "careers.clouddefense.io")
    assert len(runs) == 1
    assert runs[0]["status"] == "challenge"
    assert runs[0]["note"] == "challenge"
    assert runs[0]["items_count"] == 0

    # No postings inserted
    postings = test_db.all("SELECT * FROM postings WHERE company='clouddefense'")
    assert len(postings) == 0


# 7. Routes & 502 handling: tests GET /api/domjobs/recipes, DELETE /api/domjobs/recipes/{host}, and POST /api/domjobs/run mapping LLMError to HTTP 502.
def test_routes_and_502_handling(test_db: DB, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(domjobs.crawl, "allowed", lambda db, url: True)
    monkeypatch.setattr(domjobs.time, "sleep", lambda s: None)

    # Populate a recipe
    rec = Recipe(role_names=["link"], link_prefix="/jobs/")
    test_db.run(
        "INSERT INTO domjobs_recipes (host, company, recipe_json, last_count, updated_at) VALUES (?, ?, ?, ?, ?)",
        "careers.routertest.com",
        "routertest",
        rec.model_dump_json(),
        3,
        "2026-11-24T00:00:00Z",
    )

    settings = Settings({
        "career_pages": ["https://careers.routertest.com/jobs"],
        "domjobs_max_pages": 1,
    })

    from sidequest.routes import domjobs as domjobs_routes
    monkeypatch.setattr(domjobs_routes, "open_db", lambda: (test_db, settings))

    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)

    # 1. GET /api/domjobs/recipes
    resp = client.get("/api/domjobs/recipes")
    assert resp.status_code == 200
    data = resp.json()
    assert "recipes" in data
    assert len(data["recipes"]) == 1
    assert data["recipes"][0]["host"] == "careers.routertest.com"

    # 2. DELETE /api/domjobs/recipes/{host}
    del_resp = client.delete("/api/domjobs/recipes/careers.routertest.com")
    assert del_resp.status_code == 200
    assert del_resp.json() == {"deleted": "careers.routertest.com"}
    assert test_db.one("SELECT * FROM domjobs_recipes WHERE host=?", "careers.routertest.com") is None

    # 3. POST /api/domjobs/run with normal run
    mock_browser = MockBrowser(
        snapshot_pages=['- link "Backend Engineer" [ref=e1] url="/jobs/1"'],
        sid="sq-routes",
    )
    monkeypatch.setattr(domjobs, "run_browser", mock_browser)
    fake_llm = FakeLLM([
        SnapshotPage(
            items=[JobItem(title="Backend Engineer", ref="e1", link="/jobs/1")],
            recipe=Recipe(role_names=["link"], link_prefix="/jobs/"),
        )
    ])
    monkeypatch.setattr(domjobs, "for_agent", lambda s, name: fake_llm)

    run_resp = client.post("/api/domjobs/run")
    assert run_resp.status_code == 200
    assert "summary" in run_resp.json()
    assert "1 postings from 1 sites" in run_resp.json()["summary"]

    # 4. GET /api/domjobs/runs
    runs_resp = client.get("/api/domjobs/runs")
    assert runs_resp.status_code == 200
    runs_data = runs_resp.json()
    assert "runs" in runs_data
    assert len(runs_data["runs"]) >= 1

    # 5. POST /api/domjobs/run with LLMError -> HTTP 502
    monkeypatch.setattr(domjobs, "for_agent", lambda s, name: FailingLLM())
    err_resp = client.post("/api/domjobs/run")
    assert err_resp.status_code == 502
    assert "Local Ollama connection failed" in err_resp.json()["detail"]
