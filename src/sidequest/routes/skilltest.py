"""Skill Test routes and background job handlers for adaptive 20-question skill tests."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from .. import service
from ..db import Store, now
from ..models import Job
from ..jobs import JobQueue, register_handler
from ..proof.skilltest import (
    MAX_ANSWER_CHARS,
    TOTAL_TURNS,
    SkillTest,
    SkillTestListResponse,
    SkillTestView,
    Turn,
    finalize_test,
    generate_question,
    grade_answer,
    initial_difficulty,
    plan_concepts,
    resolve_skill_context,
    to_skill_test_view,
    to_summary,
)
from ..providers.base import LLM

router = APIRouter(prefix="/api")


class StartSkillTestRequest(BaseModel):
    skill_id: str
    force_new: bool = False


class AnswerSkillTestRequest(BaseModel):
    turn_index: int
    answer: str


def _handle_skill_test_step(
    store: Store,
    llm: LLM,
    payload: dict[str, Any],
    progress: Callable[[str, float], None],
    _submit: Callable[[str, dict[str, Any] | None], Job],
) -> dict[str, Any]:
    """Background handler for `'skill_test_step'`: initialize test/Q1 or grade turn N and generate Q(N+1)."""
    action = str(payload.get("action") or "answer")
    test_id = str(payload.get("test_id") or "")
    test = service.store_get(store, "skill_test", test_id, SkillTest)
    if test is None:
        raise ValueError(f"Skill test '{test_id}' not found")
    if test.status != "active":
        raise ValueError(f"Skill test '{test_id}' is '{test.status}', not active")

    if action == "start":
        ctx = resolve_skill_context(store, test.skill_id)
        if ctx is None:
            raise ValueError(f"Skill '{test.skill_id}' not found")

        if not test.concepts:
            progress("Planning concepts for skill test", 0.35)
            concepts = plan_concepts(llm, ctx)
            test = test.model_copy(update={"concepts": concepts, "updated_at": now()})
            store.put("skill_test", test.id, test)

        if not test.turns:
            progress("Generating opening question", 0.75)
            start_d = initial_difficulty(store, test.skill_id)
            q1 = generate_question(llm, test, start_difficulty=start_d)
            test = test.model_copy(
                update={
                    "turns": [Turn(index=0, question=q1)],
                    "current_index": 0,
                    "updated_at": now(),
                }
            )
            store.put("skill_test", test.id, test)

        progress("Skill test ready", 1.0)
        return {
            "test_id": test.id,
            "skill_id": test.skill_id,
            "test": to_skill_test_view(test).model_dump(mode="json"),
        }

    turn_index = int(payload.get("turn_index", -1))
    if turn_index < 0 or turn_index >= len(test.turns):
        raise ValueError(f"Turn index {turn_index} out of range for skill test '{test_id}'")

    raw_answer = str(payload.get("answer") or "").strip()
    turn = test.turns[turn_index]
    if turn.answer is None:
        if not raw_answer:
            raise ValueError(f"Missing answer for turn {turn_index}")
        turn = turn.model_copy(update={"answer": raw_answer, "answered_at": now()})
        turns = list(test.turns)
        turns[turn_index] = turn
        test = test.model_copy(update={"turns": turns, "updated_at": now()})
        store.put("skill_test", test.id, test)

    if turn.verdict is None:
        progress(f"Grading answer {turn_index + 1} of {TOTAL_TURNS}", 0.35)
        verdict = grade_answer(llm, turn.question, turn.answer or raw_answer)
        turn = turn.model_copy(update={"verdict": verdict})
        turns = list(test.turns)
        turns[turn_index] = turn
        test = test.model_copy(update={"turns": turns, "updated_at": now()})
        store.put("skill_test", test.id, test)

    if len(test.turns) <= turn_index + 1 and turn_index + 1 < TOTAL_TURNS:
        progress(f"Preparing question {turn_index + 2} of {TOTAL_TURNS}", 0.75)
        start_d = initial_difficulty(store, test.skill_id)
        next_q = generate_question(llm, test, start_difficulty=start_d)
        turns = [*test.turns, Turn(index=turn_index + 1, question=next_q)]
        test = test.model_copy(
            update={
                "turns": turns,
                "current_index": turn_index + 1,
                "updated_at": now(),
            }
        )
        store.put("skill_test", test.id, test)

    progress("Question ready", 1.0)
    return {
        "test_id": test.id,
        "skill_id": test.skill_id,
        "turn_index": turn_index,
        "test": to_skill_test_view(test).model_dump(mode="json"),
    }


def _handle_skill_test_finish(
    store: Store,
    llm: LLM,
    payload: dict[str, Any],
    progress: Callable[[str, float], None],
    _submit: Callable[[str, dict[str, Any] | None], Job],
) -> dict[str, Any]:
    """Background handler for `'skill_test_finish'`: grade turn 20, run rescue, build report, and update proof."""
    test_id = str(payload.get("test_id") or "")
    test = service.store_get(store, "skill_test", test_id, SkillTest)
    if test is None:
        raise ValueError(f"Skill test '{test_id}' not found")
    if test.status == "completed" and test.report is not None:
        return {
            "test_id": test.id,
            "skill_id": test.skill_id,
            "test": to_skill_test_view(test).model_dump(mode="json"),
        }
    if test.status != "active":
        raise ValueError(f"Skill test '{test_id}' is '{test.status}', not active")

    turn_index = int(payload.get("turn_index", TOTAL_TURNS - 1))
    if turn_index < 0 or turn_index >= len(test.turns):
        raise ValueError(f"Turn index {turn_index} out of range for skill test '{test_id}'")

    raw_answer = str(payload.get("answer") or "").strip()
    turn = test.turns[turn_index]
    if turn.answer is None:
        if not raw_answer:
            raise ValueError(f"Missing answer for final turn {turn_index}")
        turn = turn.model_copy(update={"answer": raw_answer, "answered_at": now()})
        turns = list(test.turns)
        turns[turn_index] = turn
        test = test.model_copy(update={"turns": turns, "updated_at": now()})
        store.put("skill_test", test.id, test)

    if turn.verdict is None:
        progress(f"Grading final answer {turn_index + 1} of {TOTAL_TURNS}", 0.25)
        verdict = grade_answer(llm, turn.question, turn.answer or raw_answer)
        turn = turn.model_copy(update={"verdict": verdict})
        turns = list(test.turns)
        turns[turn_index] = turn
        test = test.model_copy(update={"turns": turns, "updated_at": now()})
        store.put("skill_test", test.id, test)

    progress("Computing skill test report and recommendations", 0.65)
    completed_test, _attempt, _weaknesses, _state = finalize_test(store, llm, test)
    progress("Skill test complete", 1.0)
    return {
        "test_id": completed_test.id,
        "skill_id": completed_test.skill_id,
        "test": to_skill_test_view(completed_test).model_dump(mode="json"),
    }


register_handler("skill_test_step", _handle_skill_test_step)
register_handler("skill_test_finish", _handle_skill_test_finish)


@router.get("/skill-tests", response_model=SkillTestListResponse)
def list_skill_tests(
    request: Request,
    skill_id: str | None = Query(default=None),
) -> SkillTestListResponse:
    store: Store = request.app.state.store
    all_tests = service.store_all(store, "skill_test", SkillTest)
    clean_skill = (skill_id or "").strip()
    tests = [t for t in all_tests if t.skill_id == clean_skill] if clean_skill else all_tests

    active_tests = sorted(
        (t for t in tests if t.status == "active"),
        key=lambda t: (t.updated_at, t.created_at),
        reverse=True,
    )
    active = to_skill_test_view(active_tests[0]) if active_tests else None
    finished = sorted(
        (t for t in tests if t.status != "active"),
        key=lambda t: (t.updated_at, t.created_at),
        reverse=True,
    )
    return SkillTestListResponse(
        active=active,
        history=[to_summary(t) for t in finished],
    )


@router.post("/skill-tests", response_model=Job, status_code=202)
def start_skill_test(body: StartSkillTestRequest, request: Request) -> Job | JSONResponse:
    store: Store = request.app.state.store
    jobs: JobQueue = request.app.state.jobs

    skill_id = (body.skill_id or "").strip()
    if not skill_id:
        raise HTTPException(status_code=422, detail="skill_id is required")

    ctx = resolve_skill_context(store, skill_id)
    if ctx is None:
        raise HTTPException(status_code=404, detail=f"Skill '{skill_id}' not found")

    existing_active = sorted(
        (
            t for t in service.store_all(store, "skill_test", SkillTest)
            if t.skill_id == skill_id and t.status == "active"
        ),
        key=lambda t: (t.updated_at, t.created_at),
        reverse=True,
    )
    if existing_active and not body.force_new:
        return JSONResponse(
            status_code=409,
            content={
                "active_test_id": existing_active[0].id,
                "detail": f"An active skill test already exists for '{skill_id}'.",
            },
        )

    ts = now()
    for prior in existing_active:
        abandoned = prior.model_copy(update={"status": "abandoned", "updated_at": ts})
        store.put("skill_test", abandoned.id, abandoned)

    test = SkillTest(
        id=f"stest_{uuid.uuid4().hex[:12]}",
        skill_id=ctx.skill_id,
        skill_name=ctx.skill_name,
        grounded=ctx.grounded,
        proof_label=ctx.proof_label,
        status="active",
        concepts=[],
        turns=[],
        current_index=0,
        report=None,
        warning=ctx.warning,
        created_at=ts,
        updated_at=ts,
    )
    store.put("skill_test", test.id, test)
    return jobs.submit(
        "skill_test_step",
        {"action": "start", "test_id": test.id, "skill_id": ctx.skill_id},
    )


@router.get("/skill-tests/{test_id}", response_model=SkillTestView)
def get_skill_test(test_id: str, request: Request) -> SkillTestView:
    store: Store = request.app.state.store
    test = service.store_get(store, "skill_test", test_id, SkillTest)
    if test is None:
        raise HTTPException(status_code=404, detail=f"Skill test '{test_id}' not found")
    return to_skill_test_view(test)


@router.post("/skill-tests/{test_id}/answer", response_model=Job, status_code=202)
def answer_skill_test(
    test_id: str,
    body: AnswerSkillTestRequest,
    request: Request,
) -> Job | JSONResponse:
    store: Store = request.app.state.store
    jobs: JobQueue = request.app.state.jobs

    test = service.store_get(store, "skill_test", test_id, SkillTest)
    if test is None:
        raise HTTPException(status_code=404, detail=f"Skill test '{test_id}' not found")

    trimmed = (body.answer or "").strip()
    if not (1 <= len(trimmed) <= MAX_ANSWER_CHARS):
        raise HTTPException(
            status_code=422,
            detail=f"Answer must be between 1 and {MAX_ANSWER_CHARS} characters.",
        )

    if test.status != "active":
        raise HTTPException(
            status_code=409,
            detail=f"Skill test '{test_id}' is '{test.status}', not active.",
        )

    if body.turn_index != test.current_index or body.turn_index < 0 or body.turn_index >= len(test.turns):
        return JSONResponse(
            status_code=409,
            content={
                "detail": f"Stale turn_index {body.turn_index}; expected {test.current_index}.",
                "current_index": test.current_index,
            },
        )

    in_flight = any(
        j.kind in ("skill_test_step", "skill_test_finish")
        and j.status in ("queued", "running")
        and j.payload.get("test_id") == test_id
        and j.payload.get("turn_index") == body.turn_index
        for j in service.store_all(store, "job", Job)
    )
    if in_flight:
        return JSONResponse(
            status_code=409,
            content={
                "detail": f"Turn {body.turn_index} is already being processed.",
                "current_index": test.current_index,
            },
        )

    # Persist the answer immediately before submitting/grading so provider errors never lose user input.
    target_turn = test.turns[body.turn_index]
    if target_turn.verdict is None:
        updated_turn = target_turn.model_copy(update={"answer": trimmed, "answered_at": now()})
        turns = list(test.turns)
        turns[body.turn_index] = updated_turn
        test = test.model_copy(update={"turns": turns, "updated_at": now()})
        store.put("skill_test", test.id, test)

    if body.turn_index == TOTAL_TURNS - 1:
        return jobs.submit(
            "skill_test_finish",
            {"test_id": test.id, "turn_index": body.turn_index, "answer": trimmed},
        )
    return jobs.submit(
        "skill_test_step",
        {"action": "answer", "test_id": test.id, "turn_index": body.turn_index, "answer": trimmed},
    )


@router.delete("/skill-tests/{test_id}", status_code=204)
def abandon_skill_test(test_id: str, request: Request) -> Response:
    store: Store = request.app.state.store
    test = service.store_get(store, "skill_test", test_id, SkillTest)
    if test is None:
        raise HTTPException(status_code=404, detail=f"Skill test '{test_id}' not found")
    if test.status == "completed":
        raise HTTPException(
            status_code=409,
            detail=f"Skill test '{test_id}' is already completed and cannot be abandoned.",
        )
    if test.status == "active":
        updated = test.model_copy(update={"status": "abandoned", "updated_at": now()})
        store.put("skill_test", updated.id, updated)
    return Response(status_code=204)
