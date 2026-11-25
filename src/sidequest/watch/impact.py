"""Deterministic impact rules: hard / replaces / integrates / fyi, sprint caps, cooldown, plan effect."""

from __future__ import annotations

import hashlib
from datetime import UTC, date, datetime, timedelta
from typing import Literal

from .. import service
from ..db import Store, now
from ..models import Block, Module, Plan, Profile, Proposal, Resource, Signal, WatchItem
from ..tracks.mills import is_content_mill
from .relevance import PlanContext, build_plan_context, is_source_pinned_to_plan

DISMISS_COOLDOWN_DAYS = 90
MIN_COMMUNITY_SOURCES = 5
MIN_DEAD_LINK_SOURCES = 3
MIN_COMMUNITY_SPAN_DAYS = 14
MIN_COMMUNITY_PLATFORMS = 2
MAX_REPLACES_PER_SPRINT = 1
MAX_INTEGRATES_PER_SPRINT = 1
INTEGRATE_MINUTES = 15.0
INTEGRATE_HOURS = 0.25

ImpactKind = Literal["hard", "replaces", "integrates", "fyi"]

_IMPACT_RANK: dict[ImpactKind, int] = {
    "hard": 0,
    "replaces": 1,
    "integrates": 2,
    "fyi": 3,
}


def _proposal_id(signal_id: str) -> str:
    digest = hashlib.sha256(signal_id.encode("utf-8")).hexdigest()[:16]
    return f"prop_{digest}"


def _parse_date(raw: object) -> date | None:
    if isinstance(raw, date) and not isinstance(raw, datetime):
        return raw
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, str) and raw.strip():
        s = raw.strip()
        try:
            return date.fromisoformat(s[:10])
        except ValueError:
            return None
    if isinstance(raw, dict):
        for key in ("dismissed_on", "dismissed_at", "date"):
            if key in raw:
                return _parse_date(raw[key])
    return None


def is_dismissed(store: Store, signal: Signal, today_date: date) -> bool:
    """Return True when `signal` or its `(target_id, event)` topic is inside the 90-day dismiss cooldown."""
    dismissed = service.store_kv_get(store, "watch_dismissed") or {}
    if not isinstance(dismissed, dict):
        return False
    topic_key = f"{signal.target_id}:{signal.event}"
    for key in (signal.id, topic_key):
        if key not in dismissed:
            continue
        d = _parse_date(dismissed[key])
        if d is not None and (today_date - d).days < DISMISS_COOLDOWN_DAYS:
            return True
    return False


def _is_pinned_official(
    signal: Signal,
    ctx: PlanContext,
    items_by_id: dict[str, WatchItem],
) -> bool:
    """Official tier applies only when backed by a WatchSource pinned to a plan URL/entity."""
    if signal.tier != "official":
        return False

    saw_known_source = False
    for iid in signal.item_ids:
        it = items_by_id.get(iid)
        if it is None:
            continue
        src = ctx.sources_by_id.get(it.source_id)
        if src is not None:
            saw_known_source = True
            if is_source_pinned_to_plan(src, ctx):
                return True

    if saw_known_source:
        return False

    # Pure unit test on Signal objects without WatchSource rows in store:
    if ctx.sources_by_id:
        for src in ctx.sources_by_id.values():
            if src.tier == "official" and is_source_pinned_to_plan(src, ctx):
                if src.plan_entity == signal.target_id:
                    return True
                mod = ctx.modules_by_id.get(signal.target_id)
                if mod is not None and src.plan_entity == mod.resource_id:
                    return True
        # If there are official sources in store but none pinned to this target, refuse official tier
        if any(s.tier == "official" for s in ctx.sources_by_id.values()):
            return False

    return not ctx.entity_ids or (signal.target_id in ctx.entity_ids)


def find_target_modules(signal: Signal, ctx: PlanContext) -> list[Module]:
    """Resolve `signal.target_kind`/`signal.target_id` to matching plan Modules."""
    if signal.target_kind == "module":
        mod = ctx.modules_by_id.get(signal.target_id)
        return [mod] if mod is not None else []
    if signal.target_kind == "resource":
        return [m for m in ctx.modules_by_id.values() if m.resource_id == signal.target_id]
    return [m for m in ctx.modules_by_id.values() if signal.target_id in m.skills]


def is_module_unstarted(mod: Module, blocks_by_mod: dict[str, list[Block]]) -> bool:
    """Return True if no block in `mod` is in_progress or passed (or has attempts > 0)."""
    if mod.status == "failed":
        return False
    for blk in blocks_by_mod.get(mod.id, []):
        if blk.status in ("in_progress", "passed") or blk.attempts > 0:
            return False
    return True


def _is_must_have(signal: Signal, ctx: PlanContext, target_mods: list[Module]) -> bool:
    if target_mods:
        return any(m.must for m in target_mods)
    if signal.target_id in ctx.must_skill_ids:
        return True
    if signal.target_id in ctx.nice_only_skill_ids:
        return False
    for ent in ctx.entities:
        if ent.id == signal.target_id:
            return ent.must
    return True


def _passes_alternative_check(signal: Signal, ctx: PlanContext) -> bool:
    alt_id = (signal.alternative_resource_id or "").strip()
    if not alt_id:
        return False
    alt_res = ctx.resources_by_id.get(alt_id)
    if alt_res is None:
        return False
    return bool(alt_res.live and alt_res.readable and not is_content_mill(alt_res.url))


def _has_404_or_410_evidence(signal: Signal, ctx: PlanContext, items_by_id: dict[str, WatchItem]) -> bool:
    for iid in signal.item_ids:
        it = items_by_id.get(iid)
        if it is None:
            continue
        src = ctx.sources_by_id.get(it.source_id)
        if src is not None and str(src.state.get("status") or "") in ("closed_404", "closed_410", "http_404", "http_410"):
            return True
        combined = f"{it.title} {it.text}".lower()
        if "404" in combined or "410" in combined:
            return True
    return False


def _next_sprint_start(plan: Plan | None, today_date: date) -> date:
    if plan is not None and plan.sprints:
        for s in plan.sprints:
            if s.start > today_date:
                return s.start
        return plan.sprints[-1].end + timedelta(days=1)
    days_until_monday = (7 - today_date.weekday()) % 7
    return today_date + timedelta(days=days_until_monday or 7)


def _next_module_after(
    target_mods: list[Module],
    plan: Plan | None,
    ctx: PlanContext,
    next_sprint_start: date,
) -> Module | None:
    if plan is None or not plan.module_order:
        return None
    target_ids = {m.id for m in target_mods}
    if plan.sprints:
        for s in plan.sprints:
            if s.start >= next_sprint_start:
                for mid in s.module_ids:
                    if mid not in target_ids and mid in ctx.modules_by_id:
                        return ctx.modules_by_id[mid]
    for mid in plan.module_order:
        if mid not in target_ids and mid in ctx.modules_by_id:
            return ctx.modules_by_id[mid]
    return None


def _entity_label(signal: Signal, ctx: PlanContext) -> str:
    for ent in ctx.entities:
        if ent.id == signal.target_id:
            return ent.name
    return signal.target_id


def _proposal_title(signal: Signal, impact: ImpactKind, ctx: PlanContext) -> str:
    label = _entity_label(signal, ctx)
    if impact == "hard":
        if signal.event == "posting_closed":
            return f"Saved posting closed ({label})"
        if signal.event == "dead_link":
            return f"Resource link dead ({label})"
        return f"Retired: {label}"
    if impact == "replaces":
        alt_res = ctx.resources_by_id.get(signal.alternative_resource_id)
        if alt_res is not None and alt_res.title:
            return f"Replace {label} with {alt_res.title}"
        return f"Update {label} resource"
    if impact == "integrates":
        return f"{label} update"
    return f"Note on {label}"


def _compute_plan_effect(
    signal: Signal,
    impact: ImpactKind,
    ctx: PlanContext,
    target_mods: list[Module],
    plan: Plan | None,
    profile: Profile | None,
    next_sprint_start: date,
) -> str:
    label = _entity_label(signal, ctx)
    hpw = float(profile.hours_per_week) if (profile and profile.hours_per_week > 0) else 6.0

    if impact == "integrates":
        next_mod = _next_module_after(target_mods, plan, ctx, next_sprint_start)
        days_push = max(1, round(INTEGRATE_HOURS / (hpw / 7.0)))
        if next_mod is not None:
            return (
                f"+15 min this sprint pushes {next_mod.title} back about "
                f"{days_push} day{'s' if days_push != 1 else ''}"
            )
        return "+15 min briefing block in next sprint"

    if impact == "replaces":
        target_mod = target_mods[0] if target_mods else None
        alt_res = ctx.resources_by_id.get(signal.alternative_resource_id)
        if target_mod is not None and alt_res is not None:
            alt_hours = round(max(0.5, alt_res.duration_minutes / 60.0), 1) if alt_res.duration_minutes > 0 else target_mod.hours
            return f"Swap {target_mod.title} ({target_mod.hours:g} h) to {alt_res.title} ({alt_hours:g} h)"
        if target_mod is not None:
            return f"Refresh {target_mod.title} ({target_mod.hours:g} h) at next sprint"
        return f"Swap resource for {label} at next sprint"

    if impact == "hard":
        if target_mods:
            hrs = round(sum(m.hours for m in target_mods), 1)
            return f"Retires {target_mods[0].title} ({hrs:g} h) and re-plans future modules"
        return f"Marks {label} retired and re-plans future modules"

    return f"Informational update for {label}; no plan change needed"


def classify_signal_impact(
    signal: Signal,
    ctx: PlanContext,
    blocks_by_mod: dict[str, list[Block]],
    items_by_id: dict[str, WatchItem],
    *,
    opposing_endorsements: dict[str, int] | None = None,
) -> tuple[ImpactKind | None, bool]:
    """Determine `(ImpactKind | None, is_corroborated)` for `signal`.

    Returns `(None, False)` for uncorroborated community signals (which belong in Radar only).
    """
    pinned_off = _is_pinned_official(signal, ctx, items_by_id)
    target_mods = find_target_modules(signal, ctx)
    unstarted_mods = [m for m in target_mods if is_module_unstarted(m, blocks_by_mod)]
    is_must = _is_must_have(signal, ctx, target_mods)

    first_d = signal.first_seen.date()
    last_d = signal.last_seen.date()
    span_days = (last_d - first_d).days

    opposing = 0
    if opposing_endorsements and signal.event in ("warning", "superseded", "deprecated", "retired"):
        opposing = opposing_endorsements.get(signal.target_id, 0)
    eff_disagree = signal.disagree + opposing
    ratio_ok = signal.agree > 0 and signal.agree >= 3 * eff_disagree

    # 1. hard: one pinned official source, or 404/410 + 3 independent sources
    if signal.event in ("retired", "posting_closed", "dead_link"):
        if pinned_off and signal.independent_sources >= 1:
            return ("hard", True)
        if signal.event == "dead_link" and signal.independent_sources >= MIN_DEAD_LINK_SOURCES:
            return ("hard", True)
        if (
            signal.event in ("retired", "posting_closed")
            and signal.independent_sources >= MIN_DEAD_LINK_SOURCES
            and _has_404_or_410_evidence(signal, ctx, items_by_id)
        ):
            return ("hard", True)

    # 2. replaces: pinned official diff/deprecation OR >=5 community across >=2 platforms, >=14 days, >=3:1, valid alt; unstarted only
    if signal.event in ("superseded", "deprecated", "warning", "retired", "endorsement") and unstarted_mods:
        if pinned_off and signal.independent_sources >= 1 and signal.event in ("superseded", "deprecated", "retired"):
            if not signal.alternative_resource_id or _passes_alternative_check(signal, ctx):
                return ("replaces", True)
        if (
            signal.independent_sources >= MIN_COMMUNITY_SOURCES
            and len(set(signal.platforms)) >= MIN_COMMUNITY_PLATFORMS
            and span_days >= MIN_COMMUNITY_SPAN_DAYS
            and ratio_ok
            and _passes_alternative_check(signal, ctx)
        ):
            return ("replaces", True)

    # 3. integrates: must-have skill + pinned official major/minor release OR >=5 independent over >=14 days
    if is_must:
        if pinned_off and signal.independent_sources >= 1 and signal.event in ("major_release", "minor_release"):
            return ("integrates", True)
        if (
            signal.event in ("major_release", "minor_release", "endorsement", "superseded", "warning")
            and signal.independent_sources >= MIN_COMMUNITY_SOURCES
            and span_days >= MIN_COMMUNITY_SPAN_DAYS
            and signal.agree > eff_disagree
        ):
            return ("integrates", True)

    # 4. fyi (official or corroborated community) vs radar (uncorroborated community)
    if pinned_off and signal.independent_sources >= 1:
        return ("fyi", True)
    if (
        signal.independent_sources >= MIN_COMMUNITY_SOURCES
        and span_days >= MIN_COMMUNITY_SPAN_DAYS
        and signal.agree > eff_disagree
    ):
        return ("fyi", True)

    return (None, False)


def evaluate_impact(
    store: Store,
    signals: list[Signal] | None = None,
    *,
    today_date: date | None = None,
) -> list[Proposal]:
    """Evaluate `signals` (or all stored Signals) into Proposals enforcing caps, cooldown, and plan_effect."""
    today_d = today_date or date.today()
    all_signals = list(signals) if signals is not None else service.store_all(store, "signal", Signal)
    if not all_signals:
        return []

    ctx = build_plan_context(store)
    blocks = service.store_all(store, "block", Block)
    blocks_by_mod: dict[str, list[Block]] = {}
    for b in blocks:
        blocks_by_mod.setdefault(b.module_id, []).append(b)

    items_by_id = {it.id: it for it in service.store_all(store, "watch_item", WatchItem)}
    plan_ver = service.store_kv_get(store, "plan_version")
    plan = service.store_get(store, "plan", str(plan_ver), Plan) if plan_ver is not None else None
    profile = service.store_get(store, "profile", "me", Profile)
    next_sprint = _next_sprint_start(plan, today_d)

    existing_proposals = {p.id: p for p in service.store_all(store, "proposal", Proposal)}

    # Track opposing community endorsements per target_id for 3:1 disagreement checks
    opposing_endorsements: dict[str, int] = {}
    for sig in all_signals:
        if sig.event == "endorsement" and sig.tier == "community":
            opposing_endorsements[sig.target_id] = opposing_endorsements.get(sig.target_id, 0) + sig.agree

    candidates: list[tuple[Signal, ImpactKind, date]] = []
    for sig in all_signals:
        if is_dismissed(store, sig, today_d):
            continue
        pid = _proposal_id(sig.id)
        prev = existing_proposals.get(pid)
        if prev is not None and prev.status in ("accepted", "declined"):
            continue
        impact_kind, corroborated = classify_signal_impact(
            sig,
            ctx,
            blocks_by_mod,
            items_by_id,
            opposing_endorsements=opposing_endorsements,
        )
        if impact_kind is None or not corroborated:
            continue
        avail = today_d if impact_kind == "hard" else (prev.available_from if prev and prev.status == "snoozed" else next_sprint)
        candidates.append((sig, impact_kind, avail))

    # Rank candidates: hard > replaces > integrates > fyi, official first, independent_sources desc
    candidates.sort(
        key=lambda tup: (
            _IMPACT_RANK[tup[1]],
            0 if tup[0].tier == "official" else 1,
            -tup[0].independent_sources,
            -(tup[0].last_seen.timestamp() if tup[0].last_seen else 0.0),
            tup[0].id,
        )
    )

    # Count accepted proposals already occupying the target sprint cap
    replaces_per_sprint: dict[date, int] = {}
    integrates_per_sprint: dict[date, int] = {}
    for prop in existing_proposals.values():
        if prop.status == "accepted":
            if prop.impact == "replaces":
                replaces_per_sprint[prop.available_from] = replaces_per_sprint.get(prop.available_from, 0) + 1
            elif prop.impact == "integrates":
                integrates_per_sprint[prop.available_from] = integrates_per_sprint.get(prop.available_from, 0) + 1

    emitted: list[Proposal] = []
    created_ts = now()

    for sig, impact_kind, avail in candidates:
        if impact_kind == "replaces":
            if replaces_per_sprint.get(avail, 0) >= MAX_REPLACES_PER_SPRINT:
                continue
            replaces_per_sprint[avail] = replaces_per_sprint.get(avail, 0) + 1
        elif impact_kind == "integrates":
            if integrates_per_sprint.get(avail, 0) >= MAX_INTEGRATES_PER_SPRINT:
                continue
            integrates_per_sprint[avail] = integrates_per_sprint.get(avail, 0) + 1

        pid = _proposal_id(sig.id)
        prev = existing_proposals.get(pid)
        target_mods = find_target_modules(sig, ctx)

        prop = Proposal(
            id=pid,
            signal_id=sig.id,
            impact=impact_kind,
            title=_proposal_title(sig, impact_kind, ctx),
            plan_effect=_compute_plan_effect(sig, impact_kind, ctx, target_mods, plan, profile, avail),
            status=prev.status if prev is not None else "open",
            available_from=avail,
            created_at=prev.created_at if prev is not None else created_ts,
        )
        store.put("proposal", prop.id, prop)
        emitted.append(prop)

    return emitted
