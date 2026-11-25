"""YouTube channel Atom feed collector (title + description only, no transcript scraping)."""

from __future__ import annotations

import re
from urllib.parse import parse_qs, urlparse

from lxml import etree

from ...db import Store, now
from ...fetch import polite
from ...models import WatchItem, WatchSource
from ._common import _XML_PARSER, _atom_author, _atom_link, _child_text, _localname, parse_datetime, sha256_id

YOUTUBE_FEED_BASE = "https://www.youtube.com/feeds/videos.xml"
_CHANNEL_ID_RE = re.compile(r"^UC[A-Za-z0-9_-]{10,}$")


def _resolve_feed_url(target: str) -> str:
    raw = (target or "").strip()
    if not raw:
        return ""
    if raw.startswith(("http://", "https://")):
        u = urlparse(raw)
        host = (u.hostname or "").lower()
        if host not in ("youtube.com", "www.youtube.com", "m.youtube.com"):
            return ""
        if (u.path or "").startswith("/feeds/videos.xml"):
            cid = (parse_qs(u.query).get("channel_id") or [""])[0].strip()
            return f"{YOUTUBE_FEED_BASE}?channel_id={cid}" if cid else ""
        m = re.match(r"^/channel/([^/?#]+)", u.path or "")
        if m:
            return f"{YOUTUBE_FEED_BASE}?channel_id={m.group(1)}"
        return ""
    if _CHANNEL_ID_RE.match(raw) or re.match(r"^[A-Za-z0-9_-]{8,}$", raw):
        return f"{YOUTUBE_FEED_BASE}?channel_id={raw}"
    return ""


def _media_description(entry: etree._Element) -> str:
    for child in entry:
        if _localname(child) == "group":
            desc = _child_text(child, "description")
            if desc:
                return desc
    return _child_text(entry, "description", "summary")


def collect(source: WatchSource, store: Store, *, limit: int = 20) -> list[WatchItem]:
    """Collect recent uploads from a YouTube channel's Atom feed (title + description only)."""
    if limit <= 0:
        return []
    feed_url = _resolve_feed_url(source.target)
    if not feed_url:
        source.state["status"] = "invalid_target"
        return []

    try:
        res = polite.fetch(
            feed_url,
            accept="application/atom+xml, application/xml, text/xml;q=0.9",
            store=store,
        )
    except Exception as exc:
        source.state["status"] = "error"
        source.state["last_error"] = str(exc)
        return []

    if not (200 <= res.status < 400):
        source.state["status"] = f"http_{res.status}"
        return []

    raw_bytes = res.bytes_ if res.bytes_ else res.text.encode("utf-8", errors="replace")
    try:
        root = etree.fromstring(raw_bytes, parser=_XML_PARSER)
    except Exception:
        source.state["status"] = "parse_error"
        return []
    if root is None:
        return []

    feed_author = _atom_author(root, _child_text(root, "title") or "youtube")
    fetched = now()
    items: list[WatchItem] = []

    for entry in root:
        if _localname(entry) != "entry":
            continue
        title = _child_text(entry, "title")
        video_id = _child_text(entry, "videoid")
        link = _atom_link(entry, feed_url) or (f"https://www.youtube.com/watch?v={video_id}" if video_id else "")
        native_id = video_id or _child_text(entry, "id") or link
        if not link and not native_id:
            continue
        desc = _media_description(entry)
        text = f"{title}\n\n{desc}".strip() if (title and desc) else (title or desc)
        author = _atom_author(entry, feed_author)
        pub = parse_datetime(_child_text(entry, "published") or _child_text(entry, "updated"))

        items.append(
            WatchItem(
                id=sha256_id(f"{source.id}:yt:{native_id}"),
                source_id=source.id,
                platform="youtube",
                author=author,
                url=link,
                canonical_url=link,
                title=title,
                text=text,
                score=0,
                published_at=pub,
                fetched_at=fetched,
            )
        )
        if len(items) >= limit:
            break

    source.state["status"] = "ok"
    source.state.pop("last_error", None)
    return items
