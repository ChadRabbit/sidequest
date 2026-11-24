"""Structured public index lookups (Wikipedia, Wikibooks, Open Library, MIT OCW, OpenStax).

All HTTP calls go through sidequest.fetch.polite.fetch.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from urllib.parse import quote, quote_plus, urljoin

import httpx
from lxml import html as lxml_html

from ..db import Store
from ..models import SearchHit
from . import polite

DEFAULT_SOURCES: tuple[str, ...] = ("wikipedia", "wikibooks", "openlibrary", "mit_ocw")

_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _strip_tags(text: str) -> str:
    return re.sub(r"\s+", " ", _HTML_TAG_RE.sub("", text or "")).strip()


def _build_query(title: str, publisher: str) -> str:
    parts = [p.strip() for p in (title, publisher) if p and p.strip()]
    return " ".join(parts)


def _search_wikimedia(
    host: str,
    query: str,
    limit: int,
    *,
    store: Store | None = None,
    transport: httpx.BaseTransport | None = None,
) -> list[SearchHit]:
    url = f"https://{host}/w/rest.php/v1/search/page?q={quote_plus(query)}&limit={limit}"
    res = polite.fetch(url, accept="application/json", store=store, transport=transport)
    if res.status < 200 or res.status >= 400 or not res.text:
        return []
    data = json.loads(res.text)
    hits: list[SearchHit] = []
    for page in data.get("pages", [])[:limit]:
        key = page.get("key") or page.get("title") or ""
        title = page.get("title") or key
        if not key or not title:
            continue
        page_url = f"https://{host}/wiki/{quote(str(key).replace(' ', '_'), safe='/:_()')}"
        snippet = _strip_tags(page.get("excerpt") or page.get("description") or "")
        hits.append(SearchHit(title=str(title), url=page_url, snippet=snippet))
    return hits


def _search_wikipedia(
    query: str, limit: int, *, store: Store | None = None, transport: httpx.BaseTransport | None = None
) -> list[SearchHit]:
    return _search_wikimedia("en.wikipedia.org", query, limit, store=store, transport=transport)


def _search_wikibooks(
    query: str, limit: int, *, store: Store | None = None, transport: httpx.BaseTransport | None = None
) -> list[SearchHit]:
    return _search_wikimedia("en.wikibooks.org", query, limit, store=store, transport=transport)


def _search_openlibrary(
    query: str, limit: int, *, store: Store | None = None, transport: httpx.BaseTransport | None = None
) -> list[SearchHit]:
    url = f"https://openlibrary.org/search.json?q={quote_plus(query)}&limit={limit}"
    res = polite.fetch(url, accept="application/json", store=store, transport=transport)
    if res.status < 200 or res.status >= 400 or not res.text:
        return []
    data = json.loads(res.text)
    hits: list[SearchHit] = []
    for doc in data.get("docs", [])[:limit]:
        key = doc.get("key") or ""
        title = doc.get("title") or ""
        if not key or not title:
            continue
        item_url = urljoin("https://openlibrary.org/", str(key))
        meta_parts: list[str] = []
        authors = doc.get("author_name")
        if isinstance(authors, list) and authors:
            meta_parts.append(", ".join(str(a) for a in authors[:2]))
        publishers = doc.get("publisher")
        if isinstance(publishers, list) and publishers:
            meta_parts.append(str(publishers[0]))
        year = doc.get("first_publish_year")
        if year:
            meta_parts.append(str(year))
        hits.append(SearchHit(title=str(title), url=item_url, snippet=" - ".join(meta_parts)))
    return hits


def _search_mit_ocw(
    query: str, limit: int, *, store: Store | None = None, transport: httpx.BaseTransport | None = None
) -> list[SearchHit]:
    url = f"https://ocw.mit.edu/search/?q={quote_plus(query)}"
    res = polite.fetch(url, accept="text/html", store=store, transport=transport)
    if res.status < 200 or res.status >= 400 or not res.text:
        return []

    ct = (res.content_type or "").lower()
    if "json" in ct or res.text.lstrip().startswith("{"):
        try:
            data = json.loads(res.text)
            hits: list[SearchHit] = []
            items = data.get("hits", {}).get("hits", []) if isinstance(data.get("hits"), dict) else data.get("results", [])
            for item in items[:limit]:
                src = item.get("_source", item) if isinstance(item, dict) else {}
                slug = src.get("url") or src.get("slug") or ""
                title = src.get("title") or ""
                if not slug or not title:
                    continue
                item_url = urljoin("https://ocw.mit.edu/", str(slug))
                snippet = _strip_tags(src.get("short_description") or src.get("description") or "")
                hits.append(SearchHit(title=str(title), url=item_url, snippet=snippet))
            return hits
        except Exception:
            pass

    doc = lxml_html.fromstring(res.text)
    hits = []
    seen: set[str] = set()
    for a in doc.xpath("//a[@href]"):
        href = (a.get("href") or "").strip()
        if "/courses/" not in href:
            continue
        full_url = urljoin("https://ocw.mit.edu/", href)
        if full_url in seen:
            continue
        title = re.sub(r"\s+", " ", a.text_content() or "").strip()
        if not title:
            continue
        seen.add(full_url)
        snippet = ""
        parent = a.getparent()
        if parent is not None:
            grand = parent.getparent() if parent.tag in ("h2", "h3", "h4", "div") else parent
            if grand is not None:
                p_nodes = grand.xpath(".//p")
                if p_nodes:
                    snippet = re.sub(r"\s+", " ", p_nodes[0].text_content() or "").strip()
        hits.append(SearchHit(title=title, url=full_url, snippet=snippet))
        if len(hits) >= limit:
            break
    return hits


def _search_openstax(
    query: str, limit: int, *, store: Store | None = None, transport: httpx.BaseTransport | None = None
) -> list[SearchHit]:
    url = f"https://openstax.org/apps/cms/api/v2/pages/?type=books.Book&fields=title,slug,description&search={quote_plus(query)}"
    res = polite.fetch(url, accept="application/json", store=store, transport=transport)
    if res.status < 200 or res.status >= 400 or not res.text:
        return []
    data = json.loads(res.text)
    hits: list[SearchHit] = []
    for item in data.get("items", [])[:limit]:
        slug = item.get("slug") or item.get("meta", {}).get("slug") or ""
        title = item.get("title") or ""
        if not slug or not title:
            continue
        hits.append(
            SearchHit(
                title=str(title),
                url=f"https://openstax.org/details/books/{quote(str(slug))}",
                snippet=_strip_tags(item.get("description") or ""),
            )
        )
    return hits


_SOURCE_FUNCS = {
    "wikipedia": _search_wikipedia,
    "wikibooks": _search_wikibooks,
    "openlibrary": _search_openlibrary,
    "mit_ocw": _search_mit_ocw,
    "openstax": _search_openstax,
}


def lookup(
    title: str,
    publisher: str = "",
    *,
    limit: int = 5,
    store: Store | None = None,
    transport: httpx.BaseTransport | None = None,
    sources: Sequence[str] | None = None,
) -> list[SearchHit]:
    """Query public structured indexes for candidate resource URLs via polite.fetch."""
    query = _build_query(title, publisher)
    if not query:
        return []

    if sources is None:
        chosen = list(DEFAULT_SOURCES)
        if "openstax" in query.lower():
            chosen.append("openstax")
    else:
        chosen = list(sources)

    results: list[SearchHit] = []
    seen_urls: set[str] = set()

    for name in chosen:
        fn = _SOURCE_FUNCS.get(name)
        if fn is None:
            continue
        try:
            hits = fn(query, limit, store=store, transport=transport)
        except (polite.FetchError, httpx.HTTPError, ValueError, KeyError):
            continue
        for hit in hits:
            if hit.url and hit.url not in seen_urls:
                seen_urls.add(hit.url)
                results.append(hit)

    return results
