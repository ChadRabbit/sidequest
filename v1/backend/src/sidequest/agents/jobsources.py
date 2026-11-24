"""Job sources agent: free job source aggregation and ATS auto-detection.

Aggregates job postings from Hacker News, Remotive, Himalayas, Jobicy, RemoteOK,
Arbeitnow, and Adzuna into the postings store, and probes public ATS endpoints
(Greenhouse, Lever, Ashby, SmartRecruiters, Workable, Recruitee) to auto-detect company ATS setups.
"""

from __future__ import annotations

import html
import json
import os
import re
import urllib.parse
from typing import Any

from pydantic import BaseModel, Field

from ..config import Settings, load, save
from ..db import DB, now
from ..llm import LLM
from .crawl import Blocked, CrawlDisallowed, FetchResult, fetch

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobsources_runs (
  id INTEGER PRIMARY KEY,
  summary TEXT NOT NULL,
  counts_json TEXT NOT NULL,
  inserted INTEGER NOT NULL,
  at TEXT NOT NULL
);
"""

DEFAULT_ATTRIBUTION = {
    "remotive": {
        "name": "Remotive",
        "url": "https://remotive.com",
        "notice": "Jobs powered by Remotive",
    },
    "himalayas": {
        "name": "Himalayas",
        "url": "https://himalayas.app",
        "notice": "Jobs powered by Himalayas",
    },
    "remoteok": {
        "name": "RemoteOK",
        "url": "https://remoteok.com",
        "notice": "Jobs via RemoteOK",
    },
    "arbeitnow": {
        "name": "Arbeitnow",
        "url": "https://www.arbeitnow.com",
        "notice": "Jobs provided by Arbeitnow Job Board API",
    },
    "adzuna": {
        "name": "Adzuna",
        "url": "https://www.adzuna.com",
        "notice": "Jobs powered by Adzuna",
    },
}

ATS_ENDPOINTS = [
    ("greenhouse", "https://boards-api.greenhouse.io/v1/boards/{slug}/jobs"),
    ("lever", "https://api.lever.co/v0/postings/{slug}?mode=json"),
    ("ashby", "https://api.ashbyhq.com/posting-api/job-board/{slug}"),
    ("smartrecruiters", "https://api.smartrecruiters.com/v1/companies/{slug}/postings"),
    ("workable", "https://apply.workable.com/api/v1/widget/accounts/{slug}"),
    ("recruitee", "https://{slug}.recruitee.com/api/offers/"),
]


def ensure_schema(db: DB) -> None:
    """Ensure module schema exists."""
    with db.conn() as c:
        c.executescript(SCHEMA)


def _clean_html(raw: str) -> str:
    """Strip HTML tags, unescape HTML entities, and normalize spacing."""
    if not raw:
        return ""
    text = re.sub(r"(?i)<(br|p|div)[^>]*>", "\n", raw)
    text = re.sub(r"(?i)</(p|div)>", "\n", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.split("\n")]
    return "\n".join(line for line in lines if line)


def parse_hn_first_line(first_line: str) -> tuple[str, str, str]:
    """Parse Company | Role | Location from HN Who's Hiring first line."""
    parts = [p.strip() for p in (first_line or "").split("|")]
    parts = [p for p in parts if p]
    if len(parts) >= 3:
        return parts[0], parts[1], parts[2]
    if len(parts) == 2:
        return parts[0], parts[1], ""
    if len(parts) == 1:
        return parts[0], parts[0], ""
    return "Hacker News", "Hiring", ""


def fetch_hn(db: DB, settings: Settings | None = None) -> list[dict[str, Any]]:
    """Hacker News 'Ask HN: Who is hiring?' for the current month."""
    story_url = "https://hn.algolia.com/api/v1/search_by_date?tags=story,author_whoishiring&hitsPerPage=3"
    res = fetch(db, story_url, kind="json", settings=settings)
    if res.status != 200 or not res.json:
        return []

    hits = res.json.get("hits", []) if isinstance(res.json, dict) else []
    if not hits:
        return []

    # Find story matching "who is hiring"
    story = None
    for hit in hits:
        if "who is hiring" in (hit.get("title") or "").lower():
            story = hit
            break
    if not story and hits:
        story = hits[0]

    story_id = story.get("objectID")
    if not story_id:
        return []

    comments_url = f"https://hn.algolia.com/api/v1/search?tags=comment,story_{story_id}&hitsPerPage=200"
    c_res = fetch(db, comments_url, kind="json", settings=settings)
    if c_res.status != 200 or not c_res.json:
        return []

    comment_hits = c_res.json.get("hits", []) if isinstance(c_res.json, dict) else []
    jobs = []
    for c in comment_hits:
        # Keep only top-level comments (parent_id == story id)
        parent_id = c.get("parent_id")
        if parent_id is None or str(parent_id) != str(story_id):
            continue

        raw_comment = c.get("comment_text") or ""
        cleaned = _clean_html(raw_comment)
        if not cleaned:
            continue

        lines = [line.strip() for line in cleaned.splitlines() if line.strip()]
        first_line = lines[0] if lines else ""
        company, title, location = parse_hn_first_line(first_line)

        object_id = c.get("objectID")
        jobs.append({
            "id": f"hn-{object_id}",
            "board": "hn",
            "company": company,
            "title": title,
            "url": f"https://news.ycombinator.com/item?id={object_id}",
            "location": location,
            "text": cleaned,
        })
    return jobs


def fetch_remotive(db: DB, settings: Settings | None = None) -> list[dict[str, Any]]:
    """Remotive software dev remote jobs."""
    url = "https://remotive.com/api/remote-jobs?category=software-dev"
    res = fetch(db, url, kind="json", settings=settings)
    if res.status != 200 or not res.json:
        return []

    data = res.json
    raw_jobs = data.get("jobs", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
    jobs = []
    for j in raw_jobs:
        job_id = j.get("id")
        if job_id is None:
            continue
        jobs.append({
            "id": f"remotive-{job_id}",
            "board": "remotive",
            "company": j.get("company_name") or "",
            "title": j.get("title") or "",
            "url": j.get("url") or "",
            "location": j.get("candidate_required_location") or "Remote",
            "text": _clean_html(j.get("description") or ""),
        })
    return jobs


def fetch_himalayas(db: DB, settings: Settings | None = None) -> list[dict[str, Any]]:
    """Himalayas remote jobs API."""
    url = "https://himalayas.app/jobs/api?limit=50"
    res = fetch(db, url, kind="json", settings=settings)
    if res.status != 200 or not res.json:
        return []

    data = res.json
    raw_jobs = data.get("jobs", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
    jobs = []
    for j in raw_jobs:
        raw_id = j.get("id") or j.get("slug")
        if not raw_id:
            continue

        comp = j.get("companyName") or j.get("company_name")
        if not comp:
            c_val = j.get("company")
            if isinstance(c_val, str):
                comp = c_val
            elif isinstance(c_val, dict):
                comp = c_val.get("name", "")

        loc = j.get("location")
        if not loc and isinstance(j.get("locations"), list):
            loc = ", ".join(j["locations"])

        jobs.append({
            "id": f"himalayas-{raw_id}",
            "board": "himalayas",
            "company": comp or "",
            "title": j.get("title") or "",
            "url": j.get("applicationUrl") or j.get("url") or (f"https://himalayas.app/jobs/{j.get('slug')}" if j.get("slug") else ""),
            "location": loc or "Remote",
            "text": _clean_html(j.get("description") or j.get("excerpt") or ""),
        })
    return jobs


def fetch_jobicy(db: DB, settings: Settings | None = None) -> list[dict[str, Any]]:
    """Jobicy remote jobs API."""
    url = "https://jobicy.com/api/v2/remote-jobs?count=50&tag=python"
    res = fetch(db, url, kind="json", settings=settings)
    if res.status != 200 or not res.json:
        return []

    data = res.json
    raw_jobs = data.get("jobs", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
    jobs = []
    for j in raw_jobs:
        raw_id = j.get("id") or j.get("jobId")
        if not raw_id:
            continue
        jobs.append({
            "id": f"jobicy-{raw_id}",
            "board": "jobicy",
            "company": j.get("companyName") or j.get("company_name") or j.get("company") or "",
            "title": j.get("jobTitle") or j.get("title") or "",
            "url": j.get("url") or j.get("jobUrl") or "",
            "location": j.get("jobGeo") or j.get("jobRegion") or j.get("location") or "Remote",
            "text": _clean_html(j.get("jobDescription") or j.get("description") or ""),
        })
    return jobs


def fetch_remoteok(db: DB, settings: Settings | None = None) -> list[dict[str, Any]]:
    """RemoteOK API (skips initial legal notice, max_age 12h)."""
    url = "https://remoteok.com/api"
    # max_age 12h = 43200 seconds per terms of service
    res = fetch(db, url, kind="json", max_age=43200, settings=settings)
    if res.status != 200 or not res.json:
        return []

    data = res.json
    if not isinstance(data, list):
        return []

    # First element is a legal notice; skip it
    items = data[1:] if len(data) > 1 else []
    jobs = []
    for j in items:
        if not isinstance(j, dict) or not j.get("id"):
            continue
        jobs.append({
            "id": f"remoteok-{j['id']}",
            "board": "remoteok",
            "company": j.get("company") or "",
            "title": j.get("position") or j.get("title") or "",
            "url": j.get("url") or j.get("apply_url") or (f"https://remoteok.com/l/{j['id']}"),
            "location": j.get("location") or "Remote",
            "text": _clean_html(j.get("description") or ""),
        })
    return jobs


def fetch_arbeitnow(db: DB, settings: Settings | None = None) -> list[dict[str, Any]]:
    """Arbeitnow job board API."""
    url = "https://www.arbeitnow.com/api/job-board-api"
    res = fetch(db, url, kind="json", settings=settings)
    if res.status != 200 or not res.json:
        return []

    data = res.json
    raw_jobs = data.get("data", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
    jobs = []
    for j in raw_jobs:
        raw_id = j.get("slug") or j.get("id")
        if not raw_id:
            continue
        jobs.append({
            "id": f"arbeitnow-{raw_id}",
            "board": "arbeitnow",
            "company": j.get("company_name") or "",
            "title": j.get("title") or "",
            "url": j.get("url") or "",
            "location": j.get("location") or "",
            "text": _clean_html(j.get("description") or ""),
        })
    return jobs


def fetch_adzuna(db: DB, settings: Settings | None = None) -> list[dict[str, Any]]:
    """Adzuna job search API (only if ADZUNA_APP_ID and ADZUNA_APP_KEY env vars exist)."""
    app_id = os.environ.get("ADZUNA_APP_ID")
    app_key = os.environ.get("ADZUNA_APP_KEY")
    if not app_id or not app_key:
        return []

    goal = db.get_json("goal", {}) or {}
    target_role = goal.get("target_role") or "software engineer"
    query = urllib.parse.quote(target_role)
    url = f"https://api.adzuna.com/v1/api/jobs/in/search/1?app_id={app_id}&app_key={app_key}&what={query}&results_per_page=50"

    res = fetch(db, url, kind="json", settings=settings)
    if res.status != 200 or not res.json:
        return []

    data = res.json
    results = data.get("results", []) if isinstance(data, dict) else []
    jobs = []
    for j in results:
        job_id = j.get("id")
        if not job_id:
            continue

        comp = ""
        c_val = j.get("company")
        if isinstance(c_val, dict):
            comp = c_val.get("display_name", "")
        elif isinstance(c_val, str):
            comp = c_val

        loc = ""
        l_val = j.get("location")
        if isinstance(l_val, dict):
            loc = l_val.get("display_name", "")
        elif isinstance(l_val, str):
            loc = l_val

        jobs.append({
            "id": f"adzuna-{job_id}",
            "board": "adzuna",
            "company": comp,
            "title": j.get("title") or "",
            "url": j.get("redirect_url") or j.get("url") or "",
            "location": loc,
            "text": _clean_html(j.get("description") or ""),
        })
    return jobs


SOURCES = {
    "hn": fetch_hn,
    "remotive": fetch_remotive,
    "himalayas": fetch_himalayas,
    "jobicy": fetch_jobicy,
    "remoteok": fetch_remoteok,
    "arbeitnow": fetch_arbeitnow,
    "adzuna": fetch_adzuna,
}


def get_title_keywords(db: DB) -> list[str]:
    """Retrieve title keywords from title_keywords kv, falling back to target_role words."""
    tk = db.get_json("title_keywords")
    if tk and isinstance(tk, dict) and "keywords" in tk and isinstance(tk["keywords"], list):
        return [str(k).lower().strip() for k in tk["keywords"] if str(k).strip()]
    goal = db.get_json("goal", {}) or {}
    target_role = goal.get("target_role", "")
    return [w.lower().strip() for w in target_role.split() if w.strip()]


def matches_keywords(title: str, keywords: list[str]) -> bool:
    """Check if job title matches any keyword substring."""
    if not keywords:
        return True
    t = (title or "").lower()
    return any(k in t for k in keywords)


def get_attribution(db: DB) -> dict[str, Any]:
    """Get source attribution, initializing default if absent."""
    stored = db.get_json("job_source_attribution")
    if not stored:
        db.set_json("job_source_attribution", DEFAULT_ATTRIBUTION)
        return DEFAULT_ATTRIBUTION
    return stored


def slug_candidates(company: str) -> list[str]:
    """Build slug candidates: lowercase without spaces, and hyphenated."""
    c = (company or "").strip().lower()
    if not c:
        return []
    s1 = re.sub(r"[^a-z0-9]", "", c)
    s2 = re.sub(r"[^a-z0-9]+", "-", c).strip("-")
    out: list[str] = []
    for s in (s1, s2):
        if s and s not in out:
            out.append(s)
    return out


def _extract_jobs_list(board: str, data: Any) -> list[Any] | None:
    """Extract jobs list from ATS response JSON."""
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        if board == "greenhouse" and isinstance(data.get("jobs"), list):
            return data["jobs"]
        if board == "lever":
            for k in ("postings", "jobs"):
                if isinstance(data.get(k), list):
                    return data[k]
        if board == "ashby" and isinstance(data.get("jobs"), list):
            return data["jobs"]
        if board == "smartrecruiters":
            for k in ("content", "jobs", "postings"):
                if isinstance(data.get(k), list):
                    return data[k]
        if board == "workable":
            for k in ("jobs", "results"):
                if isinstance(data.get(k), list):
                    return data[k]
        if board == "recruitee":
            for k in ("offers", "jobs"):
                if isinstance(data.get(k), list):
                    return data[k]
        for k in ("jobs", "content", "offers", "postings", "results"):
            if isinstance(data.get(k), list):
                return data[k]
    return None


def detect_ats(
    db: DB,
    company: str,
    settings: Settings | None = None,
) -> dict[str, Any] | None:
    """Detect company ATS setup, caching results in kv 'ats_cache'."""
    comp = (company or "").strip()
    if not comp:
        return None

    cache_key = comp.lower()
    ats_cache = db.get_json("ats_cache") or {}
    if cache_key in ats_cache:
        return ats_cache[cache_key]

    candidates = slug_candidates(comp)
    for board, tmpl in ATS_ENDPOINTS:
        for slug in candidates:
            url = tmpl.format(slug=slug)
            try:
                res = fetch(db, url, kind="json", settings=settings)
            except (Blocked, CrawlDisallowed, Exception):
                continue

            if res.status == 200:
                jobs = _extract_jobs_list(board, res.json)
                if isinstance(jobs, list):
                    result = {"board": board, "slug": slug, "jobs": len(jobs)}
                    ats_cache[cache_key] = result
                    db.set_json("ats_cache", ats_cache)
                    return result

    return None


def add_company(
    db: DB,
    company: str,
    settings: Settings | None = None,
) -> dict[str, Any] | None:
    """Detect company ATS, and if greenhouse/lever/ashby, append slug to job_boards in config."""
    det = detect_ats(db, company, settings)
    if not det:
        return None

    board = det.get("board")
    slug = det.get("slug")
    if board not in ("greenhouse", "lever", "ashby"):
        return None

    cfg = load()
    boards = dict(cfg["job_boards"] or {})
    current_list = list(boards.get(board) or [])
    if slug not in current_list:
        current_list.append(slug)
        boards[board] = current_list
        cfg.data["job_boards"] = boards
        save(cfg)

    if settings is not None and hasattr(settings, "data") and "job_boards" in settings.data:
        s_boards = dict(settings.data.get("job_boards") or {})
        s_list = list(s_boards.get(board) or [])
        if slug not in s_list:
            s_list.append(slug)
            s_boards[board] = s_list
            settings.data["job_boards"] = s_boards

    return {"board": board, "slug": slug, "jobs": det.get("jobs", 0)}


def run(db: DB, settings: Settings, llm: LLM | None = None) -> str:
    """Daily pipeline stage: aggregate jobs from sources and insert into postings table."""
    ensure_schema(db)
    disabled = set(settings["jobsources_disabled"] or []) if settings else set()
    keywords = get_title_keywords(db)

    source_counts: dict[str, int] = {}
    total_inserted = 0

    for source_name, fetch_fn in SOURCES.items():
        if source_name in disabled:
            continue

        try:
            raw_jobs = fetch_fn(db, settings=settings)
        except (Blocked, CrawlDisallowed, Exception):
            raw_jobs = []

        matched = [j for j in raw_jobs if matches_keywords(j.get("title", ""), keywords)]
        source_counts[source_name] = len(matched)

        for j in matched:
            if not db.one("SELECT 1 FROM postings WHERE id=?", j["id"]):
                db.run(
                    "INSERT OR IGNORE INTO postings(id, board, company, title, url, location, text, skills, fetched_at) "
                    "VALUES(?, ?, ?, ?, ?, ?, ?, NULL, ?)",
                    j["id"],
                    j["board"],
                    j["company"],
                    j["title"],
                    j["url"],
                    j["location"],
                    (j.get("text") or "")[:12000],
                    now(),
                )
                total_inserted += 1

    # Store source attribution in kv
    db.set_json("job_source_attribution", DEFAULT_ATTRIBUTION)

    # Store last run details in kv and runs table
    last_run_data = {
        "counts": source_counts,
        "inserted": total_inserted,
        "at": now(),
    }
    db.set_json("jobsources_last_run", last_run_data)

    parts = [f"{src} {cnt}" for src, cnt in source_counts.items()]
    summary_prefix = ", ".join(parts) if parts else ""
    summary = f"{summary_prefix} inserted {total_inserted}".strip()

    db.run(
        "INSERT INTO jobsources_runs(summary, counts_json, inserted, at) VALUES(?, ?, ?, ?)",
        summary,
        json.dumps(source_counts),
        total_inserted,
        now(),
    )
    return summary
