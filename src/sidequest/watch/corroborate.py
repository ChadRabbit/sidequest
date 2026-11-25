"""Corroborate classified watch items into Signals with independent-source counting."""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime
from typing import Any

from .. import service
from ..db import Store, now
from ..models import Resource, Signal, WatchItem, WatchSource
from .classify import ClassifiedItem
from .relevance import build_plan_context, is_official_item

_SIMHASH_MIN_TOKENS = 5
_SIMHASH_COLLISION_DISTANCE = 3
_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _signal_id(target_id: str, event: str) -> str:
    digest = hashlib.sha256(f"{target_id}:{event}".encode("utf-8")).hexdigest()[:16]
    return f"sig_{digest}"


def _utc(dt: datetime | None, fallback: datetime) -> datetime:
    val = dt or fallback
    return val.replace(tzinfo=UTC) if val.tzinfo is None else val.astimezone(UTC)


def _token_count(text: str) -> int:
    return len(_TOKEN_RE.findall((text or "").lower()))


def _is_reddit_summary_safe(item_meta: dict[str, Any]) -> bool:
    return str(item_meta.get("platform") or "").lower() != "reddit"


def _independent_subset(
    records: list[tuple[WatchItem, str, bool]],
    collect_mod: Any,
) -> list[tuple[WatchItem, str, bool]]:
    """Select independent sources: distinct (platform, author/channel), distinct canonical_url, simhash distance > 3."""
    # Order deterministically: official first, earliest timestamp, then item id
    fallback_dt = now()
    ordered = sorted(
        records,
        key=lambda rec: (
            0 if rec[2] else 1,
            _utc(rec[0].published_at or rec[0].fetched_at, fallback_dt),
            rec[0].id,
        ),
    )

    accepted: list[tuple[WatchItem, str, bool, str, str, bool]] = []
    seen_authors: set[tuple[str, str]] = set()
    seen_urls: set[str] = set()

    for item, stance, is_off in ordered:
        plat = (item.platform or "").strip().lower()
        author = (item.author or item.source_id or item.id).strip().lower()
        author_key = (plat, author)
        if author_key in seen_authors:
            continue

        raw_url = item.canonical_url or item.url
        canon = str(collect_mod.canonicalise_url(raw_url)) if raw_url else ""
        if canon and canon in seen_urls:
            continue

        raw_sh = (item.simhash or "").strip().lower()
        has_explicit_sh = bool(raw_sh and raw_sh != "0" * 16)
        content = f"{item.title}\n{item.text}".strip()
        if has_explicit_sh:
            sh = raw_sh
            sh_meaningful = True
        else:
            sh = str(collect_mod.simhash64(content)) if content else ""
            sh_meaningful = _token_count(content) >= _SIMHASH_MIN_TOKENS

        too_similar = False
        if sh_meaningful and sh:
            for _, _, _, _, prev_sh, prev_meaningful in accepted:
                if prev_meaningful and prev_sh:
                    dist = int(collect_mod.simhash_distance(sh, prev_sh))
                    if dist <= _SIMHASH_COLLISION_DISTANCE:
                        too_similar = True
                        break
        if too_similar:
            continue

        seen_authors.add(author_key)
        if canon:
            seen_urls.add(canon)
        accepted.append((item, stance, is_off, canon, sh, sh_meaningful))

    return [(it, st, is_off) for it, st, is_off, _, _, _ in accepted]


def _match_alternative_resource(
    store: Store,
    target_id: str,
    candidate_urls: list[str],
    collect_mod: Any,
) -> str:
    if not candidate_urls:
        return ""
    norm_candidates = {str(collect_mod.canonicalise_url(u)) for u in candidate_urls if u}
    if not norm_candidates:
        return ""
    for res in service.store_all(store, "resource", Resource):
        if res.id == target_id or not res.url:
            continue
        if str(collect_mod.canonicalise_url(res.url)) in norm_candidates:
            return res.id
    return ""


def corroborate(store: Store, classified: list[ClassifiedItem]) -> list[Signal]:
    """Group classified items by (target_id, event), count independent sources, and build/update Signals."""
    if not classified:
        return []

    collect_mod = service._import("sidequest.watch.collect")
    ctx = build_plan_context(store)

    stored_items_by_id = {it.id: it for it in service.store_all(store, "watch_item", WatchItem)}
    existing_signals = {s.id: s for s in service.store_all(store, "signal", Signal)}
    item_meta: dict[str, dict[str, Any]] = dict(service.store_kv_get(store, "watch_item_meta") or {})

    grouped: dict[tuple[str, str], list[ClassifiedItem]] = {}
    for c in classified:
        grouped.setdefault((c.target_id, c.event), []).append(c)

    updated_signals: list[Signal] = []

    for (target_id, event), new_entries in grouped.items():
        sid = _signal_id(target_id, event)
        prev_sig = existing_signals.get(sid)

        # Merge previous items on this Signal with newly classified items
        records_by_id: dict[str, tuple[WatchItem, str, bool, str, str]] = {}

        if prev_sig is not None:
            for old_id in prev_sig.item_ids:
                old_item = stored_items_by_id.get(old_id)
                if old_item is None:
                    continue
                meta = item_meta.get(old_id, {})
                stance = str(meta.get("stance") or "agree")
                is_off = is_official_item(old_item, ctx.sources_by_id)
                summary = str(meta.get("summary") or "") if _is_reddit_summary_safe({"platform": old_item.platform}) else ""
                alt_url = str(meta.get("alternative_url") or "")
                records_by_id[old_id] = (old_item, stance, is_off, summary, alt_url)

        for entry in new_entries:
            item = stored_items_by_id.get(entry.item_id)
            if item is None:
                item = WatchItem(
                    id=entry.item_id,
                    source_id=entry.source_id,
                    platform=entry.platform,
                    author=entry.author,
                    url=entry.url,
                    canonical_url=entry.canonical_url or entry.url,
                    title="",
                    text="",
                    simhash=entry.simhash,
                    published_at=entry.published_at,
                    fetched_at=entry.fetched_at,
                )
            is_off = entry.tier == "official" or is_official_item(item, ctx.sources_by_id)
            item_meta[entry.item_id] = {
                "stance": entry.stance,
                "summary": entry.summary,
                "alternative_url": entry.alternative_url,
                "platform": entry.platform,
            }
            records_by_id[entry.item_id] = (item, entry.stance, is_off, entry.summary, entry.alternative_url)

        all_records = list(records_by_id.values())
        if not all_records:
            continue

        independent = _independent_subset(
            [(it, st, is_off) for it, st, is_off, _, _ in all_records],
            collect_mod,
        )

        any_official = any(is_off for _, _, is_off in independent)
        tier = "official" if any_official else "community"
        platforms = sorted({it.platform for it, _, _ in independent if it.platform})

        fallback_now = now()
        seen_times = [_utc(it.published_at or it.fetched_at, fallback_now) for it, _, _, _, _ in all_records]
        first_seen = min(seen_times)
        last_seen = max(seen_times)

        agree_count = sum(1 for _, st, _ in independent if st == "agree")
        disagree_count = sum(1 for _, st, _ in independent if st == "disagree")

        # Choose summary: prefer official item summary, then any non-empty summary
        summary = ""
        for _, _, is_off, summ, _ in all_records:
            if is_off and summ:
                summary = summ
                break
        if not summary:
            for _, _, _, summ, _ in all_records:
                if summ:
                    summary = summ
                    break
        if not summary and prev_sig is not None:
            summary = prev_sig.summary

        alt_res_id = prev_sig.alternative_resource_id if prev_sig is not None else ""
        if not alt_res_id:
            alt_urls = [alt_u for _, _, _, _, alt_u in all_records if alt_u]
            alt_res_id = _match_alternative_resource(store, target_id, alt_urls, collect_mod)

        target_kind = new_entries[0].target_kind
        sig = Signal(
            id=sid,
            item_ids=[it.id for it, _, _, _, _ in all_records],
            target_kind=target_kind,
            target_id=target_id,
            event=event,  # type: ignore[arg-type]
            tier=tier,  # type: ignore[arg-type]
            independent_sources=len(independent),
            platforms=platforms,
            first_seen=first_seen,
            last_seen=last_seen,
            agree=agree_count,
            disagree=disagree_count,
            summary=summary,
            alternative_resource_id=alt_res_id,
        )
        store.put("signal", sig.id, sig)
        updated_signals.append(sig)

    store.kv_set("watch_item_meta", item_meta)
    return updated_signals
