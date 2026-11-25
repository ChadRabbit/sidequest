"""Generic RSS/Atom feed collector for community feeds."""

from __future__ import annotations

from ...db import Store
from ...models import WatchItem, WatchSource
from ._common import collect_feed


def collect(source: WatchSource, store: Store, *, limit: int = 20) -> list[WatchItem]:
    """Collect items from a user-added or community RSS/Atom feed."""
    if limit <= 0 or not source.target:
        return []
    return collect_feed(source, store, platform="rss", limit=limit)
