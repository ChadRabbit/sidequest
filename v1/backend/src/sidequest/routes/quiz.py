"""FastAPI router for quizzes and spaced-repetition review cards."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..agents import quiz
from ..llm import LLMError, for_agent
from ..pipeline import open_db

router = APIRouter(prefix="/api/quiz", tags=["quiz"])


class MakeQuizIn(BaseModel):
    source: str
    skill: str | None = None
    subject_text: str | None = None


class AttemptIn(BaseModel):
    answers: list[str]


class CardAnswerIn(BaseModel):
    answer: str


@router.post("/make")
def make_quiz_route(body: MakeQuizIn) -> dict:
    db, settings = open_db()
    llm = for_agent(settings, "quiz")
    try:
        created = quiz.make_quiz(
            db,
            llm,
            source=body.source,
            subject_text=body.subject_text,
            skill=body.skill,
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except LLMError as e:
        raise HTTPException(status_code=502, detail=str(e)) from e
    sanitized = quiz.get_quiz(db, created["id"], include_answer_key=False)
    return sanitized or created


@router.get("/cards/due")
def get_due_cards(today: str | None = None) -> list[dict]:
    db, _ = open_db()
    return quiz.due_cards(db, today=today)


@router.post("/cards/{card_id}/answer")
def answer_review_card(card_id: int, body: CardAnswerIn) -> dict:
    db, settings = open_db()
    llm = for_agent(settings, "quiz")
    try:
        return quiz.answer_card(db, llm, card_id, body.answer)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except LLMError as e:
        raise HTTPException(status_code=502, detail=str(e)) from e


@router.get("/{quiz_id}")
def get_quiz_route(quiz_id: int) -> dict:
    db, _ = open_db()
    q = quiz.get_quiz(db, quiz_id, include_answer_key=False)
    if not q:
        raise HTTPException(status_code=404, detail=f"quiz {quiz_id} not found")
    return q


@router.post("/{quiz_id}/attempt")
def attempt_quiz_route(quiz_id: int, body: AttemptIn) -> dict:
    db, settings = open_db()
    llm = for_agent(settings, "quiz")
    try:
        return quiz.grade(db, llm, quiz_id, body.answers)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except LLMError as e:
        raise HTTPException(status_code=502, detail=str(e)) from e
