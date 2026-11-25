"""Apply proposal actions: accept (replaces / integrates / hard / fyi), decline (cooldown), snooze (+7d)."""

from __future__ import annotations

import hashlib
from datetime import date, timedelta
from typing import Any, Callable, Literal

from .. import service
from ..db import Store, now
from ..models import (
    Block,
    Criterion,
    Gap,
    Level,
    Module,
    Plan,
    Posting,
    Profile,
    Proposal,
    Resource,
    Rubric,
    Signal,
    Skill,
    SkillState,
    WatchItem,
    WeeklyBrief,
)
from ..providers.base import LLM
from .impact import find_target_modules, is_module_unstarted
from .relevance import build_plan_context

SubmitJobFn = Callable[[str, dict[str, Any] | None], Any]
ProposalAction = Literal["accept", "decline", "snooze"]


def _short_hash(seed: str) -> str:
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:12]


def _refresh_stored_briefs(store: Store, updated: Proposal) -> None:
    for brief in service.store_all(store, "brief", WeeklyBrief):
        if any(it.id == updated.id for it in brief.items):
            new_items = [updated if it.id == updated.id else it for it in brief.items]
            store.put("brief", brief.week_start.isoformat(), brief.model_copy(update={"items": new_items}))


def _rebuild_plan_with_update_in_next_sprint(
    store: Store,
    modules: list[Module],
    profile: Profile,
    today_d: date,
    previous: Plan | None,
    reason: str,
    blocks: list[Block],
    insert_module_id: str | None = None,
) -> Plan:
    planner_plan = service._import("sidequest.planner.plan")
    plan = planner_plan.build_plan(
        modules,
        profile,
        today_d,
        previous=previous,
        reason=reason,
        blocks=blocks,
    )

    if insert_module_id is not None and plan.sprints:
        # Determine first future/unlocked sprint ("next sprint")
        next_idx: int | None = None
        for i, s in enumerate(plan.sprints):
            if not s.locked and s.start > today_d:
                next_idx = i
                break
        if next_idx is None:
            next_idx = 1 if len(plan.sprints) > 1 and plan.sprints[0].locked else 0

        cur_idx = next((i for i, s in enumerate(plan.sprints) if insert_module_id in s.module_ids), None)
        if cur_idx is not None and cur_idx != next_idx:
            sprints = [s.model_copy(deep=True) for s in plan.sprints]
            sprints[cur_idx].module_ids = [m for m in sprints[cur_idx].module_ids if m != insert_module_id]
            sprints[next_idx].module_ids = [insert_module_id, *sprints[next_idx].module_ids]
            plan = plan.model_copy(update={"sprints": sprints})

    plan = service._populate_plan_block_ids(store, plan)
    store.put("plan", str(plan.version), plan)
    store.kv_set("plan_version", plan.version)
    return plan


def _apply_replaces(
    store: Store,
    proposal: Proposal,
    signal: Signal | None,
    submit: SubmitJobFn | None,
    today_d: date,
) -> None:
    if signal is None:
        return

    ctx = build_plan_context(store)
    blocks = service.store_all(store, "block", Block)
    blocks_by_mod: dict[str, list[Block]] = {}
    for b in blocks:
        blocks_by_mod.setdefault(b.module_id, []).append(b)

    target_mods = find_target_modules(signal, ctx)
    unstarted = [m for m in target_mods if is_module_unstarted(m, blocks_by_mod)]
    mod = unstarted[0] if unstarted else (target_mods[0] if target_mods else None)
    if mod is None:
        return

    new_res_id = signal.alternative_resource_id or mod.resource_id
    alt_res = service.store_get(store, "resource", new_res_id, Resource) if new_res_id else None

    updates: dict[str, Any] = {
        "resource_id": new_res_id,
        "status": "outline",
        "error": "",
    }
    if alt_res is not None and alt_res.duration_minutes > 0:
        updates["hours"] = round(max(0.5, alt_res.duration_minutes / 60.0), 2)
        updates["hours_measured"] = alt_res.duration_measured

    updated_mod = mod.model_copy(update=updates)
    store.put("module", updated_mod.id, updated_mod)

    # Remove stale unstarted blocks of the replaced module before regeneration
    for b in blocks_by_mod.get(updated_mod.id, []):
        if b.status == "todo":
            store.delete("block", b.id)

    plan_ver = service.store_kv_get(store, "plan_version")
    previous = service.store_get(store, "plan", str(plan_ver), Plan) if plan_ver is not None else None
    profile = service.store_get(store, "profile", "me", Profile)
    if profile is not None:
        _rebuild_plan_with_update_in_next_sprint(
            store,
            service.store_all(store, "module", Module),
            profile,
            today_d,
            previous,
            f"watch:replaces:{proposal.id}",
            service.store_all(store, "block", Block),
        )

    if submit is not None:
        submit("generate_module", {"module_id": updated_mod.id})


def _apply_integrates(
    store: Store,
    proposal: Proposal,
    signal: Signal | None,
    today_d: date,
) -> None:
    ctx = build_plan_context(store)
    items_by_id = {it.id: it for it in service.store_all(store, "watch_item", WatchItem)}

    sig_items = [items_by_id[iid] for iid in (signal.item_ids if signal else []) if iid in items_by_id]
    first_item = sig_items[0] if sig_items else None
    item_url = (first_item.canonical_url or first_item.url) if first_item else ""

    # Determine whether source is official and readable
    is_official = bool(signal and signal.tier == "official")
    linked_res: Resource | None = None
    if signal and signal.alternative_resource_id:
        linked_res = service.store_get(store, "resource", signal.alternative_resource_id, Resource)
    if linked_res is None and signal and signal.target_kind == "resource":
        linked_res = service.store_get(store, "resource", signal.target_id, Resource)
    if linked_res is None and item_url:
        for res in ctx.resources_by_id.values():
            if res.url == item_url:
                linked_res = res
                break

    if linked_res is not None:
        source_readable = bool(linked_res.readable)
        res_id = linked_res.id
        if not item_url:
            item_url = linked_res.url
    else:
        source_readable = bool(first_item and (first_item.text or first_item.title).strip())
        res_id = f"res_upd_{_short_hash(proposal.id)}"
        if is_official or item_url:
            new_res = Resource(
                id=res_id,
                title=f"Update: {proposal.title}",
                publisher=first_item.author if first_item else "official",
                url=item_url,
                kind="article",
                origin="search",
                live=True,
                readable=source_readable,
                words=len((first_item.text or "").split()) if first_item else 0,
                duration_minutes=15.0,
                duration_measured=True,
                skills=[signal.target_id] if (signal and signal.target_kind in ("skill", "tool", "cert")) else [],
                checked_at=now(),
            )
            store.put("resource", new_res.id, new_res)

    grounded = bool(is_official and source_readable)

    target_mods = find_target_modules(signal, ctx) if signal else []
    skills: list[str] = []
    if signal is not None:
        if signal.target_kind in ("skill", "tool", "cert"):
            skills = [signal.target_id]
        elif target_mods:
            skills = list(target_mods[0].skills)

    mod_id = f"mod_upd_{_short_hash(proposal.id)}"
    mod_title = f"Update: {proposal.title}"
    new_mod = Module(
        id=mod_id,
        title=mod_title,
        resource_id=res_id,
        skills=skills,
        reaches=Level.FAMILIAR,
        hours=0.25,
        hours_measured=True,
        depends_on=[],
        must=True,
        status="ready",
    )
    store.put("module", new_mod.id, new_mod)

    summary_note = (signal.summary if signal and signal.summary else proposal.title).strip()
    target_label = signal.target_id if signal else "your plan"
    new_block = Block(
        id=f"blk_upd_{_short_hash(proposal.id)}",
        module_id=mod_id,
        seq=0,
        title=mod_title,
        url=item_url,
        minutes=15.0,
        minutes_measured=True,
        concepts=[proposal.title, target_label],
        prompt=(
            f"Review the update ({proposal.title}): {summary_note} "
            f"What changes in how you apply {target_label}, and what adjustment would you make first?"
        ),
        rubric=Rubric(
            criteria=[
                Criterion(id="c1", text="Identifies the concrete change introduced by this update", must=True),
                Criterion(id="c2", text="Explains how you would apply or verify it in practice", must=True),
            ]
        ),
        worked_example=f"Core takeaway: {summary_note}. Apply it by checking one existing task or workflow against the change.",
        drill_prompt=f"In two sentences, explain what changed in {proposal.title} and why it matters to you.",
        grounded=grounded,
        kind="learn",
        status="todo",
    )
    store.put("block", new_block.id, new_block)

    plan_ver = service.store_kv_get(store, "plan_version")
    previous = service.store_get(store, "plan", str(plan_ver), Plan) if plan_ver is not None else None
    profile = service.store_get(store, "profile", "me", Profile)
    if profile is not None:
        _rebuild_plan_with_update_in_next_sprint(
            store,
            service.store_all(store, "module", Module),
            profile,
            today_d,
            previous,
            f"watch:integrates:{proposal.id}",
            service.store_all(store, "block", Block),
            insert_module_id=new_mod.id,
        )


def _apply_hard(
    store: Store,
    proposal: Proposal,
    signal: Signal | None,
    today_d: date,
) -> None:
    if signal is None:
        return

    ctx = build_plan_context(store)
    retired_mod_ids: set[str] = set()
    retired_res_ids: set[str] = set()

    if signal.target_kind == "resource":
        retired_res_ids.add(signal.target_id)
        for m in ctx.modules_by_id.values():
            if m.resource_id == signal.target_id:
                retired_mod_ids.add(m.id)
    elif signal.target_kind == "module":
        retired_mod_ids.add(signal.target_id)
        mod = ctx.modules_by_id.get(signal.target_id)
        if mod is not None and mod.resource_id:
            retired_res_ids.add(mod.resource_id)
    else:
        for m in find_target_modules(signal, ctx):
            retired_mod_ids.add(m.id)
            if m.resource_id:
                retired_res_ids.add(m.resource_id)

    for rid in retired_res_ids:
        res = service.store_get(store, "resource", rid, Resource)
        if res is not None:
            store.put(
                "resource",
                res.id,
                res.model_copy(update={"live": False, "readable": False, "region_note": "retired"}),
            )

    for mid in retired_mod_ids:
        mod = service.store_get(store, "module", mid, Module)
        if mod is not None:
            store.put(
                "module",
                mod.id,
                mod.model_copy(update={"status": "failed", "error": "retired"}),
            )

    plan_ver = service.store_kv_get(store, "plan_version")
    previous = service.store_get(store, "plan", str(plan_ver), Plan) if plan_ver is not None else None
    profile = service.store_get(store, "profile", "me", Profile)
    if profile is not None:
        all_mods = service.store_all(store, "module", Module)
        all_blocks = service.store_all(store, "block", Block)
        started_mods = {b.module_id for b in all_blocks if b.status in ("in_progress", "passed")}
        unstarted_retired = retired_mod_ids - started_mods
        if previous is not None and unstarted_retired:
            cleaned_sprints = [
                s if (s.locked or s.start <= today_d) else s.model_copy(
                    update={"module_ids": [m for m in s.module_ids if m not in unstarted_retired]}
                )
                for s in previous.sprints
            ]
            previous = previous.model_copy(
                update={
                    "module_order": [m for m in previous.module_order if m not in unstarted_retired],
                    "sprints": cleaned_sprints,
                }
            )
        active_mods = [m for m in all_mods if not (m.status == "failed" and m.error == "retired")]
        _rebuild_plan_with_update_in_next_sprint(
            store,
            active_mods,
            profile,
            today_d,
            previous,
            f"watch:hard:{proposal.id}",
            all_blocks,
        )


def add_gap_module_to_plan(
    store: Store,
    llm: LLM,
    skill_id: str,
    *,
    proposal_id: str = "",
    today_date: date | None = None,
    progress: Callable[[str, float], None] | None = None,
) -> dict[str, Any]:
    """Discover + outline a module for `skill_id` and schedule it from the next sprint boundary."""
    cb = progress or service._noop_progress
    today_d = today_date or date.today()

    profile = service.store_get(store, "profile", "me", Profile)
    if profile is None:
        raise ValueError("Profile not found; complete onboarding first.")

    prev_plan_ver = service.store_kv_get(store, "plan_version")
    prev_modules = service.store_all(store, "module", Module)
    existing_mod_ids = {m.id for m in prev_modules}

    gap = service.store_get(store, "gap", skill_id, Gap)
    if gap is None:
        postings = service.store_all(store, "posting", Posting)
        states = service.store_all(store, "skill_state", SkillState)
        targets_gaps = service._import("sidequest.targets.gaps")
        recomputed = list(targets_gaps.gaps(postings, states))
        gap = next((g for g in recomputed if g.skill_id == skill_id), None)

    if gap is None:
        st = service.store_get(store, "skill_state", skill_id, SkillState)
        sk = service.store_get(store, "skill", skill_id, Skill)
        display_name = (st.name if st and st.name else "") or (sk.name if sk and sk.name else "") or skill_id
        postings_count = len(service.store_all(store, "posting", Posting))
        gap = Gap(
            skill_id=skill_id,
            name=display_name,
            current=st.level if st is not None else Level.NEW,
            target=Level.FAMILIAR,
            must=True,
            category="skill",
            posting_count=1,
            total_postings=max(1, postings_count),
        )

    created_plan_ver: int | None = None
    created_mod_ids: list[str] = []
    try:
        new_mods, _ = service.discover_and_outline_gaps(
            store,
            llm,
            [gap],
            profile,
            progress=cb,
            pct_start=0.1,
            pct_span=0.45,
            outline_pct=0.6,
            save_discovery_log=False,
            must_only_fallback=False,
            avoid_existing_module_ids=existing_mod_ids,
        )
        created_mod_ids = [m.id for m in new_mods]

        cb(f"Scheduling {gap.name} from next sprint", 0.85)
        all_modules = service.store_all(store, "module", Module)
        all_blocks = service.store_all(store, "block", Block)
        previous = service.store_get(store, "plan", str(prev_plan_ver), Plan) if prev_plan_ver is not None else None

        plan = _rebuild_plan_with_update_in_next_sprint(
            store,
            all_modules,
            profile,
            today_d,
            previous,
            f"watch:new_requirement:{proposal_id or skill_id}",
            all_blocks,
            insert_module_id=created_mod_ids[0] if created_mod_ids else None,
        )
        created_plan_ver = plan.version
        cb(f"Added {gap.name} from next sprint", 1.0)
        return {
            "plan_version": plan.version,
            "skill_id": skill_id,
            "module_ids": created_mod_ids,
        }
    except service.JobCancelled:
        if created_plan_ver is not None and created_plan_ver != prev_plan_ver:
            store.delete("plan", str(created_plan_ver))
        if prev_plan_ver is not None:
            store.kv_set("plan_version", prev_plan_ver)
        for mid in created_mod_ids:
            if mid not in existing_mod_ids:
                store.delete("module", mid)
        raise


def apply_proposal(
    store: Store,
    proposal_id: str,
    action: ProposalAction,
    submit: SubmitJobFn | None = None,
    *,
    today_date: date | None = None,
) -> Proposal:
    """Apply `accept`, `decline`, or `snooze` to a stored Proposal."""
    proposal = service.store_get(store, "proposal", proposal_id, Proposal)
    if proposal is None:
        raise KeyError(f"Proposal '{proposal_id}' not found")

    today_d = today_date or date.today()
    signal = service.store_get(store, "signal", proposal.signal_id, Signal)

    if action == "decline":
        updated = proposal.model_copy(update={"status": "declined"})
        store.put("proposal", updated.id, updated)
        dismissed = dict(service.store_kv_get(store, "watch_dismissed") or {})
        dismissed[proposal.signal_id] = today_d.isoformat()
        if signal is not None:
            dismissed[f"{signal.target_id}:{signal.event}"] = today_d.isoformat()
        store.kv_set("watch_dismissed", dismissed)
        _refresh_stored_briefs(store, updated)
        return updated

    if action == "snooze":
        updated = proposal.model_copy(
            update={
                "status": "snoozed",
                "available_from": proposal.available_from + timedelta(days=7),
            }
        )
        store.put("proposal", updated.id, updated)
        _refresh_stored_briefs(store, updated)
        return updated

    if action == "accept":
        updated = proposal.model_copy(update={"status": "accepted"})
        store.put("proposal", updated.id, updated)

        if signal is not None and signal.event == "new_requirement":
            if submit is not None:
                submit(
                    "plan",
                    {
                        "add_skill_id": signal.target_id,
                        "proposal_id": updated.id,
                        "today": today_d.isoformat(),
                    },
                )
        elif updated.impact == "replaces":
            _apply_replaces(store, updated, signal, submit, today_d)
        elif updated.impact == "integrates":
            _apply_integrates(store, updated, signal, today_d)
        elif updated.impact == "hard":
            _apply_hard(store, updated, signal, today_d)

        _refresh_stored_briefs(store, updated)
        return updated

    raise ValueError(f"Unsupported proposal action: {action!r}")
