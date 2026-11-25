"""Hacker News Algolia search collector (`points >= 20`)."""

from __future__ import annotations

import json
from urllib.parse import quote_plus

from ...db import Store, now
from ...fetch import polite
from ...models import WatchItem, WatchSource
from ._common import parse_datetime, sha256_id, strip_html

MIN_POINTS = 20
HN_ALGOLIA_BASE = "https://hn.algolia.com/api/v1/search_by_date"


def collect(source: WatchSource, store: Store, *, limit: int = 20) -> list[WatchItem]:
    """Search Hacker News stories via the public Algolia API and keep points >= 20."""
    query = (source.target or "").strip()
    if limit <= 0 or not query:
        return []

    hits_per_page = min(max(limit * 2, 20), 50)
    url = f"{HN_ALGOLIA_BASE}?query={quote_plus(query)}&tags=story&hitsPerPage={hits_per_page}"
    try:
        res = polite.fetch(url, accept="application/json", store=store)
    except Exception as exc:
        source.state["status"] = "error"
        source.state["last_error"] = str(exc)
        return []

    if not (200 <= res.status < 400):
        source.state["status"] = f"http_{res.status}"
        return []

    try:
        data = json.loads(res.text)
    except Exception as exc:
        source.state["status"] = "invalid_json"
        source.state["last_error"] = str(exc)
        return []

    hits = data.get("hits") if isinstance(data, dict) else []
    if not isinstance(hits, list):
        hits = []

    fetched = now()
    items: list[WatchItem] = []
    for hit in hits:
        if not isinstance(hit, dict):
            continue
        points = int(hit.get("points") or 0)
        if points < MIN_POINTS:
            continue
        obj_id = str(hit.get("objectID") or "").strip()
        hn_url = f"https://news.ycombinator.com/item?id={obj_id}" if obj_id else ""
        outbound_url = str(hit.get("url") or "").strip()
        item_url = hn_url or outbound_url
        if not item_url:
            continue
        canonical = outbound_url or hn_url
        title = str(hit.get("title") or "").strip()
        story_text = strip_html(str(hit.get("story_text") or ""))
        text = f"{title}\n\n{story_text}".strip() if (title and story_text) else (story_text or title)
        author = str(hit.get("author") or "").strip()
        published_at = parse_datetime(hit.get("created_at") or hit.get("created_at_i"))
        items.append(
            WatchItem(
                id=sha256_id(f"{source.id}:hn:{obj_id or canonical}"),
                source_id=source.id,
                platform="hn",
                author=author,
                url=item_url,
                canonical_url=canonical,
                title=title,
                text=text,
                score=points,
                published_at=published_at,
                fetched_at=fetched,
            )
        )
        if len(items) >= limit:
            break

    source.state["status"] = "ok"
    source.state.pop("last_error", None)
    return items
