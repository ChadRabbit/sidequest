"""Skill state progression from completed module blocks."""

from __future__ import annotations

from collections.abc import Sequence

from ..models import Attempt, Block, Level, Module, ProofStatus, SkillState

_STATUS_RANK: dict[ProofStatus, int] = {
    "self_assessed": 0,
    "self_check": 1,
    "defended": 2,
    "artifact_backed": 3,
}


def _higher_status(current: ProofStatus, candidate: ProofStatus) -> ProofStatus:
    """Return the higher proof status without ever downgrading `defended` or `artifact_backed`."""
    if _STATUS_RANK[candidate] > _STATUS_RANK[current]:
        return candidate
    return current


def _higher_level(current: Level, candidate: Level) -> Level:
    """Return the higher skill level without ever lowering an existing level."""
    return Level(max(int(current), int(candidate)))


def _resolve_blocks_and_target(
    block: Block | Sequence[Block],
    attempt: Attempt,
    blocks: Sequence[Block] | None,
) -> tuple[Block | None, list[Block]]:
    if isinstance(block, Block):
        target = block
        pool = list(blocks) if blocks is not None else [block]
        if all(b.id != target.id for b in pool):
            pool.append(target)
        return target, pool

    pool = list(block)
    if blocks is not None:
        seen = {b.id for b in pool}
        for b in blocks:
            if b.id not in seen:
                pool.append(b)
                seen.add(b.id)
    target = next((b for b in pool if b.id == attempt.block_id), pool[0] if pool else None)
    return target, pool


def _resolve_module(modules: Sequence[Module] | Module, module_id: str) -> Module | None:
    if isinstance(modules, Module):
        return modules if modules.id == module_id else None
    return next((m for m in modules if m.id == module_id), None)


def apply_attempt(
    states: Sequence[SkillState],
    block: Block | Sequence[Block],
    attempt: Attempt,
    modules: Sequence[Module] | Module,
    blocks: Sequence[Block] | None = None,
) -> list[SkillState]:
    """Promote module skills once all blocks of the module are passed.

    - Never lowers an existing `Level`.
    - Sets status to `'defended'` if every block in the module is grounded, else `'self_check'`.
    - Never downgrades `'defended'` or `'artifact_backed'`.
    - Appends evidence line `'Passed <module title> (<n> blocks)'`.
    """
    copied_states = [s.model_copy(deep=True) for s in states]
    if not attempt.passed:
        return copied_states

    target_block, pool = _resolve_blocks_and_target(block, attempt, blocks)
    if target_block is None:
        return copied_states

    module = _resolve_module(modules, target_block.module_id)
    if module is None:
        return copied_states

    extra_blocks = getattr(module, "blocks", None)
    if blocks is None and isinstance(block, Block) and isinstance(extra_blocks, (list, tuple)):
        seen_ids = {b.id for b in pool}
        for b in extra_blocks:
            if isinstance(b, Block) and b.id not in seen_ids:
                pool.append(b)
                seen_ids.add(b.id)

    module_blocks = [b for b in pool if b.module_id == module.id]
    if not module_blocks:
        return copied_states

    passed_ids = {target_block.id, attempt.block_id}
    all_passed = all(
        b.status == "passed" or b.id in passed_ids
        for b in module_blocks
    )
    if not all_passed:
        return copied_states

    all_grounded = all(b.grounded for b in module_blocks)
    candidate_status: ProofStatus = "defended" if all_grounded else "self_check"
    evidence_line = f"Passed {module.title} ({len(module_blocks)} blocks)"

    target_skill_ids = set(module.skills)
    seen_skill_ids: set[str] = set()
    updated: list[SkillState] = []

    for st in copied_states:
        if st.skill_id not in target_skill_ids:
            updated.append(st)
            continue
        seen_skill_ids.add(st.skill_id)
        new_level = _higher_level(st.level, module.reaches)
        new_status = _higher_status(st.status, candidate_status)
        new_evidence = list(st.evidence)
        if evidence_line not in new_evidence:
            new_evidence.append(evidence_line)
        updated.append(
            st.model_copy(
                update={
                    "level": new_level,
                    "status": new_status,
                    "evidence": new_evidence,
                }
            )
        )

    for skill_id in module.skills:
        if skill_id not in seen_skill_ids:
            updated.append(
                SkillState(
                    skill_id=skill_id,
                    name=skill_id,
                    level=module.reaches,
                    status=candidate_status,
                    evidence=[evidence_line],
                )
            )
            seen_skill_ids.add(skill_id)

    return updated
