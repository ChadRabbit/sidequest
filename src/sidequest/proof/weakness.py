"""Weakness tag creation from failed must-criteria and closure on passing attempts."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

from ..models import Attempt, Block, Module, Weakness


def _norm_text(text: str) -> str:
    return " ".join(text.split()).lower()


def record(attempt: Attempt, block: Block, module: Module) -> list[Weakness]:
    """Create one open `Weakness` per unmet `must` criterion on `block.rubric`."""
    met_ids = {r.criterion_id for r in attempt.results if r.met}
    skill_id = module.skills[0] if module.skills else ""
    created_at = datetime.now(UTC)

    weaknesses: list[Weakness] = []
    for crit in block.rubric.criteria:
        if not crit.must:
            continue
        if crit.id in met_ids:
            continue
        weaknesses.append(
            Weakness(
                id=uuid.uuid4().hex,
                skill_id=skill_id,
                text=crit.text,
                block_id=block.id,
                open=True,
                created_at=created_at,
            )
        )
    return weaknesses


def _resolve_target_skills(
    weaknesses: Sequence[Weakness],
    block: Block,
    attempt: Attempt,
    module: Module | Sequence[Module] | None,
) -> set[str]:
    if isinstance(module, Module):
        if module.id == block.module_id or not module.id:
            return set(module.skills)
    elif module is not None:
        matched = next((m for m in module if m.id == block.module_id), None)
        if matched is not None:
            return set(matched.skills)

    block_skills = getattr(block, "skills", None)
    if isinstance(block_skills, (list, tuple, set)) and block_skills:
        return {str(s) for s in block_skills}
    block_skill_id = getattr(block, "skill_id", None)
    if isinstance(block_skill_id, str) and block_skill_id:
        return {block_skill_id}

    block_ids = {block.id, attempt.block_id}
    return {w.skill_id for w in weaknesses if w.block_id in block_ids and w.skill_id}


def close_passed(
    weaknesses: Sequence[Weakness],
    attempt: Attempt,
    block: Block,
    module: Module | Sequence[Module] | None = None,
) -> list[Weakness]:
    """Close open weaknesses when an attempt passes a block of the same module/skill.

    Closes:
    - Any open weakness for this block (`w.block_id == block.id`).
    - Any open weakness of the same skill whose text matches a criterion met in `attempt`.
    """
    copied = [w.model_copy(deep=True) for w in weaknesses]
    if not attempt.passed:
        return copied

    met_ids = {r.criterion_id for r in attempt.results if r.met}
    if met_ids:
        met_texts = {
            _norm_text(c.text)
            for c in block.rubric.criteria
            if c.id in met_ids
        }
    else:
        met_texts = {
            _norm_text(c.text)
            for c in block.rubric.criteria
            if c.must
        }

    target_skills = _resolve_target_skills(copied, block, attempt, module)
    this_block_ids = {block.id, attempt.block_id}

    updated: list[Weakness] = []
    for w in copied:
        if not w.open:
            updated.append(w)
            continue

        for_this_block = w.block_id in this_block_ids
        same_skill = (not target_skills) or (w.skill_id in target_skills)
        text_matches_met = _norm_text(w.text) in met_texts

        if for_this_block or (same_skill and text_matches_met):
            updated.append(w.model_copy(update={"open": False}))
        else:
            updated.append(w)

    return updated
