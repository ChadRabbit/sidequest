"""Tests for Sidequest v2 server: auth, jobs, service, api, and cli."""

from __future__ import annotations

import json
import sys
import types
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from sidequest import cli
from sidequest.api import create_app
from sidequest.db import Store
from sidequest.jobs import JobQueue
from sidequest.models import (
    Plan,
    Attempt,
    Block,
    Criterion,
    CriterionResult,
    Gap,
    Job,
    Level,
    Module,
    Posting,
    ProbeResult,
    Profile,
    ProviderConfig,
    Requirement,
    Resource,
    Rubric,
    SearchHit,
    Section,
    Skill,
    SkillState,
    Weakness,
)
from sidequest.providers.base import LLM, Provider, ProviderError, QuotaError


class FakeProvider:
    name = "claude_cli"
    model = "fake-model"

    def probe(self) -> ProbeResult:
        return ProbeResult(name="claude_cli", installed=True, version="1.0", isolation_ok=True)

    def complete(self, system: str, prompt: str, *, timeout_s: int = 300) -> str:
        return "fake completion"

    def search(self, query: str, *, max_results: int = 8) -> list[SearchHit]:
        return []


class FakeLLM(LLM):
    def __init__(self, store: Store, *, fail_with: Exception | None = None) -> None:
        super().__init__(FakeProvider(), store)
        self.fail_with = fail_with
        self.calls: list[tuple[str, str]] = []

    def structured(self, system: str, prompt: str, schema: type[BaseModel], *, task: str):
        self.calls.append(("structured", task))
        if self.fail_with is not None:
            raise self.fail_with
        raise NotImplementedError("FakeLLM structured should not be called when pipeline modules are monkeypatched")

    def text(self, system: str, prompt: str, *, task: str) -> str:
        self.calls.append(("text", task))
        if self.fail_with is not None:
            raise self.fail_with
        return "Focus on the core trade-off in the rubric."

    def search(self, query: str, *, max_results: int = 8) -> list[SearchHit]:
        self.calls.append(("search", query))
        if self.fail_with is not None:
            raise self.fail_with
        return []


@pytest.fixture
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("SIDEQUEST_HOME", str(tmp_path))
    return tmp_path


def _install_fake_pipeline(monkeypatch: pytest.MonkeyPatch, *, grade_pass_sequence: list[bool] | None = None):
    """Install lightweight fake implementations of parallel pods via sys.modules."""
    seq = list(grade_pass_sequence or [True])
    step_logs: list[str] = []

    profile_resume = types.ModuleType("sidequest.profile.resume")
    profile_resume.extract_pdf_text = lambda data: "Extracted Resume Text"
    profile_resume.strip_contacts = lambda text: text.replace("me@example.com", "[removed]")

    profile_skills = types.ModuleType("sidequest.profile.skills")

    def fake_claimed_skills(llm: LLM, profile: Profile, skills: list[Skill]) -> list[SkillState]:
        if isinstance(llm, FakeLLM) and llm.fail_with is not None:
            raise llm.fail_with
        return [
            SkillState(
                skill_id=s.id,
                name=s.name,
                level=Level.FAMILIAR if s.id == "python" else Level.NEW,
                status="self_assessed",
                evidence=["resume"] if s.id == "python" else [],
            )
            for s in skills
        ]

    profile_skills.claimed_skills = fake_claimed_skills

    targets_req = types.ModuleType("sidequest.targets.requirements")

    def fake_extract(llm: LLM, posting: Posting) -> list[Requirement]:
        if isinstance(llm, FakeLLM) and llm.fail_with is not None:
            raise llm.fail_with
        return [
            Requirement(skill_id="sql", name="Structured Query Language", kind="must", category="skill", quote="SQL required"),
            Requirement(skill_id="docker", name="Docker", kind="nice", category="tool", quote="Docker nice to have"),
        ]

    targets_req.extract = fake_extract

    targets_canon = types.ModuleType("sidequest.targets.canon")

    def fake_canonicalise(llm: LLM, requirement_names: list[str], background_skill_names: list[str]) -> dict[str, Skill]:
        if isinstance(llm, FakeLLM) and llm.fail_with is not None:
            raise llm.fail_with
        return {
            "Structured Query Language": Skill(id="sql", name="SQL", aliases=["Structured Query Language"]),
            "Docker": Skill(id="docker", name="Docker", aliases=[]),
        }

    targets_canon.canonicalise = fake_canonicalise

    targets_gaps = types.ModuleType("sidequest.targets.gaps")

    def fake_gaps(postings: list[Posting], states: list[SkillState]) -> list[Gap]:
        state_map = {s.skill_id: s for s in states}
        total = len(postings)
        return [
            Gap(
                skill_id="sql",
                name="SQL",
                current=state_map["sql"].level if "sql" in state_map else Level.NEW,
                target=Level.CONFIDENT,
                must=True,
                category="skill",
                posting_count=total,
                total_postings=total,
            ),
            Gap(
                skill_id="docker",
                name="Docker",
                current=state_map["docker"].level if "docker" in state_map else Level.NEW,
                target=Level.FAMILIAR,
                must=False,
                category="tool",
                posting_count=max(1, total - 1),
                total_postings=total,
            ),
        ]

    targets_gaps.gaps = fake_gaps

    tracks_discover = types.ModuleType("sidequest.tracks.discover")

    def fake_candidates(llm: LLM, gap: Gap, profile: Profile) -> list[Resource]:
        if isinstance(llm, FakeLLM) and llm.fail_with is not None:
            raise llm.fail_with
        step_logs.append(f"discover:{gap.skill_id}")
        return [
            Resource(
                id=f"res_{gap.skill_id}",
                title=f"{gap.name} Guide",
                publisher="Docs",
                url=f"https://example.org/{gap.skill_id}",
                kind="docs",
                origin="search",
                live=True,
                readable=gap.skill_id == "sql",
                words=1200,
                duration_minutes=30.0,
                duration_measured=True,
                sections=[
                    Section(
                        title=f"{gap.name} Intro",
                        anchor_url=f"https://example.org/{gap.skill_id}#intro",
                        words=1200,
                        minutes=30.0,
                        text="Section text",
                    )
                ],
                skills=[gap.skill_id],
            )
        ]

    tracks_discover.candidates = fake_candidates

    tracks_outline = types.ModuleType("sidequest.tracks.outline")

    def fake_outline(llm: LLM, gaps: list[Gap], resources: list[Resource], profile: Profile) -> list[Module]:
        if isinstance(llm, FakeLLM) and llm.fail_with is not None:
            raise llm.fail_with
        return [
            Module(
                id="mod_sql",
                title="SQL Fundamentals",
                resource_id="res_sql",
                skills=["sql"],
                reaches=Level.CONFIDENT,
                hours=6.0,
                hours_measured=True,
                depends_on=[],
                must=True,
            ),
            Module(
                id="mod_docker",
                title="Docker Basics",
                resource_id="res_docker",
                skills=["docker"],
                reaches=Level.FAMILIAR,
                hours=4.0,
                hours_measured=True,
                depends_on=["mod_sql"],
                must=False,
            ),
        ]

    tracks_outline.outline = fake_outline

    tracks_blocks = types.ModuleType("sidequest.tracks.blocks")

    def fake_generate_blocks(llm: LLM, module: Module, resource: Resource) -> list[Block]:
        if isinstance(llm, FakeLLM) and llm.fail_with is not None:
            raise llm.fail_with
        return [
            Block(
                id=f"blk_{module.id}_1",
                module_id=module.id,
                seq=0,
                title=f"{module.title} Block 1",
                url=f"{resource.url}#intro",
                minutes=30.0,
                minutes_measured=True,
                concepts=["Joins" if module.id == "mod_sql" else "Containers"],
                prompt=f"Apply {module.title} to a real scenario.",
                rubric=Rubric(
                    criteria=[
                        Criterion(id="c1", text="Explains trade-off", must=True),
                        Criterion(id="c2", text="Gives concrete example", must=True),
                    ]
                ),
                worked_example="Worked example text for this scenario.",
                drill_prompt="Smaller drill prompt for practice.",
                grounded=resource.readable,
            )
        ]

    tracks_blocks.generate = fake_generate_blocks

    tracks_user_res = types.ModuleType("sidequest.tracks.user_resource")

    def fake_add_user_resource(store: Store, gap_skill_id: str, url: str | None = None, text: str | None = None, title: str | None = None) -> Resource:
        return Resource(
            id="res_user_1",
            title=title or "User Notes",
            publisher="user",
            url=url or "",
            kind="user_text" if text else "article",
            origin="user",
            live=True,
            readable=True,
            words=200,
            duration_minutes=15.0,
            duration_measured=True,
            skills=[gap_skill_id],
        )

    tracks_user_res.add_user_resource = fake_add_user_resource

    proof_grade = types.ModuleType("sidequest.proof.grade")
    attempt_counter = {"n": 0}

    def fake_grade(llm: LLM, block: Block, answer: str) -> Attempt:
        if isinstance(llm, FakeLLM) and llm.fail_with is not None:
            raise llm.fail_with
        idx = attempt_counter["n"]
        attempt_counter["n"] += 1
        passed = seq[idx] if idx < len(seq) else seq[-1]
        return Attempt(
            id=f"att_{idx + 1}",
            block_id=block.id,
            answer=answer,
            results=[
                CriterionResult(criterion_id=c.id, met=passed, note="ok" if passed else "missing")
                for c in block.rubric.criteria
            ],
            passed=passed,
            feedback="Good defense." if passed else "Missing concrete example and trade-off.",
            model=llm.provider.model,
            created_at=datetime.now(UTC),
        )

    proof_grade.grade = fake_grade

    proof_weakness = types.ModuleType("sidequest.proof.weakness")

    def fake_record(attempt: Attempt, block: Block, module: Module) -> list[Weakness]:
        return [
            Weakness(
                id=f"wk_{attempt.id}",
                skill_id=module.skills[0],
                text="Gives concrete example",
                block_id=block.id,
                open=True,
                created_at=datetime.now(UTC),
            )
        ]

    def fake_close(weaknesses: list[Weakness], attempt: Attempt, block: Block) -> list[Weakness]:
        return [
            w.model_copy(update={"open": False})
            for w in weaknesses
            if w.block_id == block.id and w.open
        ]

    proof_weakness.record = fake_record
    proof_weakness.close_passed = fake_close

    proof_skills = types.ModuleType("sidequest.proof.skills")

    def fake_apply_attempt(states: list[SkillState], block: Block, attempt: Attempt, modules: list[Module]) -> list[SkillState]:
        if not attempt.passed:
            return states
        mod = next((m for m in modules if m.id == block.module_id), None)
        if mod is None:
            return states
        new_status = "defended" if block.grounded else "self_check"
        out: list[SkillState] = []
        for st in states:
            if st.skill_id in mod.skills:
                out.append(st.model_copy(update={"level": mod.reaches, "status": new_status, "evidence": [*st.evidence, f"block {block.id} passed"]}))
            else:
                out.append(st)
        return out

    proof_skills.apply_attempt = fake_apply_attempt

    mapping = {
        "sidequest.profile.resume": profile_resume,
        "sidequest.profile.skills": profile_skills,
        "sidequest.targets.requirements": targets_req,
        "sidequest.targets.canon": targets_canon,
        "sidequest.targets.gaps": targets_gaps,
        "sidequest.tracks.discover": tracks_discover,
        "sidequest.tracks.outline": tracks_outline,
        "sidequest.tracks.blocks": tracks_blocks,
        "sidequest.tracks.user_resource": tracks_user_res,
        "sidequest.proof.grade": proof_grade,
        "sidequest.proof.weakness": proof_weakness,
        "sidequest.proof.skills": proof_skills,
    }
    for name, mod in mapping.items():
        monkeypatch.setitem(sys.modules, name, mod)
        parent_name, attr = name.rsplit(".", 1)
        if parent_name in sys.modules:
            monkeypatch.setattr(sys.modules[parent_name], attr, mod, raising=False)

    return step_logs


def _authenticate(client: TestClient, token: str) -> None:
    resp = client.get(f"/auth?token={token}", follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/"
    cookie = resp.headers.get("set-cookie", "")
    assert "sq_session=" in cookie
    assert "HttpOnly" in cookie
    assert "SameSite=strict" in cookie or "SameSite=Strict" in cookie


def test_auth_cookie_host_and_origin_protection(isolated_env: Path):
    store = Store(isolated_env / "test.db")
    app = create_app(store=store, llm_factory=lambda s: FakeLLM(s), port=4321, run_inline=True)
    client = TestClient(app, base_url="http://127.0.0.1:4321")

    # No cookie -> 401 on /api/* and /openapi.json
    assert client.get("/api/state").status_code == 401
    assert client.get("/openapi.json").status_code == 401

    # Bad token -> 403
    assert client.get("/auth?token=wrong-token", follow_redirects=False).status_code == 403

    # Good token -> 303 + HttpOnly SameSite=Strict cookie -> API works
    _authenticate(client, app.state.auth_token)
    state_resp = client.get("/api/state")
    assert state_resp.status_code == 200
    assert state_resp.json()["setup_done"] is False
    assert client.get("/openapi.json").status_code == 200

    # Foreign Host rejected
    bad_host = client.get("/api/state", headers={"Host": "evil.example:4321"})
    assert bad_host.status_code == 403
    wrong_port = client.get("/api/state", headers={"Host": "127.0.0.1:9999"})
    assert wrong_port.status_code == 403

    # Cross-origin state-changing POST rejected, same-origin accepted
    bad_origin = client.post(
        "/api/providers/select",
        json={"name": "claude_cli", "model": "", "base_url": "", "api_key_env": ""},
        headers={"Origin": "https://attacker.example"},
    )
    assert bad_origin.status_code == 403

    ok_origin = client.post(
        "/api/providers/select",
        json={"name": "claude_cli", "model": "", "base_url": "", "api_key_env": ""},
        headers={"Origin": "http://127.0.0.1:4321"},
    )
    assert ok_origin.status_code == 200


def test_spa_fallback_and_missing_ui_page(isolated_env: Path, monkeypatch: pytest.MonkeyPatch):
    store = Store(isolated_env / "test.db")
    empty_static = isolated_env / "empty_static"
    empty_static.mkdir()
    app = create_app(store=store, llm_factory=lambda s: FakeLLM(s), static_dir=empty_static, run_inline=True)
    client = TestClient(app, base_url="http://127.0.0.1:4321")

    r = client.get("/")
    assert r.status_code == 200
    assert "build" in r.text.lower()

    # With index.html present, unknown non-api paths fall back to index.html, while /api/* 404s.
    (empty_static / "index.html").write_text("<html><body>Sidequest App</body></html>", encoding="utf-8")
    assert "Sidequest App" in client.get("/plan/sprints").text
    _authenticate(client, app.state.auth_token)
    assert client.get("/api/does-not-exist").status_code == 404


def test_onboarding_plan_today_grade_escape_and_sse_end_to_end(
    isolated_env: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    _install_fake_pipeline(monkeypatch, grade_pass_sequence=[False, False, False, True])
    store = Store(isolated_env / "test.db")
    app = create_app(store=store, llm_factory=lambda s: FakeLLM(s), port=4321, run_inline=True)
    client = TestClient(app, base_url="http://127.0.0.1:4321")
    _authenticate(client, app.state.auth_token)

    # Provider setup
    monkeypatch.setattr(
        "sidequest.providers.registry.probe_all",
        lambda saved=None: [ProbeResult(name="claude_cli", installed=True, version="1.0", isolation_ok=True)],
    )
    assert len(client.get("/api/providers").json()) == 1
    assert client.post(
        "/api/providers/select",
        json={"name": "claude_cli", "model": "sonnet", "base_url": "", "api_key_env": ""},
    ).status_code == 200

    # Resume PDF upload
    resume_resp = client.post(
        "/api/resume",
        files={"file": ("resume.pdf", b"%PDF-1.4 fake pdf bytes", "application/pdf")},
    )
    assert resume_resp.status_code == 200
    assert resume_resp.json()["text"] == "Extracted Resume Text"

    # Onboarding runs synchronously under run_inline=True
    onboard_resp = client.post(
        "/api/onboarding",
        json={
            "background_text": "Worked on Python. Contact me@example.com",
            "role": "Data Engineer",
            "seniority": "mid",
            "region": "India",
            "hours_per_week": 6.0,
            "postings": [
                {"text": "Need SQL and Docker"},
                {"text": "Need SQL"},
            ],
        },
    )
    assert onboard_resp.status_code == 200
    onboard_job = onboard_resp.json()
    assert onboard_job["kind"] == "onboard"
    assert onboard_job["status"] == "done"

    profile = store.get("profile", "me", Profile)
    assert profile is not None
    assert "me@example.com" not in profile.clean_text

    # Skills endpoint and PATCH
    skills_resp = client.get("/api/skills")
    assert skills_resp.status_code == 200
    assert {s["skill_id"] for s in skills_resp.json()} == {"sql", "docker"}
    patch_resp = client.patch("/api/skills/docker", json={"level": 1})
    assert patch_resp.status_code == 200
    assert patch_resp.json()["level"] == 1

    # Add user resource
    res_resp = client.post(
        "/api/resources",
        json={"skill_id": "sql", "title": "My SQL Notes", "text": "SELECT * FROM t;"},
    )
    assert res_resp.status_code == 200
    assert res_resp.json()["origin"] == "user"

    # Build plan end-to-end
    plan_job_resp = client.post("/api/plan")
    assert plan_job_resp.status_code == 200
    plan_job = plan_job_resp.json()
    assert plan_job["status"] == "done"

    # SSE endpoint emits at least one Job JSON event and finishes on terminal status
    sse_resp = client.get(f"/api/jobs/{plan_job['id']}/events")
    assert sse_resp.status_code == 200
    assert "text/event-stream" in sse_resp.headers["content-type"]
    data_lines = [ln[6:] for ln in sse_resp.text.splitlines() if ln.startswith("data: ")]
    assert len(data_lines) >= 1
    assert json.loads(data_lines[0])["id"] == plan_job["id"]

    # Plan endpoint returns sprints, modules, resources, gaps
    plan_data = client.get("/api/plan").json()
    assert plan_data["plan"]["version"] == 1
    assert len(plan_data["modules"]) == 2
    assert all(m["status"] == "ready" for m in plan_data["modules"])

    # Today cards assemble provenance, criteria count, and grounded proof_label
    today_resp = client.get("/api/today?minutes=45&low_energy=false")
    assert today_resp.status_code == 200
    cards = today_resp.json()
    assert len(cards) == 1
    card = cards[0]
    assert card["why"] == "Asked by 2 of 2 job postings for this role"
    assert card["done_when"] == "Answer one scenario question that meets 2 criteria"
    assert card["proof_label"] == "defended"

    block_id = card["block"]["id"]
    assert client.post(f"/api/blocks/{block_id}/start").json()["status"] == "in_progress"
    assert client.get(f"/api/blocks/{block_id}/help").json() == {}

    # Fail 1 -> escape_stage 0
    g1 = client.post(f"/api/blocks/{block_id}/answer", json={"answer": "wrong 1"}).json()
    assert g1["status"] == "done"
    assert g1["result"]["block"]["escape_stage"] == 0
    assert client.get(f"/api/blocks/{block_id}/help").json() == {}

    # Fail 2 -> escape_stage 1 (worked_example)
    g2 = client.post(f"/api/blocks/{block_id}/answer", json={"answer": "wrong 2"}).json()
    assert g2["result"]["block"]["escape_stage"] == 1
    help1 = client.get(f"/api/blocks/{block_id}/help").json()
    assert "worked_example" in help1 and "drill_prompt" not in help1

    # Fail 3 -> escape_stage 2 (worked_example + drill_prompt)
    g3 = client.post(f"/api/blocks/{block_id}/answer", json={"answer": "wrong 3"}).json()
    assert g3["result"]["block"]["escape_stage"] == 2
    help2 = client.get(f"/api/blocks/{block_id}/help").json()
    assert "worked_example" in help2 and "drill_prompt" in help2

    # Pass -> block passed, weakness closed, skill defended
    g4 = client.post(f"/api/blocks/{block_id}/answer", json={"answer": "complete answer"}).json()
    assert g4["result"]["attempt"]["passed"] is True
    assert g4["result"]["block"]["status"] == "passed"

    proof = client.get("/api/proof").json()
    sql_skill = next(s for s in proof["skills"] if s["skill_id"] == "sql")
    assert sql_skill["status"] == "defended"
    assert sql_skill["level"] == int(Level.CONFIDENT)
    assert all(w["open"] is False for w in proof["weaknesses"])
    assert len(proof["attempts"]) == 4

    # Adjust and rebalance routes
    adj = client.post("/api/plan/adjust", json={"choice": "add_hours", "value": 4}).json()
    assert adj["status"] == "done"
    assert store.get("profile", "me", Profile).hours_per_week == 10.0

    reb = client.post("/api/plan/rebalance")
    assert reb.status_code == 200

    # Defer the remaining todo block (mod_docker)
    docker_cards = client.get("/api/today?minutes=20&low_energy=true").json()
    assert len(docker_cards) == 1
    assert docker_cards[0]["proof_label"] == "self_check"
    docker_blk_id = docker_cards[0]["block"]["id"]
    assert client.post(f"/api/blocks/{docker_blk_id}/defer").json()["status"] == "deferred"
    assert client.get("/api/today?minutes=90").json() == []


def test_background_worker_thread_and_sse_streaming(
    isolated_env: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    _install_fake_pipeline(monkeypatch)
    store = Store(isolated_env / "test.db")
    app = create_app(store=store, llm_factory=lambda s: FakeLLM(s), port=4321, run_inline=False)
    with TestClient(app, base_url="http://127.0.0.1:4321") as client:
        _authenticate(client, app.state.auth_token)
        job = client.post(
            "/api/onboarding",
            json={
                "background_text": "Python dev",
                "role": "Backend Engineer",
                "seniority": "mid",
                "region": "Remote",
                "hours_per_week": 6.0,
                "postings": [{"text": "Need SQL"}],
            },
        ).json()

        with client.stream("GET", f"/api/jobs/{job['id']}/events") as stream:
            assert stream.status_code == 200
            events = [
                json.loads(line[6:])
                for line in stream.iter_lines()
                if line.startswith("data: ")
            ]
        assert len(events) >= 1
        assert events[-1]["status"] == "done"


def test_plan_progress_text_and_deferred_generate_module_order(
    isolated_env: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    _install_fake_pipeline(monkeypatch)
    store = Store(isolated_env / "test.db")

    # Pre-populate profile, postings, skill states so build_plan can run directly.
    store.put("profile", "me", Profile(background_text="x", clean_text="x", role="Engineer", hours_per_week=6.0))
    store.put("posting", "post_1", Posting(id="post_1", text="SQL and Docker"))
    store.put("skill_state", "sql", SkillState(skill_id="sql", name="SQL", level=Level.NEW))
    store.put("skill_state", "docker", SkillState(skill_id="docker", name="Docker", level=Level.NEW))

    recorded_steps: list[tuple[str, float]] = []
    submitted: list[tuple[str, dict]] = []

    from sidequest import service

    result = service.build_plan(
        store,
        FakeLLM(store),
        progress=lambda step, pct: recorded_steps.append((step, pct)),
        submit_fn=lambda kind, payload: (
            submitted.append((kind, payload))
            or Job(
                id=f"job_{len(submitted)}",
                kind=kind,  # type: ignore[arg-type]
                payload=payload,
                created_at=datetime.now(UTC),
                updated_at=datetime.now(UTC),
            )
        ),
    )
    assert result["plan_version"] == 1
    assert any(step == "Finding resources for SQL (1/2)" for step, _ in recorded_steps)
    assert any(step == "Finding resources for Docker (2/2)" for step, _ in recorded_steps)

    # Sprint 1 has mod_sql (6h == 6h/week), so mod_docker was enqueued for background generation.
    assert store.get("module", "mod_sql", Module).status == "ready"
    assert store.get("module", "mod_docker", Module).status == "outline"
    assert submitted == [("generate_module", {"module_id": "mod_docker"})]


def test_fast_start_plans_head_first_then_completes(
    isolated_env: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    _install_fake_pipeline(monkeypatch)
    from sidequest import service

    monkeypatch.setattr(service, "FAST_START_MIN_GAPS", 2)
    monkeypatch.setattr(service, "FAST_START_MAX_HEAD", 1)
    import sys

    fake_outline = sys.modules["sidequest.tracks.outline"].outline
    monkeypatch.setattr(
        sys.modules["sidequest.tracks.outline"],
        "outline",
        lambda llm, gaps, resources, profile: [
            m for m in fake_outline(llm, gaps, resources, profile) if m.skills[0] in {g.skill_id for g in gaps}
        ],
    )
    store = Store(isolated_env / "test.db")
    store.put("profile", "me", Profile(background_text="x", clean_text="x", role="Engineer", hours_per_week=6.0))
    store.put("posting", "post_1", Posting(id="post_1", text="SQL and Docker"))
    store.put("skill_state", "sql", SkillState(skill_id="sql", name="SQL", level=Level.NEW))
    store.put("skill_state", "docker", SkillState(skill_id="docker", name="Docker", level=Level.NEW))

    submitted: list[tuple[str, dict]] = []

    def _submit(kind, payload):
        submitted.append((kind, payload))
        return Job(id=f"job_{len(submitted)}", kind=kind, payload=payload, created_at=datetime.now(UTC), updated_at=datetime.now(UTC))

    service.build_plan(store, FakeLLM(store), submit_fn=_submit)
    plan = store.get("plan", "1", Plan)
    assert plan.provisional is True
    assert len(service.store_all(store, "module", Module)) == 1
    assert ("plan_rest", {}) in submitted

    out = service.complete_plan(store, FakeLLM(store), submit_fn=_submit)
    done = store.get("plan", str(out["plan_version"]), Plan)
    assert done.provisional is False
    assert len(service.store_all(store, "module", Module)) == 2
    assert out["plan_version"] == 2


def test_quota_pause_resume_and_provider_failure(
    isolated_env: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    _install_fake_pipeline(monkeypatch)
    store = Store(isolated_env / "test.db")

    llm_state = {"mode": "quota"}

    def llm_factory(s: Store) -> LLM:
        if llm_state["mode"] == "quota":
            return FakeLLM(s, fail_with=QuotaError("daily limit hit", resets_hint="at 00:00 UTC"))
        if llm_state["mode"] == "error":
            return FakeLLM(s, fail_with=ProviderError("bad gateway"))
        return FakeLLM(s)

    app = create_app(store=store, llm_factory=llm_factory, port=4321, run_inline=True)
    client = TestClient(app, base_url="http://127.0.0.1:4321")
    _authenticate(client, app.state.auth_token)

    # QuotaError -> status paused with message + resets hint
    paused_job = client.post(
        "/api/onboarding",
        json={
            "background_text": "SQL user",
            "role": "Analyst",
            "seniority": "entry",
            "region": "US",
            "hours_per_week": 6.0,
            "postings": [{"text": "Need SQL"}],
        },
    ).json()
    assert paused_job["status"] == "paused"
    assert "daily limit hit" in paused_job["error"]
    assert "at 00:00 UTC" in paused_job["error"]

    # Fix provider and resume -> job completes
    llm_state["mode"] = "ok"
    resumed_job = client.post(f"/api/jobs/{paused_job['id']}/resume").json()
    assert resumed_job["status"] == "done"

    # ProviderError -> status failed
    llm_state["mode"] = "error"
    failed_job = client.post("/api/plan").json()
    assert failed_job["status"] == "failed"
    assert "bad gateway" in failed_job["error"]


def test_worker_recovers_persisted_paused_and_queued_jobs(
    isolated_env: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    _install_fake_pipeline(monkeypatch)
    store = Store(isolated_env / "test.db")
    store.put("profile", "me", Profile(background_text="x", clean_text="x", role="Analyst"))
    store.put("posting", "post_1", Posting(id="post_1", text="Need SQL"))
    store.put("skill_state", "sql", SkillState(skill_id="sql", name="SQL", level=Level.NEW))

    ts = datetime.now(UTC)
    store.put(
        "job",
        "job_paused_1",
        Job(
            id="job_paused_1",
            kind="plan",
            status="paused",
            error="quota",
            created_at=ts,
            updated_at=ts,
        ),
    )

    jq = JobQueue(store, llm_factory=lambda s: FakeLLM(s), run_inline=True)
    recovered = jq.recover_pending()
    assert len(recovered) == 1
    assert recovered[0].status == "done"
    assert store.kv_get("plan_version") == 1


def test_cli_probe_and_reset(isolated_env: Path, monkeypatch: pytest.MonkeyPatch, capsys):
    monkeypatch.setattr(
        "sidequest.providers.registry.probe_all",
        lambda: [ProbeResult(name="claude_cli", installed=True, version="2.0", isolation_ok=True, detail="ok")],
    )
    rc = cli.main(["probe"])
    assert rc == 0
    assert "claude_cli: ready 2.0 - ok" in capsys.readouterr().out

    db_file = isolated_env / "sidequest-v2.db"
    db_file.write_text("dummy", encoding="utf-8")
    monkeypatch.setattr("builtins.input", lambda _prompt: "y")
    rc = cli.main(["reset"])
    assert rc == 0
    assert not db_file.exists()
