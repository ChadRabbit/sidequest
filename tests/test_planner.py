"""Comprehensive tests for sidequest.planner pure deterministic modules."""

from __future__ import annotations

import ast
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
import random

from sidequest.models import (
    Block,
    Criterion,
    Level,
    Module,
    Plan,
    Profile,
    Rubric,
    Sprint,
    Weakness,
)
from sidequest.planner.escape import after_attempt
from sidequest.planner.order import order_modules
from sidequest.planner.plan import build_plan, feasibility
from sidequest.planner.rebalance import rebalance
from sidequest.planner.today import today


def _mod(
    mid: str,
    *,
    hours: float = 4.0,
    must: bool = True,
    reaches: Level = Level.FAMILIAR,
    depends_on: list[str] | None = None,
    skills: list[str] | None = None,
) -> Module:
    return Module(
        id=mid,
        title=f"Module {mid}",
        resource_id=f"res-{mid}",
        skills=skills or [f"skill-{mid}"],
        reaches=reaches,
        hours=hours,
        depends_on=depends_on or [],
        must=must,
    )


def _block(
    bid: str,
    module_id: str,
    seq: int = 0,
    *,
    minutes: float = 25.0,
    status: str = "todo",
    attempts: int = 0,
    escape_stage: int = 0,
) -> Block:
    return Block(
        id=bid,
        module_id=module_id,
        seq=seq,
        title=f"Block {bid}",
        url=f"https://example.com/{module_id}/{bid}",
        minutes=minutes,
        prompt="Explain your approach to the scenario.",
        rubric=Rubric(criteria=[Criterion(id="c1", text="Addresses trade-offs", must=True)]),
        worked_example="Worked example text",
        drill_prompt="Smaller drill prompt",
        grounded=True,
        status=status,  # type: ignore[arg-type]
        attempts=attempts,
        escape_stage=escape_stage,  # type: ignore[arg-type]
    )


def test_planner_has_no_forbidden_imports() -> None:
    planner_dir = Path(__file__).resolve().parent.parent / "src" / "sidequest" / "planner"
    forbidden = {"providers", "fetch", "httpx", "sqlite3", "sqlite", "db"}
    for py_file in planner_dir.glob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    parts = set(alias.name.split("."))
                    assert not (parts & forbidden), f"{py_file.name} imports {alias.name}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                parts = set(node.module.split("."))
                assert not (parts & forbidden), f"{py_file.name} imports from {node.module}"


# ---------- order.py ----------


def test_order_modules_topological_and_priority() -> None:
    m_adv = _mod("m_adv", must=True, reaches=Level.CONFIDENT, depends_on=["m_base"])
    m_base = _mod("m_base", must=True, reaches=Level.FAMILIAR)
    m_nice = _mod("m_nice", must=False, reaches=Level.FAMILIAR)
    m_must_conf = _mod("m_must_conf", must=True, reaches=Level.CONFIDENT)
    m_must_fam_a = _mod("m_must_fam_a", must=True, reaches=Level.FAMILIAR)

    ordered = order_modules([m_adv, m_nice, m_must_conf, m_base, m_must_fam_a])
    # Must + FAMILIAR first (alphabetical: m_base, m_must_fam_a), then must + CONFIDENT (m_adv, m_must_conf), then nice
    assert ordered == ["m_base", "m_must_fam_a", "m_adv", "m_must_conf", "m_nice"]


def test_order_modules_cycle_breaking_and_determinism() -> None:
    # 3-cycle: m2 depends on m1, m3 depends on m2, m1 depends on m3.
    # Edge into lexicographically smallest id ("m1") is m3 -> m1, which is dropped.
    m1 = _mod("m1", depends_on=["m3"])
    m2 = _mod("m2", depends_on=["m1"])
    m3 = _mod("m3", depends_on=["m2"])

    expected = ["m1", "m2", "m3"]
    assert order_modules([m1, m2, m3]) == expected

    # Verify determinism across all permutations / shuffles
    items = [m1, m2, m3]
    rng = random.Random(42)
    for _ in range(15):
        shuffled = list(items)
        rng.shuffle(shuffled)
        assert order_modules(shuffled) == expected


def test_order_modules_overlapping_cycles_and_self_loop() -> None:
    a = _mod("a", depends_on=["a", "b", "unknown"])
    b = _mod("b", depends_on=["c"])
    c = _mod("c", depends_on=["a", "b"])
    assert order_modules([c, b, a]) == ["a", "b", "c"]
    assert order_modules([]) == []


# ---------- plan.py (feasibility & build_plan) ----------


def test_feasibility_fits_and_default_deadline() -> None:
    today_date = date(2026, 11, 25)
    # Default deadline = today + 84 days = 12 weeks.
    # available_hours = 6.0 * 12 * 0.85 = 61.2
    prof = Profile(background_text="bg", role="Analyst", hours_per_week=6.0)
    mods = [_mod("m1", hours=20.0, must=True), _mod("m2", hours=30.0, must=True), _mod("m3", hours=10.0, must=False)]
    f = feasibility(mods, prof, today_date)
    assert f.needed_hours == 50.0
    assert f.available_hours == 61.2
    assert f.fits is True
    assert f.options == []


def test_feasibility_not_fitting_options_math() -> None:
    today_date = date(2026, 11, 25)
    # 4 weeks deadline -> 28 days. hpw = 5.0 -> available = 5 * 4 * 0.85 = 17.0h
    prof = Profile(
        background_text="bg",
        role="Engineer",
        hours_per_week=5.0,
        deadline=today_date + timedelta(days=28),
    )
    # Must modules: m1 (10h), m2 (6h), m3 (12h) -> needed = 28.0h
    # Top-K must that fit in 17.0h: m1 (10h) + m2 (6h) = 16h <= 17h -> K = 2
    mods = [
        _mod("m1", hours=10.0, must=True),
        _mod("m2", hours=6.0, must=True),
        _mod("m3", hours=12.0, must=True),
        _mod("m4", hours=5.0, must=False),
    ]
    f = feasibility(mods, prof, today_date)
    assert f.fits is False
    assert f.needed_hours == 28.0
    assert f.available_hours == 17.0

    # Option 1: extend deadline
    # needed_weeks = ceil(28.0 / (5.0 * 0.85)) = ceil(28 / 4.25) = ceil(6.588) = 7 weeks
    expected_date = (today_date + timedelta(days=7 * 7)).isoformat()
    assert f"extend deadline to {expected_date}" in f.options

    # Option 2: add N h/week (rounded up to 0.5)
    # extra_hpw = (28.0 - 17.0) / (4 * 0.85) = 11.0 / 3.4 = 3.235 -> rounded up to 0.5 is 3.5
    assert "add 3.5 h/week" in f.options

    # Option 4: narrow to top-K must modules that fit
    assert "narrow to top 2 must modules" in f.options


def test_feasibility_drop_nice_to_haves_when_must_alone_fits() -> None:
    today_date = date(2026, 11, 25)
    prof = Profile(
        background_text="bg",
        role="Engineer",
        hours_per_week=5.0,
        deadline=today_date + timedelta(days=28),  # available = 17.0h
    )
    mods = [
        _mod("m1", hours=15.0, must=True),
        _mod("m2", hours=10.0, must=False),
    ]
    f = feasibility(mods, prof, today_date)
    assert f.fits is True
    assert "drop nice-to-haves" in f.options


def test_build_plan_monday_alignment_and_spanning_modules() -> None:
    # 2026-11-25 is a Wednesday; Monday of that week is 2026-11-23
    today_date = date(2026, 11, 25)
    prof = Profile(background_text="bg", role="Dev", hours_per_week=6.0)
    # m1 = 4h, m2 = 5h (spans sprint 1 [2h] and sprint 2 [3h]), m3 = 3h (sprint 2 [3h])
    mods = [
        _mod("m1", hours=4.0),
        _mod("m2", hours=5.0, depends_on=["m1"]),
        _mod("m3", hours=3.0, depends_on=["m2"]),
    ]
    plan = build_plan(mods, prof, today_date, previous=None, reason="initial")
    assert plan.version == 1
    assert plan.module_order == ["m1", "m2", "m3"]
    assert len(plan.sprints) == 2

    s1, s2 = plan.sprints
    assert s1.index == 1
    assert s1.start == date(2026, 11, 23)
    assert s1.end == date(2026, 11, 29)
    assert s1.start.weekday() == 0
    assert s1.module_ids == ["m1", "m2"]
    assert s1.block_ids == []
    assert s1.locked is True

    assert s2.index == 2
    assert s2.start == date(2026, 11, 30)
    assert s2.end == date(2026, 12, 6)
    assert s2.module_ids == ["m2", "m3"]
    assert s2.block_ids == []
    assert s2.locked is False


def test_build_plan_preserves_locked_sprints_and_started_modules() -> None:
    today_date = date(2026, 11, 25)
    prof = Profile(background_text="bg", role="Dev", hours_per_week=6.0)
    m1 = _mod("m1", hours=6.0)
    m2 = _mod("m2", hours=6.0)
    m3 = _mod("m3", hours=6.0)

    plan1 = build_plan([m1, m2, m3], prof, today_date)
    assert plan1.version == 1
    assert plan1.sprints[0].module_ids == ["m1"]
    assert plan1.sprints[0].locked is True

    # Simulate blocks generated for m1 and m2 (m2 has an in_progress block)
    b2 = _block("b2", "m2", seq=0, status="in_progress")
    m4 = _mod("m4", hours=6.0)

    # Re-plan with [m3, m4], omitting m1 (in locked sprint 1) and m2 (has in_progress block)
    plan2 = build_plan([m3, m4], prof, today_date, previous=plan1, reason="replan", blocks=[b2])
    assert plan2.version == 2
    # Sprint 1 preserved intact
    assert plan2.sprints[0].module_ids == ["m1"]
    assert plan2.sprints[0].locked is True
    # Protected module m2 and preserved module m1 are not dropped
    assert "m1" in plan2.module_order
    assert "m2" in plan2.module_order
    all_scheduled = [mid for s in plan2.sprints for mid in s.module_ids]
    assert "m1" in all_scheduled
    assert "m2" in all_scheduled
    assert "m3" in all_scheduled
    assert "m4" in all_scheduled


# ---------- today.py ----------


def test_today_budgets_20_45_90_and_in_progress_priority() -> None:
    today_date = date(2026, 11, 25)
    prof = Profile(background_text="bg", role="Dev", hours_per_week=10.0)
    m1 = _mod("m1", hours=4.0)
    m2 = _mod("m2", hours=4.0, depends_on=["m1"])
    plan = build_plan([m1, m2], prof, today_date)

    blocks = [
        _block("m1-b0", "m1", seq=0, minutes=20.0, status="todo"),
        _block("m1-b1", "m1", seq=1, minutes=20.0, status="todo"),
        _block("m1-b2", "m1", seq=2, minutes=25.0, status="todo"),
        _block("m1-b3", "m1", seq=3, minutes=20.0, status="todo"),
        _block("m1-b4", "m1", seq=4, minutes=20.0, status="todo"),
        _block("m2-b0", "m2", seq=0, minutes=20.0, status="todo"),
    ]

    # 20 min -> 1 block
    res_20 = today(plan, [m1, m2], blocks, minutes=20, low_energy=False, weaknesses=[], today=today_date)
    assert [b.id for b in res_20] == ["m1-b0"]

    # 45 min -> up to 2 consecutive blocks of ONE module fitting within 45 min (20 + 20 = 40 <= 45)
    res_45 = today(plan, [m1, m2], blocks, minutes=45, low_energy=False, weaknesses=[], today=today_date)
    assert [b.id for b in res_45] == ["m1-b0", "m1-b1"]

    # 90 min -> up to 4 consecutive blocks fitting within 90 min (20 + 20 + 25 + 20 = 85 <= 90)
    res_90 = today(plan, [m1, m2], blocks, minutes=90, low_energy=False, weaknesses=[], today=today_date)
    assert [b.id for b in res_90] == ["m1-b0", "m1-b1", "m1-b2", "m1-b3"]

    # If m2 has an in_progress block, m2 is chosen over m1
    blocks_in_prog = [*blocks[:-1], _block("m2-b0", "m2", seq=0, minutes=20.0, status="in_progress")]
    res_ip = today(plan, [m1, m2], blocks_in_prog, minutes=20, low_energy=False, weaknesses=[], today=today_date)
    assert [b.id for b in res_ip] == ["m2-b0"]


def test_today_single_block_exceeding_budget_and_minute_cap() -> None:
    today_date = date(2026, 11, 25)
    prof = Profile(background_text="bg", role="Dev", hours_per_week=10.0)
    m1 = _mod("m1", hours=4.0)
    plan = build_plan([m1], prof, today_date)

    blocks = [
        _block("m1-b0", "m1", seq=0, minutes=30.0, status="todo"),
        _block("m1-b1", "m1", seq=1, minutes=25.0, status="todo"),
    ]
    # For 20 min budget, single block is 30 min (>20), still returns that 1 block
    res_20 = today(plan, [m1], blocks, minutes=20, low_energy=False, weaknesses=[], today=today_date)
    assert [b.id for b in res_20] == ["m1-b0"]

    # For 45 min budget, 30 + 25 = 55 > 45, so only 1 block is returned
    res_45 = today(plan, [m1], blocks, minutes=45, low_energy=False, weaknesses=[], today=today_date)
    assert [b.id for b in res_45] == ["m1-b0"]


def test_today_low_energy_and_weakness_preference() -> None:
    today_date = date(2026, 11, 25)
    prof = Profile(background_text="bg", role="Dev", hours_per_week=10.0)
    # m1 and m2 have equal structural order (both must=True, reaches=FAMILIAR, no dependencies)
    m1 = _mod("m1", hours=3.0, skills=["sql"])
    m2 = _mod("m2", hours=3.0, skills=["python"])
    plan = build_plan([m1, m2], prof, today_date)

    blocks = [
        _block("m1-b0", "m1", seq=0, minutes=35.0, status="todo"),
        _block("m2-b0", "m2", seq=0, minutes=20.0, status="todo"),
        _block("m2-b1", "m2", seq=1, minutes=20.0, status="todo"),
    ]

    # Low energy picks the single shortest todo block in the current sprint
    res_low = today(plan, [m1, m2], blocks, minutes=90, low_energy=True, weaknesses=[], today=today_date)
    assert [b.id for b in res_low] == ["m2-b0"]

    # Weakness preference: m2 has an open weakness on "python", so m2 is preferred over m1 of equal order
    weak = Weakness(
        id="w1",
        skill_id="python",
        text="Missed edge case handling",
        block_id="old-b",
        open=True,
        created_at=datetime.now(UTC),
    )
    res_weak = today(plan, [m1, m2], blocks, minutes=45, low_energy=False, weaknesses=[weak], today=today_date)
    assert [b.id for b in res_weak] == ["m2-b0", "m2-b1"]


# ---------- escape.py ----------


def test_escape_after_attempt_stages() -> None:
    b0 = _block("b1", "m1", seq=0, status="todo", attempts=0, escape_stage=0)

    # 1st fail -> attempts=1, status=in_progress, escape_stage=0
    b1 = after_attempt(b0, passed=False)
    assert b1.attempts == 1
    assert b1.status == "in_progress"
    assert b1.escape_stage == 0

    # 2nd fail -> attempts=2, status=in_progress, escape_stage=1
    b2 = after_attempt(b1, passed=False)
    assert b2.attempts == 2
    assert b2.status == "in_progress"
    assert b2.escape_stage == 1

    # 3rd fail -> attempts=3, status=in_progress, escape_stage=2
    b3 = after_attempt(b2, passed=False)
    assert b3.attempts == 3
    assert b3.status == "in_progress"
    assert b3.escape_stage == 2

    # Pass -> status=passed
    b4 = after_attempt(b3, passed=True)
    assert b4.status == "passed"
    assert b4.attempts == 3
    assert b4.escape_stage == 2


# ---------- rebalance.py ----------


def test_rebalance_moves_past_unfinished_modules_forward_and_locks_only_current() -> None:
    # Create a plan starting 2 weeks ago (Monday 2026-11-09)
    start_date = date(2026, 11, 9)
    prof = Profile(background_text="bg", role="Dev", hours_per_week=4.0)
    m1 = _mod("m1", hours=4.0)
    m2 = _mod("m2", hours=4.0, depends_on=["m1"])
    m3 = _mod("m3", hours=4.0, depends_on=["m2"])
    m4 = _mod("m4", hours=4.0, depends_on=["m3"])

    plan = build_plan([m1, m2, m3, m4], prof, start_date)
    assert len(plan.sprints) == 4
    assert plan.sprints[0].locked is True

    # Today is Wednesday 2026-11-25 (inside Sprint 3: 2026-11-23..2026-11-29).
    # Sprints 1 and 2 ended before today.
    today_date = date(2026, 11, 25)
    rebalanced = rebalance(plan, today_date)

    # Nothing deleted from module_order
    assert rebalanced.module_order == ["m1", "m2", "m3", "m4"]

    # Sprints from the current week on (Sprint 3 and Sprint 4) contain all unfinished modules in order
    current_sprint = next(s for s in rebalanced.sprints if s.start <= today_date <= s.end)
    assert current_sprint.index == 3
    assert current_sprint.module_ids == ["m1", "m2", "m3"]

    # Locked flag is ONLY on the current sprint
    for s in rebalanced.sprints:
        if s.index == current_sprint.index:
            assert s.locked is True
        else:
            assert s.locked is False
