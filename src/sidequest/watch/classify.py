"""Classification of watch items (batched LLM for non-Reddit; deterministic code-only for Reddit)."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from .. import service
from ..db import Store
from ..models import WatchItem, WatchSource
from ..providers.base import LLM, data_block
from .relevance import (
    PlanContext,
    PlanEntity,
    build_plan_context,
    find_term_span,
    is_official_item,
    is_source_pinned_to_plan,
)

MAX_WORDS_PER_ITEM = 600
_REDDIT_WINDOW_CHARS = 250

TargetKind = Literal["module", "resource", "tool", "cert", "skill"]
EventKind = Literal[
    "retired",
    "deprecated",
    "major_release",
    "minor_release",
    "superseded",
    "endorsement",
    "warning",
    "posting_closed",
    "dead_link",
]
StanceKind = Literal["agree", "disagree", "neutral"]

_REDDIT_POS_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\brecommend(?:s|ed|ing)?\b", re.IGNORECASE),
    re.compile(r"\bbest\b", re.IGNORECASE),
    re.compile(r"\bhelped me\b", re.IGNORECASE),
    re.compile(r"\bworth it\b", re.IGNORECASE),
)
_REDDIT_NEG_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\boutdated\b", re.IGNORECASE),
    re.compile(r"\bwaste\b", re.IGNORECASE),
    re.compile(r"\bavoid\b", re.IGNORECASE),
    re.compile(r"\bdeprecated\b", re.IGNORECASE),
)

_ENTITY_KIND_PRIORITY: dict[str, int] = {
    "resource": 0,
    "module": 1,
    "cert": 2,
    "tool": 3,
    "skill": 4,
}


class ClassifiedItem(BaseModel):
    """Normalized classification result produced before corroboration."""

    item_id: str
    source_id: str
    platform: str
    author: str = ""
    url: str
    canonical_url: str = ""
    simhash: str = ""
    published_at: datetime | None = None
    fetched_at: datetime
    tier: Literal["official", "community"] = "community"
    pinned_to_plan: bool = False
    target_kind: TargetKind
    target_id: str
    event: EventKind
    stance: StanceKind = "agree"
    summary: str = ""
    quote: str = ""
    alternative_url: str = ""


class _LLMClassificationEntry(BaseModel):
    item_id: str
    target_kind: TargetKind
    target_id: str
    event: EventKind
    stance: StanceKind = "agree"
    summary: str = Field("", description="One plain sentence addressed to 'you' or neutral factual summary")
    quote: str = ""
    relevant: bool = True


class _LLMClassificationBatch(BaseModel):
    classifications: list[_LLMClassificationEntry] = Field(default_factory=list)


def _is_reddit_item(item: WatchItem, sources_by_id: dict[str, WatchSource]) -> bool:
    if (item.platform or "").strip().lower() == "reddit":
        return True
    src = sources_by_id.get(item.source_id)
    if src is not None and src.kind == "reddit":
        return True
    return False


def _truncate_words(text: str, max_words: int = MAX_WORDS_PER_ITEM) -> str:
    words = (text or "").split()
    if len(words) <= max_words:
        return (text or "").strip()
    return " ".join(words[:max_words])


def _canonicalise(url: str) -> str:
    if not url:
        return ""
    collect_mod = service._import("sidequest.watch.collect")
    return str(collect_mod.canonicalise_url(url))


def _one_sentence(text: str) -> str:
    clean = re.sub(r"\s+", " ", (text or "").strip())
    if not clean:
        return ""
    if len(clean) > 260:
        clean = clean[:257].rstrip() + "..."
    return clean


def _classify_reddit_item(item: WatchItem, ctx: PlanContext) -> ClassifiedItem | None:
    """Classify a single Reddit item strictly by local deterministic rules (never touches any LLM)."""
    combined = f"{item.title}\n\n{item.text}".strip() if item.text else item.title
    item_urls = {
        u
        for u in (
            item.canonical_url,
            item.url,
            _canonicalise(item.canonical_url),
            _canonicalise(item.url),
        )
        if u
    }

    # Find candidate entity mentions ordered by specificity (resource > module > cert > tool > skill)
    ordered_entities = sorted(ctx.entities, key=lambda e: (_ENTITY_KIND_PRIORITY.get(e.kind, 9), e.id))

    candidates: list[tuple[PlanEntity, str]] = []
    for ent in ordered_entities:
        # 1. URL match for resources
        url_matched = any(u in item_urls or u in combined for u in ent.urls)
        if url_matched:
            window = f"{item.title}\n{combined[:400]}".strip()
            candidates.append((ent, window))
            continue

        # 2. Name / alias match with character window around mention
        for term in ent.terms:
            span = find_term_span(term, combined)
            if span is not None:
                lo = max(0, span[0] - _REDDIT_WINDOW_CHARS)
                hi = min(len(combined), span[1] + _REDDIT_WINDOW_CHARS)
                candidates.append((ent, combined[lo:hi]))
                break

    for ent, window in candidates:
        pos_hits = sum(1 for pat in _REDDIT_POS_PATTERNS if pat.search(window))
        neg_hits = sum(1 for pat in _REDDIT_NEG_PATTERNS if pat.search(window))

        if pos_hits == 0 and neg_hits == 0:
            continue

        if neg_hits > pos_hits or (neg_hits > 0 and pos_hits == 0):
            event: EventKind = "warning"
            summary = f"Flagged as outdated or not recommended in a Reddit thread about {ent.name}."
        else:
            event = "endorsement"
            summary = f"Recommended in a Reddit thread for {ent.name}."

        alt_url = ""
        canon = _canonicalise(item.canonical_url or item.url)
        if canon and "reddit.com" not in canon.lower() and "redd.it" not in canon.lower():
            alt_url = canon

        return ClassifiedItem(
            item_id=item.id,
            source_id=item.source_id,
            platform="reddit",
            author=item.author,
            url=item.url,
            canonical_url=canon or item.url,
            simhash=item.simhash,
            published_at=item.published_at,
            fetched_at=item.fetched_at,
            tier="community",
            pinned_to_plan=False,
            target_kind=ent.kind,  # type: ignore[arg-type]
            target_id=ent.id,
            event=event,
            stance="agree",
            summary=summary,
            quote="",
            alternative_url=alt_url,
        )

    return None


def _format_plan_entities_block(ctx: PlanContext) -> str:
    lines: list[str] = []
    for ent in ctx.entities:
        aliases = ", ".join(ent.terms[:4])
        url_part = f" | url={ent.urls[0]}" if ent.urls else ""
        must_tag = "must" if ent.must else "nice"
        lines.append(f"- kind={ent.kind} | id={ent.id} | name={ent.name} | tier={must_tag} | terms=[{aliases}]{url_part}")

    for p in ctx.postings_by_id.values():
        req_ids = [r.skill_id for r in p.requirements if r.skill_id in ctx.entity_ids]
        if req_ids:
            lines.append(
                f"- posting_ref={p.id} | title={p.title} | url={p.url} | "
                f"map posting_closed to one of its entity ids={req_ids[:5]}"
            )
    return "\n".join(lines) if lines else "(none)"


def _classify_non_reddit_batch(
    llm: LLM,
    items: list[WatchItem],
    ctx: PlanContext,
) -> list[ClassifiedItem]:
    """Classify all non-Reddit items in ONE batched `llm.structured` call."""
    if not items or not ctx.entity_ids:
        return []

    # Hard safety invariant: Reddit items must never reach any LLM prompt.
    for it in items:
        if _is_reddit_item(it, ctx.sources_by_id):
            raise AssertionError("Reddit item leaked into LLM classification batch")

    items_by_id = {it.id: it for it in items}
    entity_blocks: list[str] = []
    for idx, it in enumerate(items, start=1):
        src = ctx.sources_by_id.get(it.source_id)
        pinned_hint = src.plan_entity if (src is not None and src.plan_entity) else ""
        truncated_text = _truncate_words(it.text, MAX_WORDS_PER_ITEM)
        payload = (
            f"item_id: {it.id}\n"
            f"platform: {it.platform}\n"
            f"source_tier: {'official' if is_official_item(it, ctx.sources_by_id) else 'community'}\n"
            f"pinned_entity_hint: {pinned_hint}\n"
            f"title: {it.title}\n"
            f"url: {it.url}\n"
            f"canonical_url: {it.canonical_url}\n"
            f"text:\n{truncated_text}"
        )
        entity_blocks.append(data_block(f"watch_item_{idx}", payload))

    entities_text = _format_plan_entities_block(ctx)
    system = (
        "You classify field-watch updates against a learner's plan.\n"
        "For each watch_item block, bind it to ONE plan entity from the plan_entities list using the exact "
        "target_kind ('module', 'resource', 'tool', 'cert', 'skill') and target_id from plan_entities.\n"
        "Never invent a target_id; if no plan entity matches, omit the item or set relevant=false.\n"
        "Choose event from: retired, deprecated, major_release, minor_release, superseded, endorsement, "
        "warning, posting_closed, dead_link.\n"
        "Guidelines:\n"
        "- Exam/syllabus v2->v3 or resource replaced -> superseded\n"
        "- Tool/library major or minor version release -> major_release or minor_release\n"
        "- Exam/API/resource retired -> retired; deprecated -> deprecated\n"
        "- Saved job posting closed/404 -> posting_closed (bind to one of that posting's skill/cert/tool/module ids)\n"
        "- Broken/dead resource link -> dead_link\n"
        "- Community recommendation -> endorsement; community caution/outdated -> warning\n"
        "Set stance to 'agree' if the item supports the event, 'disagree' if it argues against it, or 'neutral'.\n"
        "Write summary as one plain sentence addressing the user as 'you' or stating the factual update."
    )
    prompt = (
        "Plan entities (valid target_kind and target_id values):\n"
        f"{data_block('plan_entities', entities_text)}\n\n"
        "Items to classify:\n"
        + "\n\n".join(entity_blocks)
    )

    batch = llm.structured(system, prompt, _LLMClassificationBatch, task="watch_classify")

    entity_kind_by_id = {ent.id: ent.kind for ent in ctx.entities}
    results: list[ClassifiedItem] = []
    seen_item_ids: set[str] = set()

    for entry in batch.classifications:
        if not entry.relevant:
            continue
        if entry.item_id not in items_by_id or entry.item_id in seen_item_ids:
            continue
        if entry.target_id not in ctx.entity_ids:
            continue

        it = items_by_id[entry.item_id]
        src = ctx.sources_by_id.get(it.source_id)
        is_off = is_official_item(it, ctx.sources_by_id)
        pinned = is_source_pinned_to_plan(src, ctx)

        # Ensure target_kind matches a valid Literal; if target_id uniquely identifies a kind, align if needed
        target_kind = entry.target_kind
        if target_kind not in ("module", "resource", "tool", "cert", "skill"):
            target_kind = entity_kind_by_id.get(entry.target_id, "skill")  # type: ignore[assignment]

        canon = _canonicalise(it.canonical_url or it.url)
        alt_url = canon if (canon and canon != _canonicalise(it.url)) else (canon if entry.event in ("superseded", "endorsement") else "")

        seen_item_ids.add(it.id)
        results.append(
            ClassifiedItem(
                item_id=it.id,
                source_id=it.source_id,
                platform=it.platform,
                author=it.author,
                url=it.url,
                canonical_url=canon or it.url,
                simhash=it.simhash,
                published_at=it.published_at,
                fetched_at=it.fetched_at,
                tier="official" if is_off else "community",
                pinned_to_plan=pinned,
                target_kind=target_kind,
                target_id=entry.target_id,
                event=entry.event,
                stance=entry.stance,
                summary=_one_sentence(entry.summary) or _one_sentence(it.title),
                quote=_one_sentence(entry.quote),
                alternative_url=alt_url,
            )
        )

    return results


def classify_items(
    store: Store,
    llm: LLM | None,
    items: list[WatchItem],
) -> list[ClassifiedItem]:
    """Classify prefiltered watch items (Reddit deterministically in code; non-Reddit in one LLM batch)."""
    if not items:
        return []

    ctx = build_plan_context(store)
    reddit_items: list[WatchItem] = []
    non_reddit_items: list[WatchItem] = []

    for it in items:
        if _is_reddit_item(it, ctx.sources_by_id):
            reddit_items.append(it)
        else:
            non_reddit_items.append(it)

    classified: list[ClassifiedItem] = []
    for it in reddit_items:
        res = _classify_reddit_item(it, ctx)
        if res is not None:
            classified.append(res)

    if non_reddit_items and llm is not None:
        classified.extend(_classify_non_reddit_batch(llm, non_reddit_items, ctx))

    return classified
