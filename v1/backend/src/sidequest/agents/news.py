"""Sidequest AI news agent.

Reads trusted AI sources, filters by user skill gaps and goals,
and selects the top 3-6 items with personalized reasons.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import hashlib
from urllib.parse import urlparse
import html
import json
import re
import time
from typing import Any
import xml.etree.ElementTree as ET

from pydantic import BaseModel, Field

from ..config import Settings
from ..db import DB, now
from ..llm import LLM, for_agent
from ..net import UnsafeURL, safe_get

DEFAULT_FEEDS: list[dict[str, str]] = [
    {"name": "Simon Willison", "url": "https://simonwillison.net/atom/everything/"},
    {"name": "Hugging Face blog", "url": "https://huggingface.co/blog/feed.xml"},
    {"name": "OpenAI news", "url": "https://openai.com/news/rss.xml"},
    {"name": "arXiv cs.CL", "url": "https://rss.arxiv.org/rss/cs.CL"},
    {"name": "Latent Space", "url": "https://www.latent.space/feed"},
    {
        "name": "Hacker News",
        "url": "https://hn.algolia.com/api/v1/search?tags=story&query=LLM&numericFilters=created_at_i>{unix_ts_2_days_ago}",
    },
]

BUILTIN_TERMS: list[str] = [
    "agent",
    "eval",
    "rag",
    "mcp",
    "fine-tun",
    "inference",
    "llm",
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS news_items (
  id TEXT PRIMARY KEY,
  source TEXT,
  title TEXT,
  url TEXT,
  published TEXT,
  summary TEXT,
  score REAL,
  why TEXT,
  status TEXT DEFAULT 'new',
  fetched_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_news_items_status ON news_items(status);
CREATE INDEX IF NOT EXISTS idx_news_items_score ON news_items(score);
"""


def ensure_schema(db: DB) -> None:
    with db.conn() as c:
        c.executescript(SCHEMA)


class RankedItem(BaseModel):
    id: str
    score: float = Field(ge=0.0, le=1.0)
    why: str


class Ranked(BaseModel):
    items: list[RankedItem] = Field(default_factory=list)


def strip_html(text: str) -> str:
    """Strip HTML tags, unescape HTML entities, and collapse whitespace."""
    if not text:
        return ""
    clean = re.sub(r"<[^>]+>", " ", text)
    clean = html.unescape(clean)
    clean = " ".join(clean.split())
    return clean[:600]


def parse_date(date_str: str) -> datetime | None:
    """Parse an ISO 8601 or RFC 2822 date string into a datetime object."""
    if not date_str or not date_str.strip():
        return None
    s = date_str.strip()
    # Try ISO format
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        pass
    # Try RFC 2822 format (standard RSS pubDate)
    try:
        return parsedate_to_datetime(s)
    except Exception:
        pass
    return None


def is_within_days(date_str: str, days: int = 3, now_dt: datetime | None = None) -> bool:
    """Check if date_str is within `days` days of now. If date is not available, returns True."""
    if not date_str or not date_str.strip():
        return True
    dt = parse_date(date_str)
    if dt is None:
        return True
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    if now_dt is None:
        now_dt = datetime.now(timezone.utc)
    elif now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=timezone.utc)
    return dt >= now_dt - timedelta(days=days)


def _local_tag(elem: ET.Element) -> str:
    tag = elem.tag
    return tag.split("}")[-1] if "}" in tag else tag


def _parse_xml_feed(content: str | bytes) -> list[dict[str, str]]:
    """Parse RSS 2.0 or Atom XML content into a list of item dictionaries."""
    if isinstance(content, str):
        content = content.encode("utf-8")
    root = ET.fromstring(content)
    items: list[dict[str, str]] = []

    for elem in root.iter():
        if _local_tag(elem).lower() not in ("item", "entry"):
            continue

        title = ""
        link = ""
        pub_date = ""
        summary = ""

        for child in elem:
            tag = _local_tag(child).lower()
            if tag == "title":
                title = (child.text or "").strip()
            elif tag == "link":
                href = child.attrib.get("href")
                rel = child.attrib.get("rel")
                if href:
                    if not link or rel == "alternate":
                        link = href.strip()
                elif child.text:
                    if not link:
                        link = child.text.strip()
            elif tag in ("pubdate", "published", "updated", "date"):
                if not pub_date or tag in ("pubdate", "published"):
                    pub_date = (child.text or "").strip()
            elif tag in ("summary", "description", "content", "encoded"):
                text_content = child.text or ""
                if len(child) > 0 and not text_content:
                    try:
                        text_content = ET.tostring(child, encoding="unicode", method="html")
                    except Exception:
                        text_content = child.text or ""
                if not summary or tag in ("summary", "description"):
                    summary = text_content.strip()
            elif tag == "id":
                val = (child.text or "").strip()
                if not link and val.startswith(("http://", "https://")):
                    link = val

        if not link:
            about = (
                elem.attrib.get("{http://www.w3.org/1999/02/22-rdf-syntax-ns#}about")
                or elem.attrib.get("about")
            )
            if about and about.startswith(("http://", "https://")):
                link = about.strip()

        if link:
            items.append({
                "title": title,
                "url": link,
                "published": pub_date,
                "summary": strip_html(summary),
            })

    return items


def _parse_hn_json(text: str) -> list[dict[str, str]]:
    """Parse Hacker News Algolia search JSON into news item dictionaries."""
    data = json.loads(text)
    hits = data.get("hits", [])
    items: list[dict[str, str]] = []
    for hit in hits:
        title = (hit.get("title") or "").strip()
        url = hit.get("url") or (
            f"https://news.ycombinator.com/item?id={hit['objectID']}"
            if hit.get("objectID")
            else ""
        )
        if not url:
            continue
        created_at = hit.get("created_at") or ""
        story_text = hit.get("story_text") or ""
        items.append({
            "title": title,
            "url": url,
            "published": created_at,
            "summary": strip_html(story_text),
        })
    return items


def _parse_feed(url: str, text: str) -> list[dict[str, str]]:
    """Detect whether feed response is JSON or XML and parse items."""
    s = text.strip()
    if "hn.algolia.com" in url or s.startswith(("{", "[")):
        try:
            return _parse_hn_json(text)
        except Exception:
            pass
    return _parse_xml_feed(text)


def fetch_items(
    db: DB,
    settings: Settings | None = None,
    now_dt: datetime | None = None,
) -> tuple[int, list[str]]:
    """Fetch feed items, inserting unseen items published within 3 days. Returns (n_new, errors)."""
    ensure_schema(db)
    feeds_config = None
    if settings is not None:
        try:
            feeds_config = settings["news_feeds"]
        except Exception:
            feeds_config = None
    feeds = feeds_config or DEFAULT_FEEDS

    two_days_ago = int(time.time()) - 2 * 86400
    n_new = 0
    errors: list[str] = []

    for feed in feeds:
        name = feed.get("name") or "feed"
        raw_url = feed.get("url") or ""
        if not raw_url:
            continue

        fetch_url = raw_url.replace("{unix_ts_2_days_ago}", str(two_days_ago))

        try:
            res = safe_get(fetch_url)
            resp = res[0] if isinstance(res, tuple) else res
            if resp.status_code >= 400:
                errors.append(f"{name} ({fetch_url}): HTTP {resp.status_code}")
                continue
            feed_items = _parse_feed(fetch_url, resp.text)
        except Exception as e:
            errors.append(f"{name} ({fetch_url}): {e}")
            continue

        for item in feed_items:
            item_url = (item.get("url") or "").strip()
            parsed = urlparse(item_url)
            if parsed.scheme not in ("http", "https") or not parsed.netloc:
                continue  # feed content is third-party: never store javascript:, data: or relative links

            pub = item.get("published") or ""
            if not is_within_days(pub, days=3, now_dt=now_dt):
                continue

            item_id = hashlib.sha1(item_url.encode("utf-8")).hexdigest()
            existing = db.one("SELECT id FROM news_items WHERE id=?", item_id)
            if existing:
                continue

            db.run(
                "INSERT INTO news_items(id, source, title, url, published, summary, score, why, status, fetched_at) "
                "VALUES (?, ?, ?, ?, ?, ?, NULL, NULL, 'new', ?)",
                item_id,
                name,
                item.get("title") or "",
                item_url,
                pub,
                item.get("summary") or "",
                now(),
            )
            n_new += 1

    db.set_json("news_errors", errors)
    return n_new, errors


def _build_prefilter_regex(db: DB) -> re.Pattern:
    """Build a regex pattern matching terms from gaps, skills, target role, and built-ins."""
    terms: set[str] = set()

    for term in BUILTIN_TERMS:
        terms.add(term.lower().strip())

    try:
        gap_rows = db.all("SELECT skill FROM gaps")
        for r in gap_rows:
            s = (r.get("skill") or "").strip().lower()
            if s:
                terms.add(s)
    except Exception:
        pass

    try:
        skill_rows = db.all("SELECT skill FROM skills")
        for r in skill_rows:
            s = (r.get("skill") or "").strip().lower()
            if s:
                terms.add(s)
    except Exception:
        pass

    try:
        goal = db.get_json("goal") or {}
        target_role = (goal.get("target_role") or "").strip().lower()
        if target_role:
            terms.add(target_role)
            for word in re.split(r"[^\w\-]+", target_role):
                if len(word) > 2 and word not in ("and", "the", "for", "with"):
                    terms.add(word)
    except Exception:
        pass

    patterns: list[str] = []
    for t in sorted(terms):
        if not t:
            continue
        if t == "fine-tun":
            patterns.append(r"\bfine-tun\w*")
        elif t in ("agent", "eval", "inference"):
            patterns.append(r"\b" + re.escape(t) + r"\w*")
        elif re.search(r"[\s\-_]", t):
            # multi-word or hyphenated term
            escaped = re.escape(t)
            patterns.append(r"(?:^|[^\w])" + escaped + r"(?:[^\w]|$)")
        else:
            patterns.append(r"\b" + re.escape(t) + r"s?\b")

    if not patterns:
        return re.compile(r"a^")
    return re.compile("|".join(patterns), re.IGNORECASE)


def prefilter(db: DB, items: list[dict] | None = None) -> list[dict]:
    """Prefilter unranked new items by checking for gaps, skills, role, or AI terms."""
    ensure_schema(db)
    if items is None:
        items = db.all(
            "SELECT * FROM news_items WHERE score IS NULL AND status = 'new' ORDER BY fetched_at DESC"
        )

    regex = _build_prefilter_regex(db)
    candidates: list[dict] = []

    for item in items:
        text = f"{item.get('title') or ''} {item.get('summary') or ''}"
        if regex.search(text):
            candidates.append(item)

    return candidates[:40]


def rank(db: DB, llm: LLM, candidates: list[dict]) -> list[dict]:
    """Rank candidate items using an LLM against user goal and gaps."""
    ensure_schema(db)
    if not candidates:
        return []

    goal = db.get_json("goal") or {}
    top_gaps = db.all(
        "SELECT skill, demand, have, priority, why FROM gaps ORDER BY priority DESC LIMIT 5"
    )

    candidate_payload = [
        {"id": c["id"], "title": c.get("title", ""), "summary": c.get("summary", "")}
        for c in candidates
    ]

    system = (
        "You are Sidequest's AI news curator. Your job is to select the 3-6 news items that matter "
        "most to this specific user's career pivot goal and skill gaps. "
        "Assign a score between 0.0 and 1.0 (only items >= 0.5 will be kept). "
        "For each chosen item, write one specific line in 'why' explaining directly how it relates "
        "to their gap or goal. Ignore irrelevant items. Return at most 6 items."
    )

    prompt = (
        f"User Goal: {json.dumps(goal)}\n\n"
        f"Top Skill Gaps: {json.dumps(top_gaps)}\n\n"
        f"Candidate News Items:\n{json.dumps(candidate_payload, indent=2)}\n\n"
        "Rank the most relevant items (score >= 0.5, max 6 items total)."
    )

    ranked: Ranked = llm.structured(system, prompt, Ranked, effort="medium")

    valid_id_map = {c["id"]: c for c in candidates}
    qualifying: list[RankedItem] = []

    for item in ranked.items:
        if item.id not in valid_id_map:
            # Ignore unknown ids
            continue
        if item.score < 0.5:
            # Score >= 0.5 only
            continue
        qualifying.append(item)

    qualifying.sort(key=lambda x: x.score, reverse=True)
    picked = qualifying[:6]

    updated_items: list[dict] = []
    for p in picked:
        db.run(
            "UPDATE news_items SET score=?, why=? WHERE id=?",
            round(p.score, 3),
            p.why.strip(),
            p.id,
        )
        row = db.one("SELECT * FROM news_items WHERE id=?", p.id)
        if row:
            updated_items.append(row)

    return updated_items


def get_picks(db: DB, limit: int = 10) -> list[dict]:
    """Retrieve today's picks (scored items with status new or saved, newest digest first)."""
    ensure_schema(db)
    digest = db.get_json("news_digest") or {}
    digest_ids = digest.get("ids", []) if isinstance(digest, dict) else []
    digest_id_map = {item_id: idx for idx, item_id in enumerate(digest_ids)}

    rows = db.all(
        "SELECT * FROM news_items WHERE score IS NOT NULL AND status IN ('new', 'saved')"
    )

    def sort_key(row: dict) -> tuple[int, int, float, str]:
        row_id = row.get("id") or ""
        in_digest = 0 if row_id in digest_id_map else 1
        digest_idx = digest_id_map.get(row_id, 999999)
        score = float(row.get("score") or 0.0)
        fetched = row.get("fetched_at") or ""
        return (in_digest, digest_idx, -score, fetched)

    rows.sort(key=sort_key)
    return rows[:limit]


def run(db: DB, settings: Settings, llm: LLM | None = None) -> str:
    """Daily pipeline stage: fetch, prefilter, rank, update digest, and return summary."""
    ensure_schema(db)
    n_new, _ = fetch_items(db, settings)
    candidates = prefilter(db)

    picked: list[dict] = []
    if candidates:
        if llm is None:
            llm = for_agent(settings, "news")
        picked = rank(db, llm, candidates)

    picked_ids = [p["id"] for p in picked]
    db.set_json("news_digest", {"at": now(), "ids": picked_ids})

    return f"{n_new} fetched, {len(picked_ids)} picked"
