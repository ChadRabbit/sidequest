"""Readable text and structure extraction for HTML, PDF, video, and pasted text."""

from __future__ import annotations

import hashlib
import io
import json
import posixpath
import re
from collections import Counter
from pathlib import PurePosixPath
from typing import Literal
from urllib.parse import urljoin, urlparse

import httpx
from lxml import html as lxml_html
from pypdf import PdfReader

from ..db import Store, now
from ..models import Resource, Section
from . import polite

try:
    import trafilatura
except ImportError:  # pragma: no cover - trafilatura is in project dependencies
    trafilatura = None  # type: ignore[assignment]

ResourceKind = Literal[
    "docs", "course", "book", "video", "exam_guide", "article", "practice", "pdf", "user_text"
]
ResourceOrigin = Literal["pack", "catalog", "search", "index", "user", "posting_cert"]

WORDS_PER_MINUTE = 200.0
PRACTICE_FACTOR = 1.6
MIN_READABLE_WORDS = 300

_JS_SHELL_MARKERS: tuple[str, ...] = (
    "enable javascript",
    "javascript is required",
    "you need to enable javascript",
    "please enable javascript",
    "turn on javascript",
    "javascript must be enabled",
    "requires javascript",
)

_PAYWALL_LOGIN_MARKERS: tuple[str, ...] = (
    "sign in to continue",
    "log in to continue",
    "login to continue",
    "sign in to read",
    "log in to read",
    "subscribe to read",
    "subscribe to continue",
    "subscription required",
    "create a free account to read",
    "create an account to continue",
    "unlock this article",
    "this content is for subscribers",
    "members-only story",
    "read the rest of this story",
    "please log in to view",
    "please sign in to view",
)

_VIDEO_HOSTS = frozenset(
    {
        "youtube.com",
        "www.youtube.com",
        "m.youtube.com",
        "youtu.be",
        "vimeo.com",
        "www.vimeo.com",
        "player.vimeo.com",
    }
)

_COURSE_HOSTS = ("ocw.mit.edu", "coursera.org", "edx.org", "khanacademy.org", "udemy.com", "classcentral.com")
_BOOK_HOSTS = ("openstax.org", "wikibooks.org", "openlibrary.org", "gutenberg.org", "oreilly.com")
_PRACTICE_HOSTS = ("leetcode.com", "exercism.org", "hackerrank.com", "kaggle.com", "sqlbolt.com", "codewars.com")
_DOCS_HOST_PREFIXES = ("docs.", "doc.", "developer.", "developers.", "devdocs.", "learn.")

_ISO_DURATION_RE = re.compile(
    r"^P(?:(?P<days>\d+)D)?(?:T(?:(?P<hours>\d+)H)?(?:(?P<minutes>\d+)M)?(?:(?P<seconds>\d+(?:\.\d+)?)S)?)?$",
    re.IGNORECASE,
)

_CHAPTER_LINE_RE = re.compile(
    r"^\s*(?:\[|\()?((?:\d{1,2}:)?\d{1,2}:\d{2})(?:\]|\))?\s*[-–—|:]?\s+(.+?)\s*$"
)

_NOISE_TAGS = frozenset({"script", "style", "noscript", "svg", "nav", "footer", "aside", "form", "template"})
_COURSE_KINDS = frozenset({"docs", "course", "practice", "book"})
_ASSET_EXTENSIONS: tuple[str, ...] = (
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".svg",
    ".webp",
    ".ico",
    ".css",
    ".js",
    ".zip",
    ".tar",
    ".gz",
    ".xml",
    ".json",
    ".mp4",
    ".mp3",
)
_GENERIC_LINK_TEXTS = frozenset(
    {
        "up",
        "next",
        "previous",
        "prev",
        "back",
        "home",
        "skip to content",
        "skip to main content",
        "read more",
        "learn more",
        "here",
        "click here",
    }
)
_UTILITY_PATH_SEGS = frozenset(
    {
        "login",
        "signin",
        "sign-in",
        "signup",
        "sign-up",
        "register",
        "logout",
        "pricing",
        "about",
        "contact",
        "privacy",
        "terms",
        "cookie",
        "cookies",
        "search",
        "careers",
        "jobs",
        "legal",
        "account",
        "settings",
        "cart",
        "checkout",
        "support",
    }
)
_LESSON_PREFIX_SEGS = frozenset(
    {
        "lesson",
        "lessons",
        "chapter",
        "chapters",
        "module",
        "modules",
        "docs",
        "doc",
        "tutorial",
        "tutorials",
        "guide",
        "guides",
        "unit",
        "units",
        "lecture",
        "lectures",
        "week",
        "weeks",
        "part",
        "parts",
        "course",
        "courses",
        "section",
        "sections",
        "topic",
        "topics",
        "exercise",
        "exercises",
        "learn",
    }
)
_COURSE_LINK_COUNTS: dict[str, int] = {}
_MAX_COURSE_LINK_CACHE = 256


def _record_course_links(url: str, final_url: str, count: int) -> None:
    for key in {url, final_url}:
        if not key:
            continue
        _COURSE_LINK_COUNTS[key] = count
        if len(_COURSE_LINK_COUNTS) > _MAX_COURSE_LINK_CACHE:
            oldest = next(iter(_COURSE_LINK_COUNTS))
            _COURSE_LINK_COUNTS.pop(oldest, None)


def course_link_count(*urls: str) -> int:
    """Return the cached TOC lesson link count recorded by `read()` for any matching URL."""
    for u in urls:
        if u and u in _COURSE_LINK_COUNTS:
            return _COURSE_LINK_COUNTS[u]
    return 0


def _word_count(text: str) -> int:
    return len(re.findall(r"\S+", text or ""))


def _reading_minutes(words: int) -> float:
    if words <= 0:
        return 0.0
    return round((words / WORDS_PER_MINUTE) * PRACTICE_FACTOR, 1)


def _strip_fragment(url: str) -> str:
    return url.split("#", 1)[0]


def _resource_id(seed: str, prefix: str = "res") -> str:
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:12]
    return f"{prefix}_{digest}"


def _clean_ws(text: str) -> str:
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


def detect_kind(url: str, content_type: str = "", bytes_: bytes = b"", title: str = "") -> ResourceKind:
    ct = (content_type or "").split(";", 1)[0].strip().lower()
    u = urlparse(url)
    host = (u.hostname or "").lower()
    path = (u.path or "").lower()
    title_l = (title or "").lower()

    if ct == "application/pdf" or path.endswith(".pdf") or bytes_.startswith(b"%PDF-"):
        return "pdf"

    if host in _VIDEO_HOSTS or any(host.endswith("." + vh) for vh in ("youtube.com", "vimeo.com")):
        return "video"

    if any(k in path or k in title_l for k in ("exam-guide", "exam_guide", "study-guide", "certification", "syllabus")):
        return "exam_guide"

    if any(host == ch or host.endswith("." + ch) for ch in _COURSE_HOSTS) or any(
        seg in path for seg in ("/course/", "/courses/", "/lecture/", "/lectures/", "/curriculum/")
    ):
        return "course"

    if any(host == bh or host.endswith("." + bh) for bh in _BOOK_HOSTS) or any(
        seg in path for seg in ("/book/", "/books/", "/chapter/", "/textbook/")
    ):
        return "book"

    if any(host == ph or host.endswith("." + ph) for ph in _PRACTICE_HOSTS) or any(
        seg in path for seg in ("/practice/", "/exercises/", "/problems/")
    ):
        return "practice"

    if host.startswith(_DOCS_HOST_PREFIXES) or "readthedocs" in host or any(
        seg in path for seg in ("/docs/", "/documentation/", "/manual/", "/reference/", "/guide/", "/api/")
    ):
        return "docs"

    return "article"


def parse_iso8601_duration(value: str) -> float | None:
    """Parse ISO 8601 duration (e.g. PT1H23M45S) into seconds."""
    if not value:
        return None
    m = _ISO_DURATION_RE.match(value.strip())
    if not m:
        return None
    days = int(m.group("days") or 0)
    hours = int(m.group("hours") or 0)
    minutes = int(m.group("minutes") or 0)
    seconds = float(m.group("seconds") or 0.0)
    total = days * 86400 + hours * 3600 + minutes * 60 + seconds
    return total if total > 0 else None


def _timestamp_to_seconds(ts: str) -> int:
    parts = [int(p) for p in ts.split(":")]
    if len(parts) == 3:
        return parts[0] * 3600 + parts[1] * 60 + parts[2]
    return parts[0] * 60 + parts[1]


def _video_anchor(base_url: str, seconds: int) -> str:
    clean = _strip_fragment(base_url)
    sep = "&" if "?" in clean else "?"
    return f"{clean}{sep}t={seconds}"


def _parse_video_chapters(description: str, base_url: str, total_seconds: float | None) -> list[Section]:
    if not description:
        return []
    # Unescape literal \n if pulled from embedded JSON
    normalized = description.replace("\\n", "\n")
    raw_entries: list[tuple[int, str]] = []
    seen_ts: set[int] = set()
    for line in normalized.splitlines():
        m = _CHAPTER_LINE_RE.match(line)
        if not m:
            continue
        ts_str, ch_title = m.group(1), m.group(2).strip()
        if not ch_title:
            continue
        sec = _timestamp_to_seconds(ts_str)
        if sec in seen_ts:
            continue
        seen_ts.add(sec)
        raw_entries.append((sec, ch_title))

    if not raw_entries:
        return []

    raw_entries.sort(key=lambda item: item[0])
    sections: list[Section] = []
    for idx, (sec, ch_title) in enumerate(raw_entries):
        if idx + 1 < len(raw_entries):
            dur_s = max(0, raw_entries[idx + 1][0] - sec)
        elif total_seconds is not None and total_seconds > sec:
            dur_s = total_seconds - sec
        else:
            dur_s = 600.0  # fallback 10 min for final chapter if total unknown
        sections.append(
            Section(
                title=ch_title,
                anchor_url=_video_anchor(base_url, sec),
                words=0,
                minutes=round(dur_s / 60.0, 2),
                text=ch_title,
            )
        )
    return sections


def _extract_meta(doc: lxml_html.HtmlElement, attr: str, value: str) -> str:
    nodes = doc.xpath(f"//meta[translate(@{attr}, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz')='{value.lower()}']/@content")
    for n in nodes:
        txt = str(n).strip()
        if txt:
            return txt
    return ""


def _extract_json_ld_objects(doc: lxml_html.HtmlElement) -> list[dict]:
    objs: list[dict] = []
    for script in doc.xpath("//script[@type='application/ld+json']"):
        raw = (script.text_content() or "").strip()
        if not raw:
            continue
        try:
            parsed = json.loads(raw)
        except Exception:
            continue
        if isinstance(parsed, dict):
            objs.append(parsed)
        elif isinstance(parsed, list):
            objs.extend(item for item in parsed if isinstance(item, dict))
    return objs


def _extract_video(html_text: str, final_url: str, fallback_title: str, publisher: str) -> dict:
    doc = lxml_html.fromstring(html_text)
    title = (
        fallback_title
        or _extract_meta(doc, "property", "og:title")
        or _extract_meta(doc, "name", "title")
        or (doc.xpath("string(//title)") or "").strip()
        or final_url
    )
    pub = publisher or _extract_meta(doc, "property", "og:site_name") or (urlparse(final_url).hostname or "")

    duration_s: float | None = None
    iso_meta = _extract_meta(doc, "itemprop", "duration")
    if iso_meta:
        duration_s = parse_iso8601_duration(iso_meta)

    if duration_s is None:
        og_dur = _extract_meta(doc, "property", "og:video:duration") or _extract_meta(doc, "name", "og:video:duration")
        if og_dur:
            try:
                val = float(og_dur)
                if val > 0:
                    duration_s = val
            except ValueError:
                duration_s = parse_iso8601_duration(og_dur)

    json_lds = _extract_json_ld_objects(doc)
    if duration_s is None:
        for obj in json_lds:
            d = obj.get("duration")
            if isinstance(d, str):
                duration_s = parse_iso8601_duration(d)
                if duration_s is not None:
                    break

    desc_candidates: list[str] = []
    for meta_desc in (
        _extract_meta(doc, "name", "description"),
        _extract_meta(doc, "property", "og:description"),
    ):
        if meta_desc:
            desc_candidates.append(meta_desc)
    for obj in json_lds:
        if isinstance(obj.get("description"), str):
            desc_candidates.append(obj["description"])

    # Also inspect visible description / article body text for chapters
    for elem in doc.xpath("//*[@id='description' or contains(@class, 'description') or self::article or self::main]"):
        txt = elem.text_content()
        if txt:
            desc_candidates.append(txt)

    # Embedded YouTube shortDescription
    m_short = re.search(r'"shortDescription"\s*:\s*"((?:[^"\\]|\\.)*)"', html_text)
    if m_short:
        try:
            desc_candidates.append(json.loads(f'"{m_short.group(1)}"'))
        except Exception:
            desc_candidates.append(m_short.group(1))

    sections: list[Section] = []
    for cand in desc_candidates:
        parsed_chapters = _parse_video_chapters(cand, final_url, duration_s)
        if len(parsed_chapters) > len(sections):
            sections = parsed_chapters

    # Extract readable text (e.g. if page includes transcript/article)
    main_text = _extract_html_main_text(html_text, doc)
    words = _word_count(main_text)
    readable = _is_html_readable(html_text, main_text, words, doc)

    duration_minutes = round(duration_s / 60.0, 2) if duration_s is not None else 0.0
    duration_measured = duration_s is not None

    return {
        "title": title,
        "publisher": pub,
        "words": words,
        "readable": readable,
        "duration_minutes": duration_minutes,
        "duration_measured": duration_measured,
        "sections": sections,
    }


def _extract_html_main_text(html_text: str, doc: lxml_html.HtmlElement) -> str:
    extracted = ""
    if trafilatura is not None:
        try:
            extracted = (
                trafilatura.extract(
                    html_text,
                    include_comments=False,
                    include_tables=True,
                    favor_recall=True,
                )
                or ""
            )
        except Exception:
            extracted = ""

    if extracted.strip():
        return _clean_ws(extracted)

    # Fallback: lxml heuristics stripping noise tags
    clone = lxml_html.fromstring(html_text)
    for bad in clone.xpath("//script|//style|//noscript|//nav|//footer|//aside|//svg|//template"):
        parent = bad.getparent()
        if parent is not None:
            parent.remove(bad)
    root = _find_content_root(clone)
    return _clean_ws(root.text_content() or "")


def _find_content_root(doc: lxml_html.HtmlElement) -> lxml_html.HtmlElement:
    for xp in (
        "//main",
        "//article",
        "//*[@role='main']",
        "//*[@id='mw-content-text']",
        "//*[@id='content']",
        "//body",
    ):
        matches = doc.xpath(xp)
        if matches:
            return matches[0]
    return doc


def _heading_anchor_id(el: lxml_html.HtmlElement) -> str:
    hid = (el.get("id") or "").strip()
    if hid:
        return hid
    for child in el.iterdescendants():
        cid = (child.get("id") or child.get("name") or "").strip()
        if cid:
            return cid
    parent = el.getparent()
    if parent is not None and isinstance(parent.tag, str) and parent.tag.lower() in ("section", "div"):
        pid = (parent.get("id") or "").strip()
        if pid:
            return pid
    return ""


def _extract_html_sections(doc: lxml_html.HtmlElement, base_url: str, fallback_title: str) -> list[Section]:
    clean_base = _strip_fragment(base_url)
    root = _find_content_root(doc)

    # Walk descendants in document order, partitioning by h1/h2/h3 headings
    current_title = fallback_title or "Overview"
    current_anchor = clean_base
    current_chunks: list[str] = []
    has_heading = False
    raw_sections: list[tuple[str, str, str]] = []

    def flush() -> None:
        text = _clean_ws("\n\n".join(c for c in current_chunks if c.strip()))
        if text:
            raw_sections.append((current_title, current_anchor, text))

    def walk(node: lxml_html.HtmlElement) -> None:
        nonlocal current_title, current_anchor, current_chunks, has_heading
        if not isinstance(node.tag, str):
            return
        tag = node.tag.lower()
        if tag in _NOISE_TAGS:
            return

        if tag in ("h1", "h2", "h3"):
            heading_txt = _clean_ws(node.text_content() or "")
            if heading_txt:
                if has_heading or _word_count("\n".join(current_chunks)) >= 30:
                    flush()
                current_chunks = []
                current_title = heading_txt
                hid = _heading_anchor_id(node)
                current_anchor = f"{clean_base}#{hid}" if hid else clean_base
                has_heading = True
            return

        if tag in ("p", "li", "pre", "blockquote", "dt", "dd", "table"):
            txt = _clean_ws(node.text_content() or "")
            if txt:
                current_chunks.append(txt)
            return

        # Container element: recurse into children (and capture direct text if any)
        if node.text and node.text.strip():
            current_chunks.append(node.text.strip())
        for child in node:
            walk(child)
            if child.tail and child.tail.strip():
                current_chunks.append(child.tail.strip())

    walk(root)
    flush()

    sections: list[Section] = []
    for sec_title, anchor, text in raw_sections:
        w = _word_count(text)
        if w == 0:
            continue
        sections.append(
            Section(
                title=sec_title,
                anchor_url=anchor,
                words=w,
                minutes=_reading_minutes(w),
                text=text,
            )
        )
    return sections


def _has_blockers(html_text: str, main_text: str, words: int, doc: lxml_html.HtmlElement) -> bool:
    """Return True when the HTML shows paywall, login-wall, or JS-shell markers."""
    lowered_html = html_text.lower()
    lowered_text = main_text.lower()

    for marker in _PAYWALL_LOGIN_MARKERS:
        if marker in lowered_text:
            return True
        if words < 800 and marker in lowered_html:
            return True

    noscript_text = " ".join(el.text_content() or "" for el in doc.xpath("//noscript")).lower()
    for marker in _JS_SHELL_MARKERS:
        if marker in lowered_text:
            return True
        if words < 600 and (marker in noscript_text or marker in lowered_html):
            return True

    ratio = len(main_text) / max(len(html_text), 1)
    if ratio < 0.01 and words < 500:
        return True

    return False


def _is_html_readable(html_text: str, main_text: str, words: int, doc: lxml_html.HtmlElement) -> bool:
    if words < MIN_READABLE_WORDS:
        return False
    return not _has_blockers(html_text, main_text, words, doc)


def _is_utility_path(path: str) -> bool:
    segs = [s.lower() for s in path.split("/") if s]
    if not segs:
        return True
    first = segs[0]
    last = segs[-1].rsplit(".", 1)[0]
    if first in _UTILITY_PATH_SEGS or last in _UTILITY_PATH_SEGS:
        return True
    return False


def _extract_course_links(doc: lxml_html.HtmlElement, base_url: str, *, relaxed: bool = False) -> list[tuple[str, str]]:
    """Extract ordered same-host TOC/lesson links from main content or nav."""
    parsed_base = urlparse(base_url)
    base_host = (parsed_base.hostname or "").lower()
    if not base_host:
        return []
    landing_path = parsed_base.path or "/"
    if re.search(r"/(news|news-events|blog|press|events?)/", landing_path.lower()):
        return []  # a news/blog article is not a course; its side links are unrelated pages
    landing_norm = _strip_fragment(base_url).rstrip("/")

    has_structural_containers = not relaxed and bool(
        doc.xpath("//main | //article | //*[@role='main'] | //*[@id='content'] | //*[@id='mw-content-text'] | //nav")
    )

    body_nodes = doc.xpath("//body//a[@href]")
    anchors = body_nodes if body_nodes else doc.xpath("//a[@href]")
    anchors = anchors[:2000]  # bound work on hostile or enormous pages

    # (clean_url, title, path, in_main, in_nav, in_list)
    collected: list[tuple[str, str, str, bool, bool, bool]] = []
    seen_urls: set[str] = set()

    for a in anchors:
        if a.xpath("ancestor::footer"):
            continue
        in_main = bool(
            a.xpath(
                "ancestor::main | ancestor::article | ancestor::*[@role='main'] "
                "| ancestor::*[@id='content'] | ancestor::*[@id='mw-content-text']"
            )
        )
        in_nav = bool(a.xpath("ancestor::nav"))
        if has_structural_containers and not (in_main or in_nav):
            continue
        if not has_structural_containers and a.xpath("ancestor::header"):
            continue

        href = (a.get("href") or "").strip()
        if not href or href.startswith(("#", "mailto:", "javascript:", "tel:")):
            continue

        clean_url = _strip_fragment(urljoin(base_url, href))
        if clean_url in seen_urls or clean_url.rstrip("/") == landing_norm:
            continue

        pu = urlparse(clean_url)
        if pu.scheme not in ("http", "https"):
            continue
        if (pu.hostname or "").lower() != base_host:
            continue
        path = pu.path or "/"
        if path == "/" or path.lower().endswith(_ASSET_EXTENSIONS):
            continue

        link_title = _clean_ws(a.text_content() or "")
        if not link_title:
            link_title = _clean_ws(a.get("aria-label") or a.get("title") or "")
        if len(link_title) < 2 or link_title.lower() in _GENERIC_LINK_TEXTS:
            continue

        in_list = bool(a.xpath("ancestor::ul | ancestor::ol"))
        seen_urls.add(clean_url)
        collected.append((clean_url, link_title, path, in_main, in_nav, in_list))

    if not collected:
        return [] if relaxed else _extract_course_links(doc, base_url, relaxed=True)

    # 1. Links sharing the landing page's non-root path prefix
    if landing_path != "/":
        prefixes: list[str] = []
        self_dir = landing_path if landing_path.endswith("/") else (landing_path.rstrip("/") + "/")
        if self_dir != "/":
            prefixes.append(self_dir)
        parent = posixpath.dirname(landing_path.rstrip("/"))
        parent_dir = (parent.rstrip("/") + "/") if parent and parent != "/" else ""
        if parent_dir and parent_dir not in prefixes:
            prefixes.append(parent_dir)

        for prefix in prefixes:
            matched = [
                (u, t)
                for (u, t, p, _im, _in, _il) in collected
                if p.startswith(prefix) and not _is_utility_path(p)
            ]
            if len(matched) >= 3:
                return matched

    # 2. Common lesson path prefix (e.g. /lesson/..., /docs/..., /chapter/...)
    prefix_groups: dict[str, list[tuple[str, str, bool]]] = {}
    for u, t, p, im, _in, _il in collected:
        if _is_utility_path(p):
            continue
        segs = [s for s in p.split("/") if s]
        if len(segs) >= 2:
            p1 = f"/{segs[0]}/"
            prefix_groups.setdefault(p1, []).append((u, t, im))
        if len(segs) >= 3:
            p2 = f"/{segs[0]}/{segs[1]}/"
            prefix_groups.setdefault(p2, []).append((u, t, im))

    best_group: list[tuple[str, str]] | None = None
    best_score: tuple[int, int, int, int] | None = None
    for pfx, items in prefix_groups.items():
        if len(items) < 3:
            continue
        main_hits = sum(1 for _u, _t, im in items if im)
        segs = [s.lower() for s in pfx.split("/") if s]
        lesson_hint = 1 if any(s in _LESSON_PREFIX_SEGS for s in segs) else 0
        score = (1 if main_hits > 0 else 0, lesson_hint, len(items), len(segs))
        if best_score is None or score > best_score:
            best_score = score
            best_group = [(u, t) for u, t, _im in items]

    if best_group is not None:
        return best_group

    # 3. Ordered chapter list fallback (ul/ol inside main content or nav)
    list_links = [
        (u, t)
        for (u, t, p, im, in_nav, in_list) in collected
        if (im or in_nav) and in_list and not _is_utility_path(p)
    ]
    if len(list_links) >= 3:
        # A site's top menu (Download / Community / Developers...) is not a course: real lessons
        # live together under one section of the site.
        first_segs = [
            (urlparse(u).path.strip("/").split("/") or [""])[0].lower() for u, _t in list_links
        ]
        top = max(Counter(first_segs).values(), default=0)
        if top >= max(3, int(0.6 * len(list_links))):
            return list_links

    return [] if relaxed else _extract_course_links(doc, base_url, relaxed=True)


def _extract_html(html_text: str, final_url: str, fallback_title: str, publisher: str) -> dict:
    doc = lxml_html.fromstring(html_text)
    page_title = (
        fallback_title
        or _extract_meta(doc, "property", "og:title")
        or (doc.xpath("string(//title)") or "").strip()
        or (doc.xpath("string(//h1)") or "").strip()
        or final_url
    )
    pub = publisher or _extract_meta(doc, "property", "og:site_name") or (urlparse(final_url).hostname or "")

    main_text = _extract_html_main_text(html_text, doc)
    sections = _extract_html_sections(doc, final_url, page_title)

    main_words = _word_count(main_text)
    sec_words = sum(s.words for s in sections)
    words = main_words if main_words > 0 else sec_words

    if not sections and main_text.strip():
        sections = [
            Section(
                title=page_title,
                anchor_url=_strip_fragment(final_url),
                words=words,
                minutes=_reading_minutes(words),
                text=main_text,
            )
        ]

    readable = _is_html_readable(html_text, main_text, words, doc)
    duration_minutes = _reading_minutes(words) if readable else 0.0

    return {
        "title": page_title,
        "publisher": pub,
        "words": words,
        "readable": readable,
        "duration_minutes": duration_minutes,
        "duration_measured": readable,
        "sections": sections if readable else [],
    }


def _flatten_pdf_outline(reader: PdfReader, items: object) -> list[tuple[int, str]]:
    entries: list[tuple[int, str]] = []
    if not isinstance(items, list):
        return entries
    for item in items:
        if isinstance(item, list):
            entries.extend(_flatten_pdf_outline(reader, item))
            continue
        title = getattr(item, "title", None)
        if not title:
            continue
        try:
            page_idx = reader.get_destination_page_number(item)
        except Exception:
            continue
        if isinstance(page_idx, int) and page_idx >= 0:
            entries.append((page_idx, str(title).strip()))
    return entries


def _extract_pdf(pdf_bytes: bytes, final_url: str, fallback_title: str, publisher: str) -> dict:
    reader = PdfReader(io.BytesIO(pdf_bytes))
    clean_base = _strip_fragment(final_url)

    meta_title = ""
    if reader.metadata and getattr(reader.metadata, "title", None):
        meta_title = str(reader.metadata.title).strip()
    stem_title = PurePosixPath(urlparse(final_url).path).stem.replace("-", " ").replace("_", " ").strip()
    title = fallback_title or meta_title or stem_title or final_url
    pub = publisher or (urlparse(final_url).hostname or "")

    page_texts = [_clean_ws(page.extract_text() or "") for page in reader.pages]
    num_pages = len(page_texts)

    outline_entries: list[tuple[int, str]] = []
    try:
        raw_outline = reader.outline
        if raw_outline:
            outline_entries = _flatten_pdf_outline(reader, raw_outline)
    except Exception:
        outline_entries = []

    sections: list[Section] = []
    if outline_entries:
        # Sort by page index and deduplicate identical (page, title)
        outline_entries.sort(key=lambda pair: pair[0])
        deduped: list[tuple[int, str]] = []
        for pg, ttl in outline_entries:
            if not deduped or deduped[-1] != (pg, ttl):
                deduped.append((pg, ttl))
        for i, (start_pg, sec_title) in enumerate(deduped):
            if start_pg >= num_pages:
                continue
            end_pg = deduped[i + 1][0] if i + 1 < len(deduped) else num_pages
            if end_pg <= start_pg:
                end_pg = min(start_pg + 1, num_pages)
            sec_text = _clean_ws("\n\n".join(page_texts[start_pg:end_pg]))
            w = _word_count(sec_text)
            sections.append(
                Section(
                    title=sec_title,
                    anchor_url=f"{clean_base}#page={start_pg + 1}",
                    words=w,
                    minutes=_reading_minutes(w),
                    text=sec_text,
                )
            )
    else:
        step = 5
        for start_pg in range(0, num_pages, step):
            end_pg = min(start_pg + step, num_pages)
            sec_text = _clean_ws("\n\n".join(page_texts[start_pg:end_pg]))
            w = _word_count(sec_text)
            label = f"Page {start_pg + 1}" if end_pg == start_pg + 1 else f"Pages {start_pg + 1}-{end_pg}"
            sections.append(
                Section(
                    title=label,
                    anchor_url=f"{clean_base}#page={start_pg + 1}",
                    words=w,
                    minutes=_reading_minutes(w),
                    text=sec_text,
                )
            )

    total_words = sum(_word_count(t) for t in page_texts)
    readable = total_words >= MIN_READABLE_WORDS
    return {
        "title": title,
        "publisher": pub,
        "words": total_words,
        "readable": readable,
        "duration_minutes": _reading_minutes(total_words) if readable else 0.0,
        "duration_measured": readable,
        "sections": [s for s in sections if s.words > 0] if readable else [],
    }


_SOFT_404_PHRASES: tuple[str, ...] = (
    "404",
    "page not found",
    "not found",
    "no longer available",
    "doesn't exist",
    "does not exist",
    "has been removed",
    "page you requested",
    "oops",
    "something went wrong",
    "access denied",
    "this content is unavailable",
    "article not found",
)
_SOFT_404_RE = re.compile(
    r"\b(?:" + "|".join(re.escape(p) for p in _SOFT_404_PHRASES) + r")\b",
    re.IGNORECASE,
)


def looks_like_soft_404(title: str, text: str, words: int) -> bool:
    """True when a page returned 200 but reads like a not-found/removed page.

    Only short pages are checked (long articles are never flagged), and only the title and
    the first 400 characters of the text are searched, so a passing mention deep in a page does not count.
    """
    if words >= 450:
        return False
    head = f"{title or ''} {(text or '')[:400]}"
    return _SOFT_404_RE.search(head) is not None


def read(
    url: str,
    *,
    title: str = "",
    publisher: str = "",
    origin: ResourceOrigin = "search",
    store: Store | None = None,
    transport: httpx.BaseTransport | None = None,
) -> Resource:
    """Fetch a URL politely and extract its readable text, sections, and duration."""
    guessed_kind = detect_kind(url, title=title)
    accept = (
        "application/pdf"
        if guessed_kind == "pdf"
        else "text/html,application/xhtml+xml,application/pdf;q=0.9,*/*;q=0.8"
    )
    try:
        res = polite.fetch(url, accept=accept, store=store, transport=transport)
    except (polite.FetchError, httpx.HTTPError):
        return Resource(
            id=_resource_id(url),
            title=title or url,
            publisher=publisher or (urlparse(url).hostname or ""),
            url=url,
            kind=guessed_kind,
            origin=origin,
            live=False,
            readable=False,
            checked_at=now(),
        )

    final_url = res.final_url or url
    live = 200 <= res.status < 400
    kind = detect_kind(final_url, res.content_type, res.bytes_, title=title)

    if not live:
        return Resource(
            id=_resource_id(final_url),
            title=title or final_url,
            publisher=publisher or (urlparse(final_url).hostname or ""),
            url=final_url,
            kind=kind,
            origin=origin,
            live=False,
            readable=False,
            checked_at=now(),
        )

    try:
        if kind == "pdf":
            info = _extract_pdf(res.bytes_, final_url, title, publisher)
        elif kind == "video":
            info = _extract_video(res.text, final_url, title, publisher)
        else:
            info = _extract_html(res.text, final_url, title, publisher)
    except Exception:
        return Resource(
            id=_resource_id(final_url),
            title=title or final_url,
            publisher=publisher or (urlparse(final_url).hostname or ""),
            url=final_url,
            kind=kind,
            origin=origin,
            live=True,
            readable=False,
            checked_at=now(),
        )

    # Re-run kind detection with extracted title (unless already pdf/video)
    if kind not in ("pdf", "video"):
        kind = detect_kind(final_url, res.content_type, res.bytes_, title=info["title"])
        try:
            doc = lxml_html.fromstring(res.text)
            _record_course_links(url, final_url, len(_extract_course_links(doc, final_url)))
        except Exception:
            _record_course_links(url, final_url, 0)

    if kind not in ("pdf", "video"):
        try:
            body_text = _extract_html_main_text(res.text, lxml_html.fromstring(res.text))
        except Exception:
            body_text = ""
        if looks_like_soft_404(info["title"], body_text, info["words"]):
            return Resource(
                id=_resource_id(final_url),
                title=info["title"],
                publisher=info["publisher"],
                url=final_url,
                kind=kind,
                origin=origin,
                live=False,
                readable=False,
                checked_at=now(),
            )

    if not info["readable"] and kind not in ("pdf", "video"):
        # Our own reader got nothing usable (often a script-built page): try the optional agent-reach reader.
        from . import reach

        got = reach.read_any(final_url)
        if got is not None:
            r_title, r_text = got
            alt = read_text(info["title"] or r_title or final_url, r_text)
            if alt.readable:
                sections = [sec.model_copy(update={"anchor_url": final_url}) for sec in alt.sections]
                return Resource(
                    id=_resource_id(final_url),
                    title=info["title"] or r_title or final_url,
                    publisher=info["publisher"],
                    url=final_url,
                    kind=kind,
                    origin=origin,
                    live=True,
                    readable=True,
                    words=alt.words,
                    duration_minutes=alt.duration_minutes,
                    duration_measured=alt.duration_measured,
                    sections=sections,
                    checked_at=now(),
                )

    return Resource(
        id=_resource_id(final_url),
        title=info["title"],
        publisher=info["publisher"],
        url=final_url,
        kind=kind,
        origin=origin,
        live=True,
        readable=info["readable"],
        words=info["words"],
        duration_minutes=info["duration_minutes"],
        duration_measured=info["duration_measured"],
        sections=info["sections"],
        checked_at=now(),
    )


def read_course(
    url: str,
    *,
    max_pages: int = 40,
    title: str = "",
    publisher: str = "",
    origin: ResourceOrigin = "search",
    store: Store | None = None,
    transport: httpx.BaseTransport | None = None,
) -> Resource:
    """Read a course/docs landing page, follow its ordered TOC lesson links politely, and return one Section per lesson."""
    guessed_kind = detect_kind(url, title=title)
    accept = (
        "application/pdf"
        if guessed_kind == "pdf"
        else "text/html,application/xhtml+xml,application/pdf;q=0.9,*/*;q=0.8"
    )
    try:
        res = polite.fetch(url, accept=accept, store=store, transport=transport)
    except (polite.FetchError, httpx.HTTPError):
        return Resource(
            id=_resource_id(url),
            title=title or url,
            publisher=publisher or (urlparse(url).hostname or ""),
            url=url,
            kind=guessed_kind,
            origin=origin,
            live=False,
            readable=False,
            checked_at=now(),
        )

    final_url = res.final_url or url
    live = 200 <= res.status < 400
    kind = detect_kind(final_url, res.content_type, res.bytes_, title=title)

    if not live:
        return Resource(
            id=_resource_id(final_url),
            title=title or final_url,
            publisher=publisher or (urlparse(final_url).hostname or ""),
            url=final_url,
            kind=kind,
            origin=origin,
            live=False,
            readable=False,
            checked_at=now(),
        )

    if kind in ("pdf", "video"):
        return read(final_url, title=title, publisher=publisher, origin=origin, store=store, transport=transport)

    try:
        doc = lxml_html.fromstring(res.text)
        landing_info = _extract_html(res.text, final_url, title, publisher)
        toc_links = _extract_course_links(doc, final_url)
    except Exception:
        return Resource(
            id=_resource_id(final_url),
            title=title or final_url,
            publisher=publisher or (urlparse(final_url).hostname or ""),
            url=final_url,
            kind=kind,
            origin=origin,
            live=True,
            readable=False,
            checked_at=now(),
        )

    kind = detect_kind(final_url, res.content_type, res.bytes_, title=landing_info["title"])
    _record_course_links(url, final_url, len(toc_links))

    if not toc_links or max_pages <= 0:
        return Resource(
            id=_resource_id(final_url),
            title=landing_info["title"],
            publisher=landing_info["publisher"],
            url=final_url,
            kind=kind,
            origin=origin,
            live=True,
            readable=landing_info["readable"],
            words=landing_info["words"],
            duration_minutes=landing_info["duration_minutes"],
            duration_measured=landing_info["duration_measured"],
            sections=landing_info["sections"],
            checked_at=now(),
        )

    sections: list[Section] = []
    for lesson_url, link_title in toc_links[:max_pages]:
        try:
            lres = polite.fetch(
                lesson_url,
                accept="text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
                store=store,
                transport=transport,
            )
        except polite.Blocked:
            break
        except (polite.CrawlDisallowed, polite.FetchError, httpx.HTTPError):
            continue

        if not (200 <= lres.status < 400):
            continue

        lfinal_url = _strip_fragment(lres.final_url or lesson_url)
        try:
            ldoc = lxml_html.fromstring(lres.text)
            lesson_text = _extract_html_main_text(lres.text, ldoc)
        except Exception:
            continue

        lw = _word_count(lesson_text)
        if lw == 0 or _has_blockers(lres.text, lesson_text, lw, ldoc):
            continue

        sec_title = (
            link_title
            or _clean_ws(ldoc.xpath("string(//h1)") or "")
            or _clean_ws(ldoc.xpath("string(//title)") or "")
            or lfinal_url
        )
        sections.append(
            Section(
                title=sec_title,
                anchor_url=lfinal_url,
                words=lw,
                minutes=_reading_minutes(lw),
                text=lesson_text,
            )
        )

    if not sections:
        return Resource(
            id=_resource_id(final_url),
            title=landing_info["title"],
            publisher=landing_info["publisher"],
            url=final_url,
            kind=kind,
            origin=origin,
            live=True,
            readable=landing_info["readable"],
            words=landing_info["words"],
            duration_minutes=landing_info["duration_minutes"],
            duration_measured=landing_info["duration_measured"],
            sections=landing_info["sections"],
            checked_at=now(),
        )

    total_words = sum(s.words for s in sections)
    readable = total_words >= MIN_READABLE_WORDS
    return Resource(
        id=_resource_id(final_url),
        title=landing_info["title"],
        publisher=landing_info["publisher"],
        url=final_url,
        kind=kind,
        origin=origin,
        live=True,
        readable=readable,
        words=total_words,
        duration_minutes=_reading_minutes(total_words) if readable else 0.0,
        duration_measured=readable,
        sections=sections,
        checked_at=now(),
    )


def read_text(title: str, text: str) -> Resource:
    """Wrap user-pasted text (syllabus, notes, article) as a readable Resource."""
    clean_title = title.strip() or "Pasted text"
    cleaned = _clean_ws(text or "")
    words = _word_count(cleaned)

    # Split on markdown headings (# / ## / ###) if present
    sections: list[Section] = []
    heading_re = re.compile(r"^#{1,3}\s+(.+)$")
    cur_title = clean_title
    cur_lines: list[str] = []
    saw_heading = False

    for line in cleaned.splitlines():
        m = heading_re.match(line.strip())
        if m:
            body = _clean_ws("\n".join(cur_lines))
            if body:
                w = _word_count(body)
                sections.append(
                    Section(title=cur_title, anchor_url="", words=w, minutes=_reading_minutes(w), text=body)
                )
            cur_title = m.group(1).strip()
            cur_lines = []
            saw_heading = True
        else:
            cur_lines.append(line)

    tail = _clean_ws("\n".join(cur_lines))
    if tail:
        w = _word_count(tail)
        sections.append(Section(title=cur_title, anchor_url="", words=w, minutes=_reading_minutes(w), text=tail))

    if not saw_heading and cleaned and not sections:
        sections = [
            Section(title=clean_title, anchor_url="", words=words, minutes=_reading_minutes(words), text=cleaned)
        ]

    total_words = sum(s.words for s in sections) if sections else words
    readable = total_words > 0
    return Resource(
        id=_resource_id(f"{clean_title}\0{cleaned}", prefix="res_text"),
        title=clean_title,
        publisher="user",
        url="",
        kind="user_text",
        origin="user",
        live=True,
        readable=readable,
        words=total_words,
        duration_minutes=_reading_minutes(total_words),
        duration_measured=readable,
        sections=sections,
        checked_at=now(),
    )
