"""Saved job posting liveness collector (detects 404/410 or closed-posting phrases)."""

from __future__ import annotations

from urllib.parse import urlparse

from ...db import Store, now
from ...fetch import polite
from ...models import WatchItem, WatchSource
from ._common import sha256_id, strip_html

_CLOSED_PHRASES: tuple[str, ...] = (
    "no longer accepting applications",
    "no longer accepting",
    "this job is no longer available",
    "job is no longer available",
    "this position has been filled",
    "position has been filled",
    "role has been filled",
    "this job has expired",
    "job has expired",
    "posting has expired",
    "listing has expired",
    "this posting is closed",
    "posting is closed",
    "applications are closed",
    "application closed",
    "job has been closed",
    "this role is closed",
    "this position is closed",
    "we are no longer hiring for this role",
    "job not found",
)

_JS_SHELL_MARKERS: tuple[str, ...] = (
    "enable javascript",
    "javascript is required",
    "you need to enable javascript",
    "please enable javascript",
    "javascript must be enabled",
    "requires javascript",
)


def _is_js_shell(html_text: str, plain_text: str) -> bool:
    words = len(plain_text.split())
    if words >= 120:
        return False
    lowered_html = (html_text or "").lower()
    lowered_plain = (plain_text or "").lower()
    return any(m in lowered_html or m in lowered_plain for m in _JS_SHELL_MARKERS)


def collect(source: WatchSource, store: Store, *, limit: int = 20) -> list[WatchItem]:
    """Re-check a saved posting URL for 404/410 status or closed-posting phrases."""
    if limit <= 0 or not source.target:
        return []

    try:
        res = polite.fetch(source.target, accept="text/html,application/xhtml+xml,*/*;q=0.8", store=store)
    except Exception as exc:
        source.state["status"] = "check_manually"
        source.state["last_error"] = str(exc)
        return []

    fetched = now()
    label = source.label or source.target
    host = urlparse(res.final_url or source.target).hostname or ""

    if res.status in (404, 410):
        source.state["status"] = f"closed_{res.status}"
        source.state.pop("last_error", None)
        return [
            WatchItem(
                id=sha256_id(f"{source.id}:closed:{res.status}"),
                source_id=source.id,
                platform="official",
                author=host,
                url=source.target,
                canonical_url=source.target,
                title=f"Saved posting closed (HTTP {res.status}): {label}",
                text=f"Saved posting returned HTTP {res.status} and appears to be closed or removed.",
                score=0,
                published_at=fetched,
                fetched_at=fetched,
            )
        ]

    if 200 <= res.status < 400:
        plain = strip_html(res.text)
        lowered = plain.lower()
        for phrase in _CLOSED_PHRASES:
            if phrase in lowered:
                source.state["status"] = "closed_phrase"
                source.state.pop("last_error", None)
                url = res.final_url or source.target
                return [
                    WatchItem(
                        id=sha256_id(f"{source.id}:closed_phrase:{phrase}"),
                        source_id=source.id,
                        platform="official",
                        author=host,
                        url=url,
                        canonical_url=url,
                        title=f"Saved posting closed: {label}",
                        text=f"Saved posting page indicates it is no longer open (matched: '{phrase}').",
                        score=0,
                        published_at=fetched,
                        fetched_at=fetched,
                    )
                ]

        if _is_js_shell(res.text, plain):
            source.state["status"] = "check_manually"
            source.state["note"] = "Page requires JavaScript; check manually."
            return []

        source.state["status"] = "open"
        source.state.pop("last_error", None)
        return []

    source.state["status"] = f"http_{res.status}"
    return []
