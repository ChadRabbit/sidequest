"""Page outline diff collector for official docs and exam guides."""

from __future__ import annotations

import difflib
import hashlib
import re
from urllib.parse import urlparse

from lxml import html as lxml_html

from ...db import Store, now
from ...fetch import extract, polite
from ...models import Resource, WatchItem, WatchSource
from ._common import sha256_id

MAX_DIFF_CHARS = 4000

_NOISE_TAGS = frozenset({"script", "style", "noscript", "svg", "nav", "footer", "aside", "form", "template"})

_MONTH_NAMES = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    r"jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)
_DATE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b\d{4}-\d{1,2}-\d{1,2}(?:[T ]\d{1,2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:?\d{2})?)?\b", re.IGNORECASE),
    re.compile(r"\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b"),
    re.compile(rf"\b{_MONTH_NAMES}\.?\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s*\d{{2,4}}\b", re.IGNORECASE),
    re.compile(rf"\b\d{{1,2}}(?:st|nd|rd|th)?\s+{_MONTH_NAMES}\.?,?\s*\d{{2,4}}\b", re.IGNORECASE),
    re.compile(rf"\b{_MONTH_NAMES}\.?\s+\d{{4}}\b", re.IGNORECASE),
    re.compile(r"\b\d+\s+(?:seconds?|minutes?|hours?|days?|weeks?|months?|years?)\s+ago\b", re.IGNORECASE),
)
_NUMBER_RE = re.compile(r"\b\d+(?:[.,:/-]\d+)*%?\b")
_LEADING_BULLET_RE = re.compile(r"^\s*(?:[-*•·▪▸►]+|\(?\d+[.)]|\(?[a-zA-Z][.)])\s+")

_BOILERPLATE_SUBSTRINGS: tuple[str, ...] = (
    "last updated",
    "last modified",
    "published on",
    "updated on",
    "all rights reserved",
    "copyright",
    "©",
    "table of contents",
    "on this page",
    "back to top",
    "skip to main content",
    "skip to content",
    "privacy policy",
    "terms of service",
    "terms of use",
    "cookie policy",
    "cookie settings",
    "manage cookies",
    "edit this page",
    "feedback",
    "share this page",
    "print this page",
    "sign in",
    "log in",
    "subscribe to our newsletter",
)


def _normalize_outline_line(raw: str) -> str:
    """Strip list prefixes, dates, numbers, and boilerplate from an outline line."""
    line = re.sub(r"\s+", " ", (raw or "")).strip()
    if not line:
        return ""
    lowered = line.lower()
    for bp in _BOILERPLATE_SUBSTRINGS:
        if lowered == bp or (bp in lowered and len(lowered) < len(bp) + 32):
            return ""

    line = _LEADING_BULLET_RE.sub("", line)
    for pat in _DATE_PATTERNS:
        line = pat.sub(" ", line)
    line = _NUMBER_RE.sub(" ", line)
    # Collapse stray punctuation left behind by stripped dates/numbers (e.g. "()", ":")
    line = re.sub(r"\(\s*\)|\[\s*\]", " ", line)
    line = re.sub(r"\s+", " ", line).strip(" -–—|:;.,")
    if len(line) < 3:
        return ""
    lowered_after = line.lower()
    for bp in _BOILERPLATE_SUBSTRINGS:
        if lowered_after == bp or lowered_after.startswith(bp + " "):
            return ""
    return line


def _extract_outline_from_html(html_text: str) -> list[str]:
    """Extract headings (h1-h4) and list items (li) from the page's main content root."""
    doc = lxml_html.fromstring(html_text)
    root = extract._find_content_root(doc)
    raw_lines: list[str] = []

    def walk(node: lxml_html.HtmlElement) -> None:
        if not isinstance(node.tag, str):
            return
        tag = node.tag.lower()
        if tag in _NOISE_TAGS:
            return
        if tag in ("h1", "h2", "h3", "h4"):
            txt = re.sub(r"\s+", " ", (node.text_content() or "")).strip()
            if txt:
                raw_lines.append(txt)
            return
        if tag == "li":
            # Take direct text of li (and inline children) without duplicating nested sub-lists
            parts: list[str] = []
            if node.text and node.text.strip():
                parts.append(node.text.strip())
            sublists: list[lxml_html.HtmlElement] = []
            for child in node:
                ctag = child.tag.lower() if isinstance(child.tag, str) else ""
                if ctag in ("ul", "ol"):
                    sublists.append(child)
                elif ctag not in _NOISE_TAGS:
                    ctext = re.sub(r"\s+", " ", (child.text_content() or "")).strip()
                    if ctext:
                        parts.append(ctext)
                if child.tail and child.tail.strip():
                    parts.append(child.tail.strip())
            item_txt = re.sub(r"\s+", " ", " ".join(parts)).strip()
            if item_txt:
                raw_lines.append(item_txt)
            for sub in sublists:
                walk(sub)
            return
        for child in node:
            walk(child)

    walk(root)
    return raw_lines


def _extract_outline_from_resource(res: Resource) -> list[str]:
    """Fallback outline extraction from Resource sections (headings + short/list lines)."""
    raw_lines: list[str] = []
    for sec in res.sections:
        if sec.title:
            raw_lines.append(sec.title)
        for ln in (sec.text or "").splitlines():
            s = ln.strip()
            if not s:
                continue
            if _LEADING_BULLET_RE.match(s) or len(s) <= 140:
                raw_lines.append(s)
    return raw_lines


def extract_outline(res: Resource, *, html_text: str = "") -> list[str]:
    """Return normalized outline lines (headings + list items with dates/numbers/boilerplate stripped)."""
    raw_lines: list[str] = []
    if html_text and "<" in html_text:
        try:
            raw_lines = _extract_outline_from_html(html_text)
        except Exception:
            raw_lines = []
    if not raw_lines:
        raw_lines = _extract_outline_from_resource(res)

    cleaned: list[str] = []
    for ln in raw_lines:
        norm = _normalize_outline_line(ln)
        if not norm:
            continue
        if cleaned and cleaned[-1].lower() == norm.lower():
            continue
        cleaned.append(norm)
    return cleaned


def _cached_html(store: Store, *urls: str) -> str:
    polite.ensure_schema(store)
    for u in urls:
        if not u:
            continue
        row = polite._http_cache_get(store, u)
        if row and row.get("body"):
            ct = str(row.get("content_type") or "")
            if "html" in ct.lower() or not ct:
                return polite._decode_bytes(polite._row_bytes(row.get("body")), ct or "text/html")
    return ""


def collect(source: WatchSource, store: Store, *, limit: int = 20) -> list[WatchItem]:
    """Check an official page's normalized outline for structural changes."""
    if limit <= 0:
        return []

    res = extract.read(source.target, title=source.label, store=store)
    if not res.live:
        source.state["status"] = "unreachable"
        return []
    if not res.readable:
        source.state["status"] = "unreadable"
        return []

    html_text = _cached_html(store, source.target, res.url)
    outline_lines = extract_outline(res, html_text=html_text)
    if not outline_lines:
        source.state["status"] = "empty_outline"
        return []

    canonical_digest_input = "\n".join(ln.lower() for ln in outline_lines)
    outline_hash = hashlib.sha256(canonical_digest_input.encode("utf-8")).hexdigest()

    prev_hash = source.state.get("outline_hash")
    prev_lines = list(source.state.get("outline_lines") or [])

    source.state["outline_hash"] = outline_hash
    source.state["outline_lines"] = outline_lines

    if not prev_hash:
        source.state["status"] = "baseline"
        return []

    if outline_hash == prev_hash:
        source.state["status"] = "unchanged"
        return []

    diff_lines = list(
        difflib.unified_diff(
            prev_lines,
            outline_lines,
            fromfile="previous",
            tofile="current",
            lineterm="",
        )
    )
    diff_text = "\n".join(diff_lines)
    if len(diff_text) > MAX_DIFF_CHARS:
        diff_text = diff_text[:MAX_DIFF_CHARS]

    source.state["status"] = "changed"
    url = res.url or source.target
    title = res.title or source.label or url
    author = res.publisher or (urlparse(url).hostname or "")
    fetched = now()
    return [
        WatchItem(
            id=sha256_id(f"{source.id}:{outline_hash}"),
            source_id=source.id,
            platform="official",
            author=author,
            url=url,
            canonical_url=url,
            title=f"Outline changed: {title}",
            text=diff_text,
            score=0,
            published_at=fetched,
            fetched_at=fetched,
        )
    ]
