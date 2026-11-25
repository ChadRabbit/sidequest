"""Module test-out selection and completion handler."""

from __future__ import annotations

from .. import service
from ..db import Store
from ..models import Attempt, Block, Level, Module, ProofStatus, SkillState, Weakness
from . import skills as proof_skills
from . import weakness as proof_weakness


def start_testout(store: Store, module_id: str) -> Block | None:
    """Choose the module's last grounded block, else its last block; return None if no blocks exist."""
    blocks = [
        b
        for b in service.store_all(store, "block", Block)
        if b.module_id == module_id
    ]
    if not blocks:
        return None

    blocks.sort(key=lambda b: (b.seq, b.id))
    grounded = [b for b in blocks if b.grounded]
    if grounded:
        return grounded[-1]
    return blocks[-1]


def finish_testout(store: Store, module_id: str, attempt: Attempt) -> list[SkillState]:
    """Complete a module test-out attempt.

    When `attempt.passed` is True:
    - Marks every block of `module_id` as `'passed'`.
    - Applies skill progression via `proof.skills` rules (`'defended'` if grounded else `'self_check'`).
    - Records evidence `'Tested out of <module>'` on each skill covered by the module.
    """
    store.put("attempt", attempt.id, attempt)

    module = service.store_get(store, "module", module_id, Module)
    all_blocks = service.store_all(store, "block", Block)
    mod_blocks = [b for b in all_blocks if b.module_id == module_id]
    mod_blocks.sort(key=lambda b: (b.seq, b.id))

    states = service.store_all(store, "skill_state", SkillState)
    if not attempt.passed:
        return states

    updated_mod_blocks: list[Block] = []
    for blk in mod_blocks:
        inc = 1 if blk.id == attempt.block_id else 0
        passed_blk = blk.model_copy(
            update={
                "status": "passed",
                "attempts": blk.attempts + inc,
            }
        )
        store.put("block", passed_blk.id, passed_blk)
        updated_mod_blocks.append(passed_blk)

    testout_block = next(
        (b for b in updated_mod_blocks if b.id == attempt.block_id),
        None,
    )
    if testout_block is None and updated_mod_blocks:
        grounded = [b for b in updated_mod_blocks if b.grounded]
        testout_block = grounded[-1] if grounded else updated_mod_blocks[-1]

    if module is None:
        return states

    # Close any open weaknesses covered by the passed test-out attempt
    existing_weaknesses = service.store_all(store, "weakness", Weakness)
    if existing_weaknesses and testout_block is not None:
        for w in proof_weakness.close_passed(existing_weaknesses, attempt, testout_block, module=module):
            store.put("weakness", w.id, w)

    # Apply proof.skills progression rules using the test-out block's grounded status
    if testout_block is not None:
        promoted = proof_skills.apply_attempt(states, testout_block, attempt, [module])
    else:
        synthetic_blk = Block(
            id=attempt.block_id or f"testout_{module.id}",
            module_id=module.id,
            seq=0,
            title=module.title,
            url="",
            minutes=20.0,
            prompt="",
            rubric={"criteria": []},  # type: ignore[arg-type]
            grounded=True,
            status="passed",
        )
        promoted = proof_skills.apply_attempt(states, synthetic_blk, attempt, [module])

    module_label = module.title.strip() or module.id
    testout_evidence = f"Tested out of {module_label}"
    generic_prefix = f"Passed {module.title} ("
    target_skills = set(module.skills)

    final_states: list[SkillState] = []
    for st in promoted:
        if st.skill_id in target_skills:
            cleaned_evidence = [
                ev for ev in st.evidence if not ev.startswith(generic_prefix)
            ]
            if testout_evidence not in cleaned_evidence:
                cleaned_evidence.append(testout_evidence)
            st = st.model_copy(update={"evidence": cleaned_evidence})
        store.put("skill_state", st.skill_id, st)
        final_states.append(st)

    if module.status != "ready":
        store.put("module", module.id, module.model_copy(update={"status": "ready", "error": ""}))

    return final_states
