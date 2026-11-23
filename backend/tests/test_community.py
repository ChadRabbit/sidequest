from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sidequest.agents import community
from sidequest.config import Settings
from sidequest.db import DB, now
from sidequest.llm import LLMError
from sidequest.routes.community import router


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
    community.ensure_schema(d)
    community.ensure_schema(d)  # verify schema creation is idempotent
    d.set_json("profile", {"name": "Test User", "years_experience": 4, "skills": ["python", "docker"]})
    d.set_json("goal", {"target_role": "Forward Deployed Engineer", "hours_per_week": 8, "notes": "AI/LLM"})
    d.run(
        "INSERT INTO gaps(skill, demand, have, priority, why, updated_at) VALUES(?,?,?,?,?,?)",
        "LLM evals",
        0.8,
        "none",
        0.9,
        "top gap",
        now(),
    )
    return d


@pytest.fixture
def settings(tmp_path):
    return Settings(
        data={
            "community": {
                "reddit": {"subreddits": ["developersIndia"], "queries": ["forward deployed engineer"]},
                "telegram": ["@test_channel"],
            }
        }
    )


def test_ensure_schema_creates_tables_and_indexes(db):
    raw = db.all("SELECT * FROM community_raw")
    facts = db.all("SELECT * FROM community_facts")
    assert raw == []
    assert facts == []


def test_reddit_not_configured_returns_cleanly_without_exception(db, settings, monkeypatch):
    monkeypatch.delenv("REDDIT_CLIENT_ID", raising=False)
    monkeypatch.delenv("REDDIT_CLIENT_SECRET", raising=False)
    monkeypatch.delenv("REDDIT_USERNAME", raising=False)
    monkeypatch.delenv("REDDIT_PASSWORD", raising=False)

    n, note = community.collect_reddit(db, settings)
    assert n == 0
    assert "not configured" in note


def test_reddit_search_and_comments_parsing_from_canned_json(db, settings, monkeypatch):
    monkeypatch.setenv("REDDIT_CLIENT_ID", "fake_id")
    monkeypatch.setenv("REDDIT_CLIENT_SECRET", "fake_secret")
    monkeypatch.setenv("REDDIT_USERNAME", "fake_user")
    monkeypatch.setenv("REDDIT_PASSWORD", "fake_pass")

    search_canned = {
        "data": {
            "children": [
                {
                    "data": {
                        "id": "sub_1",
                        "title": "FDE salary in Bangalore",
                        "selftext": "Offering 35 LPA at startup for FDE role",
                        "score": 42,
                        "permalink": "/r/developersIndia/comments/sub_1/fde_salary/",
                        "created_utc": 1700000000,
                        "num_comments": 1,
                    }
                }
            ]
        }
    }

    comments_canned = [
        {"data": {"children": []}},
        {
            "data": {
                "children": [
                    {
                        "data": {
                            "id": "c_1",
                            "body": "35 LPA is standard for 4 yoe in Bangalore",
                            "score": 15,
                            "permalink": "/r/developersIndia/comments/sub_1/fde_salary/c_1/",
                            "created_utc": 1700000100,
                        }
                    }
                ]
            }
        },
    ]

    def mock_post(url, *args, **kwargs):
        if "access_token" in url:
            return httpx.Response(200, json={"access_token": "bearer_123"}, headers={})
        return httpx.Response(404)

    def mock_get(url, *args, **kwargs):
        if "/search" in url:
            return httpx.Response(200, json=search_canned, headers={"x-ratelimit-remaining": "50"})
        if "/comments/" in url:
            return httpx.Response(200, json=comments_canned, headers={"x-ratelimit-remaining": "49"})
        return httpx.Response(404)

    client = httpx.Client()
    monkeypatch.setattr(client, "post", mock_post)
    monkeypatch.setattr(client, "get", mock_get)

    n, note = community.collect_reddit(db, settings, client=client)
    assert n == 2  # 1 post + 1 comment
    assert note == ""

    rows = db.all("SELECT * FROM community_raw ORDER BY id")
    assert len(rows) == 2
    post_row = db.one("SELECT * FROM community_raw WHERE id='reddit:sub_1'")
    assert post_row["score"] == 42
    assert post_row["url"] == "https://reddit.com/r/developersIndia/comments/sub_1/fde_salary/"
    assert post_row["processed"] == 0

    comment_row = db.one("SELECT * FROM community_raw WHERE id='reddit:c_1'")
    assert comment_row["score"] == 15
    assert comment_row["processed"] == 0


def test_reddit_rate_limit_header_handling_calls_sleep(monkeypatch):
    sleep_calls = []

    def mock_sleep(seconds):
        sleep_calls.append(seconds)

    monkeypatch.setattr(community.time, "sleep", mock_sleep)

    resp = httpx.Response(200, headers={"X-Ratelimit-Remaining": "3.5", "X-Ratelimit-Reset": "2.0"})
    community._check_rate_limit(resp)
    assert sleep_calls == [2.0]

    # When remaining >= 5, should not sleep
    sleep_calls.clear()
    resp_ok = httpx.Response(200, headers={"X-Ratelimit-Remaining": "15.0", "X-Ratelimit-Reset": "2.0"})
    community._check_rate_limit(resp_ok)
    assert sleep_calls == []


def test_telegram_skipped_when_session_file_is_missing(db, settings, monkeypatch, tmp_path):
    monkeypatch.setattr(community, "get_telegram_session_path", lambda: tmp_path / "nonexistent.session")
    monkeypatch.setenv("TELEGRAM_API_ID", "12345")
    monkeypatch.setenv("TELEGRAM_API_HASH", "hash123")

    n, note = community.collect_telegram(db, settings)
    assert n == 0
    assert "telegram not configured" in note
    assert "telegram-login" in note


def test_extraction_with_fake_llm_and_no_reprocessing(db):
    # Insert two raw records
    db.run(
        """INSERT INTO community_raw (id, source, channel, url, title, text, score, created_at, fetched_at, processed)
        VALUES ('reddit:p1', 'reddit', 'developersIndia', 'https://reddit.com/p1', 'Palantir offer', 'Got 30 LPA for FDE', 25, ?, ?, 0)""",
        now(),
        now(),
    )
    db.run(
        """INSERT INTO community_raw (id, source, channel, url, title, text, score, created_at, fetched_at, processed)
        VALUES ('reddit:p2', 'reddit', 'LocalLLaMA', 'https://reddit.com/p2', 'Course rec', 'Fast.ai course is amazing', 50, ?, ?, 0)""",
        now(),
        now(),
    )

    fake_output = {
        "facts": [
            {
                "raw_id": "reddit:p1",
                "kind": "salary",
                "subject": "Palantir FDE",
                "detail": "30 LPA base",
                "sentiment": "positive",
                "company": "Palantir",
                "role": "Forward Deployed Engineer",
                "level": "L4",
                "location": "Bangalore",
                "comp_low": 3000000.0,
                "comp_high": 3000000.0,
                "currency": "INR",
                "comp_period": "year",
                "years_experience": 3.0,
            },
            {
                "raw_id": "reddit:p2",
                "kind": "course",
                "subject": "Fast.ai Practical Deep Learning",
                "detail": "Hands-on PyTorch",
                "sentiment": "positive",
            },
        ]
    }

    llm = FakeLLM([fake_output])
    extracted = community.extract_facts(db, llm, batch_size=8)
    assert extracted == 2

    # Verify facts were stored
    facts = db.all("SELECT * FROM community_facts ORDER BY id")
    assert len(facts) == 2
    sal_fact = facts[0]
    assert sal_fact["kind"] == "salary"
    assert sal_fact["comp_low"] == 3000000.0
    assert sal_fact["currency"] == "INR"
    assert sal_fact["comp_period"] == "year"
    assert sal_fact["url"] == "https://reddit.com/p1"

    course_fact = facts[1]
    assert course_fact["kind"] == "course"
    assert course_fact["subject"] == "Fast.ai Practical Deep Learning"
    assert course_fact["url"] == "https://reddit.com/p2"

    # Verify community_raw rows are marked processed = 1
    raw_rows = db.all("SELECT id, processed FROM community_raw ORDER BY id")
    assert all(r["processed"] == 1 for r in raw_rows)

    # Calling extract_facts again does not call LLM because no rows are unprocessed
    extracted_again = community.extract_facts(db, llm, batch_size=8)
    assert extracted_again == 0
    assert len(llm.prompts) == 1  # Still 1, not re-sent!


def test_salaries_aggregation_grouping_median_and_n(db):
    # Insert facts for group 1 (FDE, Senior, Remote, USD)
    for low, high in [(180000, 200000), (190000, 210000), (200000, 220000)]:
        db.run(
            """INSERT INTO community_facts (
                raw_id, kind, subject, detail, sentiment, company, role, level, location,
                comp_low, comp_high, currency, comp_period, years_experience, url, created_at
            ) VALUES ('r1', 'salary', 'FDE', 'test', 'neutral', 'Company', 'Forward Deployed Engineer', 'Senior', 'Remote',
                      ?, ?, 'USD', 'year', 5.0, 'https://url/salary', ?)""",
            low,
            high,
            now(),
        )

    # Insert fact for group 2 (AI Engineer, L3, India, INR)
    db.run(
        """INSERT INTO community_facts (
            raw_id, kind, subject, detail, sentiment, company, role, level, location,
            comp_low, comp_high, currency, comp_period, years_experience, url, created_at
        ) VALUES ('r2', 'salary', 'AI Eng', 'test', 'neutral', 'Company2', 'AI Engineer', 'L3', 'India',
                  2500000, 3000000, 'INR', 'year', 2.0, 'https://url/salary2', ?)""",
        now(),
    )

    all_salaries = community.salaries(db)
    assert len(all_salaries) == 2

    # Group 1 has n=3
    g1 = next(s for s in all_salaries if s["role"] == "Forward Deployed Engineer")
    assert g1["n"] == 3
    assert g1["median_low"] == 190000.0
    assert g1["median_high"] == 210000.0
    assert g1["min"] == 180000.0
    assert g1["max"] == 220000.0
    assert g1["currency"] == "USD"
    assert g1["urls"] == ["https://url/salary"]

    # Test filtering by role_like
    filtered = community.salaries(db, role_like="ai engineer")
    assert len(filtered) == 1
    assert filtered[0]["role"] == "AI Engineer"
    assert filtered[0]["n"] == 1

    empty = community.salaries(db, role_like="quantum researcher")
    assert empty == []


def test_courses_aggregation_and_ranking(db):
    # Insert raw items with scores
    db.run(
        """INSERT INTO community_raw (id, source, channel, url, title, text, score, created_at, fetched_at, processed)
        VALUES ('raw_c1', 'reddit', 'MachineLearning', 'https://c1.org', '', '', 100, ?, ?, 1)""",
        now(),
        now(),
    )
    db.run(
        """INSERT INTO community_raw (id, source, channel, url, title, text, score, created_at, fetched_at, processed)
        VALUES ('raw_c2', 'reddit', 'MachineLearning', 'https://c2.org', '', '', 10, ?, ?, 1)""",
        now(),
        now(),
    )
    db.run(
        """INSERT INTO community_raw (id, source, channel, url, title, text, score, created_at, fetched_at, processed)
        VALUES ('raw_c3', 'reddit', 'MachineLearning', 'https://c3.org', '', '', 50, ?, ?, 1)""",
        now(),
        now(),
    )

    # Course A: 2 positive, raw_score = 100 -> positive diff, high score
    db.run(
        """INSERT INTO community_facts (raw_id, kind, subject, sentiment, url, created_at)
        VALUES ('raw_c1', 'course', 'DeepLearning.AI Spec', 'positive', 'https://c1.org', ?)""",
        now(),
    )
    db.run(
        """INSERT INTO community_facts (raw_id, kind, subject, sentiment, url, created_at)
        VALUES ('raw_c1', 'course', 'DeepLearning.AI Spec', 'positive', 'https://c1.org/review', ?)""",
        now(),
    )

    # Course B: 1 positive, raw_score = 10 -> positive diff, lower score
    db.run(
        """INSERT INTO community_facts (raw_id, kind, subject, sentiment, url, created_at)
        VALUES ('raw_c2', 'course', 'Fast.ai Practical DL', 'positive', 'https://c2.org', ?)""",
        now(),
    )

    # Course C: 2 negative, raw_score = 50 -> negative diff
    db.run(
        """INSERT INTO community_facts (raw_id, kind, subject, sentiment, url, created_at)
        VALUES ('raw_c3', 'course', 'Generic Bootcamp', 'negative', 'https://c3.org', ?)""",
        now(),
    )
    db.run(
        """INSERT INTO community_facts (raw_id, kind, subject, sentiment, url, created_at)
        VALUES ('raw_c3', 'course', 'Generic Bootcamp', 'negative', 'https://c3.org', ?)""",
        now(),
    )

    ranked_courses = community.courses(db)
    assert len(ranked_courses) == 3

    top = ranked_courses[0]
    assert top["subject"] == "DeepLearning.AI Spec"
    assert top["positive"] == 2
    assert top["negative"] == 0
    assert top["mentions"] == 2
    assert len(top["urls"]) == 2
    assert top["rank"] > ranked_courses[1]["rank"]

    assert ranked_courses[1]["subject"] == "Fast.ai Practical DL"
    assert ranked_courses[2]["subject"] == "Generic Bootcamp"
    assert ranked_courses[2]["rank"] < 0  # negative diff weighted by score


def test_questions_counting_and_normalisation(db):
    db.run(
        """INSERT INTO community_facts (raw_id, kind, subject, company, role, created_at)
        VALUES ('r1', 'question', 'How do you evaluate LLM outputs?', 'Anthropic', 'FDE', ?)""",
        now(),
    )
    db.run(
        """INSERT INTO community_facts (raw_id, kind, subject, company, role, created_at)
        VALUES ('r2', 'question', 'how do you evaluate llm outputs? ', 'Scale AI', 'AI Eng', ?)""",
        now(),
    )
    db.run(
        """INSERT INTO community_facts (raw_id, kind, subject, company, role, created_at)
        VALUES ('r3', 'question', 'Explain attention mechanism', 'Palantir', 'FDE', ?)""",
        now(),
    )

    q_list = community.questions(db)
    assert len(q_list) == 2
    top_q = q_list[0]
    assert top_q["question"] == "how do you evaluate llm outputs?"
    assert top_q["count"] == 2
    assert set(top_q["companies"]) == {"Anthropic", "Scale AI"}

    second_q = q_list[1]
    assert second_q["question"] == "explain attention mechanism"
    assert second_q["count"] == 1


def test_interview_notes_filtering(db):
    db.run(
        """INSERT INTO community_facts (raw_id, kind, subject, detail, company, created_at)
        VALUES ('r1', 'interview', 'Palantir FDE Rounds', '3 coding + 1 decomp round', 'Palantir', '2026-11-20T10:00:00Z')""",
    )
    db.run(
        """INSERT INTO community_facts (raw_id, kind, subject, detail, company, created_at)
        VALUES ('r2', 'interview', 'Databricks AI Eng', 'ML systems design', 'Databricks', '2026-11-21T10:00:00Z')""",
    )

    all_notes = community.interview_notes(db)
    assert len(all_notes) == 2
    assert all_notes[0]["company"] == "Databricks"  # latest first

    palantir_notes = community.interview_notes(db, company="palantir")
    assert len(palantir_notes) == 1
    assert palantir_notes[0]["company"] == "Palantir"

    empty_notes = community.interview_notes(db, company="nonexistent")
    assert empty_notes == []


def test_run_pipeline_integration(db, settings, monkeypatch, tmp_path):
    monkeypatch.setattr(community, "get_telegram_session_path", lambda: tmp_path / "nonexistent.session")
    monkeypatch.delenv("REDDIT_CLIENT_ID", raising=False)

    # Insert a course fact so top courses will populate
    db.run(
        """INSERT INTO community_facts (raw_id, kind, subject, sentiment, created_at)
        VALUES ('raw_1', 'course', 'CS25: Transformers United', 'positive', ?)""",
        now(),
    )

    fake_llm = FakeLLM([{"facts": []}])
    summary = community.run(db, settings, llm=fake_llm)

    assert "reddit 0, telegram 0, facts 0" in summary
    assert "reddit not configured" in summary

    # Verify top courses was written to db.kv
    top_courses = db.get_json("community_courses_top")
    assert isinstance(top_courses, list)
    assert len(top_courses) == 1
    assert top_courses[0]["subject"] == "CS25: Transformers United"


def test_fastapi_routes(db, settings, monkeypatch):
    app = FastAPI()
    app.include_router(router)

    # Monkeypatch open_db used by routes
    monkeypatch.setattr("sidequest.routes.community.open_db", lambda: (db, settings))

    # Prepopulate data
    db.run(
        """INSERT INTO community_facts (raw_id, kind, subject, role, comp_low, comp_high, currency, created_at)
        VALUES ('r1', 'salary', 'FDE', 'Forward Deployed Engineer', 200000, 220000, 'USD', ?)""",
        now(),
    )
    db.run(
        """INSERT INTO community_facts (raw_id, kind, subject, sentiment, created_at)
        VALUES ('r2', 'course', 'Fast.ai', 'positive', ?)""",
        now(),
    )
    db.run(
        """INSERT INTO community_facts (raw_id, kind, subject, company, created_at)
        VALUES ('r3', 'interview', 'Palantir FDE', 'Palantir', ?)""",
        now(),
    )
    db.run(
        """INSERT INTO community_facts (raw_id, kind, subject, created_at)
        VALUES ('r4', 'question', 'What is LoRA?', ?)""",
        now(),
    )

    client = TestClient(app)

    # GET /status
    res = client.get("/api/community/status")
    assert res.status_code == 200
    status_data = res.json()
    assert "sources" in status_data
    assert "counts" in status_data
    assert status_data["counts"]["facts"] == 4

    # GET /salaries
    res = client.get("/api/community/salaries")
    assert res.status_code == 200
    assert len(res.json()) == 1

    # GET /courses
    res = client.get("/api/community/courses")
    assert res.status_code == 200
    assert len(res.json()) == 1
    assert res.json()[0]["subject"] == "Fast.ai"

    # GET /interviews
    res = client.get("/api/community/interviews?company=palantir")
    assert res.status_code == 200
    assert len(res.json()) == 1

    # GET /questions
    res = client.get("/api/community/questions")
    assert res.status_code == 200
    assert len(res.json()) == 1
    assert res.json()[0]["question"] == "what is lora?"

    # POST /refresh with success
    def fake_run(d, s, llm=None):
        return "reddit 0, telegram 0, facts 0"

    monkeypatch.setattr(community, "run", fake_run)
    res = client.post("/api/community/refresh")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"
    assert res.json()["summary"] == "reddit 0, telegram 0, facts 0"

    # POST /refresh with LLMError -> 502
    def fail_run(d, s, llm=None):
        raise LLMError("API rate limit exceeded")

    monkeypatch.setattr(community, "run", fail_run)
    res_err = client.post("/api/community/refresh")
    assert res_err.status_code == 502
    assert "API rate limit exceeded" in res_err.json()["detail"]
