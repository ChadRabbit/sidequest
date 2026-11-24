"""Tests for the AI news agent and routes."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

# relative, so the 3-day news window never makes this test rot
RECENT = format_datetime(datetime.now(timezone.utc) - timedelta(hours=6), usegmt=True)

from datetime import datetime, timedelta, timezone
import hashlib
import json

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from sidequest.agents import news
from sidequest.config import Settings
from sidequest.db import DB, now
from sidequest.llm import LLMError
from sidequest.routes import news as news_route


class FakeLLM:
    def __init__(self, outputs: list[dict | Exception] | None = None) -> None:
        self.outputs = list(outputs or [])
        self.prompts: list[str] = []

    def structured(self, system: str, prompt: str, schema: type, effort: str = "medium"):
        self.prompts.append(prompt)
        if not self.outputs:
            raise LLMError("FakeLLM ran out of outputs")
        out = self.outputs.pop(0)
        if isinstance(out, Exception):
            raise out
        return schema.model_validate(out)

    def chat(self, system: str, messages: list[dict[str, str]], effort: str = "medium") -> str:
        return "ok"


class MockResponse:
    def __init__(self, text: str, status_code: int = 200) -> None:
        self.text = text
        self.status_code = status_code


@pytest.fixture
def db(tmp_path) -> DB:
    d = DB(tmp_path / "t.db")
    news.ensure_schema(d)
    news.ensure_schema(d)  # idempotent test
    d.set_json(
        "profile",
        {"name": "Devansh", "years_experience": 5, "skills": ["Python", "Docker"]},
    )
    d.set_json(
        "goal",
        {
            "target_role": "Forward Deployed Engineer",
            "hours_per_week": 10,
            "notes": "Targeting AI engineering roles",
        },
    )
    return d


SAMPLE_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>AI Research News</title>
    <link>https://example.com/rss</link>
    <item>
      <title>LLM Evaluation in Practice</title>
      <link>https://example.com/evals-in-practice</link>
      <pubDate>Mon, 21 Nov 2026 12:00:00 GMT</pubDate>
      <description>&lt;p&gt;Comprehensive &lt;b&gt;guide&lt;/b&gt; to benchmarking LLMs and eval harnesses.&lt;/p&gt;</description>
    </item>
  </channel>
</rss>
"""

SAMPLE_ATOM = """<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>Simon Willison Weblog</title>
  <link href="https://simonwillison.net/"/>
  <entry>
    <title>Building Agents with MCP</title>
    <link href="https://simonwillison.net/2026/mcp-agents/" rel="alternate"/>
    <published>2026-11-21T18:00:00Z</published>
    <summary type="html">&lt;div&gt;How the Model Context Protocol transforms AI agent development.&lt;/div&gt;</summary>
  </entry>
</feed>
"""

SAMPLE_HN_JSON = json.dumps({
    "hits": [
        {
            "objectID": "991001",
            "title": "Show HN: Open Source RAG Benchmarking Toolkit",
            "url": "https://github.com/example/rag-bench",
            "created_at": "2026-11-21T15:00:00Z",
            "story_text": "<p>A new toolkit for evaluating retrieval augmented generation pipelines.</p>",
        },
        {
            "objectID": "991002",
            "title": "Ask HN: How do you do fine-tuning for local models?",
            "url": None,
            "created_at": "2026-11-21T16:00:00Z",
            "story_text": "Discussion on LoRA fine-tuning techniques.",
        },
    ]
})


def test_parse_rss_and_atom() -> None:
    # RSS 2.0 parsing
    rss_items = news._parse_feed("https://example.com/rss.xml", SAMPLE_RSS)
    assert len(rss_items) == 1
    rss_item = rss_items[0]
    assert rss_item["title"] == "LLM Evaluation in Practice"
    assert rss_item["url"] == "https://example.com/evals-in-practice"
    assert rss_item["published"] == "Mon, 21 Nov 2026 12:00:00 GMT"
    assert rss_item["summary"] == "Comprehensive guide to benchmarking LLMs and eval harnesses."

    # Atom parsing
    atom_items = news._parse_feed("https://simonwillison.net/atom/everything/", SAMPLE_ATOM)
    assert len(atom_items) == 1
    atom_item = atom_items[0]
    assert atom_item["title"] == "Building Agents with MCP"
    assert atom_item["url"] == "https://simonwillison.net/2026/mcp-agents/"
    assert atom_item["published"] == "2026-11-21T18:00:00Z"
    assert (
        atom_item["summary"]
        == "How the Model Context Protocol transforms AI agent development."
    )


def test_parse_hn_json() -> None:
    hn_items = news._parse_feed(
        "https://hn.algolia.com/api/v1/search?tags=story&query=LLM",
        SAMPLE_HN_JSON,
    )
    assert len(hn_items) == 2
    assert hn_items[0]["title"] == "Show HN: Open Source RAG Benchmarking Toolkit"
    assert hn_items[0]["url"] == "https://github.com/example/rag-bench"
    assert "retrieval augmented generation" in hn_items[0]["summary"]

    # Fallback to ycombinator item URL when url is null
    assert hn_items[1]["url"] == "https://news.ycombinator.com/item?id=991002"
    assert "fine-tuning" in hn_items[1]["summary"]


def test_deduplicate_by_url_hash_and_fault_tolerance(db: DB, monkeypatch: pytest.MonkeyPatch) -> None:
    feed1_xml = """<rss version="2.0"><channel><item>
        <title>Item 1</title>
        <link>https://example.com/item1</link>
        <pubDate>""" + RECENT + """</pubDate>
        <description>Summary 1</description>
    </item></channel></rss>"""

    feed3_xml = """<rss version="2.0"><channel>
        <item>
            <title>Item 1 Duplicate</title>
            <link>https://example.com/item1</link>
            <pubDate>""" + RECENT + """</pubDate>
            <description>Duplicate summary</description>
        </item>
        <item>
            <title>Item 2</title>
            <link>https://example.com/item2</link>
            <pubDate>Mon, 21 Nov 2026 11:00:00 GMT</pubDate>
            <description>Summary 2</description>
        </item>
    </channel></rss>"""

    def mock_safe_get(url: str, hops: int = 5, timeout: float = 20):
        if "feed1" in url:
            return MockResponse(feed1_xml, 200), url
        if "feed2-failing" in url:
            raise RuntimeError("Connection timed out")
        if "feed3" in url:
            return MockResponse(feed3_xml, 200), url
        return MockResponse("", 404), url

    monkeypatch.setattr(news, "safe_get", mock_safe_get)

    settings = Settings({
        "news_feeds": [
            {"name": "Feed 1", "url": "https://example.com/feed1.xml"},
            {"name": "Feed 2 Failing", "url": "https://example.com/feed2-failing.xml"},
            {"name": "Feed 3", "url": "https://example.com/feed3.xml"},
        ]
    })

    now_dt = datetime(2026, 11, 21, 12, 0, 0, tzinfo=timezone.utc)
    n_new, errors = news.fetch_items(db, settings, now_dt=now_dt)

    # Feed 1 adds 1 item; Feed 2 fails; Feed 3 adds 1 new item (skips duplicate Item 1)
    assert n_new == 2
    assert len(errors) == 1
    assert "Feed 2 Failing" in errors[0]

    # Verify rows in DB
    rows = db.all("SELECT id, url, title FROM news_items ORDER BY title ASC")
    assert len(rows) == 2
    assert rows[0]["url"] == "https://example.com/item1"
    assert rows[0]["id"] == hashlib.sha1(b"https://example.com/item1").hexdigest()
    assert rows[1]["url"] == "https://example.com/item2"

    # Fetching again inserts 0 items due to deduplication
    n_new_again, errors_again = news.fetch_items(db, settings, now_dt=now_dt)
    assert n_new_again == 0


def test_date_filtering_published_within_3_days(db: DB, monkeypatch: pytest.MonkeyPatch) -> None:
    now_dt = datetime(2026, 11, 21, 12, 0, 0, tzinfo=timezone.utc)
    feed_xml = f"""<rss version="2.0"><channel>
        <item>
            <title>Recent Post</title>
            <link>https://example.com/recent</link>
            <pubDate>{(now_dt - timedelta(days=1)).strftime("%a, %d %b %Y %H:%M:%S GMT")}</pubDate>
            <description>Recent LLM news</description>
        </item>
        <item>
            <title>Old Post</title>
            <link>https://example.com/old</link>
            <pubDate>{(now_dt - timedelta(days=5)).strftime("%a, %d %b %Y %H:%M:%S GMT")}</pubDate>
            <description>Old news</description>
        </item>
        <item>
            <title>Undated Post</title>
            <link>https://example.com/undated</link>
            <description>No date available</description>
        </item>
    </channel></rss>"""

    monkeypatch.setattr(news, "safe_get", lambda url, *args, **kwargs: (MockResponse(feed_xml, 200), url))

    settings = Settings({
        "news_feeds": [{"name": "Test Feed", "url": "https://example.com/feed.xml"}]
    })

    n_new, errors = news.fetch_items(db, settings, now_dt=now_dt)
    assert n_new == 2  # Recent and Undated are inserted, Old is skipped
    rows = db.all("SELECT title FROM news_items ORDER BY title ASC")
    titles = [r["title"] for r in rows]
    assert titles == ["Recent Post", "Undated Post"]


def test_prefilter_matches_gap_terms_and_caps_40(db: DB) -> None:
    # Insert gaps and skills
    db.run(
        "INSERT INTO gaps(skill, demand, have, priority, why, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
        "Vector Search",
        0.9,
        "exposure",
        0.85,
        "High market demand",
        now(),
    )
    db.run(
        "INSERT INTO skills(skill, level, evidence, source_ref, updated_at) VALUES (?, ?, ?, ?, ?)",
        "LangChain",
        "working",
        "Used in project",
        "resume",
        now(),
    )

    # Insert test news items directly
    # 1. Matches gap skill "Vector Search"
    db.run(
        "INSERT INTO news_items(id, source, title, url, published, summary, score, why, status, fetched_at) "
        "VALUES ('id-gap', 'S', 'Scaling Vector Search', 'https://e.com/1', '', 'All about vector databases', NULL, NULL, 'new', ?)",
        now(),
    )
    # 2. Matches user skill "LangChain"
    db.run(
        "INSERT INTO news_items(id, source, title, url, published, summary, score, why, status, fetched_at) "
        "VALUES ('id-skill', 'S', 'LangChain v1.0 Released', 'https://e.com/2', '', 'Framework updates', NULL, NULL, 'new', ?)",
        now(),
    )
    # 3. Matches target role "Forward Deployed"
    db.run(
        "INSERT INTO news_items(id, source, title, url, published, summary, score, why, status, fetched_at) "
        "VALUES ('id-role', 'S', 'The Rise of Forward Deployed Engineering', 'https://e.com/3', '', 'Industry trends', NULL, NULL, 'new', ?)",
        now(),
    )
    # 4. Matches builtin term "fine-tuning"
    db.run(
        "INSERT INTO news_items(id, source, title, url, published, summary, score, why, status, fetched_at) "
        "VALUES ('id-builtin', 'S', 'LoRA fine-tuning guide', 'https://e.com/4', '', 'Optimizing open weights', NULL, NULL, 'new', ?)",
        now(),
    )
    # 5. Completely unrelated - should be filtered out
    db.run(
        "INSERT INTO news_items(id, source, title, url, published, summary, score, why, status, fetched_at) "
        "VALUES ('id-unrelated', 'S', 'Best Italian Pasta Recipes', 'https://e.com/5', '', 'Flour and eggs', NULL, NULL, 'new', ?)",
        now(),
    )

    candidates = news.prefilter(db)
    candidate_ids = {c["id"] for c in candidates}

    assert "id-gap" in candidate_ids
    assert "id-skill" in candidate_ids
    assert "id-role" in candidate_ids
    assert "id-builtin" in candidate_ids
    assert "id-unrelated" not in candidate_ids

    # Test cap at 40 candidates
    for i in range(50):
        db.run(
            "INSERT INTO news_items(id, source, title, url, published, summary, score, why, status, fetched_at) "
            "VALUES (?, 'S', ?, ?, '', 'Agent evaluations', NULL, NULL, 'new', ?)",
            f"id-many-{i}",
            f"Agent Benchmark {i}",
            f"https://e.com/many/{i}",
            now(),
        )

    capped_candidates = news.prefilter(db)
    assert len(capped_candidates) == 40


def test_rank_ignores_unknown_ids_and_drops_score_below_half(db: DB) -> None:
    # Set up candidates
    cand1 = {"id": "c1", "title": "RAG Evaluation Framework", "summary": "How to eval RAG"}
    cand2 = {"id": "c2", "title": "Minor Model Update", "summary": "Version bump"}
    cand3 = {"id": "c3", "title": "Model Context Protocol in Practice", "summary": "MCP tools"}

    for c in [cand1, cand2, cand3]:
        db.run(
            "INSERT INTO news_items(id, source, title, url, published, summary, score, why, status, fetched_at) "
            "VALUES (?, 'S', ?, ?, '', ?, NULL, NULL, 'new', ?)",
            c["id"],
            c["title"],
            f"https://e.com/{c['id']}",
            c["summary"],
            now(),
        )

    # Fake LLM output with:
    # - c1: score 0.85 (keep)
    # - c2: score 0.35 (drop, score < 0.5)
    # - c3: score 0.75 (keep)
    # - unknown_id: score 0.95 (ignore, unknown)
    fake_ranked = {
        "items": [
            {"id": "c1", "score": 0.85, "why": "Directly addresses your RAG evaluation gap"},
            {"id": "c2", "score": 0.35, "why": "Minor update with little impact"},
            {"id": "unknown_id", "score": 0.95, "why": "Invented item by hallucinating LLM"},
            {"id": "c3", "score": 0.75, "why": "Relevant to MCP agent architecture"},
        ]
    }
    llm = FakeLLM([fake_ranked])

    picked = news.rank(db, llm, [cand1, cand2, cand3])
    picked_ids = [p["id"] for p in picked]

    assert picked_ids == ["c1", "c3"]  # Sorted by score descending, unknown ignored, <0.5 dropped
    assert len(picked) == 2

    row_c1 = db.one("SELECT score, why FROM news_items WHERE id='c1'")
    assert row_c1["score"] == 0.85
    assert "Directly addresses your RAG" in row_c1["why"]

    row_c2 = db.one("SELECT score, why FROM news_items WHERE id='c2'")
    assert row_c2["score"] is None
    assert row_c2["why"] is None

    row_c3 = db.one("SELECT score, why FROM news_items WHERE id='c3'")
    assert row_c3["score"] == 0.75


def test_full_run_and_digest(db: DB, monkeypatch: pytest.MonkeyPatch) -> None:
    feed_xml = """<rss version="2.0"><channel>
        <item>
            <title>Building Evaluators for LLM Systems</title>
            <link>https://example.com/evals</link>
            <pubDate>""" + RECENT + """</pubDate>
            <description>Eval harness guide</description>
        </item>
    </channel></rss>"""
    monkeypatch.setattr(news, "safe_get", lambda url, *args, **kwargs: (MockResponse(feed_xml, 200), url))

    fake_output = {
        "items": [
            {
                "id": hashlib.sha1(b"https://example.com/evals").hexdigest(),
                "score": 0.9,
                "why": "Core requirement for forward deployed AI roles",
            }
        ]
    }
    fake_llm = FakeLLM([fake_output])
    settings = Settings({
        "news_feeds": [{"name": "Test Source", "url": "https://example.com/rss.xml"}]
    })

    summary = news.run(db, settings, llm=fake_llm)
    assert summary == "1 fetched, 1 picked"

    digest = db.get_json("news_digest")
    assert digest is not None
    assert len(digest["ids"]) == 1

    picks = news.get_picks(db, limit=10)
    assert len(picks) == 1
    assert picks[0]["id"] == digest["ids"][0]


def test_routes(db: DB, monkeypatch: pytest.MonkeyPatch) -> None:
    app = FastAPI()
    app.include_router(news_route.router)
    client = TestClient(app)

    # Patch open_db to use our test db
    monkeypatch.setattr(news_route, "open_db", lambda *args, **kwargs: (db, Settings()))

    # Insert two items: one scored 'new', one scored 'saved', one 'dismissed'
    now_str = now()
    db.run(
        "INSERT INTO news_items(id, source, title, url, published, summary, score, why, status, fetched_at) "
        "VALUES ('item-new', 'S', 'New Pick', 'https://e.com/new', '', 'Summary', 0.8, 'Why new', 'new', ?)",
        now_str,
    )
    db.run(
        "INSERT INTO news_items(id, source, title, url, published, summary, score, why, status, fetched_at) "
        "VALUES ('item-saved', 'S', 'Saved Pick', 'https://e.com/saved', '', 'Summary', 0.9, 'Why saved', 'saved', ?)",
        now_str,
    )
    db.run(
        "INSERT INTO news_items(id, source, title, url, published, summary, score, why, status, fetched_at) "
        "VALUES ('item-dismissed', 'S', 'Dismissed Pick', 'https://e.com/dismissed', '', 'Summary', 0.95, 'Why dis', 'dismissed', ?)",
        now_str,
    )
    db.set_json("news_digest", {"at": now_str, "ids": ["item-saved", "item-new"]})
    db.set_json("news_errors", ["Feed warning: 1 slow request"])

    # 1. GET /api/news
    resp = client.get("/api/news")
    assert resp.status_code == 200
    data = resp.json()
    assert "items" in data
    assert "errors" in data
    assert len(data["items"]) == 2  # item-saved and item-new; item-dismissed is excluded
    assert data["errors"] == ["Feed warning: 1 slow request"]
    assert data["items"][0]["id"] == "item-saved"
    assert data["items"][1]["id"] == "item-new"

    # 2. PATCH /api/news/{item_id} - valid status update
    patch_resp = client.patch("/api/news/item-new", json={"status": "saved"})
    assert patch_resp.status_code == 200
    assert patch_resp.json()["status"] == "saved"

    # 3. PATCH /api/news/{item_id} - invalid status
    bad_resp = client.patch("/api/news/item-new", json={"status": "invalid_status"})
    assert bad_resp.status_code == 400
    assert "invalid status" in bad_resp.json()["detail"]

    # 4. PATCH /api/news/{item_id} - 404 for missing item
    not_found_resp = client.patch("/api/news/non-existent-id", json={"status": "read"})
    assert not_found_resp.status_code == 404

    # 5. POST /api/news/refresh - success
    monkeypatch.setattr(news, "fetch_items", lambda *a, **k: (1, []))
    monkeypatch.setattr(news, "prefilter", lambda *a, **k: [])
    refresh_resp = client.post("/api/news/refresh")
    assert refresh_resp.status_code == 200
    assert "summary" in refresh_resp.json()
    assert "items" in refresh_resp.json()

    # 6. POST /api/news/refresh - LLMError -> 502
    def broken_run(*args, **kwargs):
        raise LLMError("Provider unavailable")

    monkeypatch.setattr(news, "run", broken_run)
    err_resp = client.post("/api/news/refresh")
    assert err_resp.status_code == 502
    assert "Provider unavailable" in err_resp.json()["detail"]
