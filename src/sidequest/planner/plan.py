"""Feasibility gate and deterministic 1-week sprint plan builder."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
import math

from ..models import Block, Feasibility, FeasibilityAction, Module, Plan, Profile, Sprint
from .order import order_modules

SLACK_FACTOR = 0.85
DEFAULT_DEADLINE_DAYS = 84
EPS = 1e-9


def _format_human_date(d: date) -> str:
    """Format date as '<d> <Mon> <yyyy>' without a leading zero (cross-platform)."""
    return f"{d.day} {d.strftime('%b %Y')}"


def feasibility(modules: list[Module], profile: Profile, today: date) -> Feasibility:
    """Check whether must-have module hours fit into available hours before the deadline."""
    deadline = profile.deadline if profile.deadline is not None else (today + timedelta(days=DEFAULT_DEADLINE_DAYS))
    days = (deadline - today).days
    weeks = max(0, math.ceil(days / 7))
    hpw = float(profile.hours_per_week)

    available_hours = round(hpw * weeks * SLACK_FACTOR, 4)
    must_modules = [m for m in modules if m.must]
    nice_modules = [m for m in modules if not m.must]
    needed_hours = round(sum(float(m.hours) for m in must_modules), 4)
    total_hours = round(sum(float(m.hours) for m in modules), 4)

    fits = needed_hours <= available_hours + EPS
    options: list[str] = []
    actions: list[FeasibilityAction] = []

    if not fits:
        # 1. Extend deadline to the date that fits
        if hpw > 0:
            needed_weeks = math.ceil((needed_hours - EPS) / (hpw * SLACK_FACTOR))
            fit_date = today + timedelta(days=needed_weeks * 7)
            options.append(f"extend deadline to {fit_date.isoformat()}")
            actions.append(
                FeasibilityAction(
                    choice="extend",
                    value=fit_date.isoformat(),
                    label=f"Move deadline to {_format_human_date(fit_date)}",
                )
            )

        # 2. Add N h/week (rounded up to 0.5)
        if weeks > 0:
            extra_hpw = (needed_hours - available_hours) / (weeks * SLACK_FACTOR)
            add_hpw = max(0.5, math.ceil((extra_hpw - EPS) * 2) / 2)
            options.append(f"add {add_hpw:g} h/week")
            new_hpw = round(hpw + add_hpw, 2)
            actions.append(
                FeasibilityAction(
                    choice="add_hours",
                    value=f"{new_hpw:g}",
                    label=f"Study {new_hpw:g} h/week instead of {hpw:g}",
                )
            )

        # 3. Drop nice-to-haves (structured action when nice-to-have modules exist)
        if nice_modules:
            actions.append(
                FeasibilityAction(
                    choice="narrow",
                    value="",
                    label="Drop nice-to-have skills",
                )
            )

        # 4. Narrow to the top-K must modules that fit
        by_id = {m.id: m for m in modules}
        ordered_ids = order_modules(modules)
        ordered_must = [by_id[mid] for mid in ordered_ids if mid in by_id and by_id[mid].must]
        cum_hours = 0.0
        k = 0
        for m in ordered_must:
            if cum_hours + float(m.hours) <= available_hours + EPS:
                cum_hours += float(m.hours)
                k += 1
            else:
                break
        options.append(f"narrow to top {k} must modules")
    elif nice_modules and total_hours > available_hours + EPS:
        options.append("drop nice-to-haves")
        actions.append(
            FeasibilityAction(
                choice="narrow",
                value="",
                label="Drop nice-to-have skills",
            )
        )

    return Feasibility(
        needed_hours=needed_hours,
        available_hours=available_hours,
        fits=fits,
        options=options,
        actions=actions,
    )


def _monday_of(d: date) -> date:
    return d - timedelta(days=d.weekday())


def build_plan(
    modules: list[Module],
    profile: Profile,
    today: date,
    previous: Plan | None = None,
    reason: str = "initial",
    blocks: list[Block] | None = None,
) -> Plan:
    """Build a deterministic 1-week sprint plan starting from the Monday-aligned week of today."""
    hpw = float(profile.hours_per_week) if profile.hours_per_week > 0 else 6.0
    by_id: dict[str, Module] = {m.id: m for m in modules}

    # Protected modules that have in_progress or passed blocks
    protected_ids: list[str] = []
    if blocks:
        for b in blocks:
            if b.status in ("in_progress", "passed") and b.module_id not in protected_ids:
                protected_ids.append(b.module_id)

    # Identify preserved sprints from previous plan (sprint 1..current/locked)
    preserved_sprints: list[Sprint] = []
    preserved_mod_ids: list[str] = []
    if previous is not None and previous.sprints:
        cutoff_idx = -1
        for i, s in enumerate(previous.sprints):
            if s.locked or s.start <= today:
                cutoff_idx = i
        if cutoff_idx >= 0:
            for s in previous.sprints[: cutoff_idx + 1]:
                preserved_sprints.append(s.model_copy(deep=True))
                for mid in s.module_ids:
                    if mid not in preserved_mod_ids:
                        preserved_mod_ids.append(mid)
        # Also protect any module from previous plan that already had block_ids assigned
        for s in previous.sprints:
            if s.block_ids:
                for mid in s.module_ids:
                    if mid not in protected_ids:
                        protected_ids.append(mid)

    ordered_current = order_modules(modules)

    # Build final module_order preserving started/locked modules and never dropping protected modules
    module_order: list[str] = []
    for mid in preserved_mod_ids:
        if mid not in module_order:
            module_order.append(mid)
    for mid in ordered_current:
        if mid not in module_order:
            module_order.append(mid)
    if previous is not None:
        for mid in previous.module_order:
            if mid in protected_ids and mid not in module_order:
                module_order.append(mid)
    for mid in protected_ids:
        if mid not in module_order:
            module_order.append(mid)

    # Compute remaining hours per module after accounting for preserved sprints
    remaining: dict[str, float] = {
        mid: float(by_id[mid].hours) if mid in by_id else 0.0
        for mid in module_order
    }

    if preserved_sprints and previous is not None:
        unpreserved_mods = {
            mid
            for s in previous.sprints[len(preserved_sprints) :]
            for mid in s.module_ids
        }
        for s in preserved_sprints:
            room = hpw
            for mid in s.module_ids:
                if mid not in remaining:
                    continue
                if room <= EPS:
                    break
                used = min(room, remaining[mid])
                remaining[mid] = max(0.0, remaining[mid] - used)
                room -= used
        # Modules that were only in preserved sprints (did not span into later sprints) are done
        for mid in preserved_mod_ids:
            if mid not in unpreserved_mods:
                remaining[mid] = 0.0

    sprints: list[Sprint] = list(preserved_sprints)
    if sprints:
        next_index = sprints[-1].index + 1
        next_start = sprints[-1].start + timedelta(days=7)
    else:
        next_index = 1
        next_start = _monday_of(today)

    cur_mods: list[str] = []
    cur_hours = 0.0

    def _flush_sprint() -> None:
        nonlocal next_index, next_start, cur_mods, cur_hours
        sprints.append(
            Sprint(
                index=next_index,
                start=next_start,
                end=next_start + timedelta(days=6),
                module_ids=cur_mods,
                block_ids=[],
                locked=(next_index == 1 and not preserved_sprints),
            )
        )
        next_index += 1
        next_start = next_start + timedelta(days=7)
        cur_mods = []
        cur_hours = 0.0

    for mid in module_order:
        if mid in preserved_mod_ids and remaining.get(mid, 0.0) <= EPS:
            continue
        left = remaining.get(mid, 0.0)
        if left <= EPS:
            if mid not in cur_mods:
                cur_mods.append(mid)
            continue
        while left > EPS:
            room = hpw - cur_hours
            if room <= EPS:
                _flush_sprint()
                room = hpw
            take = min(room, left)
            if mid not in cur_mods:
                cur_mods.append(mid)
            cur_hours += take
            left -= take
            if hpw - cur_hours <= EPS:
                _flush_sprint()

    if cur_mods:
        _flush_sprint()

    # Ensure sprint 1 is locked on initial creation, and current/preserved locked sprint stays locked
    if sprints and not any(s.locked for s in sprints):
        sprints[0].locked = True

    all_modules_for_feasibility = list(modules)
    version = (previous.version + 1) if previous is not None else 1

    return Plan(
        version=version,
        created_at=datetime.now(UTC),
        reason=reason,
        module_order=module_order,
        sprints=sprints,
        feasibility=feasibility(all_modules_for_feasibility, profile, today),
    )
