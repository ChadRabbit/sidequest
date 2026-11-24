"""Deterministic daily block selection for Today view."""

from __future__ import annotations

from datetime import date
from typing import Literal

from ..models import Block, Module, Plan, Sprint, Weakness

EPS = 1e-9
ACTIONABLE_STATUSES = ("in_progress", "todo")


def _max_blocks_for_budget(minutes: int) -> int:
    if minutes <= 20:
        return 1
    if minutes <= 45:
        return 2
    return 4


def _select_current_sprint(
    plan: Plan,
    blocks_by_module: dict[str, list[Block]],
    today_date: date,
) -> Sprint | None:
    """Return the sprint containing today if it has actionable blocks, else the first sprint with actionable blocks."""
    containing: Sprint | None = None
    for s in plan.sprints:
        if s.start <= today_date <= s.end:
            containing = s
            break

    def _has_actionable(sprint: Sprint) -> bool:
        return any(
            b.status in ACTIONABLE_STATUSES
            for mid in sprint.module_ids
            for b in blocks_by_module.get(mid, [])
        )

    if containing is not None and _has_actionable(containing):
        return containing

    for s in sorted(plan.sprints, key=lambda sp: sp.index):
        if _has_actionable(s):
            return s

    return containing


def today(
    plan: Plan,
    modules: list[Module],
    blocks: list[Block],
    minutes: Literal[20, 45, 90] = 45,
    low_energy: bool = False,
    weaknesses: list[Weakness] | None = None,
    today: date | None = None,
) -> list[Block]:
    """Select consecutive blocks of a single module for today's study session."""
    if not blocks:
        return []

    today_date = today if today is not None else date.today()
    open_weak_skills: set[str] = {
        w.skill_id for w in (weaknesses or []) if w.open
    }

    mod_by_id: dict[str, Module] = {m.id: m for m in modules}
    blocks_by_module: dict[str, list[Block]] = {}
    for b in blocks:
        blocks_by_module.setdefault(b.module_id, []).append(b)
    for mid in blocks_by_module:
        blocks_by_module[mid].sort(key=lambda blk: (blk.seq, blk.id))

    current_sprint = _select_current_sprint(plan, blocks_by_module, today_date)
    if current_sprint is not None and current_sprint.module_ids:
        candidate_mod_ids = list(dict.fromkeys(current_sprint.module_ids))
    elif plan.module_order:
        candidate_mod_ids = list(dict.fromkeys(plan.module_order))
    else:
        candidate_mod_ids = list(dict.fromkeys(m.id for m in modules)) or list(blocks_by_module.keys())

    # Filter to modules that actually have actionable blocks
    actionable_mods = [
        mid
        for mid in candidate_mod_ids
        if any(b.status in ACTIONABLE_STATUSES for b in blocks_by_module.get(mid, []))
    ]
    if not actionable_mods:
        # Fallback across all modules in plan order if current sprint had none
        all_order = list(dict.fromkeys(plan.module_order + [m.id for m in modules] + list(blocks_by_module.keys())))
        actionable_mods = [
            mid
            for mid in all_order
            if any(b.status in ACTIONABLE_STATUSES for b in blocks_by_module.get(mid, []))
        ]
    if not actionable_mods:
        return []

    order_pos: dict[str, int] = {mid: idx for idx, mid in enumerate(plan.module_order)}
    for idx, mid in enumerate(candidate_mod_ids):
        order_pos.setdefault(mid, len(plan.module_order) + idx)

    def _mod_has_open_weakness(mid: str) -> bool:
        m = mod_by_id.get(mid)
        if m is None or not open_weak_skills:
            return False
        return any(s in open_weak_skills for s in m.skills)

    # Set of all modules that still have unfinished blocks
    unfinished_all = {
        mid
        for mid, blks in blocks_by_module.items()
        if any(b.status in ACTIONABLE_STATUSES for b in blks)
    }

    def _mod_Equal_order_rank(mid: str) -> tuple[int, int, int]:
        """Structural order rank before id tie-breaking: (unmet_prereq, not_must, reaches)."""
        m = mod_by_id.get(mid)
        if m is None:
            return (0, 0, 0)
        unmet = 1 if any(d in unfinished_all and d != mid for d in m.depends_on) else 0
        return (unmet, 0 if m.must else 1, int(m.reaches))

    if low_energy:
        todo_candidates: list[Block] = [
            b
            for mid in actionable_mods
            for b in blocks_by_module.get(mid, [])
            if b.status == "todo"
        ]
        if not todo_candidates:
            todo_candidates = [
                b
                for mid in actionable_mods
                for b in blocks_by_module.get(mid, [])
                if b.status in ACTIONABLE_STATUSES
            ]
        if not todo_candidates:
            return []

        todo_candidates.sort(
            key=lambda b: (
                float(b.minutes),
                _mod_Equal_order_rank(b.module_id),
                0 if _mod_has_open_weakness(b.module_id) else 1,
                order_pos.get(b.module_id, 999999),
                b.seq,
                b.id,
            )
        )
        return [todo_candidates[0]]

    # Normal mode: choose ONE module
    # Priority:
    # 1. Has an in_progress block
    # 2. Structural order rank (unmet prerequisites, must vs nice, reaches level)
    # 3. Open weakness on module skills (when modules have equal structural order)
    # 4. Position in plan.module_order / sprint
    def _module_sort_key(mid: str) -> tuple[int, tuple[int, int, int], int, int, str]:
        blks = blocks_by_module.get(mid, [])
        has_in_progress = any(b.status == "in_progress" for b in blks)
        return (
            0 if has_in_progress else 1,
            _mod_Equal_order_rank(mid),
            0 if _mod_has_open_weakness(mid) else 1,
            order_pos.get(mid, 999999),
            mid,
        )

    chosen_mid = min(actionable_mods, key=_module_sort_key)
    mod_blocks = [
        b for b in blocks_by_module.get(chosen_mid, []) if b.status in ACTIONABLE_STATUSES
    ]
    if not mod_blocks:
        return []

    # Start from the first in_progress block if one exists, else from the first todo block
    start_idx = 0
    for idx, b in enumerate(mod_blocks):
        if b.status == "in_progress":
            start_idx = idx
            break
    consecutive_blocks = mod_blocks[start_idx:]

    max_count = _max_blocks_for_budget(minutes)
    picked: list[Block] = []
    used_minutes = 0.0

    for b in consecutive_blocks:
        if len(picked) >= max_count:
            break
        b_min = float(b.minutes)
        if not picked:
            picked.append(b)
            used_minutes += b_min
        elif used_minutes + b_min <= float(minutes) + EPS:
            picked.append(b)
            used_minutes += b_min
        else:
            break

    return picked
