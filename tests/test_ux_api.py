"""Tests for UX v3 backend additions: home, targets, add_posting, cancel/retry, proof hydration, and service metadata."""

from __future__ import annotations

import sys
import threading
import types
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, TypeVar

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from sidequest import service
from sidequest.api import create_app
from sidequest.db import Store
from sidequest.jobs import JobQueue
from sidequest.models import (
    Application,
    Attempt,
    Block,
    Criterion,
    CriterionResult,
    Feasibility,
    Gap,
    Job,
    Level,
    Module,
    Plan,
    PositioningKit,
    Posting,
    ProbeResult,
    Profile,
    Proposal,
    ProviderConfig,
    Requirement,
    Resource,
    Rubric,
    SearchHit,
    Section,
    Signal,
    Skill,
    SkillState,
    Sprint,
    Weakness,
)
from sidequest.outcomes import positioning
from sidequest.providers.base import LLM, ProviderError
from sidequest.watch.apply import apply_proposal

T = TypeVar("T", bound=BaseModel)


class FakeProvider:
    name = "openai_compat"
    model = "qwen2.5:14b"

    def probe(self) -> ProbeResult:
        return ProbeResult(name="openai_compat", installed=True, version="1.0", isolation_ok=True)

    def complete(self, system: str, prompt: str, *, timeout_s: int = 300) -> str:
        return "<<<JSON\n{}\nJSON>>>"

    def search(self, query: str, *, max_results: int = 8) -> list[SearchHit]:
        return []


class FakeLLM(LLM):
    """Fake LLM supporting structured/text/search calls without network or CLI subprocesses."""

    def __init__(self, store: Store, *, fail_with: Exception | None = None) -> None:
        super().__init__(FakeProvider(), store)
        self.fail_with = fail_with
        self.calls: list[tuple[str, str]] = []

    def structured(self, system: str, prompt: str, schema: type[T], *, task: str) -> T:
        self.calls.append(("structured", task))
        if self.fail_with is not None:
            raise self.fail_with
        raise NotImplementedError(f"Unexpected structured task in FakeLLM: {task}")

    def text(self, system: str, prompt: str, *, task: str) -> str:
        self.calls.append(("text", task))
        if self.fail_with is not None:
            raise self.fail_with
        return "Focus on the trade-off."

    def search(self, query: str, *, max_results: int = 8) -> list[SearchHit]:
        self.calls.append(("search", query))
        if self.fail_with is not None:
            raise self.fail_with
        return []


@pytest.fixture
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("SIDEQUEST_HOME", str(tmp_path))
    return tmp_path


def _authenticate(client: TestClient, token: str) -> None:
    resp = client.get(f"/auth?token={token}", follow_redirects=False)
    assert resp.status_code == 303


def _install_module(monkeypatch: pytest.MonkeyPatch, name: str, mod: types.ModuleType) -> None:
    monkeypatch.setitem(sys.modules, name, mod)
    parent_name, attr = name.rsplit(".", 1)
    if parent_name in sys.modules:
        monkeypatch.setattr(sys.modules[parent_name], attr, mod, raising=False)


def _make_block(
    bid: str,
    module_id: str,
    seq: int,
    *,
    title: str | None = None,
    minutes: float = 30.0,
    status: str = "todo",
    grounded: bool = True,
) -> Block:
    return Block(
        id=bid,
        module_id=module_id,
        seq=seq,
        title=title or f"Block {bid}",
        url=f"https://example.org/{module_id}#{bid}",
        minutes=minutes,
        minutes_measured=True,
        concepts=["Core concept"],
        prompt=f"Apply {bid} to a scenario.",
        rubric=Rubric(
            criteria=[
                Criterion(id="c1", text="Names the right mechanism", must=True),
                Criterion(id="c2", text="Explains a concrete trade-off", must=True),
            ]
        ),
        worked_example="Example",
        drill_prompt="Drill",
        grounded=grounded,
        status=status,  # type: ignore[arg-type]
    )


def _seed_home_plan(store: Store, *, today_d: date) -> None:
    monday = today_d - timedelta(days=today_d.weekday())
    store.kv_set(
        "provider",
        ProviderConfig(
            name="openai_compat",
            model="qwen2.5:14b",
            base_url="http://127.0.0.1:11434/v1",
        ).model_dump(),
    )
    store.put(
        "profile",
        "me",
        Profile(
            background_text="Python developer",
            clean_text="Python developer",
            role="Platform Engineer",
            seniority="mid",
            region="Remote",
            hours_per_week=6.0,
            deadline=monday + timedelta(weeks=8),
            created_at=datetime.now(UTC) - timedelta(days=10),
        ),
    )

    store.put(
        "posting",
        "post_1",
        Posting(
            id="post_1",
            title="Senior Platform Engineer",
            company="Northstar",
            text="Need SQL, Docker, and Kubernetes. Terraform is nice.",
            requirements=[
                Requirement(skill_id="sql", name="SQL", kind="must", category="skill", quote="Need SQL"),
                Requirement(skill_id="docker", name="Docker", kind="must", category="tool", quote="Docker"),
                Requirement(skill_id="terraform", name="Terraform", kind="nice", category="tool", quote="Terraform is nice"),
            ],
        ),
    )
    store.put(
        "posting",
        "post_2",
        Posting(
            id="post_2",
            title="Cloud Engineer",
            company="Orbit",
            text="Need SQL and Kubernetes.",
            requirements=[
                Requirement(skill_id="sql", name="SQL", kind="must", category="skill", quote="Need SQL"),
                Requirement(skill_id="k8s", name="Kubernetes", kind="must", category="tool", quote="Kubernetes"),
            ],
        ),
    )

    store.put("skill", "sql", Skill(id="sql", name="SQL"))
    store.put("skill", "docker", Skill(id="docker", name="Docker"))
    store.put("skill", "k8s", Skill(id="k8s", name="Kubernetes"))
    store.put("skill", "terraform", Skill(id="terraform", name="Terraform"))

    # 3 unique must skills across postings: sql (defended), docker (self_check), k8s (self_assessed) -> 2/3 proven
    store.put("skill_state", "sql", SkillState(skill_id="sql", name="SQL", level=Level.CONFIDENT, status="defended"))
    store.put("skill_state", "docker", SkillState(skill_id="docker", name="Docker", level=Level.FAMILIAR, status="self_check"))
    store.put("skill_state", "k8s", SkillState(skill_id="k8s", name="Kubernetes", level=Level.NEW, status="self_assessed"))
    store.put("skill_state", "terraform", SkillState(skill_id="terraform", name="Terraform", level=Level.CONFIDENT, status="artifact_backed"))

    mod_1 = Module(id="mod_1", title="SQL Deep Dive", resource_id="res_1", skills=["sql"], reaches=Level.CONFIDENT, hours=2.0, must=True, status="ready")
    mod_2 = Module(id="mod_2", title="Container Runtime", resource_id="res_2", skills=["docker"], reaches=Level.FAMILIAR, hours=2.0, must=True, status="generating")
    mod_3 = Module(id="mod_3", title="Kubernetes Core", resource_id="res_3", skills=["k8s"], reaches=Level.CONFIDENT, hours=3.0, must=True, status="ready")
    for m in (mod_1, mod_2, mod_3):
        store.put("module", m.id, m)

    # Sprint 1 (current week): b1 passed (30m), b2 deferred (30m), b3 todo (30m -> Today focus), b4 todo (30m -> up_next #1)
    # Sprint 2 (next week): b5 todo (25m -> up_next #2)
    b1 = _make_block("b1", "mod_1", 0, title="SQL Joins", minutes=30.0, status="passed")
    b2 = _make_block("b2", "mod_1", 1, title="SQL Deferred", minutes=30.0, status="deferred")
    b3 = _make_block("b3", "mod_1", 2, title="SQL Window Functions", minutes=30.0, status="todo")
    b4 = _make_block("b4", "mod_1", 3, title="SQL Query Plans", minutes=30.0, status="todo")
    b5 = _make_block("b5", "mod_3", 0, title="Pods and Deployments", minutes=25.0, status="todo")
    for b in (b1, b2, b3, b4, b5):
        store.put("block", b.id, b)

    s1 = Sprint(
        index=1,
        start=monday,
        end=monday + timedelta(days=6),
        module_ids=["mod_1", "mod_2"],
        block_ids=["b1", "b2", "b3", "b4"],
        locked=True,
    )
    s2 = Sprint(
        index=2,
        start=monday + timedelta(days=7),
        end=monday + timedelta(days=13),
        module_ids=["mod_3"],
        block_ids=["b5"],
        locked=False,
    )
    plan = Plan(
        version=1,
        created_at=datetime.now(UTC),
        reason="initial",
        module_order=["mod_1", "mod_2", "mod_3"],
        sprints=[s1, s2],
        feasibility=Feasibility(needed_hours=7.0, available_hours=40.0, fits=True),
    )
    store.put("plan", "1", plan)
    store.kv_set("plan_version", 1)

    # Proposals: 2 open, 1 accepted for future boundary, 1 accepted already active today
    ts = datetime.now(UTC)
    store.put(
        "proposal",
        "p_open_1",
        Proposal(id="p_open_1", signal_id="s1", impact="integrates", title="Open 1", plan_effect="+15m", status="open", available_from=s2.start, created_at=ts),
    )
    store.put(
        "proposal",
        "p_open_2",
        Proposal(id="p_open_2", signal_id="s2", impact="replaces", title="Open 2", plan_effect="Swap", status="open", available_from=s2.start, created_at=ts),
    )
    store.put(
        "proposal",
        "p_queued",
        Proposal(id="p_queued", signal_id="s3", impact="integrates", title="Queued", plan_effect="+15m", status="accepted", available_from=today_d + timedelta(days=2), created_at=ts),
    )
    store.put(
        "proposal",
        "p_active",
        Proposal(id="p_active", signal_id="s4", impact="hard", title="Active", plan_effect="Now", status="accepted", available_from=today_d, created_at=ts),
    )

    # Attempts: today, yesterday, 2 days ago (and a gap on day-3, then day-4) -> streak_days == 3
    for days_ago, aid in ((0, "a0"), (1, "a1"), (2, "a2"), (4, "a4")):
        d = today_d - timedelta(days=days_ago)
        store.put(
            "attempt",
            aid,
            Attempt(
                id=aid,
                block_id="b1",
                answer="ans",
                results=[],
                passed=True,
                feedback="ok",
                created_at=datetime(d.year, d.month, d.day, 12, 0, tzinfo=UTC),
            ),
        )


def test_home_summary_numbers_and_provider_labels(isolated_env: Path) -> None:
    store = Store(isolated_env / "home.db")
    today_d = date.today()
    _seed_home_plan(store, today_d=today_d)

    app = create_app(store=store, llm_factory=lambda s: FakeLLM(s), run_inline=True)
    client = TestClient(app, base_url="http://127.0.0.1:4321")
    _authenticate(client, app.state.auth_token)

    resp = client.get("/api/home")
    assert resp.status_code == 200
    data = resp.json()

    assert data["goal"] == "Platform Engineer"
    assert data["provider_label"] == "Ollama · qwen2.5:14b"
    assert data["must_proven"] == 2
    assert data["must_total"] == 3
    assert data["open_updates"] == 2
    assert data["queued_updates"] == 1
    assert data["preparing"] == 1  # mod_2 has status='generating'
    assert data["streak_days"] == 3

    week = data["week"]
    monday = today_d - timedelta(days=today_d.weekday())
    assert week["sprint_index"] == 1
    assert week["sprint_count"] == 2
    assert week["start"] == monday.isoformat()
    assert week["end"] == (monday + timedelta(days=6)).isoformat()
    assert week["next_boundary"] == (monday + timedelta(days=7)).isoformat()
    assert week["blocks_done"] == 1
    assert week["blocks_total"] == 4
    assert week["minutes_done"] == pytest.approx(30.0)
    assert week["minutes_planned"] == pytest.approx(120.0)

    # Today(45) picks [b3] (30m), so up_next is the next 2 unpassed/undeferred blocks: b4, b5
    assert [u["block_id"] for u in data["up_next"]] == ["b4", "b5"]
    assert data["up_next"][0]["module_title"] == "SQL Deep Dive"
    assert data["up_next"][1]["module_title"] == "Kubernetes Core"

    # Check other provider_label mappings
    cases = [
        (ProviderConfig(name="openai_compat", base_url="http://localhost:11434/v1", model=""), "Ollama"),
        (ProviderConfig(name="openai_compat", base_url="https://api.openai.com/v1", model="gpt-4o"), "OpenAI-compatible API · gpt-4o"),
        (ProviderConfig(name="claude_cli", model="sonnet"), "Claude Code · sonnet"),
        (ProviderConfig(name="gemini_cli", model=""), "Gemini CLI"),
        (ProviderConfig(name="codex_cli", model="o3"), "Codex CLI · o3"),
        (ProviderConfig(name="agy", model=""), "Antigravity"),
        (ProviderConfig(name="anthropic", model="claude-sonnet-5-5"), "Anthropic API · claude-sonnet-5-5"),
    ]
    for cfg, expected_label in cases:
        store.kv_set("provider", cfg.model_dump())
        assert client.get("/api/home").json()["provider_label"] == expected_label


def test_targets_status_order_application_and_kit(isolated_env: Path) -> None:
    store = Store(isolated_env / "targets.db")
    ts = datetime.now(UTC)

    store.put("posting", "p1", Posting(id="p1", title="", company="Alpha", text="Need SQL"))
    store.put(
        "posting",
        "p2",
        Posting(
            id="p2",
            title="Backend Dev",
            company="Beta",
            text="Need Python",
            requirements=[Requirement(skill_id="python", name="Python", kind="must", category="skill", quote="Need Python")],
        ),
    )
    store.put("posting", "p3", Posting(id="p3", title="", company="Gamma", url="https://example.org/p3", text=""))

    # p1: decoding (running job); p2: ready + application + kit; p3: failed job + fallback title 'Target job 3'
    store.put("job", "j_p1", Job(id="j_p1", kind="add_posting", status="running", payload={"posting_id": "p1"}, created_at=ts, updated_at=ts))
    store.put("job", "j_p2", Job(id="j_p2", kind="add_posting", status="done", payload={"posting_id": "p2"}, created_at=ts, updated_at=ts))
    store.put("job", "j_p3", Job(id="j_p3", kind="add_posting", status="failed", payload={"posting_id": "p3"}, created_at=ts, updated_at=ts))

    store.put("application", "app_p2", Application(id="app_p2", posting_id="p2", status="screen"))
    positioning._save_positioning(
        store,
        PositioningKit(posting_id="p2", resume_bullets=["Built Python services"], talking_points=["Point"], words_to_use=["Python"]),
    )

    app = create_app(store=store, llm_factory=lambda s: FakeLLM(s), run_inline=True)
    client = TestClient(app, base_url="http://127.0.0.1:4321")
    _authenticate(client, app.state.auth_token)

    resp = client.get("/api/targets")
    assert resp.status_code == 200
    targets = resp.json()
    assert [t["posting_id"] for t in targets] == ["p1", "p2", "p3"]

    assert targets[0]["title"] == "Target job 1"
    assert targets[0]["status"] == "decoding"
    assert targets[0]["has_kit"] is False
    assert targets[0]["application"] is None

    assert targets[1]["title"] == "Backend Dev"
    assert targets[1]["status"] == "ready"
    assert targets[1]["has_kit"] is True
    assert targets[1]["application"]["id"] == "app_p2"
    assert targets[1]["decoded"]["must_total"] == 1

    assert targets[2]["title"] == "Target job 3"
    assert targets[2]["status"] == "failed"


def test_add_posting_job_creates_proposals_for_new_gaps_and_accept_updates_next_sprint(
    isolated_env: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = Store(isolated_env / "add_posting.db")
    today_d = date.today()
    monday = today_d - timedelta(days=today_d.weekday())

    store.put(
        "profile",
        "me",
        Profile(
            background_text="SQL analyst",
            clean_text="SQL analyst",
            role="Data Platform Engineer",
            hours_per_week=6.0,
            deadline=monday + timedelta(weeks=8),
            created_at=datetime.now(UTC),
        ),
    )
    store.put(
        "posting",
        "post_1",
        Posting(
            id="post_1",
            title="Data Analyst",
            company="BaseCorp",
            text="Requires SQL",
            requirements=[Requirement(skill_id="sql", name="SQL", kind="must", category="skill", quote="Requires SQL")],
        ),
    )
    store.put("skill", "sql", Skill(id="sql", name="SQL"))
    store.put("skill_state", "sql", SkillState(skill_id="sql", name="SQL", level=Level.NEW, status="self_assessed"))
    store.put("skill", "python", Skill(id="python", name="Python"))
    store.put("skill_state", "python", SkillState(skill_id="python", name="Python", level=Level.CONFIDENT, status="defended"))

    mod_sql = Module(id="mod_sql", title="SQL Foundations", resource_id="res_sql", skills=["sql"], reaches=Level.CONFIDENT, hours=6.0, must=True, status="ready")
    store.put("module", mod_sql.id, mod_sql)
    b_sql = _make_block("b_sql_1", "mod_sql", 0, minutes=30.0, status="in_progress")
    store.put("block", b_sql.id, b_sql)

    sprint1 = Sprint(index=1, start=monday, end=monday + timedelta(days=6), module_ids=["mod_sql"], block_ids=["b_sql_1"], locked=True)
    plan1 = Plan(
        version=1,
        created_at=datetime.now(UTC),
        reason="initial",
        module_order=["mod_sql"],
        sprints=[sprint1],
        feasibility=Feasibility(needed_hours=6.0, available_hours=40.0, fits=True),
    )
    store.put("plan", "1", plan1)
    store.kv_set("plan_version", 1)

    # Mock requirements.extract_with_meta, fetch.extract.read, tracks.discover, tracks.outline
    req_mod = types.ModuleType("sidequest.targets.requirements")

    def fake_extract_with_meta(_llm: LLM, posting: Posting):
        return (
            [
                Requirement(skill_id="sql", name="SQL", kind="must", category="skill", quote="SQL"),
                Requirement(skill_id="python", name="Python", kind="must", category="tool", quote="Python"),
                Requirement(skill_id="kafka", name="Apache Kafka", kind="must", category="tool", quote="Apache Kafka"),
            ],
            "Streaming Data Engineer",
            "StreamCo",
        )

    req_mod.extract_with_meta = fake_extract_with_meta
    req_mod.extract = lambda llm, posting: fake_extract_with_meta(llm, posting)[0]
    _install_module(monkeypatch, "sidequest.targets.requirements", req_mod)

    fetch_extract = types.ModuleType("sidequest.fetch.extract")
    fetch_extract.read = lambda url, **_kw: Resource(
        id="res_fetched_post",
        title="",
        publisher="",
        url=url,
        kind="article",
        origin="user",
        live=True,
        readable=True,
        words=150,
        sections=[Section(title="Role", anchor_url=url, words=150, minutes=1.0, text="Must know SQL, Python, and Apache Kafka.")],
    )
    _install_module(monkeypatch, "sidequest.fetch.extract", fetch_extract)

    discover_mod = types.ModuleType("sidequest.tracks.discover")
    discover_mod.candidates = lambda _llm, gap, _prof: [
        Resource(
            id=f"res_{gap.skill_id}",
            title=f"{gap.name} Docs",
            publisher="Apache",
            url=f"https://example.org/{gap.skill_id}",
            kind="docs",
            origin="search",
            live=True,
            readable=True,
            words=1800,
            duration_minutes=120.0,
            duration_measured=True,
            skills=[gap.skill_id],
        )
    ]
    _install_module(monkeypatch, "sidequest.tracks.discover", discover_mod)

    outline_mod = types.ModuleType("sidequest.tracks.outline")
    outline_mod.outline = lambda _llm, gaps, resources, _prof: [
        Module(
            id=f"mod_{g.skill_id}",
            title=f"{g.name} Fundamentals",
            resource_id=f"res_{g.skill_id}",
            skills=[g.skill_id],
            reaches=g.target,
            hours=4.0,
            hours_measured=True,
            depends_on=[],
            must=g.must,
            status="outline",
        )
        for g in gaps
    ]
    _install_module(monkeypatch, "sidequest.tracks.outline", outline_mod)

    app = create_app(store=store, llm_factory=lambda s: FakeLLM(s), run_inline=True)
    client = TestClient(app, base_url="http://127.0.0.1:4321")
    _authenticate(client, app.state.auth_token)

    # POST /api/postings with URL only -> stores posting immediately (empty title/company) and runs add_posting job
    resp = client.post("/api/postings", json={"url": "https://jobs.example.org/streamco"})
    assert resp.status_code == 200
    job = resp.json()
    assert job["kind"] == "add_posting"
    assert job["status"] == "done"
    posting_id = job["payload"]["posting_id"]

    # Only 'Apache Kafka' is a NEW gap (sql is already covered by mod_sql; python is already CONFIDENT)
    assert job["result"]["posting_id"] == posting_id
    assert job["result"]["new_skills"] == ["Apache Kafka"]
    assert len(job["result"]["proposals"]) == 1
    prop_id = job["result"]["proposals"][0]

    saved_posting = store.get("posting", posting_id, Posting)
    assert saved_posting is not None
    assert saved_posting.title == "Streaming Data Engineer"
    assert saved_posting.company == "StreamCo"

    prop = store.get("proposal", prop_id, Proposal)
    assert prop is not None
    assert prop.impact == "integrates"
    assert prop.status == "open"
    assert prop.title == "Add Apache Kafka (asked by Streaming Data Engineer)"
    assert prop.available_from == monday + timedelta(days=7)
    assert f"from {(monday + timedelta(days=7)).isoformat()}" in prop.plan_effect

    sig = store.get("signal", prop.signal_id, Signal)
    assert sig is not None
    assert sig.event == "new_requirement"
    assert sig.tier == "official"
    assert sig.target_kind == "skill"
    assert sig.target_id == "kafka"
    assert sig.summary == "Streaming Data Engineer asks for Apache Kafka"

    # Current sprint (version 1) was NOT touched by adding the posting
    assert store.kv_get("plan_version") == 1
    assert store.get("plan", "1", Plan).sprints[0].module_ids == ["mod_sql"]

    # Accept the new_requirement proposal -> adds module starting at next sprint boundary, never touching Sprint 1
    acc_resp = client.post(f"/api/proposals/{prop_id}", json={"action": "accept"})
    assert acc_resp.status_code == 200
    assert acc_resp.json()["status"] == "accepted"

    new_plan_ver = store.kv_get("plan_version")
    assert new_plan_ver == 2
    new_plan = store.get("plan", "2", Plan)
    assert new_plan is not None
    assert new_plan.sprints[0].module_ids == ["mod_sql"]
    assert new_plan.sprints[0].locked is True
    assert len(new_plan.sprints) >= 2
    assert "mod_kafka" in new_plan.sprints[1].module_ids

    kafka_mod = store.get("module", "mod_kafka", Module)
    assert kafka_mod is not None
    assert kafka_mod.status == "outline"
    assert kafka_mod.category == "tool"
    assert kafka_mod.posting_count == 1

    # Also verify non-inline apply_proposal returns immediately with status='accepted'
    submitted_calls: list[tuple[str, dict[str, Any] | None]] = []
    store.put("proposal", "prop_imm", prop.model_copy(update={"id": "prop_imm", "status": "open"}))
    imm = apply_proposal(store, "prop_imm", "accept", submit=lambda k, p: submitted_calls.append((k, p)), today_date=today_d)
    assert imm.status == "accepted"
    assert submitted_calls == [("plan", {"add_skill_id": "kafka", "proposal_id": "prop_imm", "today": today_d.isoformat()})]


def test_cancel_queued_and_running_jobs_and_retry(
    isolated_env: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = Store(isolated_env / "cancel_retry.db")
    today_d = date.today()
    monday = today_d - timedelta(days=today_d.weekday())
    store.put("profile", "me", Profile(background_text="bg", clean_text="bg", role="Engineer", hours_per_week=6.0))
    store.put(
        "posting",
        "post_1",
        Posting(
            id="post_1",
            title="Engineer",
            text="SQL",
            requirements=[Requirement(skill_id="sql", name="SQL", kind="must", category="skill", quote="SQL")],
        ),
    )
    store.put("skill_state", "sql", SkillState(skill_id="sql", name="SQL", level=Level.NEW))

    prev_plan = Plan(
        version=1,
        created_at=datetime.now(UTC),
        reason="initial",
        module_order=["mod_old"],
        sprints=[Sprint(index=1, start=monday, end=monday + timedelta(days=6), module_ids=["mod_old"], block_ids=[], locked=True)],
        feasibility=Feasibility(needed_hours=4.0, available_hours=20.0, fits=True),
    )
    store.put("plan", "1", prev_plan)
    store.kv_set("plan_version", 1)
    store.put("module", "mod_old", Module(id="mod_old", title="Old", resource_id="res_old", skills=["sql"], hours=4.0, status="ready"))

    # Use synchronization events so we can deterministically test queued + running cancellation
    started_event = threading.Event()
    proceed_event = threading.Event()

    discover_mod = types.ModuleType("sidequest.tracks.discover")

    def blocking_candidates(_llm: LLM, gap: Gap, _prof: Profile) -> list[Resource]:
        started_event.set()
        proceed_event.wait(timeout=5.0)
        return [
            Resource(
                id=f"res_{gap.skill_id}",
                title=f"{gap.name} Docs",
                url="https://example.org/sql",
                kind="docs",
                origin="search",
                live=True,
                readable=True,
                words=1200,
                duration_minutes=60.0,
                duration_measured=True,
                skills=[gap.skill_id],
            )
        ]

    discover_mod.candidates = blocking_candidates
    _install_module(monkeypatch, "sidequest.tracks.discover", discover_mod)

    outline_mod = types.ModuleType("sidequest.tracks.outline")
    outline_mod.outline = lambda _llm, gaps, _res, _prof: [
        Module(id="mod_new", title="New", resource_id="res_sql", skills=["sql"], hours=4.0, must=True, status="outline")
    ]
    _install_module(monkeypatch, "sidequest.tracks.outline", outline_mod)

    blocks_mod = types.ModuleType("sidequest.tracks.blocks")
    blocks_mod.generate = lambda _llm, mod, _res: [_make_block("b_new", mod.id, 0)]
    _install_module(monkeypatch, "sidequest.tracks.blocks", blocks_mod)

    app = create_app(store=store, llm_factory=lambda s: FakeLLM(s), run_inline=False)
    with TestClient(app, base_url="http://127.0.0.1:4321") as client:
        _authenticate(client, app.state.auth_token)

        # 1. Start a blocking plan job (running) and submit a second queued job behind it
        running_job = client.post("/api/plan").json()
        assert started_event.wait(timeout=3.0)

        monkeypatch.setattr("sidequest.jobs._QUICK_KINDS", frozenset())  # one lane, so the answer queues behind the plan
        queued_job = client.post("/api/blocks/missing/answer", json={"answer": "test"})
        # Use a real block so POST /answer accepts it
        store.put("block", "b_q", _make_block("b_q", "mod_old", 0))
        queued_resp = client.post("/api/blocks/b_q/answer", json={"answer": "my answer"})
        assert queued_resp.status_code == 200
        queued_job = queued_resp.json()
        assert queued_job["status"] == "queued"

        # Cancel queued job -> cancelled immediately
        q_cancel = client.post(f"/api/jobs/{queued_job['id']}/cancel")
        assert q_cancel.status_code == 200
        assert q_cancel.json()["status"] == "cancelled"

        # Cancel running plan job -> sets flag, then release discover so next progress() raises JobCancelled
        r_cancel = client.post(f"/api/jobs/{running_job['id']}/cancel")
        assert r_cancel.status_code == 200
        proceed_event.set()

        # Wait briefly for worker thread to catch JobCancelled and mark cancelled
        deadline = datetime.now(UTC) + timedelta(seconds=3)
        final_running = client.get(f"/api/jobs/{running_job['id']}").json()
        while final_running["status"] == "running" and datetime.now(UTC) < deadline:
            final_running = client.get(f"/api/jobs/{running_job['id']}").json()
        assert final_running["status"] == "cancelled"

        # Cancelling the plan job kept the previous plan intact!
        assert store.kv_get("plan_version") == 1
        assert store.get("plan", "1", Plan) == prev_plan
        assert store.get("module", "mod_old", Module) is not None

        # Cancelling an already-cancelled / done / failed job -> 409
        assert client.post(f"/api/jobs/{running_job['id']}/cancel").status_code == 409

        ts = datetime.now(UTC)
        store.put("job", "j_done", Job(id="j_done", kind="hint", status="done", created_at=ts, updated_at=ts))
        store.put("job", "j_fail", Job(id="j_fail", kind="hint", status="failed", payload={"block_id": "b_q"}, error="boom", created_at=ts, updated_at=ts))
        assert client.post("/api/jobs/j_done/cancel").status_code == 409
        assert client.post("/api/jobs/j_fail/cancel").status_code == 409

        # Retry on done -> 409; retry on cancelled or failed -> new job with same kind and payload
        assert client.post("/api/jobs/j_done/retry").status_code == 409

        retried_fail = client.post("/api/jobs/j_fail/retry")
        assert retried_fail.status_code == 200
        rf_data = retried_fail.json()
        assert rf_data["id"] != "j_fail"
        assert rf_data["kind"] == "hint"
        assert rf_data["payload"] == {"block_id": "b_q"}

        retried_cancel = client.post(f"/api/jobs/{running_job['id']}/retry")
        assert retried_cancel.status_code == 200
        rc_data = retried_cancel.json()
        assert rc_data["id"] != running_job["id"]
        assert rc_data["kind"] == "plan"

        # Wait for background jobs to finish before closing TestClient lifespan
        app.state.jobs._q.join()


def test_proof_hydration_and_grade_stores_criterion_text(
    isolated_env: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = Store(isolated_env / "proof.db")
    store.put("skill", "sql", Skill(id="sql", name="SQL Querying"))
    store.put("skill_state", "sql", SkillState(skill_id="sql", name="SQL Querying", level=Level.NEW, status="self_assessed"))
    store.put("module", "mod_sql", Module(id="mod_sql", title="SQL", resource_id="res_1", skills=["sql"], hours=2.0, status="ready"))
    blk = _make_block("blk_1", "mod_sql", 0, title="Window Functions")
    store.put("block", blk.id, blk)

    # Seed a legacy Attempt and Weakness without hydrated text/titles
    store.put(
        "attempt",
        "att_legacy",
        Attempt(
            id="att_legacy",
            block_id="blk_1",
            answer="old answer",
            results=[CriterionResult(criterion_id="c1", met=False, note="missing")],
            passed=False,
            feedback="Add mechanism.",
            created_at=datetime.now(UTC),
        ),
    )
    store.put(
        "weakness",
        "wk_1",
        Weakness(
            id="wk_1",
            skill_id="sql",
            text="Names the right mechanism",
            block_id="blk_1",
            open=True,
            created_at=datetime.now(UTC),
        ),
    )

    # Run grade_block via Fake proof.grade that omits CriterionResult.text -> service.grade_block must store it
    proof_grade = types.ModuleType("sidequest.proof.grade")
    proof_grade.grade = lambda _llm, block, answer: Attempt(
        id="att_graded",
        block_id=block.id,
        answer=answer,
        results=[
            CriterionResult(criterion_id="c1", met=True, note="clear"),
            CriterionResult(criterion_id="c2", met=True, note="clear"),
        ],
        passed=True,
        feedback="Solid answer.",
        created_at=datetime.now(UTC),
    )
    monkeypatch.setitem(sys.modules, "sidequest.proof.grade", proof_grade)
    _install_module(monkeypatch, "sidequest.proof.grade", proof_grade)

    service.grade_block(store, FakeLLM(store), "blk_1", "Window functions keep row granularity.")
    saved_attempt = store.get("attempt", "att_graded", Attempt)
    assert saved_attempt is not None
    assert saved_attempt.block_title == "Window Functions"
    assert [r.text for r in saved_attempt.results] == [
        "Names the right mechanism",
        "Explains a concrete trade-off",
    ]

    app = create_app(store=store, llm_factory=lambda s: FakeLLM(s), run_inline=True)
    client = TestClient(app, base_url="http://127.0.0.1:4321")
    _authenticate(client, app.state.auth_token)

    proof = client.get("/api/proof").json()
    assert len(proof["weaknesses"]) == 1
    wk = proof["weaknesses"][0]
    assert wk["skill_name"] == "SQL Querying"
    assert wk["block_title"] == "Window Functions"

    by_att = {a["id"]: a for a in proof["attempts"]}
    assert by_att["att_legacy"]["block_title"] == "Window Functions"
    assert by_att["att_legacy"]["results"][0]["text"] == "Names the right mechanism"
    assert by_att["att_graded"]["block_title"] == "Window Functions"


def test_service_onboard_extract_with_meta_and_build_plan_module_metadata(
    isolated_env: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = Store(isolated_env / "service_meta.db")

    profile_resume = types.ModuleType("sidequest.profile.resume")
    profile_resume.strip_contacts = lambda t: t
    _install_module(monkeypatch, "sidequest.profile.resume", profile_resume)

    profile_skills = types.ModuleType("sidequest.profile.skills")
    profile_skills.claimed_skills = lambda _llm, _prof, skills: [
        SkillState(skill_id=s.id, name=s.name, level=Level.NEW, status="self_assessed")
        for s in skills
    ]
    _install_module(monkeypatch, "sidequest.profile.skills", profile_skills)

    targets_req = types.ModuleType("sidequest.targets.requirements")
    targets_req.extract_with_meta = lambda _llm, posting: (
        [
            Requirement(skill_id="sql", name="SQL", kind="must", category="skill", quote="SQL"),
            Requirement(skill_id="aws-sa", name="AWS Certified Solutions Architect", kind="must", category="certification", quote="AWS"),
        ],
        "Cloud Data Architect",
        "Nimbus Labs",
    )
    targets_req.extract = lambda llm, posting: targets_req.extract_with_meta(llm, posting)[0]
    _install_module(monkeypatch, "sidequest.targets.requirements", targets_req)

    targets_canon = types.ModuleType("sidequest.targets.canon")
    targets_canon.canonicalise = lambda _llm, _names, _bg: {
        "SQL": Skill(id="sql", name="SQL"),
        "AWS Certified Solutions Architect": Skill(id="aws-sa", name="AWS Certified Solutions Architect"),
    }
    _install_module(monkeypatch, "sidequest.targets.canon", targets_canon)

    discover_mod = types.ModuleType("sidequest.tracks.discover")
    discover_mod.candidates = lambda _llm, gap, _prof: (
        []
        if gap.skill_id == "aws-sa"
        else [
            Resource(
                id="res_sql",
                title="SQL Guide",
                url="https://example.org/sql",
                kind="docs",
                origin="search",
                live=True,
                readable=True,
                words=1500,
                duration_minutes=60.0,
                duration_measured=True,
                skills=["sql"],
            )
        ]
    )
    _install_module(monkeypatch, "sidequest.tracks.discover", discover_mod)

    from sidequest.tracks import outline as real_outline

    outline_mod = types.ModuleType("sidequest.tracks.outline")
    outline_mod.GUIDED_ERROR_HINT = real_outline.GUIDED_ERROR_HINT
    outline_mod.DEFAULT_CERT_HOURS = real_outline.DEFAULT_CERT_HOURS
    outline_mod._hours_floor = real_outline._hours_floor
    outline_mod.guided_resource = real_outline.guided_resource
    outline_mod.guided_resource_for_module = real_outline.guided_resource_for_module
    # Return only SQL from outline so aws-sa exercises the guided fallback path too
    outline_mod.outline = lambda _llm, _gaps, _res, _prof: [
        Module(id="mod_sql", title="SQL Guide", resource_id="res_sql", skills=["sql"], hours=6.0, must=True, status="outline")
    ]
    _install_module(monkeypatch, "sidequest.tracks.outline", outline_mod)

    blocks_mod = types.ModuleType("sidequest.tracks.blocks")
    blocks_mod.generate = lambda _llm, mod, _res: [_make_block(f"blk_{mod.id}", mod.id, 0)]
    _install_module(monkeypatch, "sidequest.tracks.blocks", blocks_mod)

    llm = FakeLLM(store)
    service.onboard(
        store,
        llm,
        {
            "background_text": "Excel analyst",
            "role": "Cloud Data Architect",
            "seniority": "mid",
            "region": "US",
            "hours_per_week": 6.0,
            "postings": [{"text": "Need SQL and AWS Certified Solutions Architect"}],
        },
    )
    saved_posting = store.get("posting", "post_1", Posting)
    assert saved_posting is not None
    assert saved_posting.title == "Cloud Data Architect"
    assert saved_posting.company == "Nimbus Labs"

    service.build_plan(store, llm)
    mods_by_skill = {sid: m for m in store.all("module", Module) for sid in m.skills}
    assert mods_by_skill["sql"].category == "skill"
    assert mods_by_skill["sql"].posting_count == 1
    assert mods_by_skill["aws-sa"].category == "certification"
    assert mods_by_skill["aws-sa"].posting_count == 1


def test_onboard_market_check_counts_only_skills_seen_in_more_than_one_posting(
    isolated_env: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = Store(isolated_env / "market.db")

    profile_resume = types.ModuleType("sidequest.profile.resume")
    profile_resume.strip_contacts = lambda t: t
    _install_module(monkeypatch, "sidequest.profile.resume", profile_resume)

    profile_skills = types.ModuleType("sidequest.profile.skills")
    profile_skills.claimed_skills = lambda _llm, _prof, skills: [
        SkillState(skill_id=s.id, name=s.name, level=Level.NEW, status="self_assessed") for s in skills
    ]
    _install_module(monkeypatch, "sidequest.profile.skills", profile_skills)

    by_post = {
        "post_1": ["sql"],
        "mkt_1": ["sql", "docker"],
        "mkt_2": ["docker", "kafka"],
    }
    targets_req = types.ModuleType("sidequest.targets.requirements")
    targets_req.extract_with_meta = lambda _llm, posting: (
        [Requirement(skill_id=sid, name=sid.upper(), kind="must", category="skill", quote=sid) for sid in by_post[posting.id]],
        "Title",
        "Co",
    )
    targets_req.extract = lambda llm, posting: targets_req.extract_with_meta(llm, posting)[0]
    _install_module(monkeypatch, "sidequest.targets.requirements", targets_req)

    targets_canon = types.ModuleType("sidequest.targets.canon")
    targets_canon.canonicalise = lambda _llm, names, _bg: {n: Skill(id=n.lower(), name=n) for n in names}
    _install_module(monkeypatch, "sidequest.targets.canon", targets_canon)

    market_mod = types.ModuleType("sidequest.targets.market")
    market_mod.find_postings = lambda _llm, _profile, _exclude: [
        Posting(id="mkt_1", source="market", url="https://a.example/1", title="Data Eng", text="x"),
        Posting(id="mkt_2", source="market", url="https://b.example/2", title="Data Eng II", text="y"),
    ]
    _install_module(monkeypatch, "sidequest.targets.market", market_mod)

    service.onboard(
        store,
        FakeLLM(store),
        {"background_text": "analyst", "role": "Data Engineer", "seniority": "mid",
         "postings": [{"text": "We need SQL", "title": "DE", "company": "Co"}]},
    )
    skill_ids = {s.id for s in service.store_all(store, "skill", Skill)}
    assert skill_ids == {"sql", "docker"}  # kafka was asked by one posting only, so it is dropped
    assert [p.id for p in service.store_all(store, "posting", Posting)] == ["post_1"]
    assert {p.id for p in service.store_all(store, "market_posting", Posting)} == {"mkt_1", "mkt_2"}
    check = service.store_kv_get(store, "market_check")
    assert check["postings"] == 2 and check["added_skills"] == ["DOCKER"]
    assert len(service.target_postings(store)) == 3
