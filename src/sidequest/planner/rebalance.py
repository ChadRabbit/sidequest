"""Rebalance unfinished modules and blocks from past sprints into sprints from the current week on."""

from __future__ import annotations

from datetime import date, timedelta

from ..models import Block, Plan, Sprint


def _monday_of(d: date) -> date:
    return d - timedelta(days=d.weekday())


def rebalance(
    plan: Plan,
    today: date,
    blocks: list[Block] | None = None,
) -> Plan:
    """Move unfinished modules and blocks of sprints that ended before today into
    sprints from the current week on, preserving order and deleting nothing.
    Only the current sprint has locked=True.
    """
    if not plan.sprints:
        return plan.model_copy(deep=True)

    # Determine finished blocks and finished modules if `blocks` is provided
    finished_block_ids: set[str] = set()
    finished_module_ids: set[str] = set()
    if blocks:
        by_mod: dict[str, list[Block]] = {}
        for b in blocks:
            by_mod.setdefault(b.module_id, []).append(b)
            if b.status == "passed":
                finished_block_ids.add(b.id)
        for mid, m_blocks in by_mod.items():
            if m_blocks and all(b.status == "passed" for b in m_blocks):
                finished_module_ids.add(mid)

    order_rank: dict[str, int] = {mid: idx for idx, mid in enumerate(plan.module_order)}

    sprints = [s.model_copy(deep=True) for s in sorted(plan.sprints, key=lambda sp: sp.index)]
    past_sprints = [s for s in sprints if s.end < today]
    active_sprints = [s for s in sprints if s.end >= today]

    carried_modules: list[str] = []
    carried_blocks: list[str] = []

    for s in past_sprints:
        kept_mods: list[str] = []
        for mid in s.module_ids:
            if mid in finished_module_ids:
                kept_mods.append(mid)
            else:
                if mid not in carried_modules:
                    carried_modules.append(mid)
        s.module_ids = kept_mods

        kept_blks: list[str] = []
        for bid in s.block_ids:
            if bid in finished_block_ids:
                kept_blks.append(bid)
            else:
                if bid not in carried_blocks:
                    carried_blocks.append(bid)
        s.block_ids = kept_blks
        s.locked = False

    # Ensure there is a sprint for the current week if active_sprints is empty or starts after today
    curr_monday = _monday_of(today)
    curr_sunday = curr_monday + timedelta(days=6)
    has_current_sprint = any(s.start <= today <= s.end for s in active_sprints)

    if not active_sprints:
        next_idx = (past_sprints[-1].index + 1) if past_sprints else 1
        active_sprints.append(
            Sprint(
                index=next_idx,
                start=curr_monday,
                end=curr_sunday,
                module_ids=[],
                block_ids=[],
                locked=True,
            )
        )
    elif not has_current_sprint and active_sprints[0].start > today:
        active_sprints.insert(
            0,
            Sprint(
                index=active_sprints[0].index,
                start=curr_monday,
                end=curr_sunday,
                module_ids=[],
                block_ids=[],
                locked=True,
            ),
        )
        for offset, s in enumerate(active_sprints):
            s.index = ((past_sprints[-1].index + 1) if past_sprints else 1) + offset

    # Move carried modules and blocks into the first active sprint (from the current week on), keeping order
    target = active_sprints[0]
    combined_mods: list[str] = []
    for mid in carried_modules + target.module_ids:
        if mid not in combined_mods:
            combined_mods.append(mid)

    # Sort combined_mods according to plan.module_order while keeping relative order of unknown ids
    fallback_pos = {mid: i for i, mid in enumerate(combined_mods)}
    combined_mods.sort(key=lambda mid: (order_rank.get(mid, len(order_rank) + fallback_pos[mid])))
    target.module_ids = combined_mods

    combined_blocks: list[str] = []
    for bid in carried_blocks + target.block_ids:
        if bid not in combined_blocks:
            combined_blocks.append(bid)
    target.block_ids = combined_blocks

    # Set locked=True ONLY on the current sprint (containing today; or first active sprint if none contains today)
    current_set = False
    for s in active_sprints:
        if s.start <= today <= s.end and not current_set:
            s.locked = True
            current_set = True
        else:
            s.locked = False
    if not current_set and active_sprints:
        active_sprints[0].locked = True

    all_sprints = past_sprints + active_sprints
    return plan.model_copy(update={"sprints": all_sprints})
