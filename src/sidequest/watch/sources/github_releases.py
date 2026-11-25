"""GitHub releases Atom feed collector (`https://github.com/<owner>/<repo>/releases.atom`)."""

from __future__ import annotations

import re
from urllib.parse import urlparse

from ...db import Store
from ...models import WatchItem, WatchSource
from ._common import collect_feed

_REPO_RE = re.compile(r"^([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?$")


def _resolve_feed_url(target: str) -> tuple[str, str]:
    raw = (target or "").strip()
    if not raw:
        return "", ""
    if raw.startswith(("http://", "https://")):
        u = urlparse(raw)
        path = (u.path or "").strip("/")
        if path.endswith("/releases.atom"):
            parts = path.split("/")
            owner = parts[0] if len(parts) >= 3 else ""
            return raw, owner
        parts = [p for p in path.split("/") if p]
        if len(parts) >= 2 and (u.hostname or "").lower() in ("github.com", "www.github.com"):
            owner, repo = parts[0], parts[1].removesuffix(".git")
            return f"https://github.com/{owner}/{repo}/releases.atom", owner
        return "", ""
    m = _REPO_RE.match(raw.strip("/"))
    if not m:
        return "", ""
    owner, repo = m.group(1), m.group(2)
    return f"https://github.com/{owner}/{repo}/releases.atom", owner


def collect(source: WatchSource, store: Store, *, limit: int = 20) -> list[WatchItem]:
    """Collect recent GitHub releases from a repository's Atom feed."""
    if limit <= 0:
        return []
    feed_url, owner = _resolve_feed_url(source.target)
    if not feed_url:
        source.state["status"] = "invalid_target"
        return []
    return collect_feed(
        source,
        store,
        platform="github",
        limit=limit,
        feed_url=feed_url,
        default_author=owner,
    )
