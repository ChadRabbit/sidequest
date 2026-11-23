from __future__ import annotations

import json
from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sidequest.agents import quiz
from sidequest.config import Settings
from sidequest.db import DB, now
from sidequest.llm import LLMError, strict_schema
from sidequest.routes.quiz import router


class FakeLLM:
    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.prompts = []

    def structured(self, system, prompt, schema, effort="medium"):
        self.prompts.append(prompt)
        if not self.outputs:
            raise LLMError("FakeLLM ran out of outputs")
        out = self.outputs.pop(0)
        if isinstance(out, Exception):
            raise out
        return schema.model_validate(out)

    def chat(self, system, messages, effort="medium"):
        return "ok"


@pytest.fixture
def db(tmp_path):
    d = DB(tmp_path / "t.db")
    quiz.ensure_schema(d)
    return d


def _sample_quiz_payload(n: int = 5) -> dict:
    return {
        "subject": "RAG & Retrieval Evaluation",
        "questions": [
            {
                "question": f"How do you evaluate retrieval quality for question {i + 1}?",
                "answer_key": f"Measure recall@k and precision@k on a golden dataset (A{i + 1}).",
                "rubric": f"Must mention a retrieval metric and ground-truth dataset (R{i + 1}).",
            }
            for i in range(n)
        ],
    }


def test_make_quiz_and_get_quiz_never_leaks_answer_key(db):
    llm = FakeLLM([_sample_quiz_payload()])
    created = quiz.make_quiz(db, llm, "skill:RAG", "RAG primer content", "RAG")
    assert created["id"] == 1
    assert created["skill"] == "RAG"
    assert len(created["questions"]) == 5

    # get_quiz default must strip answer_key
    public_quiz = quiz.get_quiz(db, created["id"])
    assert public_quiz is not None
    assert len(public_quiz["questions"]) == 5
    for q in public_quiz["questions"]:
        assert "question" in q
        assert "answer_key" not in q
    assert "answer_key" not in json.dumps(public_quiz)


def test_grading_threshold_and_prep_progress(db):
    llm_make = FakeLLM([_sample_quiz_payload()])
    q = quiz.make_quiz(db, llm_make, "skill:LLM evals", "Evals content", "LLM evals")

    # 1. Fail attempt: mean = 0.68 < 0.7
    fail_grades = {
        "grades": [
            {"score": 0.8, "feedback": "Good"},
            {"score": 0.7, "feedback": "Okay"},
            {"score": 0.7, "feedback": "Okay"},
            {"score": 0.6, "feedback": "Partial"},
            {"score": 0.6, "feedback": "Partial"},
        ]
    }
    res_fail = quiz.grade(db, FakeLLM([fail_grades]), q["id"], ["a1", "a2", "a3", "a4", "a5"])
    assert res_fail["total"] == pytest.approx(0.68)
    assert res_fail["passed"] is False
    # Skill should not be added on a failed quiz
    assert db.one("SELECT * FROM skills WHERE skill='LLM evals'") is None
    # No review cards created on failed attempt
    assert db.all("SELECT * FROM review_cards") == []
    # Progress row still logged
    prog = db.all("SELECT * FROM prep_progress WHERE kind='quiz'")
    assert len(prog) == 1
    assert prog[0]["score"] == pytest.approx(0.68)

    # 2. Pass attempt at exact threshold: mean = 0.70 >= 0.7
    pass_grades = {
        "grades": [
            {"score": 0.7, "feedback": "Solid"},
            {"score": 0.7, "feedback": "Solid"},
            {"score": 0.7, "feedback": "Solid"},
            {"score": 0.7, "feedback": "Solid"},
            {"score": 0.7, "feedback": "Solid"},
        ]
    }
    res_pass = quiz.grade(db, FakeLLM([pass_grades]), q["id"], ["a1", "a2", "a3", "a4", "a5"])
    assert res_pass["total"] == pytest.approx(0.70)
    assert res_pass["passed"] is True
    assert db.one("SELECT level FROM skills WHERE skill='LLM evals'")["level"] == "exposure"


def test_skill_raised_only_to_exposure(db):
    # Case 1: skill missing -> becomes 'exposure'
    q1 = quiz.make_quiz(db, FakeLLM([_sample_quiz_payload()]), "skill:RAG", "RAG text", "RAG")
    all_ones = {"grades": [{"score": 1.0, "feedback": "Perfect"} for _ in range(5)]}
    quiz.grade(db, FakeLLM([all_ones]), q1["id"], ["a"] * 5)
    assert db.one("SELECT level FROM skills WHERE skill='RAG'")["level"] == "exposure"

    # Passing another quiz on 'exposure' keeps it at 'exposure' (never raises to 'working')
    quiz.grade(db, FakeLLM([all_ones]), q1["id"], ["a"] * 5)
    assert db.one("SELECT level FROM skills WHERE skill='RAG'")["level"] == "exposure"

    # Case 2: skill at 'none' -> raised to 'exposure'
    db.run(
        "INSERT INTO skills(skill, level, evidence, source_ref, updated_at) VALUES(?, 'none', '', 'init', ?)",
        "Kubernetes",
        now(),
    )
    q2 = quiz.make_quiz(db, FakeLLM([_sample_quiz_payload()]), "skill:Kubernetes", "K8s text", "Kubernetes")
    quiz.grade(db, FakeLLM([all_ones]), q2["id"], ["a"] * 5)
    assert db.one("SELECT level FROM skills WHERE skill='Kubernetes'")["level"] == "exposure"

    # Case 3: skill already at 'working' or 'strong' -> must NOT be downgraded or changed
    for skill_name, lvl in (("Python", "working"), ("FastAPI", "strong")):
        db.run(
            "INSERT INTO skills(skill, level, evidence, source_ref, updated_at) VALUES(?, ?, 'shipped', 'git', ?)",
            skill_name,
            lvl,
            now(),
        )
        q_sk = quiz.make_quiz(db, FakeLLM([_sample_quiz_payload()]), f"skill:{skill_name}", "text", skill_name)
        quiz.grade(db, FakeLLM([all_ones]), q_sk["id"], ["a"] * 5)
        assert db.one("SELECT level FROM skills WHERE skill=?", skill_name)["level"] == lvl


def test_cards_created_only_from_questions_answered_well(db):
    q = quiz.make_quiz(db, FakeLLM([_sample_quiz_payload()]), "skill:RAG", "RAG text", "RAG")
    # 3 questions >= 0.7 (0.9, 0.8, 0.7) and 2 questions < 0.7 (0.65, 0.55) -> mean = 0.72 (passed)
    mixed_grades = {
        "grades": [
            {"score": 0.9, "feedback": "Great"},
            {"score": 0.65, "feedback": "Missed recall@k"},
            {"score": 0.8, "feedback": "Good"},
            {"score": 0.55, "feedback": "Incomplete"},
            {"score": 0.7, "feedback": "Meets rubric"},
        ]
    }
    res = quiz.grade(db, FakeLLM([mixed_grades]), q["id"], ["a"] * 5)
    assert res["passed"] is True
    cards = db.all("SELECT * FROM review_cards ORDER BY id")
    assert len(cards) == 3
    card_questions = [c["question"] for c in cards]
    assert "question 1?" in card_questions[0]
    assert "question 3?" in card_questions[1]
    assert "question 5?" in card_questions[2]
    assert all(c["interval_days"] == 1 for c in cards)


def test_interval_progression_and_reset_pure_and_db(db):
    # Pure function check across full sequence: 1 -> 3 -> 7 -> 16 -> 35 -> 70 -> 70
    iv = 1
    expected_sequence = [3, 7, 16, 35, 70, 70]
    for expected in expected_sequence:
        iv = quiz.next_interval(iv, correct=True)
        assert iv == expected

    # Miss at any point resets to 1
    assert quiz.next_interval(35, correct=False) == 1
    assert quiz.next_interval(70, correct=False) == 1

    # DB review card progression and reset via answer_card
    today = date(2026, 11, 23)
    cid = db.run(
        "INSERT INTO review_cards(skill, question, answer_key, interval_days, due, reps, lapses, last_result) "
        "VALUES(?, ?, ?, ?, ?, ?, ?, ?)",
        "RAG",
        "Why use hybrid search?",
        "Combines lexical exact match (BM25) with dense semantic retrieval.",
        1,
        today.isoformat(),
        0,
        0,
        "pass",
    )

    due = quiz.due_cards(db, today=today)
    assert len(due) == 1 and due[0]["id"] == cid

    # Correct answers advance intervals: 1 -> 3 -> 7 -> 16
    for expected_iv in (3, 7, 16):
        ans_res = quiz.answer_card(
            db,
            FakeLLM([{"score": 0.85, "feedback": "Correct"}]),
            cid,
            "BM25 + dense vectors",
            today=today,
        )
        assert ans_res["passed"] is True
        assert ans_res["interval_days"] == expected_iv

    card_after_3 = db.one("SELECT * FROM review_cards WHERE id=?", cid)
    assert card_after_3["reps"] == 3
    assert card_after_3["lapses"] == 0
    assert card_after_3["interval_days"] == 16

    # Not due on today anymore since due is today + 16 days
    assert quiz.due_cards(db, today=today) == []

    # A miss resets interval_days to 1 and increments lapses
    miss_res = quiz.answer_card(
        db,
        FakeLLM([{"score": 0.3, "feedback": "Too vague"}]),
        cid,
        "It is faster",
        today=today,
    )
    assert miss_res["passed"] is False
    assert miss_res["interval_days"] == 1
    assert miss_res["lapses"] == 1
    assert miss_res["last_result"] == "fail"


def test_run_creates_quiz_for_active_task_article_once(db, monkeypatch):
    # Create articles table and an active task + article
    db.run(
        "CREATE TABLE IF NOT EXISTS articles ("
        "id INTEGER PRIMARY KEY, task_id INTEGER, title TEXT, reading_minutes INTEGER, "
        "body_md TEXT, sources TEXT, created_at TEXT)"
    )
    tid = db.run(
        "INSERT INTO tasks(title, kind, gap_skill, done_checks, status, created_at) VALUES(?, ?, ?, ?, ?, ?)",
        "Build Eval Suite",
        "project",
        "LLM evals",
        "[]",
        "todo",
        now(),
    )
    aid = db.run(
        "INSERT INTO articles(task_id, title, reading_minutes, body_md, sources, created_at) VALUES(?, ?, ?, ?, ?, ?)",
        tid,
        "Primer on LLM Evals",
        10,
        "Detailed primer text on evaluation metrics.",
        "[]",
        now(),
    )

    llm = FakeLLM([_sample_quiz_payload()])
    monkeypatch.setattr("sidequest.agents.quiz.for_agent", lambda s, name: llm)
    settings = Settings()

    summary1 = quiz.run(db, settings)
    assert f"article:{aid}" in summary1
    assert "0 due cards" in summary1
    assert len(db.all("SELECT * FROM quizzes")) == 1

    # Second run is idempotent (no new quiz created)
    summary2 = quiz.run(db, settings)
    assert summary2 == "0 due cards"
    assert len(db.all("SELECT * FROM quizzes")) == 1


def test_routes_make_get_attempt_and_cards(db, monkeypatch):
    settings = Settings()
    monkeypatch.setattr("sidequest.routes.quiz.open_db", lambda: (db, settings))

    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)

    # 1. POST /api/quiz/make
    monkeypatch.setattr("sidequest.routes.quiz.for_agent", lambda s, name: FakeLLM([_sample_quiz_payload()]))
    resp_make = client.post("/api/quiz/make", json={"source": "skill:RAG", "skill": "RAG"})
    assert resp_make.status_code == 200
    made = resp_make.json()
    quiz_id = made["id"]
    assert all("answer_key" not in q for q in made["questions"])

    # 2. GET /api/quiz/{id} never leaks answer_key
    resp_get = client.get(f"/api/quiz/{quiz_id}")
    assert resp_get.status_code == 200
    got = resp_get.json()
    assert got["id"] == quiz_id
    assert len(got["questions"]) == 5
    for q in got["questions"]:
        assert "answer_key" not in q
    assert "answer_key" not in resp_get.text

    # 404 for unknown quiz
    assert client.get("/api/quiz/9999").status_code == 404

    # 3. POST /api/quiz/{id}/attempt
    grades_payload = {
        "grades": [
            {"score": 0.9, "feedback": "Great"},
            {"score": 0.8, "feedback": "Good"},
            {"score": 0.8, "feedback": "Good"},
            {"score": 0.7, "feedback": "Pass"},
            {"score": 0.4, "feedback": "Missed"},
        ]
    }
    monkeypatch.setattr("sidequest.routes.quiz.for_agent", lambda s, name: FakeLLM([grades_payload]))
    resp_att = client.post(f"/api/quiz/{quiz_id}/attempt", json={"answers": ["a1", "a2", "a3", "a4", "a5"]})
    assert resp_att.status_code == 200
    att = resp_att.json()
    assert att["passed"] is True
    assert att["total"] == pytest.approx(0.72)
    assert att["cards_created"] == 4

    # 4. Force one card to be due today and test GET /api/quiz/cards/due & POST /api/quiz/cards/{id}/answer
    cards = db.all("SELECT * FROM review_cards ORDER BY id")
    assert len(cards) == 4
    due_card_id = cards[0]["id"]
    db.run("UPDATE review_cards SET due='2020-01-01' WHERE id=?", due_card_id)

    resp_due = client.get("/api/quiz/cards/due")
    assert resp_due.status_code == 200
    due_list = resp_due.json()
    assert len(due_list) == 1
    assert due_list[0]["id"] == due_card_id

    monkeypatch.setattr(
        "sidequest.routes.quiz.for_agent",
        lambda s, name: FakeLLM([{"score": 0.95, "feedback": "Spot on"}]),
    )
    resp_ans = client.post(f"/api/quiz/cards/{due_card_id}/answer", json={"answer": "Recall@k on golden set"})
    assert resp_ans.status_code == 200
    ans_data = resp_ans.json()
    assert ans_data["passed"] is True
    assert ans_data["interval_days"] == 3

    # 5. LLMError converts to 502 and missing IDs convert to 404
    assert client.post("/api/quiz/9999/attempt", json={"answers": []}).status_code == 404
    assert client.post("/api/quiz/cards/9999/answer", json={"answer": "x"}).status_code == 404
    monkeypatch.setattr("sidequest.routes.quiz.for_agent", lambda s, name: FakeLLM([LLMError("upstream down")]))
    resp_502 = client.post("/api/quiz/make", json={"source": "skill:RAG"})
    assert resp_502.status_code == 502


def test_strict_schema_and_resource_source(db):
    for model in (quiz.GeneratedQuiz, quiz.QuizGrade, quiz.QuestionGrade):
        s = json.dumps(strict_schema(model))
        assert '"additionalProperties": false' in s

    q = quiz.make_quiz(db, FakeLLM([_sample_quiz_payload()]), "resource:42", "Resource content", "Kubernetes")
    grades_payload = {"grades": [{"score": 0.8, "feedback": "ok"} for _ in range(5)]}
    quiz.grade(db, FakeLLM([grades_payload]), q["id"], ["a"] * 5)
    prog = db.one("SELECT * FROM prep_progress WHERE kind='quiz' AND resource_id=42")
    assert prog is not None and prog["score"] == pytest.approx(0.8)

