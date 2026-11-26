"""Unit and integration tests for Wave 3 insight (pod I): decoder, progress, testout, retrieval, and routes."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, TypeVar

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from sidequest.api import create_app
from sidequest.db import Store
from sidequest.models import (
    Attempt,
    Block,
    Criterion,
    CriterionResult,
    Feasibility,
    Gap,
    Level,
    Module,
    Plan,
    Posting,
    ProbeResult,
    Profile,
    Requirement,
    Resource,
    Rubric,
    SearchHit,
    Section,
    SkillState,
    Sprint,
    Weakness,
)
from sidequest.proof.testout import finish_testout, start_testout
from sidequest.providers.base import LLM
from sidequest.views.decoder import decode
from sidequest.views.progress import progress
from sidequest.views.retrieval import retrieval_card

T = TypeVar("T", bound=BaseModel)


class FakeProvider:
    name = "claude_cli"
    model = "fake-sonnet"

    def probe(self) -> ProbeResult:
        return ProbeResult(name="claude_cli", installed=True, version="1.0", isolation_ok=True)

    def complete(self, system: str, prompt: str, *, timeout_s: int = 300) -> str:
        return "<<<JSON\n{}\nJSON>>>"

    def search(self, query: str, *, max_results: int = 8) -> list[SearchHit]:
        return []


class FakeLLM(LLM):
    """Deterministic fake LLM for grading and block generation without network or subprocess calls."""

    def __init__(
        self,
        store: Store,
        *,
        grade_met: bool = True,
        feedback: str = "You covered the trade-offs and concrete execution details.",
    ) -> None:
        super().__init__(FakeProvider(), store)
        self.grade_met = grade_met
        self.feedback = feedback
        self.calls: list[dict[str, Any]] = []

    def structured(self, system: str, prompt: str, schema: type[T], *, task: str) -> T:
        self.calls.append({"system": system, "prompt": prompt, "schema": schema, "task": task})
        if task == "grade":
            return schema.model_validate(
                {
                    "results": [
                        {"criterion_id": "c1", "met": self.grade_met, "note": "Fully met with concrete trade-off."},
                        {"criterion_id": "c2", "met": self.grade_met, "note": "Fully met with production example."},
                    ],
                    "feedback": self.feedback,
                }
            )
        if task == "blocks_generate":
            return schema.model_validate(
                {
                    "blocks": [
                        {
                            "seq": 1,
                            "concepts": ["Indexing", "Query plans"],
                            "prompt": "How do you diagnose and fix a sequential scan on a high-write table?",
                            "criteria": [
                                "Explains index selectivity vs write overhead",
                                "Gives a concrete verification query",
                            ],
                            "worked_example": "Use EXPLAIN (ANALYZE, BUFFERS) and create a partial B-tree index.",
                            "drill_prompt": "Write one sentence comparing a partial index with a full composite index.",
                        }
                    ]
                }
            )
        raise AssertionError(f"Unexpected FakeLLM structured task: {task}")

    def text(self, system: str, prompt: str, *, task: str) -> str:
        self.calls.append({"system": system, "prompt": prompt, "task": task})
        return "Consider the trade-off between read latency and write amplification."

    def search(self, query: str, *, max_results: int = 8) -> list[SearchHit]:
        self.calls.append({"query": query, "max_results": max_results, "task": "search"})
        return []


@pytest.fixture
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("SIDEQUEST_HOME", str(tmp_path))
    return tmp_path


def _make_rubric() -> Rubric:
    return Rubric(
        criteria=[
            Criterion(id="c1", text="Explains index selectivity vs write amplification", must=True),
            Criterion(id="c2", text="Provides a concrete production verification step", must=True),
        ]
    )


def _make_block(
    block_id: str,
    module_id: str,
    *,
    seq: int = 0,
    grounded: bool = True,
    status: str = "todo",
    minutes: float = 30.0,
    prompt: str | None = None,
    drill_prompt: str | None = None,
) -> Block:
    return Block(
        id=block_id,
        module_id=module_id,
        seq=seq,
        title=f"Block {block_id}",
        url=f"https://example.org/{module_id}#{block_id}",
        minutes=minutes,
        minutes_measured=True,
        concepts=["Concept A", "Concept B"],
        prompt=prompt or f"Scenario prompt for {block_id}",
        rubric=_make_rubric(),
        worked_example=f"Worked example for {block_id}",
        drill_prompt=drill_prompt if drill_prompt is not None else f"Drill prompt for {block_id}",
        grounded=grounded,
        status=status,  # type: ignore[arg-type]
    )


def _authenticate(client: TestClient, token: str) -> None:
    resp = client.get(f"/auth?token={token}", follow_redirects=False)
    assert resp.status_code == 303


# ---------- 1. views/decoder.py tests ----------


def test_decoder_quote_verification_gap_types_mirror_phrases_and_match_line(isolated_env: Path) -> None:
    store = Store(isolated_env / "decoder.db")

    posting = Posting(
        id="post_1",
        title="Revenue Cycle Medical Coder",
        company="Metro Health",
        text=(
            "We need strong ICD-10-CM coding accuracy and daily SQL reporting. "
            "Must have 5+ years of hospital billing experience and an active CPC license. "
            "Familiarity with Epic EHR is a plus."
        ),
        requirements=[
            # 1. Defended must-have -> met, quote verified, mirror phrase populated
            Requirement(
                skill_id="icd-10",
                name="ICD-10-CM",
                kind="must",
                category="skill",
                quote="  strong   ICD-10-CM coding accuracy ",
            ),
            # 2. Claimed at target level but only self_assessed -> unproven_claim, no mirror phrase
            Requirement(
                skill_id="sql",
                name="SQL",
                kind="must",
                category="tool",
                quote="daily SQL reporting",
            ),
            # 3. Studyable must-have covered by a plan module -> studyable, in plan
            Requirement(
                skill_id="hipaa",
                name="HIPAA Compliance",
                kind="must",
                category="skill",
                quote="hallucinated quote not present in posting",
            ),
            # 4. Gate by category='license' -> gate, open gate in match_line
            Requirement(
                skill_id="cpc",
                name="CPC",
                kind="must",
                category="license",
                quote="active CPC license",
            ),
            # 5. Gate by years-of-experience text even when category='skill' -> gate
            Requirement(
                skill_id="billing-exp",
                name="5+ years hospital billing",
                kind="must",
                category="skill",
                quote="5+ years of hospital billing experience",
            ),
            # 6. Nice-to-have at self_check -> met, mirror_phrase included
            Requirement(
                skill_id="epic-ehr",
                name="Epic EHR",
                kind="nice",
                category="tool",
                quote="Familiarity with Epic EHR",
            ),
        ],
    )
    store.put("posting", posting.id, posting)

    # SkillStates
    store.put(
        "skill_state",
        "icd-10",
        SkillState(skill_id="icd-10", name="ICD-10-CM", level=Level.CONFIDENT, status="defended"),
    )
    store.put(
        "skill_state",
        "sql",
        SkillState(skill_id="sql", name="SQL", level=Level.CONFIDENT, status="self_assessed"),
    )
    store.put(
        "skill_state",
        "hipaa",
        SkillState(skill_id="hipaa", name="HIPAA Compliance", level=Level.NEW, status="self_assessed"),
    )
    store.put(
        "skill_state",
        "cpc",
        SkillState(skill_id="cpc", name="CPC", level=Level.NEW, status="self_assessed"),
    )
    store.put(
        "skill_state",
        "epic-ehr",
        SkillState(skill_id="epic-ehr", name="Epic EHR", level=Level.FAMILIAR, status="self_check"),
    )

    # Plan modules covering sql and hipaa
    mod_hipaa = Module(
        id="mod_hipaa",
        title="HIPAA Privacy & Security",
        resource_id="res_hipaa",
        skills=["hipaa"],
        reaches=Level.CONFIDENT,
        hours=3.0,
        must=True,
    )
    mod_sql = Module(
        id="mod_sql",
        title="SQL for Healthcare Analysts",
        resource_id="res_sql",
        skills=["sql"],
        reaches=Level.CONFIDENT,
        hours=4.0,
        must=True,
    )
    store.put("module", mod_hipaa.id, mod_hipaa)
    store.put("module", mod_sql.id, mod_sql)

    decoded = decode(store)
    assert len(decoded) == 1
    dp = decoded[0]

    assert dp.posting_id == "post_1"
    assert dp.title == "Revenue Cycle Medical Coder"
    assert dp.company == "Metro Health"
    assert dp.must_total == 5
    assert dp.must_defended == 1
    assert dp.must_in_plan == 2
    assert dp.gates == ["CPC", "5+ years hospital billing"]
    assert dp.match_line == (
        "Must-haves: 5 total · 1 claimed on your resume, not proven yet · 2 in your plan · 1 proven; "
        "hard requirements: CPC, 5+ years hospital billing"
    )

    by_skill = {item.requirement.skill_id: item for item in dp.items}

    assert by_skill["icd-10"].quote_verified is True
    assert by_skill["icd-10"].gap_type == "met"
    assert by_skill["icd-10"].mirror_phrase == "strong   ICD-10-CM coding accuracy"

    assert by_skill["sql"].quote_verified is True
    assert by_skill["sql"].gap_type == "unproven_claim"
    assert by_skill["sql"].mirror_phrase == ""
    assert by_skill["sql"].module_ids == ["mod_sql"]

    assert by_skill["hipaa"].quote_verified is False
    assert by_skill["hipaa"].gap_type == "studyable"
    assert by_skill["hipaa"].mirror_phrase == ""
    assert by_skill["hipaa"].module_ids == ["mod_hipaa"]

    assert by_skill["cpc"].quote_verified is True
    assert by_skill["cpc"].gap_type == "gate"
    assert by_skill["cpc"].mirror_phrase == ""

    assert by_skill["billing-exp"].quote_verified is True
    assert by_skill["billing-exp"].gap_type == "gate"
    assert by_skill["billing-exp"].mirror_phrase == ""

    assert by_skill["epic-ehr"].quote_verified is True
    assert by_skill["epic-ehr"].gap_type == "met"
    assert by_skill["epic-ehr"].mirror_phrase == "Familiarity with Epic EHR"


def test_decoder_closed_license_gate_omits_missing_license_suffix(isolated_env: Path) -> None:
    store = Store(isolated_env / "decoder_closed_gate.db")
    posting = Posting(
        id="p_closed",
        title="Accountant",
        company="Acme",
        text="Must hold an active CPA license.",
        requirements=[
            Requirement(
                skill_id="cpa",
                name="CPA",
                kind="must",
                category="license",
                quote="active CPA license",
            )
        ],
    )
    store.put("posting", posting.id, posting)
    store.put(
        "skill_state",
        "cpa",
        SkillState(skill_id="cpa", name="CPA", level=Level.CONFIDENT, status="artifact_backed"),
    )

    decoded = decode(store)
    assert len(decoded) == 1
    dp = decoded[0]
    assert dp.gates == []
    assert dp.must_defended == 1
    assert dp.must_total == 1
    assert dp.match_line == "Must-haves: 1 total · 0 in your plan · 1 proven"
    assert dp.items[0].gap_type == "met"
    assert dp.items[0].mirror_phrase == "active CPA license"


# ---------- 2. views/progress.py tests ----------


def test_progress_tracks_weekly_blocks_hours_proof_tiers_and_posting_fit(isolated_env: Path) -> None:
    store = Store(isolated_env / "progress.db")
    today_d = date(2026, 4, 15)
    created_dt = datetime(2026, 4, 1, 9, 0, tzinfo=UTC)  # 2 weeks before today_d -> 3 weekly points

    store.put(
        "profile",
        "me",
        Profile(
            background_text="Analyst",
            clean_text="Analyst",
            role="Data Analyst",
            hours_per_week=6.0,
            created_at=created_dt,
        ),
    )

    posting = Posting(
        id="target_a",
        title="Data Analyst",
        company="Target A",
        text="Must know SQL and Python.",
        requirements=[
            Requirement(skill_id="sql", name="SQL", kind="must", category="skill", quote="SQL"),
            Requirement(skill_id="python", name="Python", kind="must", category="tool", quote="Python"),
        ],
    )
    store.put("posting", posting.id, posting)

    mod_sql = Module(
        id="m_sql",
        title="SQL Module",
        resource_id="r_sql",
        skills=["sql"],
        reaches=Level.CONFIDENT,
        hours=1.0,
        must=True,
        status="ready",
    )
    mod_py = Module(
        id="m_py",
        title="Python Module",
        resource_id="r_py",
        skills=["python"],
        reaches=Level.CONFIDENT,
        hours=0.75,
        must=True,
        status="ready",
    )
    store.put("module", mod_sql.id, mod_sql)
    store.put("module", mod_py.id, mod_py)

    # Week 1: pass both blocks of m_sql (30m + 30m = 1.0h, grounded=True -> sql becomes defended)
    b_sql_1 = _make_block("b_sql_1", "m_sql", seq=0, grounded=True, status="passed", minutes=30.0)
    b_sql_2 = _make_block("b_sql_2", "m_sql", seq=1, grounded=True, status="passed", minutes=30.0)
    # Week 3: pass the single block of m_py (45m = 0.75h, grounded=False -> python becomes self_check)
    b_py_1 = _make_block("b_py_1", "m_py", seq=0, grounded=False, status="passed", minutes=45.0)
    for b in (b_sql_1, b_sql_2, b_py_1):
        store.put("block", b.id, b)

    att_w1_1 = Attempt(
        id="att_1",
        block_id="b_sql_1",
        answer="ans 1",
        results=[CriterionResult(criterion_id="c1", met=True)],
        passed=True,
        feedback="ok",
        created_at=datetime(2026, 4, 2, 12, 0, tzinfo=UTC),
    )
    att_w1_2 = Attempt(
        id="att_2",
        block_id="b_sql_2",
        answer="ans 2",
        results=[CriterionResult(criterion_id="c1", met=True)],
        passed=True,
        feedback="ok",
        created_at=datetime(2026, 4, 4, 15, 0, tzinfo=UTC),
    )
    att_w3_1 = Attempt(
        id="att_3",
        block_id="b_py_1",
        answer="ans 3",
        results=[CriterionResult(criterion_id="c1", met=True)],
        passed=True,
        feedback="ok",
        created_at=datetime(2026, 4, 15, 10, 0, tzinfo=UTC),
    )
    for a in (att_w1_1, att_w1_2, att_w3_1):
        store.put("attempt", a.id, a)

    store.put(
        "skill_state",
        "sql",
        SkillState(skill_id="sql", name="SQL", level=Level.CONFIDENT, status="defended"),
    )
    store.put(
        "skill_state",
        "python",
        SkillState(skill_id="python", name="Python", level=Level.CONFIDENT, status="self_check"),
    )

    points = progress(store, today_d)
    assert len(points) == 3

    # Week 1 (starts 2026-04-01): 2 blocks passed (1.0h), sql defended (1), python still self_assessed (1)
    assert points[0].week_start == date(2026, 3, 30)
    assert points[0].blocks_passed == 2
    assert points[0].hours == 1.0
    assert points[0].skills_by_proof["defended"] == 1
    assert points[0].skills_by_proof["self_assessed"] == 1
    assert points[0].posting_fit["target_a"] == 1

    # Week 2 (starts 2026-04-08): 0 blocks passed (0.0h), cumulative proof unchanged
    assert points[1].week_start == date(2026, 4, 6)
    assert points[1].blocks_passed == 0
    assert points[1].hours == 0.0
    assert points[1].skills_by_proof["defended"] == 1
    assert points[1].posting_fit["target_a"] == 1

    # Week 3 (starts 2026-04-15): 1 block passed (0.75h), python now self_check (met!)
    assert points[2].week_start == date(2026, 4, 13)
    assert points[2].blocks_passed == 1
    assert points[2].hours == 0.75
    assert points[2].skills_by_proof["defended"] == 1
    assert points[2].skills_by_proof["self_check"] == 1
    assert points[2].skills_by_proof["self_assessed"] == 0
    assert points[2].posting_fit["target_a"] == 2


# ---------- 3. proof/testout.py tests ----------


def test_start_and_finish_testout_grounded_and_ungrounded(isolated_env: Path) -> None:
    store = Store(isolated_env / "testout.db")

    # Module with no blocks yet -> start_testout returns None
    mod_empty = Module(
        id="mod_empty",
        title="Empty Module",
        resource_id="res_0",
        skills=["none"],
        reaches=Level.FAMILIAR,
        hours=2.0,
    )
    store.put("module", mod_empty.id, mod_empty)
    assert start_testout(store, "mod_empty") is None

    # Module with mixed grounded/ungrounded blocks -> picks last grounded block
    mod_grounded = Module(
        id="mod_g",
        title="Distributed Transactions",
        resource_id="res_g",
        skills=["dist-tx"],
        reaches=Level.CONFIDENT,
        hours=3.0,
    )
    store.put("module", mod_grounded.id, mod_grounded)
    store.put(
        "skill_state",
        "dist-tx",
        SkillState(skill_id="dist-tx", name="Distributed Transactions", level=Level.FAMILIAR, status="self_assessed"),
    )

    b1 = _make_block("bg_1", "mod_g", seq=0, grounded=True)
    b2 = _make_block("bg_2", "mod_g", seq=1, grounded=True)
    b3 = _make_block("bg_3", "mod_g", seq=2, grounded=False)
    for b in (b1, b2, b3):
        store.put("block", b.id, b)

    chosen = start_testout(store, "mod_g")
    assert chosen is not None
    assert chosen.id == "bg_2"  # Last grounded block, not bg_3

    # Failing attempt does not mark all blocks passed or promote skill
    fail_att = Attempt(
        id="att_fail",
        block_id=chosen.id,
        answer="bad answer",
        results=[CriterionResult(criterion_id="c1", met=False)],
        passed=False,
        feedback="Missed trade-off.",
        created_at=datetime.now(UTC),
    )
    finish_testout(store, "mod_g", fail_att)
    assert store.get("block", "bg_1", Block).status == "todo"
    assert store.get("skill_state", "dist-tx", SkillState).status == "self_assessed"

    # Passing attempt marks EVERY block of the module passed, promotes skill to defended, records evidence
    pass_att = Attempt(
        id="att_pass",
        block_id=chosen.id,
        answer="solid answer",
        results=[
            CriterionResult(criterion_id="c1", met=True),
            CriterionResult(criterion_id="c2", met=True),
        ],
        passed=True,
        feedback="Well reasoned.",
        created_at=datetime.now(UTC),
    )
    finish_testout(store, "mod_g", pass_att)

    for bid in ("bg_1", "bg_2", "bg_3"):
        blk = store.get("block", bid, Block)
        assert blk is not None
        assert blk.status == "passed"

    st = store.get("skill_state", "dist-tx", SkillState)
    assert st is not None
    assert st.level == Level.CONFIDENT
    assert st.status == "defended"
    assert "Tested out of Distributed Transactions" in st.evidence

    # Module with only ungrounded blocks -> picks last block, promotes to self_check
    mod_ungrounded = Module(
        id="mod_u",
        title="Paywalled Syllabus",
        resource_id="res_u",
        skills=["paywalled-skill"],
        reaches=Level.FAMILIAR,
        hours=2.0,
    )
    store.put("module", mod_ungrounded.id, mod_ungrounded)
    store.put(
        "skill_state",
        "paywalled-skill",
        SkillState(skill_id="paywalled-skill", name="Paywalled Skill", level=Level.NEW, status="self_assessed"),
    )
    bu1 = _make_block("bu_1", "mod_u", seq=0, grounded=False)
    bu2 = _make_block("bu_2", "mod_u", seq=1, grounded=False)
    store.put("block", bu1.id, bu1)
    store.put("block", bu2.id, bu2)

    chosen_u = start_testout(store, "mod_u")
    assert chosen_u is not None
    assert chosen_u.id == "bu_2"

    pass_u = pass_att.model_copy(update={"id": "att_pass_u", "block_id": chosen_u.id})
    finish_testout(store, "mod_u", pass_u)

    st_u = store.get("skill_state", "paywalled-skill", SkillState)
    assert st_u is not None
    assert st_u.level == Level.FAMILIAR
    assert st_u.status == "self_check"
    assert "Tested out of Paywalled Syllabus" in st_u.evidence


# ---------- 4. views/retrieval.py tests ----------


def test_retrieval_card_weakness_priority_14_day_spaced_and_7_day_cooldown(isolated_env: Path) -> None:
    store = Store(isolated_env / "retrieval.db")
    today_d = date(2026, 5, 20)

    mod = Module(
        id="m1",
        title="SQL Indexing",
        resource_id="r1",
        skills=["sql"],
        reaches=Level.CONFIDENT,
        hours=2.0,
    )
    store.put("module", mod.id, mod)

    blk_weak = _make_block(
        "b_weak",
        "m1",
        seq=0,
        status="in_progress",
        prompt="Main scenario for b_weak",
        drill_prompt="Targeted drill for b_weak missed criterion",
    )
    blk_old = _make_block(
        "b_old",
        "m1",
        seq=1,
        status="passed",
        prompt="Spaced scenario prompt for b_old passed 15 days ago",
        drill_prompt="Unused drill for b_old",
    )
    blk_recent = _make_block(
        "b_recent",
        "m1",
        seq=2,
        status="passed",
        prompt="Recent prompt passed only 5 days ago",
    )
    for b in (blk_weak, blk_old, blk_recent):
        store.put("block", b.id, b)

    # Attempts: b_old passed 15 days ago (>= 14), b_recent passed 5 days ago (< 14)
    store.put(
        "attempt",
        "att_old",
        Attempt(
            id="att_old",
            block_id="b_old",
            answer="ans",
            results=[CriterionResult(criterion_id="c1", met=True)],
            passed=True,
            feedback="ok",
            created_at=datetime(2026, 5, 5, 10, 0, tzinfo=UTC),  # 15 days before 2026-05-20
        ),
    )
    store.put(
        "attempt",
        "att_recent",
        Attempt(
            id="att_recent",
            block_id="b_recent",
            answer="ans",
            results=[CriterionResult(criterion_id="c1", met=True)],
            passed=True,
            feedback="ok",
            created_at=datetime(2026, 5, 15, 10, 0, tzinfo=UTC),  # 5 days before 2026-05-20
        ),
    )

    # Open weakness on b_weak
    store.put(
        "weakness",
        "w1",
        Weakness(
            id="w1",
            skill_id="sql",
            text="Explains write amplification",
            block_id="b_weak",
            open=True,
            created_at=datetime(2026, 5, 19, 10, 0, tzinfo=UTC),
        ),
    )

    # Call 1 on today_d -> picks open weakness block's drill_prompt
    card1 = retrieval_card(store, today_d)
    assert card1 is not None
    assert card1["block_id"] == "b_weak"
    assert card1["prompt"] == "Targeted drill for b_weak missed criterion"
    assert card1["source"] == "weakness"
    assert "b_weak" in store.kv_get("retrieval_log", {})

    # Call 2 on the same day -> b_weak is on 7-day cooldown, falls back to b_old (>= 14 days ago, its prompt)
    card2 = retrieval_card(store, today_d)
    assert card2 is not None
    assert card2["block_id"] == "b_old"
    assert card2["prompt"] == "Spaced scenario prompt for b_old passed 15 days ago"
    assert card2["source"] == "spaced"

    # Call 3 within 7 days (e.g. +3 days) -> both b_weak and b_old on cooldown, b_recent is only 8 days old (< 14) -> None
    assert retrieval_card(store, today_d + timedelta(days=3)) is None

    # Call 4 after 7 days (+7 days) -> b_weak cooldown expired, eligible again!
    card4 = retrieval_card(store, today_d + timedelta(days=7))
    assert card4 is not None
    assert card4["block_id"] == "b_weak"


# ---------- 5. routes/insight.py end-to-end TestClient tests ----------


def test_insight_routes_end_to_end(isolated_env: Path) -> None:
    store = Store(isolated_env / "routes_insight.db")
    created_dt = datetime.now(UTC) - timedelta(days=7)

    store.put(
        "profile",
        "me",
        Profile(
            background_text="Data practitioner",
            clean_text="Data practitioner",
            role="Analytics Engineer",
            hours_per_week=6.0,
            created_at=created_dt,
        ),
    )

    posting = Posting(
        id="p1",
        title="Analytics Engineer",
        company="Northstar",
        text=(
            "Must build dbt models, write advanced SQL, design Airflow DAGs, "
            "govern Looker semantic layers, and hold an active SnowPro license. "
            "Kubernetes is nice to have."
        ),
        requirements=[
            Requirement(skill_id="dbt", name="dbt", kind="must", category="tool", quote="build dbt models"),
            Requirement(skill_id="sql", name="SQL", kind="must", category="skill", quote="write advanced SQL"),
            Requirement(skill_id="airflow", name="Airflow", kind="must", category="tool", quote="design Airflow DAGs"),
            Requirement(skill_id="looker", name="Looker", kind="must", category="tool", quote="govern Looker semantic layers"),
            Requirement(skill_id="snowpro", name="SnowPro", kind="must", category="license", quote="active SnowPro license"),
            Requirement(skill_id="k8s", name="Kubernetes", kind="nice", category="tool", quote="Kubernetes is nice to have"),
        ],
    )
    store.put("posting", posting.id, posting)

    # User skill ratings:
    # - dbt: CONFIDENT (2) [must]
    # - sql: CONFIDENT (2) [must]
    # - airflow: FAMILIAR (1) [must]
    # - looker: NEW (0) [must]
    # - k8s: CONFIDENT (2) [nice - should NOT be returned by /api/standing]
    store.put("skill_state", "dbt", SkillState(skill_id="dbt", name="dbt", level=Level.CONFIDENT, status="self_assessed"))
    store.put("skill_state", "sql", SkillState(skill_id="sql", name="SQL", level=Level.CONFIDENT, status="self_assessed"))
    store.put("skill_state", "airflow", SkillState(skill_id="airflow", name="Airflow", level=Level.FAMILIAR, status="self_assessed"))
    store.put("skill_state", "looker", SkillState(skill_id="looker", name="Looker", level=Level.NEW, status="self_assessed"))
    store.put("skill_state", "snowpro", SkillState(skill_id="snowpro", name="SnowPro", level=Level.NEW, status="self_assessed"))
    store.put("skill_state", "k8s", SkillState(skill_id="k8s", name="Kubernetes", level=Level.CONFIDENT, status="self_assessed"))

    # Resources & Modules
    for sid, title, is_must in (
        ("dbt", "dbt Core Guide", True),
        ("sql", "Advanced SQL Tuning", True),
        ("airflow", "Airflow Orchestration", True),
        ("looker", "Looker Modeling", True),
        ("k8s", "Kubernetes Intro", False),
    ):
        res = Resource(
            id=f"res_{sid}",
            title=title,
            publisher="Docs",
            url=f"https://example.org/{sid}",
            kind="docs",
            origin="search",
            live=True,
            readable=True,
            words=1800,
            duration_minutes=30.0,
            duration_measured=True,
            sections=[
                Section(
                    title=f"{title} Section 1",
                    anchor_url=f"https://example.org/{sid}#s1",
                    words=1800,
                    minutes=30.0,
                    text="Detailed technical documentation section text for concepts and rubrics. " * 30,
                )
            ],
            skills=[sid],
        )
        store.put("resource", res.id, res)
        mod = Module(
            id=f"mod_{sid}",
            title=title,
            resource_id=res.id,
            skills=[sid],
            reaches=Level.CONFIDENT,
            hours=2.0,
            must=is_must,
            status="ready" if sid == "dbt" else "outline",
        )
        store.put("module", mod.id, mod)

    # Pre-populate 2 blocks for mod_dbt; leave mod_sql without blocks to test generate_module queueing on /testout
    b_dbt_1 = _make_block("b_dbt_1", "mod_dbt", seq=0, grounded=True, minutes=25.0)
    b_dbt_2 = _make_block("b_dbt_2", "mod_dbt", seq=1, grounded=True, minutes=35.0)
    store.put("block", b_dbt_1.id, b_dbt_1)
    store.put("block", b_dbt_2.id, b_dbt_2)

    plan = Plan(
        version=1,
        created_at=created_dt,
        reason="initial",
        module_order=["mod_dbt", "mod_sql", "mod_airflow", "mod_looker", "mod_k8s"],
        sprints=[
            Sprint(
                index=1,
                start=date.today() - timedelta(days=date.today().weekday()),
                end=date.today() - timedelta(days=date.today().weekday()) + timedelta(days=6),
                module_ids=["mod_dbt", "mod_sql"],
                block_ids=["b_dbt_1", "b_dbt_2"],
                locked=True,
            )
        ],
        feasibility=Feasibility(needed_hours=8.0, available_hours=60.0, fits=True),
    )
    store.put("plan", "1", plan)
    store.kv_set("plan_version", 1)

    fake_llm = FakeLLM(store, grade_met=True)
    app = create_app(
        store=store,
        llm_factory=lambda _s: fake_llm,
        token="test-secret-token",
        port=4321,
        run_inline=True,
    )
    client = TestClient(app, base_url="http://127.0.0.1:4321")
    _authenticate(client, "test-secret-token")

    # 1. GET /api/postings/decoded
    dec_resp = client.get("/api/postings/decoded")
    assert dec_resp.status_code == 200
    dec_list = dec_resp.json()
    assert len(dec_list) == 1
    assert dec_list[0]["posting_id"] == "p1"
    assert dec_list[0]["must_total"] == 5
    assert dec_list[0]["must_defended"] == 0
    assert dec_list[0]["must_in_plan"] == 4
    assert dec_list[0]["gates"] == ["SnowPro"]
    assert dec_list[0]["match_line"] == "Must-haves: 5 total · 2 claimed on your resume, not proven yet · 4 in your plan · 0 proven; hard requirements: SnowPro"

    # 2. POST /api/standing -> returns top 3 must-have modules by user's skill rating (dbt, sql, airflow)
    standing_resp = client.post("/api/standing")
    assert standing_resp.status_code == 200
    assert standing_resp.json() == {"module_ids": ["mod_dbt", "mod_sql", "mod_airflow"]}

    # 3. POST /api/modules/{id}/testout when blocks exist -> returns {block: Block} (last grounded block b_dbt_2)
    to_dbt_resp = client.post("/api/modules/mod_dbt/testout")
    assert to_dbt_resp.status_code == 200
    to_dbt_data = to_dbt_resp.json()
    assert "block" in to_dbt_data
    assert to_dbt_data["block"]["id"] == "b_dbt_2"

    # 4. POST /api/modules/{id}/testout when blocks are missing -> enqueues generate_module and returns {job: Job}
    to_sql_resp = client.post("/api/modules/mod_sql/testout")
    assert to_sql_resp.status_code == 200
    to_sql_data = to_sql_resp.json()
    assert "job" in to_sql_data
    assert to_sql_data["job"]["kind"] == "generate_module"
    assert to_sql_data["job"]["status"] == "done", to_sql_data["job"]["error"]

    # Subsequent call to /api/modules/mod_sql/testout now returns the generated block
    to_sql_ready = client.post("/api/modules/mod_sql/testout")
    assert to_sql_ready.status_code == 200
    assert "block" in to_sql_ready.json()

    # 5. POST /api/modules/{id}/testout/answer -> grades via proof.grade and runs finish_testout
    ans_resp = client.post(
        "/api/modules/mod_dbt/testout/answer",
        json={
            "answer": (
                "We partition the incremental dbt model by event_date and merge on a surrogate key "
                "to keep warehouse scan bytes low while validating grain uniqueness in CI."
            )
        },
    )
    assert ans_resp.status_code == 200
    ans_job = ans_resp.json()
    assert ans_job["kind"] == "testout"
    assert ans_job["status"] == "done"
    assert ans_job["result"]["passed"] is True

    # Both blocks of mod_dbt are now passed, and dbt skill is defended with 'Tested out of dbt Core Guide'
    assert store.get("block", "b_dbt_1", Block).status == "passed"
    assert store.get("block", "b_dbt_2", Block).status == "passed"
    dbt_state = store.get("skill_state", "dbt", SkillState)
    assert dbt_state is not None
    assert dbt_state.status == "defended"
    assert "Tested out of dbt Core Guide" in dbt_state.evidence

    # Decoder now reflects 1 defended must-have and mirror_phrase for dbt
    dec_after = client.get("/api/postings/decoded").json()[0]
    assert dec_after["must_defended"] == 1
    dbt_item = next(it for it in dec_after["items"] if it["requirement"]["skill_id"] == "dbt")
    assert dbt_item["gap_type"] == "met"
    assert dbt_item["mirror_phrase"] == "build dbt models"

    # 6. GET /api/progress -> shows 2 passed blocks (1.0h) and posting_fit p1=1 in the current week
    prog_resp = client.get("/api/progress")
    assert prog_resp.status_code == 200
    prog_points = prog_resp.json()
    assert len(prog_points) == 2
    latest_pt = prog_points[-1]
    assert latest_pt["blocks_passed"] == 2
    assert latest_pt["hours"] == 1.0
    assert latest_pt["skills_by_proof"]["defended"] == 1
    assert latest_pt["posting_fit"]["p1"] == 1

    # 7. GET /api/retrieval -> returns null when no open weakness and no block passed >= 14 days ago
    assert client.get("/api/retrieval").json() is None

    # Add an open weakness on b_dbt_1 -> GET /api/retrieval returns its drill card, then null on immediate repeat
    store.put(
        "weakness",
        "wk_1",
        Weakness(
            id="wk_1",
            skill_id="dbt",
            text="Explains incremental merge trade-off",
            block_id="b_dbt_1",
            open=True,
            created_at=datetime.now(UTC),
        ),
    )
    ret_resp = client.get("/api/retrieval")
    assert ret_resp.status_code == 200
    ret_card = ret_resp.json()
    assert ret_card is not None
    assert ret_card["block_id"] == "b_dbt_1"
    assert ret_card["prompt"] == "Drill prompt for b_dbt_1"
    assert client.get("/api/retrieval").json() is None

    # Error handling checks
    assert client.post("/api/modules/unknown_mod/testout").status_code == 404
    assert client.post("/api/modules/unknown_mod/testout/answer", json={"answer": "valid"}).status_code == 404
    assert client.post("/api/modules/mod_dbt/testout/answer", json={"answer": "   "}).status_code == 400
