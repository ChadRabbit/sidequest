"""Quizzes, short-answer rubric grading, and spaced-repetition review cards."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, date, datetime, timedelta
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator

from ..config import Settings
from ..db import DB, now
from ..llm import LLM, for_agent

INTERVALS: tuple[int, ...] = (1, 3, 7, 16, 35, 70)
PASS_THRESHOLD: float = 0.7

SCHEMA = """
CREATE TABLE IF NOT EXISTS quizzes (
  id INTEGER PRIMARY KEY,
  subject TEXT,
  source TEXT,
  skill TEXT,
  questions TEXT,
  created_at TEXT
);
CREATE TABLE IF NOT EXISTS quiz_attempts (
  id INTEGER PRIMARY KEY,
  quiz_id INTEGER,
  answers TEXT,
  scores TEXT,
  total REAL,
  passed INTEGER,
  feedback_md TEXT,
  at TEXT
);
CREATE TABLE IF NOT EXISTS review_cards (
  id INTEGER PRIMARY KEY,
  skill TEXT,
  question TEXT,
  answer_key TEXT,
  interval_days INTEGER,
  due TEXT,
  reps INTEGER,
  lapses INTEGER,
  last_result TEXT
);
CREATE TABLE IF NOT EXISTS prep_progress (
  id INTEGER PRIMARY KEY,
  resource_id INTEGER,
  task_id INTEGER,
  kind TEXT,
  hours REAL,
  score REAL,
  note TEXT,
  at TEXT
);
"""


def ensure_schema(db: DB) -> None:
    with db.conn() as c:
        c.executescript(SCHEMA)


# ---------------------------------------------------------------- schemas


class QuizQuestion(BaseModel):
    question: str
    answer_key: str
    rubric: str = ""


class GeneratedQuiz(BaseModel):
    subject: str = ""
    questions: list[QuizQuestion] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _coerce_questions(cls, data: Any) -> Any:
        if isinstance(data, list):
            return {"questions": data}
        return data


class QuestionGrade(BaseModel):
    score: float = Field(ge=0.0, le=1.0)
    feedback: str = ""

    @model_validator(mode="before")
    @classmethod
    def _coerce_grade(cls, data: Any) -> Any:
        if isinstance(data, (int, float)):
            return {"score": float(data), "feedback": ""}
        if isinstance(data, dict) and "score" not in data and "grades" in data and data["grades"]:
            first = data["grades"][0]
            if isinstance(first, (int, float)):
                return {"score": float(first), "feedback": ""}
            return first
        return data

    @field_validator("score", mode="before")
    @classmethod
    def _clamp_score(cls, v: Any) -> float:
        return max(0.0, min(1.0, float(v)))


class QuizGrade(BaseModel):
    grades: list[QuestionGrade] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _accept_aliases(cls, data: Any) -> Any:
        if isinstance(data, list):
            return {"grades": data}
        if isinstance(data, dict) and "grades" not in data:
            for key in ("scores", "results", "items"):
                if key in data:
                    return {"grades": data[key]}
        return data


# ---------------------------------------------------------------- prompts

MAKE_QUIZ_SYSTEM = (
    "You write a 5-question short-answer technical quiz for a software engineer. "
    "Test understanding, trade-offs, failure modes, and practical application — never trivia or syntax memorisation. "
    "For each question, provide a concise answer_key and a clear grading rubric stating what a full-credit answer must cover."
)

GRADE_QUIZ_SYSTEM = (
    "You grade short-answer technical quiz responses against each question's answer_key and rubric. "
    "Score each answer from 0.0 to 1.0 based on conceptual accuracy and practical understanding, "
    "and give one concise line of constructive feedback explaining what was right or missing."
)

GRADE_CARD_SYSTEM = (
    "You grade a single spaced-repetition review card response against its answer_key. "
    "Score the answer from 0.0 to 1.0 based on conceptual accuracy, with one concise line of feedback."
)


# ---------------------------------------------------------------- helpers


def _parse_date(d: date | datetime | str | None = None) -> date:
    if d is None:
        return datetime.now(UTC).date()
    if isinstance(d, datetime):
        return d.date()
    if isinstance(d, date):
        return d
    return date.fromisoformat(str(d)[:10])


def _safe_one(db: DB, sql: str, *args: Any) -> dict | None:
    try:
        return db.one(sql, *args)
    except sqlite3.OperationalError:
        return None


def _resolve_source(
    db: DB, source: str, subject_text: str | None = None, skill: str | None = None
) -> tuple[str, str, str]:
    """Resolve (subject_title, subject_text, skill) from source and optional overrides."""
    subj_text = (subject_text or "").strip()
    sk = (skill or "").strip()
    subj_title = ""

    if source.startswith("article:"):
        raw_id = source.split(":", 1)[1].strip()
        art = _safe_one(db, "SELECT * FROM articles WHERE id=?", int(raw_id)) if raw_id.isdigit() else None
        if art:
            subj_title = str(art.get("title") or "").strip()
            if not subj_text:
                subj_text = f"{subj_title}\n\n{art.get('body_md') or ''}".strip()
            if not sk and art.get("task_id") is not None:
                task = _safe_one(db, "SELECT gap_skill, title FROM tasks WHERE id=?", art["task_id"])
                if task:
                    sk = str(task.get("gap_skill") or "").strip()
        elif not subj_text and not sk:
            raise ValueError(f"article {raw_id} not found")

    elif source.startswith("resource:"):
        raw_id = source.split(":", 1)[1].strip()
        res = _safe_one(db, "SELECT * FROM prep_resources WHERE id=?", int(raw_id)) if raw_id.isdigit() else None
        if res:
            subj_title = str(res.get("title") or "").strip()
            if not subj_text:
                subj_text = f"{subj_title} ({res.get('provider') or ''})\n{res.get('url') or ''}".strip()
            if not sk and res.get("skills"):
                try:
                    parsed_sk = json.loads(res["skills"]) if isinstance(res["skills"], str) else res["skills"]
                    if isinstance(parsed_sk, dict) and parsed_sk:
                        sk = str(next(iter(parsed_sk.keys())))
                    elif isinstance(parsed_sk, list) and parsed_sk:
                        sk = str(parsed_sk[0])
                except Exception:
                    pass
        elif not subj_text and not sk:
            raise ValueError(f"resource {raw_id} not found")

    elif source.startswith("skill:"):
        parsed_skill = source.split(":", 1)[1].strip()
        if not sk:
            sk = parsed_skill
        subj_title = sk or parsed_skill

    else:
        if not sk:
            sk = source.strip()

    if not subj_title:
        subj_title = sk or (subj_text.splitlines()[0][:100] if subj_text else source)
    if not subj_text:
        subj_text = f"Skill: {sk or source}"

    return subj_title, subj_text, sk


def _strip_answer_keys(questions: list[dict]) -> list[dict]:
    return [{k: v for k, v in q.items() if k != "answer_key"} for q in questions]


# ---------------------------------------------------------------- quiz creation & retrieval


def make_quiz(
    db: DB,
    llm: LLM,
    source: str,
    subject_text: str | None = None,
    skill: str | None = None,
) -> dict:
    ensure_schema(db)
    subj_title, resolved_text, resolved_skill = _resolve_source(db, source, subject_text, skill)

    prompt = json.dumps(
        {
            "source": source,
            "skill": resolved_skill,
            "subject": subj_title,
            "content": resolved_text[:15000],
        },
        indent=2,
    )
    generated = llm.structured(MAKE_QUIZ_SYSTEM, prompt, GeneratedQuiz, effort="medium")
    questions_list = [q.model_dump() for q in generated.questions[:5]]
    final_subject = generated.subject.strip() if generated.subject and generated.subject.strip() else subj_title
    created_at = now()

    quiz_id = db.run(
        "INSERT INTO quizzes(subject, source, skill, questions, created_at) VALUES(?, ?, ?, ?, ?)",
        final_subject,
        source,
        resolved_skill,
        json.dumps(questions_list),
        created_at,
    )
    return {
        "id": quiz_id,
        "subject": final_subject,
        "source": source,
        "skill": resolved_skill,
        "questions": questions_list,
        "created_at": created_at,
    }


def get_quiz(db: DB, quiz_id: int, include_answer_key: bool = False) -> dict | None:
    ensure_schema(db)
    row = db.one("SELECT * FROM quizzes WHERE id=?", quiz_id)
    if not row:
        return None
    q_raw = row.get("questions")
    try:
        questions = json.loads(q_raw) if isinstance(q_raw, str) else (q_raw or [])
    except (json.JSONDecodeError, TypeError):
        questions = []
    if not include_answer_key:
        questions = _strip_answer_keys(questions)
    return {
        "id": row["id"],
        "subject": row["subject"],
        "source": row["source"],
        "skill": row["skill"],
        "questions": questions,
        "created_at": row["created_at"],
    }


# ---------------------------------------------------------------- grading


def grade(db: DB, llm: LLM, quiz_id: int, answers: list[str]) -> dict:
    ensure_schema(db)
    quiz_data = get_quiz(db, quiz_id, include_answer_key=True)
    if not quiz_data:
        raise ValueError(f"quiz {quiz_id} not found")

    questions: list[dict] = quiz_data["questions"]
    n_q = len(questions)
    padded_answers = [str(answers[i]) if i < len(answers) else "" for i in range(n_q)]

    items = [
        {
            "index": i,
            "question": q.get("question", ""),
            "answer_key": q.get("answer_key", ""),
            "rubric": q.get("rubric", ""),
            "user_answer": padded_answers[i],
        }
        for i, q in enumerate(questions)
    ]
    grade_out = llm.structured(
        GRADE_QUIZ_SYSTEM,
        json.dumps({"skill": quiz_data.get("skill", ""), "items": items}, indent=2),
        QuizGrade,
        effort="medium",
    )

    grades = list(grade_out.grades[:n_q])
    while len(grades) < n_q:
        grades.append(QuestionGrade(score=0.0, feedback="No answer provided."))

    scores = [float(g.score) for g in grades]
    total = sum(scores) / len(scores) if scores else 0.0
    passed = total >= PASS_THRESHOLD
    feedback_lines = [f"- Q{i + 1} ({g.score:.2f}): {g.feedback}" for i, g in enumerate(grades)]
    feedback_md = "\n".join(feedback_lines)
    at_ts = now()

    attempt_id = db.run(
        "INSERT INTO quiz_attempts(quiz_id, answers, scores, total, passed, feedback_md, at) "
        "VALUES(?, ?, ?, ?, ?, ?, ?)",
        quiz_id,
        json.dumps(padded_answers),
        json.dumps(scores),
        total,
        1 if passed else 0,
        feedback_md,
        at_ts,
    )

    # Record prep_progress row with kind='quiz'
    source = str(quiz_data.get("source") or "")
    resource_id: int | None = None
    task_id: int | None = None
    if source.startswith("resource:"):
        rid = source.split(":", 1)[1].strip()
        if rid.isdigit():
            resource_id = int(rid)
    elif source.startswith("article:"):
        aid = source.split(":", 1)[1].strip()
        if aid.isdigit():
            art = _safe_one(db, "SELECT task_id FROM articles WHERE id=?", int(aid))
            if art and art.get("task_id") is not None:
                task_id = int(art["task_id"])

    db.run(
        "INSERT INTO prep_progress(resource_id, task_id, kind, hours, score, note, at) "
        "VALUES(?, ?, 'quiz', ?, ?, ?, ?)",
        resource_id,
        task_id,
        0.0,
        total,
        f"quiz:{quiz_id}",
        at_ts,
    )

    skill_name = str(quiz_data.get("skill") or "").strip()
    created_cards: list[int] = []

    if passed:
        # Raise skills.level to 'exposure' ONLY if it was 'none' or missing (never higher from a quiz)
        if skill_name:
            existing_skill = db.one("SELECT skill, level FROM skills WHERE lower(skill)=lower(?)", skill_name)
            evidence_str = f"passed quiz: {quiz_data.get('subject') or source} ({total:.0%})"
            source_ref = f"quiz:{quiz_id}"
            if existing_skill is None:
                db.run(
                    "INSERT INTO skills(skill, level, evidence, source_ref, updated_at) "
                    "VALUES(?, 'exposure', ?, ?, ?)",
                    skill_name,
                    evidence_str,
                    source_ref,
                    at_ts,
                )
            elif existing_skill["level"] == "none":
                db.run(
                    "UPDATE skills SET level='exposure', evidence=?, source_ref=?, updated_at=? WHERE skill=?",
                    evidence_str,
                    source_ref,
                    at_ts,
                    existing_skill["skill"],
                )

    # Create review cards from the questions answered well (score >= 0.7) when passed
    if passed:
        initial_due = (_parse_date() + timedelta(days=INTERVALS[0])).isoformat()
        for q, g in zip(questions, grades):
            if g.score >= PASS_THRESHOLD:
                q_text = str(q.get("question") or "").strip()
                a_key = str(q.get("answer_key") or "").strip()
                if not q_text:
                    continue
                existing_card = db.one(
                    "SELECT id FROM review_cards WHERE skill=? AND question=?",
                    skill_name,
                    q_text,
                )
                if not existing_card:
                    cid = db.run(
                        "INSERT INTO review_cards(skill, question, answer_key, interval_days, due, reps, lapses, last_result) "
                        "VALUES(?, ?, ?, ?, ?, ?, ?, ?)",
                        skill_name,
                        q_text,
                        a_key,
                        INTERVALS[0],
                        initial_due,
                        0,
                        0,
                        "pass",
                    )
                    created_cards.append(cid)

    return {
        "id": attempt_id,
        "quiz_id": quiz_id,
        "answers": padded_answers,
        "scores": scores,
        "grades": [g.model_dump() for g in grades],
        "total": total,
        "passed": passed,
        "feedback_md": feedback_md,
        "cards_created": len(created_cards),
        "at": at_ts,
    }


# ---------------------------------------------------------------- spaced repetition (pure functions + DB)


def next_interval(current_interval: int, correct: bool) -> int:
    """Pure interval transition over (1, 3, 7, 16, 35, 70) days."""
    if not correct:
        return INTERVALS[0]
    if current_interval in INTERVALS:
        idx = INTERVALS.index(current_interval)
        return INTERVALS[min(idx + 1, len(INTERVALS) - 1)]
    for iv in INTERVALS:
        if iv > current_interval:
            return iv
    return INTERVALS[-1]


def schedule_review(
    interval_days: int,
    reps: int,
    lapses: int,
    correct: bool,
    today: date | datetime | str | None = None,
) -> dict[str, Any]:
    """Pure review scheduler returning updated interval_days, due date string, reps, lapses, and last_result."""
    base_date = _parse_date(today)
    new_interval = next_interval(interval_days, correct)
    new_reps = (reps + 1) if correct else reps
    new_lapses = lapses if correct else (lapses + 1)
    due_str = (base_date + timedelta(days=new_interval)).isoformat()
    return {
        "interval_days": new_interval,
        "due": due_str,
        "reps": new_reps,
        "lapses": new_lapses,
        "last_result": "pass" if correct else "fail",
    }


def due_cards(db: DB, today: date | datetime | str | None = None) -> list[dict]:
    ensure_schema(db)
    today_str = _parse_date(today).isoformat()
    return db.all(
        "SELECT * FROM review_cards WHERE substr(due, 1, 10) <= ? ORDER BY due ASC, id ASC",
        today_str,
    )


def answer_card(
    db: DB,
    llm: LLM,
    card_id: int,
    answer: str,
    today: date | datetime | str | None = None,
) -> dict:
    ensure_schema(db)
    card = db.one("SELECT * FROM review_cards WHERE id=?", card_id)
    if not card:
        raise ValueError(f"review card {card_id} not found")

    grade_out = llm.structured(
        GRADE_CARD_SYSTEM,
        json.dumps(
            {
                "skill": card.get("skill", ""),
                "question": card.get("question", ""),
                "answer_key": card.get("answer_key", ""),
                "user_answer": answer,
            },
            indent=2,
        ),
        QuestionGrade,
        effort="low",
    )

    correct = float(grade_out.score) >= PASS_THRESHOLD
    sched = schedule_review(
        int(card.get("interval_days") or INTERVALS[0]),
        int(card.get("reps") or 0),
        int(card.get("lapses") or 0),
        correct,
        today=today,
    )

    db.run(
        "UPDATE review_cards SET interval_days=?, due=?, reps=?, lapses=?, last_result=? WHERE id=?",
        sched["interval_days"],
        sched["due"],
        sched["reps"],
        sched["lapses"],
        sched["last_result"],
        card_id,
    )

    updated = db.one("SELECT * FROM review_cards WHERE id=?", card_id) or {}
    return {
        **updated,
        "score": float(grade_out.score),
        "passed": correct,
        "feedback": grade_out.feedback,
    }


# ---------------------------------------------------------------- daily pipeline stage


def run(db: DB, settings: Settings, llm: LLM | None = None) -> str:
    ensure_schema(db)
    task = db.active_task()
    created_msg = ""
    if task:
        art = _safe_one(db, "SELECT * FROM articles WHERE task_id=? ORDER BY id DESC LIMIT 1", task["id"])
        if art:
            source = f"article:{art['id']}"
            existing = db.one("SELECT id FROM quizzes WHERE source=?", source)
            if not existing:
                llm_inst = llm or for_agent(settings, "quiz")
                subj_text = f"{art.get('title') or ''}\n\n{art.get('body_md') or ''}".strip()
                skill = str(task.get("gap_skill") or "")
                q = make_quiz(db, llm_inst, source, subj_text, skill)
                created_msg = f"created quiz {q['id']} for {source}; "

    n_due = len(due_cards(db))
    return f"{created_msg}{n_due} due cards"
