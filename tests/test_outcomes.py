"""Unit and integration tests for Wave 3 jobs-outcomes (pod J): applications, advisory, positioning, and routes."""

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
    Advisory,
    Application,
    Block,
    Criterion,
    DecodedPosting,
    DecodedRequirement,
    Feasibility,
    Level,
    Module,
    Plan,
    PositioningKit,
    Posting,
    ProbeResult,
    Requirement,
    Resource,
    Rubric,
    SearchHit,
    Section,
    Skill,
    SkillState,
    Sprint,
)
from sidequest.outcomes import advisory, applications, positioning
from sidequest.providers.base import LLM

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


class SpyFakeLLM(LLM):
    """Fake LLM that records all structured/text/search calls and prompts without network or CLI calls."""

    def __init__(
        self,
        store: Store,
        *,
        positioning_bullets: list[str] | None = None,
        positioning_talking_points: list[str] | None = None,
        extracted_requirements: list[dict[str, Any]] | None = None,
    ) -> None:
        super().__init__(FakeProvider(), store)
        self.calls: list[dict[str, Any]] = []
        self.positioning_bullets = (
            positioning_bullets
            if positioning_bullets is not None
            else [
                "Optimized SQL reporting pipelines using window functions (block b_sql_1 passed: window functions).",
                "Built and defended dbt incremental models with schema tests (artifact: github.com/example/dbt-models).",
            ]
        )
        self.positioning_talking_points = (
            positioning_talking_points
            if positioning_talking_points is not None
            else [
                "You can lead with your defended SQL and artifact-backed dbt proof when walking through data modeling.",
                "Be upfront that Airflow is currently in your study plan while emphasizing your pipeline testing discipline.",
            ]
        )
        self.extracted_requirements = (
            extracted_requirements
            if extracted_requirements is not None
            else [
                {
                    "name": "SQL",
                    "kind": "must",
                    "category": "skill",
                    "quote": "strong SQL query tuning",
                },
                {
                    "name": "dbt",
                    "kind": "must",
                    "category": "tool",
                    "quote": "production dbt models",
                },
                {
                    "name": "Airflow",
                    "kind": "nice",
                    "category": "tool",
                    "quote": "Airflow DAGs",
                },
            ]
        )

    def structured(self, system: str, prompt: str, schema: type[T], *, task: str) -> T:
        self.calls.append({"system": system, "prompt": prompt, "schema": schema, "task": task})
        if task == "positioning":
            return schema.model_validate(
                {
                    "resume_bullets": self.positioning_bullets,
                    "talking_points": self.positioning_talking_points,
                }
            )
        if task == "extract_requirements":
            return schema.model_validate({"requirements": self.extracted_requirements})
        raise AssertionError(f"Unexpected task in SpyFakeLLM.structured: {task}")

    def text(self, system: str, prompt: str, *, task: str) -> str:
        self.calls.append({"system": system, "prompt": prompt, "task": task})
        return "Fake text response"

    def search(self, query: str, *, max_results: int = 8) -> list[SearchHit]:
        self.calls.append({"query": query, "max_results": max_results, "task": "search"})
        return []


@pytest.fixture
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("SIDEQUEST_HOME", str(tmp_path))
    return tmp_path


def _authenticate(client: TestClient, token: str) -> None:
    resp = client.get(f"/auth?token={token}", follow_redirects=False)
    assert resp.status_code == 303


# ---------- 1. outcomes/applications.py CRUD tests ----------


def test_applications_crud_lifecycle(isolated_env: Path) -> None:
    store = Store(isolated_env / "apps.db")
    today_d = date(2026, 6, 10)

    # Create a saved application -> applied_on stays None, updated_on defaults to today
    app1 = applications.create_application(
        store,
        "post_1",
        id="app_1",
        status="saved",
        notes="Found on company careers page",
        today=today_d,
    )
    assert app1.id == "app_1"
    assert app1.posting_id == "post_1"
    assert app1.status == "saved"
    assert app1.applied_on is None
    assert app1.updated_on == today_d
    assert app1.notes == "Found on company careers page"
    assert app1.topics == []

    # Create an applied application without explicit applied_on -> defaults applied_on to today
    app2 = applications.create_application(
        store,
        "post_2",
        id="app_2",
        status="applied",
        topics=["SQL Window Functions", "  sql window functions  ", "Data Modeling"],
        today=today_d,
    )
    assert app2.applied_on == today_d
    assert app2.topics == ["SQL Window Functions", "Data Modeling"]

    # List & Get
    all_apps = applications.list_applications(store)
    assert [a.id for a in all_apps] == ["app_1", "app_2"]
    fetched = applications.get_application(store, "app_1")
    assert fetched is not None and fetched.id == "app_1"
    assert applications.get_application(store, "nonexistent") is None

    # Update app_1 from 'saved' to 'screen' -> auto-fills applied_on and updated_on
    later_d = date(2026, 6, 15)
    updated_1 = applications.update_application(
        store,
        "app_1",
        status="screen",
        notes="Recruiter screen completed",
        topics=["System Design"],
        today=later_d,
    )
    assert updated_1.status == "screen"
    assert updated_1.applied_on == later_d
    assert updated_1.updated_on == later_d
    assert "Recruiter screen completed" in updated_1.notes
    assert updated_1.topics == ["System Design"]

    # Delete
    assert applications.delete_application(store, "app_2") is True
    assert applications.delete_application(store, "app_2") is False
    assert [a.id for a in applications.list_applications(store)] == ["app_1"]

    with pytest.raises(KeyError):
        applications.update_application(store, "app_missing", status="rejected")


# ---------- 2. outcomes/advisory.py rules tests ----------


def test_advisory_aged_applications_threshold_and_zero_screens(isolated_env: Path) -> None:
    store = Store(isolated_env / "advisory_aged.db")
    today_d = date(2026, 7, 1)
    aged_date = today_d - timedelta(days=14)
    recent_date = today_d - timedelta(days=5)

    # 14 aged applications + 3 recent applications (total 17, but only 14 aged >= 14 days) -> NO advisory
    for i in range(1, 15):
        store.put(
            "application",
            f"app_aged_{i}",
            Application(
                id=f"app_aged_{i}",
                posting_id=f"post_{i}",
                status="applied",
                applied_on=aged_date,
                updated_on=aged_date,
            ),
        )
    for i in range(1, 4):
        store.put(
            "application",
            f"app_recent_{i}",
            Application(
                id=f"app_recent_{i}",
                posting_id=f"post_r_{i}",
                status="applied",
                applied_on=recent_date,
                updated_on=recent_date,
            ),
        )

    assert advisory.evaluate(store, today=today_d) == []

    # Add 15th aged application (still 0 screens) -> emits 'swap_blocks_to_positioning'
    store.put(
        "application",
        "app_aged_15",
        Application(
            id="app_aged_15",
            posting_id="post_15",
            status="rejected",
            applied_on=today_d - timedelta(days=20),
            updated_on=today_d - timedelta(days=2),
        ),
    )
    cards = advisory.evaluate(store, today=today_d)
    assert len(cards) == 1
    assert cards[0].action == "swap_blocks_to_positioning"
    assert "15" in cards[0].text
    assert "you" in cards[0].text.lower()

    # If one application reaches 'screen', the 0-screens condition no longer holds -> card removed
    store.put(
        "application",
        "app_recent_1",
        Application(
            id="app_recent_1",
            posting_id="post_r_1",
            status="screen",
            applied_on=recent_date,
            updated_on=today_d,
        ),
    )
    assert advisory.evaluate(store, today=today_d) == []


def test_advisory_single_vs_repeated_topics_and_no_automatic_plan_changes(isolated_env: Path) -> None:
    store = Store(isolated_env / "advisory_topics.db")
    today_d = date(2026, 7, 1)

    # Seed a plan, module, and block to verify advisory evaluation NEVER mutates the plan
    plan = Plan(
        version=1,
        created_at=datetime(2026, 6, 1, tzinfo=UTC),
        reason="initial",
        module_order=["mod_1"],
        sprints=[
            Sprint(
                index=1,
                start=date(2026, 6, 1),
                end=date(2026, 6, 7),
                module_ids=["mod_1"],
                block_ids=["blk_1"],
                locked=True,
            )
        ],
        feasibility=Feasibility(needed_hours=4.0, available_hours=12.0, fits=True),
    )
    mod = Module(
        id="mod_1",
        title="Core SQL",
        resource_id="res_1",
        skills=["sql"],
        reaches=Level.CONFIDENT,
        hours=4.0,
        status="ready",
    )
    blk = Block(
        id="blk_1",
        module_id="mod_1",
        seq=1,
        title="SQL Joins",
        url="https://example.org/sql",
        minutes=30.0,
        concepts=["Joins"],
        prompt="Choose the join strategy for a skewed table.",
        rubric=Rubric(criteria=[Criterion(id="c1", text="Explains skew", must=True)]),
        grounded=True,
    )
    store.put("plan", "1", plan)
    store.kv_set("plan_version", 1)
    store.put("module", mod.id, mod)
    store.put("block", blk.id, blk)

    store.put("posting", "p_acme", Posting(id="p_acme", title="Data Engineer", company="Acme Corp", text="SQL"))
    store.put("posting", "p_beta", Posting(id="p_beta", title="Data Engineer", company="Beta Labs", text="SQL"))

    # Topic reported ONCE on app_1 -> adds company prep note on app_1 ONLY, no advisory card
    app1 = applications.create_application(
        store,
        "p_acme",
        id="app_1",
        status="screen",
        notes="Initial call went well",
        topics=["Kafka Partitioning", "CDC Debezium"],
        today=today_d,
    )
    cards_after_one = advisory.evaluate(store, today=today_d)
    assert cards_after_one == []

    app1_reloaded = applications.get_application(store, "app_1")
    assert app1_reloaded is not None
    assert "Initial call went well" in app1_reloaded.notes
    assert "Kafka Partitioning" in app1_reloaded.notes
    assert "CDC Debezium" in app1_reloaded.notes
    assert "Acme Corp" in app1_reloaded.notes

    # Report "Kafka Partitioning" (case-insensitive) on a second application app_2, plus "Airflow" once on app_2
    app2 = applications.create_application(
        store,
        "p_beta",
        id="app_2",
        status="interview",
        topics=["kafka partitioning", "Airflow Sensors"],
        today=today_d,
    )
    cards_after_two = advisory.evaluate(store, today=today_d)
    assert len(cards_after_two) == 1
    prep_card = cards_after_two[0]
    assert prep_card.action == "add_interview_prep"
    assert "Kafka Partitioning" in prep_card.text

    # Single-occurrence topic on app_1 ("CDC Debezium") stays on app_1 only;
    # Single-occurrence topic on app_2 ("Airflow Sensors") stays on app_2 only;
    # Repeated topic ("Kafka Partitioning") is promoted to the add_interview_prep advisory card.
    app1_after = applications.get_application(store, "app_1")
    app2_after = applications.get_application(store, "app_2")
    assert app1_after is not None and app2_after is not None
    assert "CDC Debezium" in app1_after.notes
    assert "CDC Debezium" not in app2_after.notes
    assert "Airflow Sensors" in app2_after.notes
    assert "Airflow Sensors" not in app1_after.notes

    # Verify plan, modules, and blocks were NEVER automatically changed
    assert store.kv_get("plan_version") == 1
    assert store.get("plan", "1", Plan) == plan
    assert store.get("module", "mod_1", Module) == mod
    assert store.get("block", "blk_1", Block) == blk

    # Dismissing the advisory hides it from subsequent evaluate() calls
    dismissed = advisory.dismiss(store, prep_card.id)
    assert dismissed.dismissed is True
    assert advisory.evaluate(store, today=today_d) == []
    assert len(advisory.evaluate(store, today=today_d, include_dismissed=True)) == 1


# ---------- 3. outcomes/positioning.py unit tests ----------


def test_positioning_feeds_only_defended_and_artifact_backed_evidence_and_uses_decoder_mirrors(
    isolated_env: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = Store(isolated_env / "positioning.db")

    posting = Posting(
        id="post_analytics",
        title="Senior Analytics Engineer",
        company="Northstar Data",
        text="Must have strong SQL query tuning, production dbt models, and Python scripting. Secret prompt text.",
        requirements=[
            Requirement(skill_id="sql", name="SQL", kind="must", category="skill", quote="strong SQL query tuning"),
            Requirement(skill_id="dbt", name="dbt", kind="must", category="tool", quote="production dbt models"),
            Requirement(skill_id="python", name="Python", kind="must", category="tool", quote="Python scripting"),
            Requirement(skill_id="k8s", name="Kubernetes", kind="nice", category="tool", quote="Kubernetes clusters"),
        ],
    )
    store.put("posting", posting.id, posting)

    # 4 skill states across all 4 proof tiers:
    # - sql: defended (MUST be fed to LLM)
    # - dbt: artifact_backed (MUST be fed to LLM)
    # - python: self_check (evidence MUST NOT be fed to LLM, though decoder mirror_phrase is allowed)
    # - k8s: self_assessed (evidence MUST NOT be fed to LLM)
    store.put(
        "skill_state",
        "sql",
        SkillState(
            skill_id="sql",
            name="SQL",
            level=Level.CONFIDENT,
            status="defended",
            evidence=["block b_sql_1 passed: window functions"],
        ),
    )
    store.put(
        "skill_state",
        "dbt",
        SkillState(
            skill_id="dbt",
            name="dbt",
            level=Level.CONFIDENT,
            status="artifact_backed",
            evidence=["artifact: github.com/example/dbt-models"],
        ),
    )
    store.put(
        "skill_state",
        "python",
        SkillState(
            skill_id="python",
            name="Python",
            level=Level.FAMILIAR,
            status="self_check",
            evidence=["FORBIDDEN_SELF_CHECK_EVIDENCE_LINE"],
        ),
    )
    store.put(
        "skill_state",
        "k8s",
        SkillState(
            skill_id="k8s",
            name="Kubernetes",
            level=Level.CONFIDENT,
            status="self_assessed",
            evidence=["FORBIDDEN_SELF_ASSESSED_RESUME_CLAIM"],
        ),
    )

    # Monkeypatch views.decoder.decode to verify lazy import and mirror phrase extraction
    decoder_calls: list[str] = []

    def fake_decode(s: Store) -> list[DecodedPosting]:
        decoder_calls.append("called")
        return [
            DecodedPosting(
                posting_id="post_analytics",
                title="Senior Analytics Engineer",
                company="Northstar Data",
                match_line="Must-haves: 2 defended / 1 in your plan / 3 total",
                must_total=3,
                must_defended=2,
                must_in_plan=1,
                gates=[],
                items=[
                    DecodedRequirement(
                        requirement=posting.requirements[0],
                        quote_verified=True,
                        level=Level.CONFIDENT,
                        proof="defended",
                        gap_type="met",
                        module_ids=[],
                        mirror_phrase="strong SQL query tuning",
                    ),
                    DecodedRequirement(
                        requirement=posting.requirements[1],
                        quote_verified=True,
                        level=Level.CONFIDENT,
                        proof="artifact_backed",
                        gap_type="met",
                        module_ids=[],
                        mirror_phrase="production dbt models",
                    ),
                    DecodedRequirement(
                        requirement=posting.requirements[2],
                        quote_verified=True,
                        level=Level.FAMILIAR,
                        proof="self_check",
                        gap_type="met",
                        module_ids=["mod_py"],
                        mirror_phrase="Python scripting",
                    ),
                    DecodedRequirement(
                        requirement=posting.requirements[3],
                        quote_verified=True,
                        level=Level.CONFIDENT,
                        proof="self_assessed",
                        gap_type="unproven_claim",
                        module_ids=[],
                        mirror_phrase="",
                    ),
                ],
            )
        ]

    monkeypatch.setattr("sidequest.views.decoder.decode", fake_decode)

    # Include one valid bullet referencing defended SQL, one valid bullet referencing artifact-backed dbt,
    # and one ungrounded bullet referencing only unproven Kubernetes -> ungrounded bullet must be filtered out!
    llm = SpyFakeLLM(
        store,
        positioning_bullets=[
            "Tuned complex reporting queries using SQL window functions (block b_sql_1 passed: window functions).",
            "Delivered incremental dbt marts with automated tests (artifact: github.com/example/dbt-models).",
            "Managed production Kubernetes clusters for 8 years at MegaCorp.",
        ],
    )

    kit = positioning.generate_positioning(store, llm, "post_analytics")

    assert decoder_calls == ["called"]
    assert len(llm.calls) == 1
    call = llm.calls[0]
    assert call["task"] == "positioning"
    prompt_sent = call["prompt"]

    # Prompt MUST include defended & artifact_backed evidence
    assert "block b_sql_1 passed: window functions" in prompt_sent
    assert "artifact: github.com/example/dbt-models" in prompt_sent

    # Prompt MUST NOT include self_assessed or self_check evidence lines
    assert "FORBIDDEN_SELF_CHECK_EVIDENCE_LINE" not in prompt_sent
    assert "FORBIDDEN_SELF_ASSESSED_RESUME_CLAIM" not in prompt_sent

    # Returned kit has words_to_use from decoder mirror phrases and filters out ungrounded Kubernetes bullet
    assert kit.posting_id == "post_analytics"
    assert kit.words_to_use == ["strong SQL query tuning", "production dbt models", "Python scripting"]
    assert len(kit.resume_bullets) == 2
    assert any("SQL" in b for b in kit.resume_bullets)
    assert any("dbt" in b for b in kit.resume_bullets)
    assert all("Kubernetes" not in b for b in kit.resume_bullets)
    assert len(kit.talking_points) == 2


# ---------- 4. routes/jobs.py end-to-end tests ----------


def test_jobs_routes_postings_lazy_extraction_positioning_applications_and_advisories(
    isolated_env: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = Store(isolated_env / "routes_jobs.db")
    llm = SpyFakeLLM(store)
    app = create_app(store=store, llm_factory=lambda _s: llm, port=4321, run_inline=True)
    client = TestClient(app, base_url="http://127.0.0.1:4321")
    _authenticate(client, app.state.auth_token)

    # Seed canonical skills and one defended + one artifact_backed skill state
    store.put("skill", "sql", Skill(id="sql", name="SQL", aliases=["Structured Query Language"]))
    store.put("skill", "dbt", Skill(id="dbt", name="dbt", aliases=[]))
    store.put(
        "skill_state",
        "sql",
        SkillState(
            skill_id="sql",
            name="SQL",
            level=Level.CONFIDENT,
            status="defended",
            evidence=["block b_sql_1 passed: window functions"],
        ),
    )
    store.put(
        "skill_state",
        "dbt",
        SkillState(
            skill_id="dbt",
            name="dbt",
            level=Level.CONFIDENT,
            status="artifact_backed",
            evidence=["artifact: github.com/example/dbt-models"],
        ),
    )

    # 1. POST /api/postings with text -> stored with source='pasted' and empty requirements (0 LLM calls)
    p1_resp = client.post(
        "/api/postings",
        json={
            "title": "Analytics Engineer",
            "company": "Acme Analytics",
            "text": "Looking for strong SQL query tuning and production dbt models. Airflow DAGs are a plus.",
        },
    )
    assert p1_resp.status_code == 200
    # UX v3: POST /api/postings returns an add_posting Job; the posting is stored at once.
    p1_job = p1_resp.json()
    assert p1_job["kind"] == "add_posting"
    p1 = next(x for x in client.get("/api/postings").json() if x["id"] == p1_job["payload"]["posting_id"])
    assert p1["source"] == "pasted"

    # 2. POST /api/postings with URL -> job fetches readable text via fetch.extract.read (monkeypatched)
    monkeypatch.setattr(
        "sidequest.fetch.extract.read",
        lambda url, **_kw: Resource(
            id="res_fetched",
            title="Fetched Data Role",
            publisher="Orbit Inc",
            url=url,
            kind="article",
            origin="user",
            live=True,
            readable=True,
            words=350,
            sections=[
                Section(
                    title="Role Overview",
                    anchor_url=url,
                    words=350,
                    minutes=2.0,
                    text="We require strong SQL query tuning and production dbt models.",
                )
            ],
        ),
    )
    p2_resp = client.post("/api/postings", json={"url": "https://jobs.example.org/data-role"})
    assert p2_resp.status_code == 200
    p2_job = p2_resp.json()
    assert p2_job["kind"] == "add_posting"
    p2 = next(x for x in client.get("/api/postings").json() if x["id"] == p2_job["payload"]["posting_id"])
    assert "strong SQL query tuning" in p2["text"]

    # 3. GET /api/postings/{id}/positioning before running job -> returns null
    pre_pos = client.get(f"/api/postings/{p1['id']}/positioning")
    assert pre_pos.status_code == 200
    assert pre_pos.json() is None

    # 4. POST /api/postings/{id}/positioning -> extracts requirements (since empty) and builds PositioningKit
    pos_job_resp = client.post(f"/api/postings/{p1['id']}/positioning")
    assert pos_job_resp.status_code == 200
    pos_job = pos_job_resp.json()
    assert pos_job["kind"] == "positioning"
    assert pos_job["status"] == "done"

    # Requirements are now populated on p1 in the store
    stored_p1 = store.get("posting", p1["id"], Posting)
    assert stored_p1 is not None
    assert len(stored_p1.requirements) >= 2
    assert {r.skill_id for r in stored_p1.requirements} >= {"sql", "dbt"}

    # GET /api/postings/{id}/positioning now returns the generated PositioningKit
    kit_resp = client.get(f"/api/postings/{p1['id']}/positioning")
    assert kit_resp.status_code == 200
    kit = kit_resp.json()
    assert kit is not None
    assert kit["posting_id"] == p1["id"]
    assert kit["words_to_use"] == ["strong SQL query tuning", "production dbt models"]
    assert len(kit["resume_bullets"]) == 2
    assert len(kit["talking_points"]) == 2

    # 5. Applications and advisories routes
    app_c1 = client.post(
        "/api/applications",
        json={
            "posting_id": p1["id"],
            "status": "screen",
            "topics": ["Query Plans"],
        },
    )
    assert app_c1.status_code == 200
    app_1_data = app_c1.json()
    # Topic reported once -> company prep note on that application only
    assert "Query Plans" in app_1_data["notes"]
    assert client.get("/api/advisories").json() == []

    # Second application created then patched with the same topic -> triggers add_interview_prep advisory
    app_c2 = client.post(
        "/api/applications",
        json={"posting_id": p2["id"], "status": "applied"},
    ).json()
    patched = client.patch(
        f"/api/applications/{app_c2['id']}",
        json={"status": "interview", "topics": ["Query Plans"]},
    )
    assert patched.status_code == 200
    assert patched.json()["status"] == "interview"

    all_apps_resp = client.get("/api/applications")
    assert all_apps_resp.status_code == 200
    assert len(all_apps_resp.json()) == 2

    advs = client.get("/api/advisories").json()
    assert len(advs) == 1
    assert advs[0]["action"] == "add_interview_prep"
    assert "Query Plans" in advs[0]["text"]

    # Dismiss advisory via POST /api/advisories/{id}/dismiss
    dis_resp = client.post(f"/api/advisories/{advs[0]['id']}/dismiss")
    assert dis_resp.status_code == 200
    assert dis_resp.json()["dismissed"] is True
    assert client.get("/api/advisories").json() == []

    # 6. Error handling on invalid inputs and missing IDs
    assert client.post("/api/postings", json={}).status_code == 400
    monkeypatch.setattr(
        "sidequest.fetch.extract.read",
        lambda url, **_kw: Resource(
            id="res_unreadable",
            title="JS Shell",
            url=url,
            live=True,
            readable=False,
        ),
    )
    shell = client.post("/api/postings", json={"url": "https://jobs.example.org/js-shell"})
    assert shell.status_code == 200 and shell.json()["status"] == "failed"  # UX v3: failure is reported by the job
    assert client.post("/api/postings/missing_post/positioning").status_code == 404
    assert client.patch("/api/applications/missing_app", json={"status": "rejected"}).status_code == 404
    assert client.post("/api/advisories/missing_adv/dismiss").status_code == 404


def test_positioning_with_no_defended_skills_and_direct_decode_monkeypatch(
    isolated_env: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = Store(isolated_env / "pos_empty.db")
    posting = Posting(
        id="p_no_proof",
        title="Backend Developer",
        company="ZeroProof Co",
        text="Requires Python and SQL.",
        requirements=[
            Requirement(skill_id="python", name="Python", kind="must", category="skill", quote="Requires Python"),
        ],
    )
    store.put("posting", posting.id, posting)
    store.put(
        "skill_state",
        "python",
        SkillState(
            skill_id="python",
            name="Python",
            level=Level.CONFIDENT,
            status="self_assessed",
            evidence=["resume: 4 years Python"],
        ),
    )

    monkeypatch.setattr(
        positioning,
        "decode",
        lambda _s: [
            DecodedPosting(
                posting_id="p_no_proof",
                title="Backend Developer",
                company="ZeroProof Co",
                match_line="Must-haves: 0 defended / 0 in your plan / 1 total",
                must_total=1,
                must_defended=0,
                must_in_plan=0,
                gates=[],
                items=[
                    DecodedRequirement(
                        requirement=posting.requirements[0],
                        quote_verified=True,
                        level=Level.CONFIDENT,
                        proof="self_assessed",
                        gap_type="unproven_claim",
                        module_ids=[],
                        mirror_phrase="",
                    )
                ],
            )
        ],
    )

    llm = SpyFakeLLM(
        store,
        positioning_bullets=["Hallucinated bullet about Python without defended proof."],
    )
    kit = positioning.generate_positioning(store, llm, "p_no_proof")
    assert kit.resume_bullets == []
    assert kit.words_to_use == []
    assert "resume: 4 years Python" not in llm.calls[0]["prompt"]

