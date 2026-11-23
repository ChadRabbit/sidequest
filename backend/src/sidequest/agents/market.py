"""Market agent: what do employers hiring for the target role actually ask for?

Reads public job-board APIs (Greenhouse, Lever, Ashby). These are the official public endpoints
companies use to publish openings, so there is no scraping of logged-in pages and nothing to evade.
"""

from __future__ import annotations

import html
import inspect
import json
import re
import time
from collections import Counter
from pathlib import Path

import httpx
from pydantic import BaseModel

from ..config import Settings
from ..db import DB, now
from ..llm import LLM
from ..net import UnsafeURL, safe_get
from ..schemas import PostingSkills
from sidequest.agents import taxonomy

UA = {"User-Agent": "sidequest/0.1 (personal job-market research)"}

# Job-board slugs -> how people write the company name (settings["company_names"] can add more).
COMPANY_NAMES = {"openai": "OpenAI", "anthropic": "Anthropic", "scaleai": "Scale AI", "databricks": "Databricks",
                 "palantir": "Palantir", "cohere": "Cohere", "sierra": "Sierra", "decagon": "Decagon"}


def company_name(slug: str, settings: Settings | None = None) -> str:
    extra = (settings["company_names"] if settings else None) or {}
    return extra.get(slug) or COMPANY_NAMES.get(slug) or slug.replace("-", " ").title()


class TitleKeywords(BaseModel):
    keywords: list[str]


def _clean(text: str) -> str:
    text = html.unescape(text or "")
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def fetch_board(board: str, org: str, client: httpx.Client) -> list[dict]:
    """Normalise one company's public board into {id, title, url, location, text}."""
    if board == "greenhouse":
        r = client.get(f"https://boards-api.greenhouse.io/v1/boards/{org}/jobs", params={"content": "true"})
        r.raise_for_status()
        return [
            {"id": f"gh-{org}-{j['id']}", "title": j["title"], "url": j.get("absolute_url"),
             "location": (j.get("location") or {}).get("name", ""), "text": _clean(j.get("content", ""))}
            for j in r.json().get("jobs", [])
        ]
    if board == "lever":
        r = client.get(f"https://api.lever.co/v0/postings/{org}", params={"mode": "json"})
        r.raise_for_status()
        out = []
        for j in r.json():
            lists = " ".join(f"{li.get('text','')}: {_clean(li.get('content',''))}" for li in j.get("lists", []))
            out.append({"id": f"lv-{org}-{j['id']}", "title": j["text"], "url": j.get("hostedUrl"),
                        "location": (j.get("categories") or {}).get("location", ""),
                        "text": (j.get("descriptionPlain", "") + " " + lists).strip()})
        return out
    if board == "ashby":
        r = client.get(f"https://api.ashbyhq.com/posting-api/job-board/{org}")
        r.raise_for_status()
        return [
            {"id": f"ab-{org}-{j['id']}", "title": j["title"], "url": j.get("jobUrl"),
             "location": j.get("location", ""), "text": j.get("descriptionPlain") or _clean(j.get("descriptionHtml", ""))}
            for j in r.json().get("jobs", [])
        ]
    raise ValueError(f"unknown board {board}")


def title_keywords(db: DB, llm: LLM, target_role: str) -> list[str]:
    cached = db.get_json("title_keywords")
    if cached and cached.get("role") == target_role:
        return cached["keywords"]
    kw = llm.structured(
        "You turn a target job role into lowercase job-title substrings that match real postings for it.",
        f"Target role: {target_role}. Give 3-8 short substrings (e.g. 'forward deployed', 'solutions engineer').",
        TitleKeywords, effort="low",
    ).keywords
    kw = [k.lower().strip() for k in kw if k.strip()]
    db.set_json("title_keywords", {"role": target_role, "keywords": kw})
    return kw


def collect(db: DB, settings: Settings, keywords: list[str]) -> tuple[list[dict], list[str]]:
    """Fetch boards, keep matching titles, store new postings. Returns (new postings, errors)."""
    new, errors = [], []
    with httpx.Client(headers=UA, timeout=30, follow_redirects=True) as client:
        for board, orgs in (settings["job_boards"] or {}).items():
            for org in orgs:
                try:
                    jobs = fetch_board(board, org, client)
                except (httpx.HTTPError, ValueError, KeyError) as e:
                    errors.append(f"{board}/{org}: {e}")
                    continue
                for j in jobs:
                    if not any(k in j["title"].lower() for k in keywords):
                        continue
                    if db.one("SELECT 1 FROM postings WHERE id=?", j["id"]):
                        continue
                    db.run(
                        "INSERT INTO postings(id,board,company,title,url,location,text,fetched_at) VALUES(?,?,?,?,?,?,?,?)",
                        j["id"], board, company_name(org, settings), j["title"], j["url"], j["location"],
                        j["text"][:12000], now(),
                    )
                    new.append(j)
    return new, errors


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")


def latest_career_run(scraper_dir: str) -> Path | None:
    runs = sorted(Path(scraper_dir).expanduser().glob("runs/*/jobs_raw.xlsx"))
    return runs[-1] if runs else None


def read_career_run(path: Path) -> list[dict]:
    """Read a career-site-scraper export (header labels -> keys), read-only."""
    from openpyxl import load_workbook

    labels = {"Company": "company", "Title": "title", "Location": "location", "Department": "department",
              "Posted": "posted", "Job ID": "job_id", "Apply URL": "apply_url"}
    ws = load_workbook(path, read_only=True).active
    rows = ws.iter_rows(values_only=True)
    header = [labels.get(str(h), None) for h in next(rows, [])]
    out = []
    for r in rows:
        job = {k: v for k, v in zip(header, r) if k and v not in (None, "")}
        if job.get("title") and job.get("company"):
            out.append(job)
    return out


def collect_career_sites(db: DB, settings: Settings, keywords: list[str]) -> tuple[list[dict], list[str]]:
    """Second source: the latest run of Saransh's own career-site-scraper (Playwright, one company at a
    time, human pace). Sidequest only reads its export, then fetches each matching job page politely
    for the description; if a page needs JavaScript the title and department stand in."""
    path = latest_career_run(settings["career_scraper_dir"])
    if not path:
        return [], ["career-site-scraper: no runs yet (run `sidequest scrape-careers`)"]
    new, errors = [], []
    fetches = 0
    # job pages come from scraped data: fetched only through the public-address-only fetcher
    for job in read_career_run(path):
        if not any(k in str(job["title"]).lower() for k in keywords):
            continue
        jid = f"cs-{_slug(job['company'])}-{_slug(str(job.get('job_id') or job.get('apply_url') or job['title']))[:80]}"
        if db.one("SELECT 1 FROM postings WHERE id=?", jid):
            continue
        text = f"{job['title']}. Department: {job.get('department', '')}."
        url = job.get("apply_url")
        if url and fetches < int(settings["career_fetch_limit"]):
            fetches += 1
            try:
                r, _ = safe_get(str(url))
                if r.status_code < 400:
                    page = _clean(r.text)
                    if len(page) > 400:
                        text = page
            except (httpx.HTTPError, UnsafeURL) as e:
                errors.append(f"{job['company']}: {e}")
            time.sleep(1.5)  # human pace, same spirit as the scraper itself
        db.run("INSERT INTO postings(id,board,company,title,url,location,text,fetched_at) VALUES(?,?,?,?,?,?,?,?)",
               jid, "career-site", job["company"], job["title"], url, job.get("location", ""), text[:12000], now())
        new.append({"id": jid, **job})
    return new, errors


SYSTEM = (
    "You extract the skills a job posting requires. Use short common skill names (e.g. 'Python', "
    "'LLM evals', 'RAG', 'Customer-facing communication', 'System design', 'Kubernetes'). "
    "must_have = stated requirements; nice_to_have = preferred/bonus. Skip perks, benefits and degrees. "
    "List any named certifications or exams separately. If the text is only a title, infer conservatively. "
    "Fill comp_low/comp_high/currency/comp_period ONLY when the posting states a pay range or number; never estimate."
)


def extract_skills(db: DB, llm: LLM, limit: int) -> int:
    rows = db.all("SELECT id,title,company,text FROM postings WHERE skills IS NULL ORDER BY fetched_at DESC LIMIT ?", limit)
    for row in rows:
        ps = llm.structured(SYSTEM, f"{row['title']} at {row['company']}\n\n{row['text'][:8000]}", PostingSkills, effort="low")
        db.run("UPDATE postings SET skills=? WHERE id=?", ps.model_dump_json(), row["id"])
    return len(rows)


def _call_canonical(db: DB, s: str) -> str:
    fn = getattr(taxonomy, "canonical", None)
    if not fn:
        return s
    try:
        sig = inspect.signature(fn)
        params = [p for p in sig.parameters.values() if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)]
        if len(params) == 1:
            return fn(s)
    except Exception:
        pass
    try:
        return fn(db, s)
    except TypeError:
        return fn(s)


def _canon(db: DB, raw: str, cache: dict[str, str], fallback_norm=lambda s: s.strip()) -> str:
    if not raw or not isinstance(raw, str):
        return ""
    s = raw.strip()
    if not s:
        return ""
    if s in cache:
        return cache[s]
    if s.lower() in cache:
        return cache[s.lower()]
    try:
        res = _call_canonical(db, s)
        if not res:
            res = fallback_norm(s) if callable(fallback_norm) else s
    except Exception:
        res = fallback_norm(s) if callable(fallback_norm) else s
    cache[s] = res
    cache[s.lower()] = res
    return res


def demand(db: DB) -> tuple[list[tuple[str, float]], int]:
    """Skill -> share of postings asking for it (must-have 1.0, nice-to-have 0.5)."""
    cache: dict[str, str] = {}
    rows = db.all("SELECT skills FROM postings WHERE skills IS NOT NULL")
    counts: Counter = Counter()
    display: dict[str, str] = {}
    for r in rows:
        try:
            ps = json.loads(r["skills"]) if isinstance(r["skills"], str) else r["skills"]
        except Exception:
            continue
        if not isinstance(ps, dict):
            continue

        must_skills: set[str] = set()
        for x in ps.get("must_have", []) or []:
            if isinstance(x, str) and x.strip():
                c = _canon(db, x, cache)
                if c:
                    must_skills.add(c)

        nice_skills: set[str] = set()
        for x in ps.get("nice_to_have", []) or []:
            if isinstance(x, str) and x.strip():
                c = _canon(db, x, cache)
                if c:
                    nice_skills.add(c)

        nice_skills -= must_skills

        for s in must_skills:
            k = s.lower()
            if k not in display or (display[k].islower() and not s.islower()):
                display[k] = s
            counts[k] += 1.0

        for s in nice_skills:
            k = s.lower()
            if k not in display or (display[k].islower() and not s.islower()):
                display[k] = s
            counts[k] += 0.5

    n = max(len(rows), 1)
    return [(display[k], round(v / n, 3)) for k, v in counts.most_common(40)], len(rows)


def cert_demand(db: DB) -> list[tuple[str, int]]:
    """Certification -> number of postings naming it."""
    cache: dict[str, str] = {}
    counts: Counter = Counter()
    display: dict[str, str] = {}
    for r in db.all("SELECT skills FROM postings WHERE skills IS NOT NULL"):
        try:
            ps = json.loads(r["skills"]) if isinstance(r["skills"], str) else r["skills"]
        except Exception:
            continue
        if not isinstance(ps, dict):
            continue

        certs: set[str] = set()
        for x in ps.get("certifications", []) or []:
            if isinstance(x, str) and x.strip():
                c = _canon(db, x, cache)
                if c:
                    certs.add(c)

        for c in certs:
            k = c.lower()
            if k not in display or (display[k].islower() and not c.islower()):
                display[k] = c
            counts[k] += 1

    return [(display[k], v) for k, v in counts.most_common(20)]


def posting_salaries(db: DB) -> list[dict]:
    """Pay ranges stated in postings (pay-transparency laws make many US postings list them).
    Grouped by company and title, yearly figures only, with the posting as the source."""
    out = []
    for r in db.all("SELECT company, title, location, url, skills FROM postings WHERE skills IS NOT NULL"):
        ps = json.loads(r["skills"])
        lo, hi, cur, per = ps.get("comp_low"), ps.get("comp_high"), ps.get("currency"), ps.get("comp_period")
        if not (lo or hi) or not cur:
            continue
        if per == "hour":
            lo, hi, per = (lo or 0) * 2080 or None, (hi or 0) * 2080 or None, "year"
        if per not in ("year", ""):
            continue
        out.append({"company": r["company"], "title": r["title"], "location": r["location"], "url": r["url"],
                    "low": lo, "high": hi, "currency": cur, "seniority": ps.get("seniority", "")})
    return sorted(out, key=lambda x: (x["currency"], -(x["high"] or x["low"] or 0)))
