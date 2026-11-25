"""Registry of watch source collectors, one module per SourceKind."""

from __future__ import annotations

from collections.abc import Callable

from ...db import Store
from ...models import SourceKind, WatchItem, WatchSource
from . import (
    github_releases,
    hn,
    page_diff,
    reddit,
    registry,
    rss,
    saved_posting,
    telegram_login,
    telegram_public,
    vendor_rss,
    youtube,
)

CollectorFn = Callable[..., list[WatchItem]]

COLLECTORS: dict[SourceKind, CollectorFn] = {
    "page_diff": page_diff.collect,
    "github_releases": github_releases.collect,
    "registry": registry.collect,
    "vendor_rss": vendor_rss.collect,
    "saved_posting": saved_posting.collect,
    "hn": hn.collect,
    "reddit": reddit.collect,
    "telegram_public": telegram_public.collect,
    "telegram_login": telegram_login.collect,
    "rss": rss.collect,
    "youtube": youtube.collect,
}


def get_collector(kind: SourceKind) -> CollectorFn:
    """Return the collector function for a given SourceKind."""
    if kind not in COLLECTORS:
        raise ValueError(f"Unsupported watch source kind: {kind!r}")
    return COLLECTORS[kind]


__all__ = [
    "COLLECTORS",
    "CollectorFn",
    "get_collector",
    "github_releases",
    "hn",
    "page_diff",
    "reddit",
    "registry",
    "rss",
    "saved_posting",
    "telegram_login",
    "telegram_public",
    "vendor_rss",
    "youtube",
]
