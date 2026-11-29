"""Wave 3 insight routes: posting decoder, progress, module test-out, standing check, and retrieval card."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel

from .. import service
from ..db import Store
from ..jobs import JobQueue, register_handler
from ..models import (
    Attempt,
    DecodedPosting,
    Gap,
    Job,
    Level,
    Module,
    Plan,
    Posting,
    ProgressPoint,
    SkillState,
)
from ..proof.testout import finish_testout, start_testout
from ..providers.base import LLM
from ..views.decoder import decode
from ..views.progress import progress as compute_progress
from ..views.retrieval import retrieval_card

router = APIRouter(prefix="/api")


class TestoutAnswerRequest(BaseModel):
    answer: str


def _handle_testout(
    store: Store,
    llm: LLM,
    payload: dict[str, Any],
    progress: Callable[[str, float], None],
    _submit: Callable[[str, dict[str, Any] | None], Job],
) -> dict[str, Any]:
    """Background job handler for job kind `'testout'`: grade via `proof.grade` then `finish_testout`."""
    module_id = str(payload.get("module_id") or "")
    answer = str(payload.get("answer") or "")
    block_id = str(payload.get("block_id") or "")

    mod = service.store_get(store, "module", module_id, Module)
    if mod is None:
        raise ValueError(f"Module {module_id} not found")

    block = start_testout(store, module_id)
    if block is None and block_id:
        from ..models import Block

        block = service.store_get(store, "block", block_id, Block)
    if block is None:
        raise ValueError(f"No blocks found for module {module_id}")

    progress("Grading your test-out answer", 0.3)
    proof_grade = service._import("sidequest.proof.grade")
    attempt: Attempt = proof_grade.grade(llm, block, answer)
    store.put("attempt", attempt.id, attempt)

    progress("Applying test-out results", 0.75)
    updated_states = finish_testout(store, module_id, attempt)

    from ..models import Block

    latest_block = service.store_get(store, "block", block.id, Block) or block
    progress("Test-out complete", 1.0)
    return {
        "module_id": module_id,
        "passed": attempt.passed,
        "attempt": attempt.model_dump(mode="json"),
        "block": latest_block.model_dump(mode="json"),
        "skills": [s.model_dump(mode="json") for s in updated_states if s.skill_id in mod.skills],
    }


register_handler("testout", _handle_testout)


def _standing_module_ids(store: Store) -> list[str]:
    """Return must-have module IDs for the 3 must skills the user rates highest."""
    modules = service.store_all(store, "module", Module)
    states = service.store_all(store, "skill_state", SkillState)
    postings = service.store_all(store, "posting", Posting)
    gaps = service.store_all(store, "gap", Gap)

    must_modules = [m for m in modules if m.must]
    if not must_modules:
        return []

    plan_ver = service.store_kv_get(store, "plan_version")
    plan = service.store_get(store, "plan", str(plan_ver), Plan) if plan_ver is not None else None
    order_rank: dict[str, int] = (
        {mid: idx for idx, mid in enumerate(plan.module_order)}
        if plan is not None
        else {m.id: idx for idx, m in enumerate(must_modules)}
    )
    ordered_must_modules = sorted(
        must_modules,
        key=lambda m: (order_rank.get(m.id, 999_999), m.id),
    )

    # Identify must skills from postings, gaps, and must-have modules.
    posting_must_skills: set[str] = set()
    posting_all_skills: set[str] = set()
    posting_counts: dict[str, int] = {}
    for p in postings:
        seen_in_p: set[str] = set()
        for req in p.requirements:
            if not req.skill_id:
                continue
            posting_all_skills.add(req.skill_id)
            if req.skill_id not in seen_in_p:
                seen_in_p.add(req.skill_id)
                posting_counts[req.skill_id] = posting_counts.get(req.skill_id, 0) + 1
            if req.kind == "must":
                posting_must_skills.add(req.skill_id)

    gap_must_skills: set[str] = {g.skill_id for g in gaps if g.must}
    gap_all_skills: set[str] = {g.skill_id for g in gaps}
    for g in gaps:
        if g.skill_id not in posting_counts:
            posting_counts[g.skill_id] = g.posting_count

    modules_by_skill: dict[str, list[Module]] = {}
    for mod in ordered_must_modules:
        for sid in mod.skills:
            modules_by_skill.setdefault(sid, []).append(mod)

    candidate_skills: list[str] = []
    for sid in modules_by_skill:
        if sid in posting_must_skills or sid in gap_must_skills:
            candidate_skills.append(sid)
        elif sid not in posting_all_skills and sid not in gap_all_skills:
            # No posting or gap explicitly marked this skill as nice-only; module.must is True.
            candidate_skills.append(sid)

    if not candidate_skills:
        candidate_skills = list(modules_by_skill.keys())

    state_by_id = {st.skill_id: st for st in states}

    def _skill_sort_key(sid: str) -> tuple[int, int, int, int, str]:
        st = state_by_id.get(sid)
        level_val = int(st.level) if st is not None else int(Level.NEW)
        unproven_prio = 1 if (st is None or st.status == "self_assessed") else 0
        freq = posting_counts.get(sid, 0)
        first_mod_rank = min(
            (order_rank.get(m.id, 999_999) for m in modules_by_skill.get(sid, [])),
            default=999_999,
        )
        return (-level_val, -unproven_prio, -freq, first_mod_rank, sid)

    top_skills = sorted(candidate_skills, key=_skill_sort_key)[:3]

    selected_module_ids: list[str] = []
    for sid in top_skills:
        for mod in modules_by_skill.get(sid, []):
            if mod.id not in selected_module_ids:
                selected_module_ids.append(mod.id)
                break

    return selected_module_ids


@router.get("/postings/decoded", response_model=list[DecodedPosting])
def get_decoded_postings(request: Request) -> list[DecodedPosting]:
    store: Store = request.app.state.store
    return decode(store)


@router.get("/progress", response_model=list[ProgressPoint])
def get_progress(
    request: Request,
    today: date | None = Query(default=None),
) -> list[ProgressPoint]:
    store: Store = request.app.state.store
    return compute_progress(store, today or date.today())


@router.post("/modules/{module_id}/testout")
def post_module_testout(module_id: str, request: Request) -> dict[str, Any]:
    store: Store = request.app.state.store
    jobs: JobQueue = request.app.state.jobs

    mod = service.store_get(store, "module", module_id, Module)
    if mod is None:
        raise HTTPException(status_code=404, detail=f"Module '{module_id}' not found")

    block = start_testout(store, module_id)
    if block is not None:
        return {"block": block.model_dump(mode="json")}

    job = jobs.submit("generate_module", {"module_id": module_id})
    return {"job": job.model_dump(mode="json")}


@router.post("/modules/{module_id}/testout/answer", response_model=Job)
def post_module_testout_answer(
    module_id: str,
    body: TestoutAnswerRequest,
    request: Request,
) -> Job:
    store: Store = request.app.state.store
    jobs: JobQueue = request.app.state.jobs

    if not body.answer.strip():
        raise HTTPException(status_code=400, detail="Answer cannot be empty")

    mod = service.store_get(store, "module", module_id, Module)
    if mod is None:
        raise HTTPException(status_code=404, detail=f"Module '{module_id}' not found")

    block = start_testout(store, module_id)
    if block is None:
        raise HTTPException(
            status_code=400,
            detail=f"Blocks for module '{module_id}' have not been generated yet",
        )

    return jobs.submit(
        "testout",
        {
            "module_id": module_id,
            "block_id": block.id,
            "answer": body.answer,
        },
    )


@router.post("/standing")
def post_standing(request: Request) -> dict[str, list[str]]:
    store: Store = request.app.state.store
    return {"module_ids": _standing_module_ids(store)}


@router.get("/retrieval")
def get_retrieval(
    request: Request,
    today: date | None = Query(default=None),
) -> dict[str, Any] | None:
    store: Store = request.app.state.store
    return retrieval_card(store, today or date.today())


@router.get("/market")
def market_check(request: Request) -> dict[str, Any]:
    """What the market check found for the person's target role (extra postings read, extra skills counted)."""
    store = request.app.state.store
    return service.store_kv_get(store, "market_check", {"role": "", "postings": 0, "sources": [], "added_skills": []})
