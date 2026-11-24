"""Tests for job sources aggregation and ATS detection.

No real LLM, no real network requests.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sidequest import config
from sidequest.agents import jobsources
from sidequest.agents.crawl import Blocked, CrawlDisallowed, FetchResult
from sidequest.config import Settings
from sidequest.db import DB
from sidequest.routes import jobsources as jobsources_routes


def _canned_res(data: Any, status: int = 200) -> FetchResult:
    return FetchResult(
        status=status,
        json=data,
        body_text=json.dumps(data) if data is not None else "",
    )


@pytest.fixture
def tmp_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Isolate DB and config to a temporary directory."""
    db_path = tmp_path / "test_sidequest.db"
    db = DB(db_path)
    jobsources.ensure_schema(db)

    cfg_path = tmp_path / "config.json"
    init_data = {
        "job_boards": {
            "greenhouse": ["scaleai"],
            "lever": ["palantir"],
            "ashby": ["cohere"],
        }
    }
    cfg_path.write_text(json.dumps(init_data, indent=2))
    monkeypatch.setattr(config, "CONFIG_PATH", cfg_path)
    monkeypatch.setattr(config, "HOME", tmp_path)
    monkeypatch.setenv("SIDEQUEST_HOME", str(tmp_path))

    settings = Settings(init_data)
    monkeypatch.setattr(jobsources_routes, "open_db", lambda: (db, settings))
    return db, settings, cfg_path


def test_parse_hn_first_line():
    """Verify HN first-line parsing handles various delimiters and formats."""
    comp, title, loc = jobsources.parse_hn_first_line("Anthropic | Forward Deployed Engineer | San Francisco | Full-time")
    assert comp == "Anthropic"
    assert title == "Forward Deployed Engineer"
    assert loc == "San Francisco"

    comp, title, loc = jobsources.parse_hn_first_line("OpenAI | Research Scientist")
    assert comp == "OpenAI"
    assert title == "Research Scientist"
    assert loc == ""

    comp, title, loc = jobsources.parse_hn_first_line("SoloCorp")
    assert comp == "SoloCorp"
    assert title == "SoloCorp"
    assert loc == ""


def test_hn_fetch_and_top_level_filter(tmp_env, monkeypatch: pytest.MonkeyPatch):
    """Verify HN top-level comments are parsed and child comments are ignored."""
    db, settings, _ = tmp_env

    story_data = {
        "hits": [
            {"objectID": "1000", "title": "Ask HN: Who is hiring? (November 2026)"}
        ]
    }
    comments_data = {
        "hits": [
            {
                "objectID": "2001",
                "parent_id": 1000,
                "story_id": 1000,
                "comment_text": "Acme | Forward Deployed Engineer | Remote | Full-time<p>Building frontier tools.<br>Apply via link.",
            },
            {
                "objectID": "2002",
                "parent_id": 2001,  # child comment
                "story_id": 1000,
                "comment_text": "Is this open to international applicants?",
            },
            {
                "objectID": "2003",
                "parent_id": 1000,
                "story_id": 1000,
                "comment_text": "BetaCorp | AI Solutions Architect | New York, NY<p>Enterprise customer engineering.",
            },
        ]
    }

    def mock_fetch(d, url, *, kind="text", max_age=21600, settings=None):
        if "tags=story" in url:
            return _canned_res(story_data)
        if "story_1000" in url:
            return _canned_res(comments_data)
        return _canned_res(None, 404)

    monkeypatch.setattr(jobsources, "fetch", mock_fetch)

    jobs = jobsources.fetch_hn(db, settings)
    assert len(jobs) == 2
    assert jobs[0]["id"] == "hn-2001"
    assert jobs[0]["company"] == "Acme"
    assert jobs[0]["title"] == "Forward Deployed Engineer"
    assert jobs[0]["location"] == "Remote"
    assert "Building frontier tools." in jobs[0]["text"]
    assert jobs[0]["url"] == "https://news.ycombinator.com/item?id=2001"

    assert jobs[1]["id"] == "hn-2003"
    assert jobs[1]["company"] == "BetaCorp"
    assert jobs[1]["title"] == "AI Solutions Architect"


def test_remoteok_skips_notice_and_uses_12h_cache(tmp_env, monkeypatch: pytest.MonkeyPatch):
    """Verify RemoteOK skips the initial legal notice and specifies max_age 12h."""
    db, settings, _ = tmp_env

    remoteok_data = [
        {"legal": "Notice: RemoteOK legal terms."},
        {
            "id": "9001",
            "company": "Anthropic",
            "position": "Forward Deployed Engineer",
            "url": "https://remoteok.com/l/9001",
            "location": "Remote",
            "description": "<p>Work on Claude.</p>",
        },
        {
            "id": "9002",
            "company": "Scale",
            "position": "AI Engineer",
            "url": "https://remoteok.com/l/9002",
            "location": "Worldwide",
            "description": "<p>Data engines.</p>",
        },
    ]

    captured_kwargs = {}

    def mock_fetch(d, url, *, kind="text", max_age=21600, settings=None):
        captured_kwargs["url"] = url
        captured_kwargs["max_age"] = max_age
        return _canned_res(remoteok_data)

    monkeypatch.setattr(jobsources, "fetch", mock_fetch)

    jobs = jobsources.fetch_remoteok(db, settings)
    assert captured_kwargs["max_age"] == 12 * 3600
    assert len(jobs) == 2
    assert jobs[0]["id"] == "remoteok-9001"
    assert jobs[0]["company"] == "Anthropic"
    assert jobs[0]["title"] == "Forward Deployed Engineer"
    assert jobs[1]["id"] == "remoteok-9002"


def test_all_sources_normalize_correctly(tmp_env, monkeypatch: pytest.MonkeyPatch):
    """Verify remotive, himalayas, jobicy, arbeitnow, and adzuna normalize jobs."""
    db, settings, _ = tmp_env

    remotive_data = {
        "jobs": [
            {
                "id": 11,
                "company_name": "RemotiveCorp",
                "title": "Forward Deployed Engineer",
                "url": "https://remotive.com/j11",
                "candidate_required_location": "US Remote",
                "description": "Remotive job description",
            }
        ]
    }
    himalayas_data = {
        "jobs": [
            {
                "id": "him-22",
                "companyName": "HimalayasCorp",
                "title": "AI Solutions Engineer",
                "applicationUrl": "https://himalayas.app/j22",
                "location": "Remote",
                "description": "Himalayas job description",
            }
        ]
    }
    jobicy_data = {
        "jobs": [
            {
                "id": 33,
                "companyName": "JobicyCorp",
                "jobTitle": "Forward Deployed Python Engineer",
                "url": "https://jobicy.com/j33",
                "jobGeo": "Worldwide",
                "jobDescription": "Jobicy job description",
            }
        ]
    }
    arbeitnow_data = {
        "data": [
            {
                "slug": "arbeit-44",
                "company_name": "ArbeitCorp",
                "title": "Forward Deployed Specialist",
                "url": "https://arbeitnow.com/j44",
                "location": "Berlin",
                "description": "Arbeitnow job description",
            }
        ]
    }
    adzuna_data = {
        "results": [
            {
                "id": "55",
                "company": {"display_name": "AdzunaCorp"},
                "title": "Forward Deployed Consultant",
                "redirect_url": "https://adzuna.com/j55",
                "location": {"display_name": "London"},
                "description": "Adzuna job description",
            }
        ]
    }

    def mock_fetch(d, url, *, kind="text", max_age=21600, settings=None):
        if "remotive.com" in url:
            return _canned_res(remotive_data)
        if "himalayas.app" in url:
            return _canned_res(himalayas_data)
        if "jobicy.com" in url:
            return _canned_res(jobicy_data)
        if "arbeitnow.com" in url:
            return _canned_res(arbeitnow_data)
        if "adzuna.com" in url:
            return _canned_res(adzuna_data)
        return _canned_res(None, 404)

    monkeypatch.setattr(jobsources, "fetch", mock_fetch)

    # Remotive
    rem = jobsources.fetch_remotive(db, settings)
    assert len(rem) == 1
    assert rem[0]["id"] == "remotive-11"
    assert rem[0]["board"] == "remotive"

    # Himalayas
    him = jobsources.fetch_himalayas(db, settings)
    assert len(him) == 1
    assert him[0]["id"] == "himalayas-him-22"
    assert him[0]["board"] == "himalayas"

    # Jobicy
    job = jobsources.fetch_jobicy(db, settings)
    assert len(job) == 1
    assert job[0]["id"] == "jobicy-33"
    assert job[0]["board"] == "jobicy"

    # Arbeitnow
    arb = jobsources.fetch_arbeitnow(db, settings)
    assert len(arb) == 1
    assert arb[0]["id"] == "arbeitnow-arbeit-44"
    assert arb[0]["board"] == "arbeitnow"

    # Adzuna with env vars
    monkeypatch.setenv("ADZUNA_APP_ID", "test_id")
    monkeypatch.setenv("ADZUNA_APP_KEY", "test_key")
    adz = jobsources.fetch_adzuna(db, settings)
    assert len(adz) == 1
    assert adz[0]["id"] == "adzuna-55"
    assert adz[0]["board"] == "adzuna"
    assert adz[0]["company"] == "AdzunaCorp"


def test_adzuna_skipped_without_env_vars(tmp_env, monkeypatch: pytest.MonkeyPatch):
    """Verify Adzuna is skipped and returns empty list when env vars are missing."""
    db, settings, _ = tmp_env
    monkeypatch.delenv("ADZUNA_APP_ID", raising=False)
    monkeypatch.delenv("ADZUNA_APP_KEY", raising=False)

    called = []

    def mock_fetch(d, url, *, kind="text", max_age=21600, settings=None):
        called.append(url)
        return _canned_res({"results": []})

    monkeypatch.setattr(jobsources, "fetch", mock_fetch)
    res = jobsources.fetch_adzuna(db, settings)
    assert res == []
    assert len(called) == 0


def test_keyword_filtering_and_fallback(tmp_env, monkeypatch: pytest.MonkeyPatch):
    """Verify title keyword filtering reuses title_keywords kv, falling back to goal target_role."""
    db, settings, _ = tmp_env

    # 1. Custom title_keywords in kv
    db.set_json("title_keywords", {"keywords": ["forward deployed", "solutions engineer"]})
    kws = jobsources.get_title_keywords(db)
    assert kws == ["forward deployed", "solutions engineer"]
    assert jobsources.matches_keywords("Senior Forward Deployed Engineer", kws) is True
    assert jobsources.matches_keywords("Lead Solutions Engineer", kws) is True
    assert jobsources.matches_keywords("Frontend UI Developer", kws) is False

    # 2. Fallback to goal target_role
    db.run("DELETE FROM kv WHERE key='title_keywords'")
    db.set_json("goal", {"target_role": "AI Engineer"})
    kws2 = jobsources.get_title_keywords(db)
    assert kws2 == ["ai", "engineer"]
    assert jobsources.matches_keywords("AI Engineer, Core", kws2) is True
    assert jobsources.matches_keywords("Systems Engineer", kws2) is True
    assert jobsources.matches_keywords("Product Designer", kws2) is False


def test_blocked_source_does_not_stop_others(tmp_env, monkeypatch: pytest.MonkeyPatch):
    """Verify one source raising Blocked or CrawlDisallowed lets other sources insert."""
    db, settings, _ = tmp_env
    db.set_json("title_keywords", {"keywords": ["engineer"]})

    hn_story = {"hits": [{"objectID": "500", "title": "Ask HN: Who is hiring? (Nov 2026)"}]}
    hn_comments = {
        "hits": [
            {
                "objectID": "501",
                "parent_id": 500,
                "story_id": 500,
                "comment_text": "GoodCorp | AI Engineer | Remote<p>We build great software.</p>",
            }
        ]
    }
    jobicy_data = {
        "jobs": [
            {
                "id": 888,
                "companyName": "JobicyCo",
                "jobTitle": "Software Engineer",
                "url": "https://jobicy.com/j888",
                "jobDescription": "Nice job",
            }
        ]
    }

    def mock_fetch(d, url, *, kind="text", max_age=21600, settings=None):
        if "remotive.com" in url:
            raise Blocked("Cloudflare challenge on remotive")
        if "himalayas.app" in url:
            raise CrawlDisallowed("robots.txt disallows himalayas")
        if "tags=story" in url:
            return _canned_res(hn_story)
        if "story_500" in url:
            return _canned_res(hn_comments)
        if "jobicy.com" in url:
            return _canned_res(jobicy_data)
        return _canned_res([], 200)

    monkeypatch.setattr(jobsources, "fetch", mock_fetch)

    summary = jobsources.run(db, settings)
    assert "hn 1" in summary
    assert "remotive 0" in summary
    assert "jobicy 1" in summary
    assert "inserted 2" in summary

    # Verify postings inserted in DB
    rows = db.all("SELECT id, board, company FROM postings ORDER BY id")
    ids = [r["id"] for r in rows]
    assert "hn-501" in ids
    assert "jobicy-888" in ids

    # Attribution is set
    attrib = db.get_json("job_source_attribution")
    assert "remotive" in attrib
    assert "remoteok" in attrib


def test_detect_ats_order_and_caching(tmp_env, monkeypatch: pytest.MonkeyPatch):
    """Verify detect_ats probes greenhouse, lever, ashby... in order, stops at first 200, and caches."""
    db, settings, _ = tmp_env

    probed_urls = []

    def mock_fetch(d, url, *, kind="text", max_age=21600, settings=None):
        probed_urls.append(url)
        if "boards-api.greenhouse.io" in url:
            # 404 on greenhouse
            return _canned_res(None, 404)
        if "api.lever.co" in url:
            # 200 on lever with postings list
            return _canned_res([{"id": "lv-1", "text": "Forward Deployed Engineer"}], 200)
        if "api.ashbyhq.com" in url:
            return _canned_res({"jobs": [{"id": "ab-1"}]}, 200)
        return _canned_res(None, 404)

    monkeypatch.setattr(jobsources, "fetch", mock_fetch)

    res1 = jobsources.detect_ats(db, "Palantir Tech", settings)
    assert res1 is not None
    assert res1["board"] == "lever"
    assert res1["slug"] in ("palantirtech", "palantir-tech")
    assert res1["jobs"] == 1

    # Ensure greenhouse was probed before lever
    gh_probed = any("boards-api.greenhouse.io" in u for u in probed_urls)
    assert gh_probed is True
    # Ensure ashby was NOT probed because lever won
    ashby_probed = any("api.ashbyhq.com" in u for u in probed_urls)
    assert ashby_probed is False

    # Check kv cache
    cache = db.get_json("ats_cache")
    assert "palantir tech" in cache
    assert cache["palantir tech"]["board"] == "lever"

    # Second call should hit cache without calling fetch
    call_count_before = len(probed_urls)
    res2 = jobsources.detect_ats(db, "Palantir Tech", settings)
    assert res2 == res1
    assert len(probed_urls) == call_count_before


def test_add_company_updates_config(tmp_env, monkeypatch: pytest.MonkeyPatch):
    """Verify add_company appends slug to config only for greenhouse/lever/ashby."""
    db, settings, cfg_path = tmp_env

    def mock_fetch(d, url, *, kind="text", max_age=21600, settings=None):
        if "boards-api.greenhouse.io/v1/boards/anthropic/jobs" in url:
            return _canned_res({"jobs": [{"id": 1}, {"id": 2}]}, 200)
        if "apply.workable.com/api/v1/widget/accounts/workableco" in url:
            return _canned_res({"jobs": [{"id": 10}]}, 200)
        return _canned_res(None, 404)

    monkeypatch.setattr(jobsources, "fetch", mock_fetch)

    # 1. Greenhouse -> added
    res_gh = jobsources.add_company(db, "Anthropic", settings)
    assert res_gh is not None
    assert res_gh["board"] == "greenhouse"
    assert res_gh["slug"] == "anthropic"

    # Verify saved in config
    cfg_data = json.loads(cfg_path.read_text())
    assert "anthropic" in cfg_data["job_boards"]["greenhouse"]

    # 2. Workable -> detected but not added to greenhouse/lever/ashby config
    res_wk = jobsources.add_company(db, "WorkableCo", settings)
    assert res_wk is None
    cfg_data_after = json.loads(cfg_path.read_text())
    assert "workableco" not in cfg_data_after.get("job_boards", {}).get("greenhouse", [])


def test_jobsources_disabled_setting(tmp_env, monkeypatch: pytest.MonkeyPatch):
    """Verify sources in settings['jobsources_disabled'] are skipped."""
    db, settings, _ = tmp_env
    settings.data["jobsources_disabled"] = ["hn", "remotive", "remoteok"]

    called_sources = []

    def mock_fetch(d, url, *, kind="text", max_age=21600, settings=None):
        called_sources.append(url)
        return _canned_res([], 200)

    monkeypatch.setattr(jobsources, "fetch", mock_fetch)

    summary = jobsources.run(db, settings)
    assert "hn" not in summary
    assert "remotive" not in summary
    assert "remoteok" not in summary
    assert "himalayas 0" in summary


def test_routes_jobsources(tmp_env, monkeypatch: pytest.MonkeyPatch):
    """Test REST API routes: /status, /refresh, /detect, /add."""
    db, settings, cfg_path = tmp_env

    app = FastAPI()
    app.include_router(jobsources_routes.router)
    client = TestClient(app)

    # 1. GET /status
    res_status = client.get("/api/jobsources/status")
    assert res_status.status_code == 200
    data_status = res_status.json()
    assert data_status["status"] == "ok"
    assert "remotive" in data_status["attribution"]

    # 2. Mock fetch for /refresh, /detect, /add
    def mock_fetch(d, url, *, kind="text", max_age=21600, settings=None):
        if "boards-api.greenhouse.io/v1/boards/stripe/jobs" in url:
            return _canned_res({"jobs": [{"id": 1}]}, 200)
        return _canned_res([], 200)

    monkeypatch.setattr(jobsources, "fetch", mock_fetch)

    # 3. POST /refresh
    res_refresh = client.post("/api/jobsources/refresh")
    assert res_refresh.status_code == 200
    data_refresh = res_refresh.json()
    assert data_refresh["status"] == "ok"
    assert "inserted 0" in data_refresh["summary"]

    # 4. POST /detect
    res_detect = client.post("/api/jobsources/detect", json={"company": "Stripe"})
    assert res_detect.status_code == 200
    data_detect = res_detect.json()
    assert data_detect["board"] == "greenhouse"
    assert data_detect["slug"] == "stripe"
    assert data_detect["jobs"] == 1

    # 5. POST /add
    res_add = client.post("/api/jobsources/add", json={"company": "Stripe"})
    assert res_add.status_code == 200
    data_add = res_add.json()
    assert data_add["board"] == "greenhouse"
    assert data_add["slug"] == "stripe"

    # Verify config was updated
    cfg_data = json.loads(cfg_path.read_text())
    assert "stripe" in cfg_data["job_boards"]["greenhouse"]
