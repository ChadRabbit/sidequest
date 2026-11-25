"""Shared helpers for watch source collectors (XML/RSS/Atom parsing, hashing, dates, HTML cleanup)."""

from __future__ import annotations

import email.utils
import hashlib
import re
from datetime import UTC, datetime
from urllib.parse import urljoin, urlparse

from lxml import etree, html as lxml_html

from ...db import Store, now
from ...fetch import polite
from ...models import WatchItem, WatchSource

_XML_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, recover=True)
_URL_IN_TEXT_RE = re.compile(r"https?://[^\s<>\"'\)\]]+", re.IGNORECASE)


def sha256_id(seed: str) -> str:
    """Return a full SHA-256 hex digest suitable for WatchItem.id."""
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()


def short_id(prefix: str, seed: str) -> str:
    """Return a deterministic short id with prefix (used for WatchSource.id)."""
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:16]
    return f"{prefix}_{digest}"


def strip_html(raw: str) -> str:
    """Strip HTML tags and normalize whitespace."""
    if not raw:
        return ""
    text = raw
    if "<" in text and ">" in text:
        try:
            doc = lxml_html.fromstring(f"<div>{text}</div>")
            text = doc.text_content() or ""
        except Exception:
            text = re.sub(r"<[^>]+>", " ", text)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.splitlines()]
    out: list[str] = []
    blank = False
    for ln in lines:
        if not ln:
            if not blank and out:
                out.append("")
            blank = True
        else:
            out.append(ln)
            blank = False
    return "\n".join(out).strip()


def parse_datetime(value: str | int | float | None) -> datetime | None:
    """Parse ISO 8601, RFC 2822, or unix timestamps into a timezone-aware UTC datetime."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(float(value), tz=UTC)
        except (OSError, OverflowError, ValueError):
            return None
    raw = str(value).strip()
    if not raw:
        return None
    # ISO 8601 (handling trailing Z)
    iso_candidate = raw[:-1] + "+00:00" if raw.endswith(("Z", "z")) else raw
    try:
        dt = datetime.fromisoformat(iso_candidate)
        return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
    except ValueError:
        pass
    # RFC 2822 (RSS pubDate)
    try:
        dt = email.utils.parsedate_to_datetime(raw)
        return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
    except Exception:
        pass
    # Fallback YYYY-MM-DD
    m = re.match(r"^(\d{4}-\d{2}-\d{2})", raw)
    if m:
        try:
            return datetime.fromisoformat(m.group(1)).replace(tzinfo=UTC)
        except ValueError:
            pass
    return None


def first_external_url(text: str, *, exclude_hosts: tuple[str, ...] = ()) -> str:
    """Return the first http(s) URL in text whose host is not in exclude_hosts."""
    if not text:
        return ""
    for m in _URL_IN_TEXT_RE.finditer(text):
        candidate = m.group(0).rstrip(".,;:!?")
        host = (urlparse(candidate).hostname or "").lower()
        if not host:
            continue
        if any(host == ex or host.endswith("." + ex) for ex in exclude_hosts):
            continue
        return candidate
    return ""


def _localname(el: etree._Element) -> str:
    if not isinstance(el.tag, str):
        return ""
    return etree.QName(el).localname.lower()


def _child_text(parent: etree._Element, *names: str) -> str:
    wanted = {n.lower() for n in names}
    for child in parent:
        if _localname(child) in wanted:
            txt = "".join(child.itertext()).strip()
            if txt:
                return txt
    return ""


def _atom_link(entry: etree._Element, base_url: str) -> str:
    fallback = ""
    for child in entry:
        if _localname(child) != "link":
            continue
        href = (child.get("href") or "").strip()
        if not href:
            href = (child.text or "").strip()
        if not href:
            continue
        rel = (child.get("rel") or "alternate").strip().lower()
        resolved = urljoin(base_url, href)
        if rel == "alternate":
            return resolved
        if not fallback:
            fallback = resolved
    return fallback


def _atom_author(entry: etree._Element, default_author: str) -> str:
    for child in entry:
        if _localname(child) == "author":
            name = _child_text(child, "name")
            if name:
                return name
            txt = "".join(child.itertext()).strip()
            if txt:
                return txt
    return _child_text(entry, "creator") or default_author


def parse_feed_xml(
    xml_bytes: bytes,
    *,
    source: WatchSource,
    platform: str,
    base_url: str,
    limit: int = 20,
    default_author: str = "",
) -> list[WatchItem]:
    """Parse RSS 1.0/2.0 or Atom 1.0 XML bytes into WatchItems without feedparser."""
    if not xml_bytes or not xml_bytes.strip():
        return []
    try:
        root = etree.fromstring(xml_bytes, parser=_XML_PARSER)
    except Exception:
        return []
    if root is None:
        return []

    fetched = now()
    root_name = _localname(root)
    items: list[WatchItem] = []

    if root_name == "feed":
        feed_author = _atom_author(root, default_author or _child_text(root, "title") or (urlparse(base_url).hostname or ""))
        for entry in root:
            if _localname(entry) != "entry":
                continue
            title = strip_html(_child_text(entry, "title"))
            link = _atom_link(entry, base_url)
            native_id = _child_text(entry, "id") or link or title
            if not link and not native_id:
                continue
            body_raw = _child_text(entry, "content") or _child_text(entry, "summary") or _child_text(entry, "description")
            body = strip_html(body_raw)
            text = f"{title}\n\n{body}".strip() if (title and body and body != title) else (body or title)
            author = _atom_author(entry, feed_author)
            pub = parse_datetime(_child_text(entry, "published") or _child_text(entry, "updated"))
            url = link or base_url
            items.append(
                WatchItem(
                    id=sha256_id(f"{source.id}:{native_id}"),
                    source_id=source.id,
                    platform=platform,
                    author=author,
                    url=url,
                    canonical_url=url,
                    title=title,
                    text=text,
                    score=0,
                    published_at=pub,
                    fetched_at=fetched,
                )
            )
            if len(items) >= limit:
                break
        return items

    # RSS 2.0 (<rss><channel><item>) or RSS 1.0 (<rdf:RDF><item>)
    channel = None
    for child in root:
        if _localname(child) == "channel":
            channel = child
            break

    feed_title = _child_text(channel, "title") if channel is not None else _child_text(root, "title")
    feed_author = default_author or feed_title or (urlparse(base_url).hostname or "")

    rss_items: list[etree._Element] = []
    if channel is not None:
        rss_items.extend(c for c in channel if _localname(c) == "item")
    if not rss_items:
        rss_items.extend(c for c in root if _localname(c) == "item")

    for entry in rss_items:
        title = strip_html(_child_text(entry, "title"))
        link = _child_text(entry, "link")
        if link:
            link = urljoin(base_url, link)
        guid = _child_text(entry, "guid")
        if not link and guid.startswith(("http://", "https://")):
            link = guid
        native_id = guid or link or title
        if not link and not native_id:
            continue
        body_raw = _child_text(entry, "encoded", "content") or _child_text(entry, "description", "summary")
        body = strip_html(body_raw)
        text = f"{title}\n\n{body}".strip() if (title and body and body != title) else (body or title)
        author = _child_text(entry, "creator", "author") or feed_author
        pub = parse_datetime(_child_text(entry, "pubdate", "date", "published", "updated"))
        url = link or base_url
        items.append(
            WatchItem(
                id=sha256_id(f"{source.id}:{native_id}"),
                source_id=source.id,
                platform=platform,
                author=author,
                url=url,
                canonical_url=url,
                title=title,
                text=text,
                score=0,
                published_at=pub,
                fetched_at=fetched,
            )
        )
        if len(items) >= limit:
            break

    return items


def collect_feed(
    source: WatchSource,
    store: Store,
    *,
    platform: str,
    limit: int = 20,
    feed_url: str | None = None,
    default_author: str = "",
) -> list[WatchItem]:
    """Fetch an RSS/Atom feed via polite.fetch and parse into WatchItems."""
    url = feed_url or source.target
    try:
        res = polite.fetch(
            url,
            accept="application/atom+xml, application/rss+xml, application/xml, text/xml;q=0.9, */*;q=0.5",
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
    items = parse_feed_xml(
        raw_bytes,
        source=source,
        platform=platform,
        base_url=res.final_url or url,
        limit=limit,
        default_author=default_author,
    )
    source.state["status"] = "ok"
    source.state.pop("last_error", None)
    return items
