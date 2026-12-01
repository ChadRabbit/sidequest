"""Built-in web search that works with every AI provider (no API key, no AI involved).

Providers that cannot search (Antigravity, Codex, Ollama, API keys) fall back to this, so Explore and
market checks behave the same whichever AI the person picked. Results are plain titles, URLs and snippets."""

from __future__ import annotations

import html
import re
from urllib.parse import parse_qs, unquote, urlparse

import httpx

from ..models import SearchHit

_UA = "Mozilla/5.0 (compatible; Sidequest/2; +local)"
_LINK = re.compile(r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', re.S)
_SNIP = re.compile(r'class="result__snippet"[^>]*>(.*?)</a>', re.S)
_TAG = re.compile(r"<[^>]+>")


def _clean(s: str) -> str:
    return html.unescape(_TAG.sub("", s)).strip()


def _real_url(href: str) -> str:
    href = html.unescape(href)
    if href.startswith("//"):
        href = "https:" + href
    q = parse_qs(urlparse(href).query)
    if "uddg" in q:
        return unquote(q["uddg"][0])
    return href


def search(query: str, *, max_results: int = 8, timeout_s: float = 15.0) -> list[SearchHit]:
    """DuckDuckGo HTML results. Returns [] on any network problem; never raises."""
    try:
        r = httpx.post(
            "https://html.duckduckgo.com/html/",
            data={"q": query},
            headers={"User-Agent": _UA},
            timeout=timeout_s,
            follow_redirects=True,
        )
        if r.status_code != 200:
            return []
        body = r.text
    except Exception:
        return []
    links = _LINK.findall(body)
    snips = _SNIP.findall(body)
    hits: list[SearchHit] = []
    for i, (href, title) in enumerate(links):
        url = _real_url(href)
        if not url.startswith("http") or "duckduckgo.com" in urlparse(url).netloc:
            continue
        hits.append(SearchHit(title=_clean(title), url=url, snippet=_clean(snips[i]) if i < len(snips) else ""))
        if len(hits) >= max_results:
            break
    return hits
