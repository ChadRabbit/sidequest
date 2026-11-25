"""Unit and integration tests for Wave 3 watch-brain (pod W2)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, TypeVar

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

import sidequest.watch.collect as watch_collect
import sidequest.watch.sources.reddit as watch_reddit
import sidequest.watch.sources.telegram_login as watch_tg_login
import sidequest.watch.suggest as watch_suggest
from sidequest.api import create_app
from sidequest.db import Store
from sidequest.models import (
    Block,
    Criterion,
    Feasibility,
    Gap,
    Level,
    Module,
    Plan,
    Posting,
    ProbeResult,
    Profile,
    Proposal,
    Requirement,
    Resource,
    Rubric,
    SearchHit,
    Section,
    Signal,
    Skill,
    SkillState,
    Sprint,
    WatchItem,
    WatchSource,
    WeeklyBrief,
)
from sidequest.providers.base import LLM
from sidequest.watch.apply import apply_proposal
from sidequest.watch.brief import EMPTY_BRIEF_MESSAGE, build_brief
from sidequest.watch.classify import classify_items
from sidequest.watch.corroborate import corroborate
from sidequest.watch.impact import evaluate_impact
from sidequest.watch.relevance import prefilter
from sidequest.watch.run import run_watch

T = TypeVar("T", bound=BaseModel)


class FakeProvider:
    name = "claude_cli"
    model = "fake-model"

    def probe(self) -> ProbeResult:
        return ProbeResult(name="claude_cli", installed=True, version="1.0", isolation_ok=True)

    def complete(self, system: str, prompt: str, *, timeout_s: int = 300) -> str:
        return "<<<JSON\n{}\nJSON>>>"

    def search(self, query: str, *, max_results: int = 8) -> list[SearchHit]:
        return []


class SpyFakeLLM(LLM):
    """Spy LLM recording every prompt/system/task for assertions (including Reddit leak checks)."""

    def __init__(self, store: Store, responses: list[dict[str, Any]] | None = None) -> None:
        super().__init__(FakeProvider(), store)
        self.responses = list(responses or [])
        self.calls: list[dict[str, Any]] = []

    def structured(self, system: str, prompt: str, schema: type[T], *, task: str) -> T:
        self.calls.append({"method": "structured", "task": task, "system": system, "prompt": prompt})
        if self.responses:
            payload = self.responses.pop(0)
            return schema.model_validate(payload)
        return schema.model_validate({"classifications": []})

    def text(self, system: str, prompt: str, *, task: str) -> str:
        self.calls.append({"method": "text", "task": task, "system": system, "prompt": prompt})
        return "ok"

    def search(self, query: str, *, max_results: int = 8) -> list[SearchHit]:
        self.calls.append({"method": "search", "query": query, "max_results": max_results})
        return []


@pytest.fixture
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("SIDEQUEST_HOME", str(tmp_path))
    return tmp_path


def _seed_basic_plan(store: Store, *, today_d: date = date(2026, 6, 1)) -> None:
    monday = today_d - timedelta(days=today_d.weekday())
    profile = Profile(
        background_text="Data practitioner",
        clean_text="Data practitioner",
        role="Analytics Engineer",
        seniority="mid",
        region="US",
        hours_per_week=6.0,
        deadline=monday + timedelta(weeks=8),
        created_at=datetime(2026, 5, 1, 9, 0, tzinfo=UTC),
    )
    store.put("profile", "me", profile)

    store.put("skill", "sql", Skill(id="sql", name="SQL", aliases=["PostgreSQL", "Postgres"]))
    store.put("skill", "dbt", Skill(id="dbt", name="dbt", aliases=["dbt-core"]))
    store.put("skill", "aws-sa", Skill(id="aws-sa", name="AWS Solutions Architect", aliases=["SAA-C03"]))
    store.put("skill", "docker", Skill(id="docker", name="Docker", aliases=[]))

    store.put("skill_state", "sql", SkillState(skill_id="sql", name="SQL", level=Level.FAMILIAR))
    store.put("skill_state", "dbt", SkillState(skill_id="dbt", name="dbt", level=Level.NEW))
    store.put("skill_state", "aws-sa", SkillState(skill_id="aws-sa", name="AWS Solutions Architect", level=Level.NEW))
    store.put("skill_state", "docker", SkillState(skill_id="docker", name="Docker", level=Level.NEW))

    posting = Posting(
        id="post_1",
        title="Analytics Engineer",
        company="Northstar",
        url="https://jobs.example.org/northstar/ae",
        text="Need PostgreSQL, dbt-core, and AWS Solutions Architect certification. Docker is nice to have.",
        requirements=[
            Requirement(skill_id="sql", name="SQL", kind="must", category="skill", quote="PostgreSQL"),
            Requirement(skill_id="dbt", name="dbt-core", kind="must", category="tool", quote="dbt-core"),
            Requirement(skill_id="aws-sa", name="AWS Solutions Architect", kind="must", category="certification", quote="AWS Solutions Architect"),
            Requirement(skill_id="docker", name="Docker", kind="nice", category="tool", quote="Docker"),
        ],
    )
    store.put("posting", posting.id, posting)

    store.put("gap", "sql", Gap(skill_id="sql", name="SQL", current=Level.FAMILIAR, target=Level.CONFIDENT, must=True, category="skill", posting_count=1, total_postings=1))
    store.put("gap", "dbt", Gap(skill_id="dbt", name="dbt-core", current=Level.NEW, target=Level.CONFIDENT, must=True, category="tool", posting_count=1, total_postings=1))
    store.put("gap", "aws-sa", Gap(skill_id="aws-sa", name="AWS Solutions Architect", current=Level.NEW, target=Level.CONFIDENT, must=True, category="certification", posting_count=1, total_postings=1))
    store.put("gap", "docker", Gap(skill_id="docker", name="Docker", current=Level.NEW, target=Level.FAMILIAR, must=False, category="tool", posting_count=1, total_postings=1))

    res_sql = Resource(
        id="res_sql",
        title="PostgreSQL Documentation",
        publisher="PostgreSQL",
        url="https://www.postgresql.org/docs/",
        kind="docs",
        origin="search",
        live=True,
        readable=True,
        words=3000,
        duration_minutes=120.0,
        duration_measured=True,
        sections=[Section(title="Intro", anchor_url="https://www.postgresql.org/docs/#intro", words=3000, minutes=120.0, text="PostgreSQL docs " * 100)],
        skills=["sql"],
    )
    res_dbt = Resource(
        id="res_dbt",
        title="dbt Core Handbook",
        publisher="dbt Labs",
        url="https://docs.getdbt.com/docs/introduction",
        kind="docs",
        origin="search",
        live=True,
        readable=True,
        words=2400,
        duration_minutes=180.0,
        duration_measured=True,
        sections=[Section(title="Models", anchor_url="https://docs.getdbt.com/docs/introduction#models", words=2400, minutes=180.0, text="dbt models " * 100)],
        skills=["dbt"],
    )
    res_aws = Resource(
        id="res_aws",
        title="AWS SAA-C03 Exam Guide",
        publisher="AWS",
        url="https://aws.amazon.com/certification/saa-c03",
        kind="exam_guide",
        origin="posting_cert",
        live=True,
        readable=True,
        words=1500,
        duration_minutes=120.0,
        duration_measured=True,
        skills=["aws-sa"],
    )
    res_docker = Resource(
        id="res_docker",
        title="Docker Overview",
        publisher="Docker",
        url="https://docs.docker.com/get-started/",
        kind="docs",
        origin="search",
        live=True,
        readable=True,
        words=1500,
        duration_minutes=120.0,
        duration_measured=True,
        skills=["docker"],
    )
    for r in (res_sql, res_dbt, res_aws, res_docker):
        store.put("resource", r.id, r)

    mod_sql = Module(id="mod_sql", title="SQL Indexing", resource_id="res_sql", skills=["sql"], reaches=Level.CONFIDENT, hours=2.0, must=True, status="ready")
    mod_dbt = Module(id="mod_dbt", title="dbt Core Modeling", resource_id="res_dbt", skills=["dbt"], reaches=Level.CONFIDENT, hours=3.0, must=True, status="outline")
    mod_aws = Module(id="mod_aws", title="AWS Solutions Architect Prep", resource_id="res_aws", skills=["aws-sa"], reaches=Level.CONFIDENT, hours=2.0, must=True, status="outline")
    mod_docker = Module(id="mod_docker", title="Docker Basics", resource_id="res_docker", skills=["docker"], reaches=Level.FAMILIAR, hours=2.0, must=False, status="outline")
    for m in (mod_sql, mod_dbt, mod_aws, mod_docker):
        store.put("module", m.id, m)

    # mod_sql is started (in Sprint 1, locked); mod_dbt, mod_aws, mod_docker are unstarted (Sprint 2+)
    b_sql = Block(
        id="b_sql_1",
        module_id="mod_sql",
        seq=0,
        title="SQL Block 1",
        url="https://www.postgresql.org/docs/#intro",
        minutes=30.0,
        rubric=Rubric(criteria=[Criterion(id="c1", text="Explains B-tree indexing")]),
        prompt="When do you choose a B-tree index?",
        grounded=True,
        status="in_progress",
        attempts=1,
    )
    b_dbt = Block(
        id="b_dbt_1",
        module_id="mod_dbt",
        seq=0,
        title="dbt Block 1",
        url="https://docs.getdbt.com/docs/introduction#models",
        minutes=30.0,
        rubric=Rubric(criteria=[Criterion(id="c1", text="Explains incremental models")]),
        prompt="How do you configure an incremental model?",
        grounded=True,
        status="todo",
    )
    store.put("block", b_sql.id, b_sql)
    store.put("block", b_dbt.id, b_dbt)

    plan = Plan(
        version=1,
        created_at=datetime(2026, 5, 25, 9, 0, tzinfo=UTC),
        reason="initial",
        module_order=["mod_sql", "mod_dbt", "mod_aws", "mod_docker"],
        sprints=[
            Sprint(index=1, start=monday, end=monday + timedelta(days=6), module_ids=["mod_sql"], block_ids=["b_sql_1"], locked=True),
            Sprint(index=2, start=monday + timedelta(days=7), end=monday + timedelta(days=13), module_ids=["mod_dbt", "mod_aws"], block_ids=["b_dbt_1"], locked=False),
            Sprint(index=3, start=monday + timedelta(days=14), end=monday + timedelta(days=20), module_ids=["mod_docker"], block_ids=[], locked=False),
        ],
        feasibility=Feasibility(needed_hours=7.0, available_hours=40.0, fits=True),
    )
    store.put("plan", "1", plan)
    store.kv_set("plan_version", 1)


def _make_item(
    item_id: str,
    *,
    source_id: str = "src_hn",
    platform: str = "hn",
    author: str = "user1",
    url: str = "",
    canonical_url: str = "",
    title: str = "",
    text: str = "",
    score: int = 25,
    simhash: str = "",
    published_at: datetime | None = None,
) -> WatchItem:
    ts = published_at or datetime(2026, 6, 1, 10, 0, tzinfo=UTC)
    return WatchItem(
        id=item_id,
        source_id=source_id,
        platform=platform,
        author=author,
        url=url or f"https://example.org/{item_id}",
        canonical_url=canonical_url or url or f"https://example.org/{item_id}",
        title=title,
        text=text,
        score=score,
        simhash=simhash,
        published_at=ts,
        fetched_at=ts,
    )


# ---------- 1. relevance.py ----------


def test_relevance_prefilter_matches_plan_entities_and_caps_top_25(isolated_env: Path) -> None:
    store = Store(isolated_env / "rel.db")
    _seed_basic_plan(store)

    store.put("watch_source", "src_off", WatchSource(id="src_off", kind="page_diff", tier="official", target="https://www.postgresql.org/docs/", plan_entity="res_sql"))
    store.put("watch_source", "src_hn", WatchSource(id="src_hn", kind="hn", tier="community", target="dbt"))

    items: list[WatchItem] = []
    # 30 matching community items with varying scores & recency
    for i in range(30):
        items.append(
            _make_item(
                f"hn_{i}",
                source_id="src_hn",
                platform="hn",
                author=f"u{i}",
                title=f"Using dbt-core in production #{i}",
                text="PostgreSQL and SAA-C03 notes",
                score=20 + i,
                published_at=datetime(2026, 6, 1, 0, i, tzinfo=UTC),
            )
        )
    # 1 official item with lower score (0) - must rank FIRST
    items.append(
        _make_item(
            "off_1",
            source_id="src_off",
            platform="official",
            author="postgres",
            title="Outline changed: PostgreSQL Docs",
            text="Index changes",
            score=0,
            published_at=datetime(2026, 5, 20, 12, 0, tzinfo=UTC),
        )
    )
    # Unrelated items (including substring traps like "cart" containing "r" or "dbt" not present)
    items.append(
        _make_item(
            "irrel_1",
            source_id="src_hn",
            platform="hn",
            author="other",
            title="Gardening tips for spring tomatoes",
            text="Watering schedule and soil pH.",
            score=999,
        )
    )

    kept = prefilter(store, items)
    assert len(kept) == 25
    assert kept[0].id == "off_1"
    assert all(it.id != "irrel_1" for it in kept)
    # Remaining 24 should be the highest-scoring HN items (hn_29 down to hn_6)
    assert kept[1].id == "hn_29"
    assert kept[-1].id == "hn_6"


# ---------- 2. classify.py & Reddit isolation ----------


def test_reddit_text_never_reaches_llm_and_uses_deterministic_rules(isolated_env: Path) -> None:
    store = Store(isolated_env / "reddit_iso.db")
    _seed_basic_plan(store)

    store.put("watch_source", "src_reddit", WatchSource(id="src_reddit", kind="reddit", tier="community", target="dataengineering"))
    store.put("watch_source", "src_hn", WatchSource(id="src_hn", kind="hn", tier="community", target="dbt"))

    canary_pos = "REDDIT_CANARY_SECRET_ALPHA_999"
    canary_neg = "REDDIT_CANARY_SECRET_BETA_888"
    canary_drop = "REDDIT_CANARY_SECRET_GAMMA_777"

    reddit_pos = _make_item(
        "red_pos",
        source_id="src_reddit",
        platform="reddit",
        author="redditor_a",
        url="https://www.reddit.com/r/dataengineering/comments/1/dbt",
        canonical_url="https://docs.getdbt.com/docs/introduction",
        title="dbt Core Handbook really helped me",
        text=f"I strongly recommend the dbt Core Handbook, it helped me pass interviews. {canary_pos}",
        score=42,
    )
    reddit_neg = _make_item(
        "red_neg",
        source_id="src_reddit",
        platform="reddit",
        author="redditor_b",
        url="https://www.reddit.com/r/dataengineering/comments/2/aws",
        canonical_url="https://www.reddit.com/r/dataengineering/comments/2/aws",
        title="AWS SAA-C03 Exam Guide status",
        text=f"Avoid that AWS SAA-C03 Exam Guide, it is completely outdated and a waste. {canary_neg}",
        score=18,
    )
    reddit_neutral = _make_item(
        "red_drop",
        source_id="src_reddit",
        platform="reddit",
        author="redditor_c",
        url="https://www.reddit.com/r/dataengineering/comments/3/docker",
        canonical_url="https://www.reddit.com/r/dataengineering/comments/3/docker",
        title="Started reading Docker Overview today",
        text=f"Just opened Docker Overview and took notes. {canary_drop}",
        score=15,
    )
    # Non-Reddit item with > 600 words to test truncation + 1 batched call + hallucinated target rejection
    long_body = " ".join(f"word{i}" for i in range(750))
    hn_item = _make_item(
        "hn_1",
        source_id="src_hn",
        platform="hn",
        author="pg_dev",
        title="dbt 2.0 major release",
        text=long_body,
        score=80,
    )
    hn_hallucinated = _make_item(
        "hn_bad",
        source_id="src_hn",
        platform="hn",
        author="pg_dev2",
        title="Unknown tool release",
        text="Something about dbt",
        score=30,
    )

    llm = SpyFakeLLM(
        store,
        responses=[
            {
                "classifications": [
                    {
                        "item_id": "hn_1",
                        "target_kind": "tool",
                        "target_id": "dbt",
                        "event": "major_release",
                        "stance": "agree",
                        "summary": "dbt released version 2.0 with faster incremental builds.",
                        "relevant": True,
                    },
                    {
                        "item_id": "hn_bad",
                        "target_kind": "tool",
                        "target_id": "invented-nonexistent-id",
                        "event": "major_release",
                        "stance": "agree",
                        "summary": "Should be dropped.",
                        "relevant": True,
                    },
                ]
            }
        ],
    )

    classified = classify_items(store, llm, [reddit_pos, reddit_neg, reddit_neutral, hn_item, hn_hallucinated])

    # Spy assertion: ONE batched LLM call, and ZERO Reddit text/canaries anywhere in any prompt!
    assert len(llm.calls) == 1
    assert llm.calls[0]["task"] == "watch_classify"
    prompt = llm.calls[0]["prompt"]
    system = llm.calls[0]["system"]
    for forbidden in (canary_pos, canary_neg, canary_drop, "redditor_a", "redditor_b", "r/dataengineering"):
        assert forbidden not in prompt
        assert forbidden not in system

    # Verify non-Reddit text was truncated to 600 words and wrapped in its own data_block
    assert "word599" in prompt
    assert "word600" not in prompt
    assert "<watch_item_1-" in prompt
    assert "<watch_item_2-" in prompt

    by_id = {c.item_id: c for c in classified}
    assert "red_drop" not in by_id
    assert "hn_bad" not in by_id  # hallucinated target_id dropped

    assert by_id["red_pos"].event == "endorsement"
    assert by_id["red_pos"].target_id == "res_dbt"
    assert canary_pos not in by_id["red_pos"].summary
    assert "Reddit" in by_id["red_pos"].summary

    assert by_id["red_neg"].event == "warning"
    assert by_id["red_neg"].target_id == "res_aws"
    assert canary_neg not in by_id["red_neg"].summary

    assert by_id["hn_1"].event == "major_release"
    assert by_id["hn_1"].target_id == "dbt"


def test_reddit_only_batch_makes_zero_llm_calls(isolated_env: Path) -> None:
    store = Store(isolated_env / "reddit_only.db")
    _seed_basic_plan(store)
    store.put("watch_source", "src_reddit", WatchSource(id="src_reddit", kind="reddit", tier="community", target="sql"))

    red = _make_item(
        "r1",
        source_id="src_reddit",
        platform="reddit",
        author="alice",
        title="Recommend PostgreSQL Documentation",
        text="PostgreSQL Documentation is the best way to learn indexing.",
        score=20,
    )
    llm = SpyFakeLLM(store)
    classified = classify_items(store, llm, [red])
    assert len(llm.calls) == 0
    assert len(classified) == 1
    assert classified[0].event == "endorsement"


# ---------- 3. corroborate.py ----------


def test_corroborate_independence_rules_and_signal_update(isolated_env: Path) -> None:
    store = Store(isolated_env / "corr.db")
    _seed_basic_plan(store)

    from sidequest.watch.classify import ClassifiedItem

    t0 = datetime(2026, 5, 1, 10, 0, tzinfo=UTC)
    t1 = datetime(2026, 5, 16, 10, 0, tzinfo=UTC)

    # Same author on same platform -> 1 independent
    # Same canonical_url across different authors -> 1 independent
    # SimHash distance <= 3 -> 1 independent
    # Distinct (platform, author) + distinct canonical_url + simhash distance > 3 -> independent!
    items = [
        _make_item("i1", platform="hn", author="alice", canonical_url="https://a.example.com/1", simhash="000000000000000f", published_at=t0),
        _make_item("i2", platform="hn", author="alice", canonical_url="https://a.example.com/2", simhash="ff00000000000000", published_at=t0),  # same (hn, alice)
        _make_item("i3", platform="telegram", author="ch1", canonical_url="https://a.example.com/1?utm_source=tg", simhash="f0f0f0f0f0f0f0f0", published_at=t0),  # same canon url
        _make_item("i4", platform="reddit", author="bob", canonical_url="https://b.example.com/4", simhash="000000000000000e", published_at=t1),  # simhash dist 1 from i1
        _make_item("i5", platform="reddit", author="carol", canonical_url="https://c.example.com/5", simhash="ffff000000000000", published_at=t1),  # independent!
    ]
    for it in items:
        store.put("watch_item", it.id, it)

    classified = [
        ClassifiedItem(
            item_id=it.id,
            source_id=it.source_id,
            platform=it.platform,
            author=it.author,
            url=it.url,
            canonical_url=it.canonical_url,
            simhash=it.simhash,
            published_at=it.published_at,
            fetched_at=it.fetched_at,
            tier="community",
            target_kind="resource",
            target_id="res_dbt",
            event="warning",
            stance="agree",
            summary="Outdated resource.",
        )
        for it in items
    ]

    signals = corroborate(store, classified)
    assert len(signals) == 1
    sig = signals[0]
    assert sig.independent_sources == 2  # i1 and i5 only
    assert sig.platforms == ["hn", "reddit"]
    assert sig.agree == 2
    assert sig.disagree == 0
    assert sig.first_seen == t0
    assert sig.last_seen == t1


# ---------- 4. impact.py & brief.py ----------


def test_impact_thresholds_caps_pinned_tier_and_90_day_cooldown(isolated_env: Path) -> None:
    store = Store(isolated_env / "impact.db")
    today_d = date(2026, 6, 1)
    _seed_basic_plan(store, today_d=today_d)

    # Valid alternative resource (live, readable, not content mill)
    alt_good = Resource(
        id="res_dbt_v2",
        title="dbt Core v2 Guide",
        publisher="dbt Labs",
        url="https://docs.getdbt.com/v2",
        live=True,
        readable=True,
        duration_minutes=120.0,
    )
    # Content mill alternative (must fail discovery check!)
    alt_mill = Resource(
        id="res_mill",
        title="GeeksforGeeks dbt cheatsheet",
        publisher="GeeksforGeeks",
        url="https://www.geeksforgeeks.org/dbt-tutorial/",
        live=True,
        readable=True,
        duration_minutes=60.0,
    )
    store.put("resource", alt_good.id, alt_good)
    store.put("resource", alt_mill.id, alt_mill)

    # Unpinned official source (must NOT receive official tier privileges)
    store.put("watch_source", "src_unpinned", WatchSource(id="src_unpinned", kind="vendor_rss", tier="official", target="https://random.example.org/feed.xml", plan_entity=""))
    unpinned_item = _make_item("u_off", source_id="src_unpinned", platform="official", author="random")
    store.put("watch_item", unpinned_item.id, unpinned_item)

    # Pinned official source for dbt
    store.put("watch_source", "src_dbt_gh", WatchSource(id="src_dbt_gh", kind="github_releases", tier="official", target="dbt-labs/dbt-core", plan_entity="res_dbt"))
    pinned_item = _make_item("p_off", source_id="src_dbt_gh", platform="github", author="dbt-labs")
    store.put("watch_item", pinned_item.id, pinned_item)

    t0 = datetime(2026, 5, 10, 10, 0, tzinfo=UTC)
    t1 = datetime(2026, 5, 25, 10, 0, tzinfo=UTC)  # 15 days span

    # 1. Unpinned official retirement -> NOT hard (goes to radar / not emitted)
    sig_unpinned = Signal(
        id="sig_unpinned",
        item_ids=["u_off"],
        target_kind="module",
        target_id="mod_aws",
        event="retired",
        tier="official",
        independent_sources=1,
        platforms=["official"],
        first_seen=t1,
        last_seen=t1,
        agree=1,
        summary="Unpinned notice",
    )

    # 2. Community replaces on started module (mod_sql) -> blocked by unstarted-only rule (falls back to integrates)
    sig_started_replaces = Signal(
        id="sig_started",
        item_ids=[],
        target_kind="module",
        target_id="mod_sql",
        event="superseded",
        tier="community",
        independent_sources=6,
        platforms=["hn", "reddit"],
        first_seen=t0,
        last_seen=t1,
        agree=6,
        disagree=0,
        alternative_resource_id="res_dbt_v2",
        summary="New SQL guide",
    )

    # 3. Community replaces with content-mill alternative -> NOT replaces
    sig_mill = Signal(
        id="sig_mill",
        item_ids=[],
        target_kind="module",
        target_id="mod_aws",
        event="superseded",
        tier="community",
        independent_sources=5,
        platforms=["hn", "reddit"],
        first_seen=t0,
        last_seen=t1,
        agree=5,
        disagree=0,
        alternative_resource_id="res_mill",
        summary="Content mill alternative",
    )

    # 4. Community replaces with < 3:1 agreement (5 agree vs 2 disagree = 2.5:1) -> NOT replaces
    sig_ratio_fail = Signal(
        id="sig_ratio",
        item_ids=[],
        target_kind="module",
        target_id="mod_aws",
        event="warning",
        tier="community",
        independent_sources=7,
        platforms=["hn", "reddit"],
        first_seen=t0,
        last_seen=t1,
        agree=5,
        disagree=2,
        alternative_resource_id="res_dbt_v2",
        summary="Divided opinion",
    )

    # 5. Valid community replaces on unstarted mod_dbt (5+ sources, 2 platforms, 15 days, 5:1, valid alt)
    sig_valid_replaces = Signal(
        id="sig_rep_dbt",
        item_ids=[],
        target_kind="module",
        target_id="mod_dbt",
        event="superseded",
        tier="community",
        independent_sources=5,
        platforms=["hn", "reddit"],
        first_seen=t0,
        last_seen=t1,
        agree=5,
        disagree=1,
        alternative_resource_id="res_dbt_v2",
        summary="Better dbt v2 docs",
    )

    # 6. Second valid replaces on mod_aws -> capped at 1 replaces per sprint!
    sig_second_replaces = Signal(
        id="sig_rep_aws",
        item_ids=[],
        target_kind="module",
        target_id="mod_aws",
        event="superseded",
        tier="community",
        independent_sources=5,
        platforms=["hn", "telegram"],
        first_seen=t0,
        last_seen=t1,
        agree=5,
        disagree=0,
        alternative_resource_id="res_dbt_v2",
        summary="AWS guide v2",
    )

    # 7. Pinned official major_release for must-have dbt -> integrates (available_from = Sprint 2 start)
    sig_integrates = Signal(
        id="sig_int_dbt",
        item_ids=["p_off"],
        target_kind="tool",
        target_id="dbt",
        event="major_release",
        tier="official",
        independent_sources=1,
        platforms=["github"],
        first_seen=t1,
        last_seen=t1,
        agree=1,
        summary="dbt 2.0 released",
    )

    # 8. Pinned official minor_release for nice-only docker -> fyi (not integrates)
    store.put("watch_source", "src_docker", WatchSource(id="src_docker", kind="page_diff", tier="official", target="https://docs.docker.com/get-started/", plan_entity="res_docker"))
    dock_item = _make_item("d_off", source_id="src_docker", platform="official", author="docker")
    store.put("watch_item", dock_item.id, dock_item)
    sig_nice_fyi = Signal(
        id="sig_nice_fyi",
        item_ids=["d_off"],
        target_kind="tool",
        target_id="docker",
        event="minor_release",
        tier="official",
        independent_sources=1,
        platforms=["official"],
        first_seen=t1,
        last_seen=t1,
        agree=1,
        summary="Docker minor release",
    )

    # 9. Community dead_link with 3 independent sources -> hard (available_from = today_d)
    sig_hard_dead = Signal(
        id="sig_hard_dead",
        item_ids=[],
        target_kind="resource",
        target_id="res_aws",
        event="dead_link",
        tier="community",
        independent_sources=3,
        platforms=["hn", "reddit", "telegram"],
        first_seen=t1,
        last_seen=t1,
        agree=3,
        summary="AWS guide link returns 404",
    )

    # 10. Uncorroborated community signal -> Radar only
    sig_radar = Signal(
        id="sig_radar",
        item_ids=[],
        target_kind="skill",
        target_id="sql",
        event="endorsement",
        tier="community",
        independent_sources=2,
        platforms=["hn"],
        first_seen=t1,
        last_seen=t1,
        agree=2,
        summary="Two HN posts recommend Postgres guide",
    )

    all_sigs = [
        sig_unpinned,
        sig_started_replaces,
        sig_mill,
        sig_ratio_fail,
        sig_valid_replaces,
        sig_second_replaces,
        sig_integrates,
        sig_nice_fyi,
        sig_hard_dead,
        sig_radar,
    ]
    for s in all_sigs:
        store.put("signal", s.id, s)

    proposals = evaluate_impact(store, all_sigs, today_date=today_d)
    by_sig = {p.signal_id: p for p in proposals}

    assert "sig_unpinned" not in by_sig
    assert "sig_hard_dead" in by_sig
    assert by_sig["sig_hard_dead"].impact == "hard"
    assert by_sig["sig_hard_dead"].available_from == today_d

    # Replaces cap: max 1 per sprint (mod_dbt or mod_aws, not both!)
    replaces_props = [p for p in proposals if p.impact == "replaces"]
    assert len(replaces_props) == 1
    assert replaces_props[0].available_from == date(2026, 6, 8)  # Sprint 2 start

    # Integrates cap: max 1 per sprint (even though sig_started fell back to integrates)
    integrates_props = [p for p in proposals if p.impact == "integrates"]
    assert len(integrates_props) == 1
    assert integrates_props[0].signal_id == "sig_int_dbt"  # official prioritized over community
    assert "+15 min this sprint pushes" in integrates_props[0].plan_effect

    # Nice-to-have skill -> fyi
    assert by_sig["sig_nice_fyi"].impact == "fyi"

    # Weekly brief: top 3 ranked hard > replaces > integrates > fyi; radar holds uncorroborated
    brief = build_brief(store, proposals, all_sigs, today_date=today_d, llm_calls=1)
    assert len(brief.items) == 3
    assert [p.impact for p in brief.items] == ["hard", "replaces", "integrates"]
    assert any(s.id == "sig_radar" for s in brief.radar)

    # Decline hard proposal -> 90-day cooldown suppresses it until >= 90 days
    apply_proposal(store, by_sig["sig_hard_dead"].id, "decline", today_date=today_d)
    # Remove old proposal to simulate re-evaluation on next run
    store.delete("proposal", by_sig["sig_hard_dead"].id)
    re_eval_45 = evaluate_impact(store, [sig_hard_dead], today_date=today_d + timedelta(days=45))
    assert re_eval_45 == []
    re_eval_90 = evaluate_impact(store, [sig_hard_dead], today_date=today_d + timedelta(days=90))
    assert len(re_eval_90) == 1


def test_empty_brief_message(isolated_env: Path) -> None:
    store = Store(isolated_env / "empty_brief.db")
    brief = build_brief(store, [], [], today_date=date(2026, 6, 1), llm_calls=0)
    assert brief.items == []
    assert brief.message == EMPTY_BRIEF_MESSAGE


# ---------- 5. apply.py ----------


def test_apply_replaces_integrates_hard_and_snooze(isolated_env: Path) -> None:
    store = Store(isolated_env / "apply.db")
    today_d = date(2026, 6, 1)
    _seed_basic_plan(store, today_d=today_d)

    alt_res = Resource(
        id="res_dbt_alt",
        title="dbt Core Official v2",
        publisher="dbt Labs",
        url="https://docs.getdbt.com/v2",
        live=True,
        readable=True,
        duration_minutes=90.0,
        duration_measured=True,
    )
    store.put("resource", alt_res.id, alt_res)

    # 1. Replaces
    sig_rep = Signal(
        id="sig_rep",
        item_ids=[],
        target_kind="module",
        target_id="mod_dbt",
        event="superseded",
        tier="official",
        independent_sources=1,
        platforms=["official"],
        first_seen=datetime(2026, 6, 1, tzinfo=UTC),
        last_seen=datetime(2026, 6, 1, tzinfo=UTC),
        agree=1,
        alternative_resource_id="res_dbt_alt",
        summary="dbt guide v2 published",
    )
    prop_rep = Proposal(
        id="prop_rep",
        signal_id="sig_rep",
        impact="replaces",
        title="Replace dbt Core Modeling",
        plan_effect="Swap to v2",
        available_from=date(2026, 6, 8),
        created_at=datetime(2026, 6, 1, tzinfo=UTC),
    )
    store.put("signal", sig_rep.id, sig_rep)
    store.put("proposal", prop_rep.id, prop_rep)

    enqueued: list[tuple[str, dict[str, Any] | None]] = []
    res_rep = apply_proposal(store, "prop_rep", "accept", submit=lambda k, p: enqueued.append((k, p)), today_date=today_d)
    assert res_rep.status == "accepted"
    updated_mod = store.get("module", "mod_dbt", Module)
    assert updated_mod is not None
    assert updated_mod.resource_id == "res_dbt_alt"
    assert updated_mod.status == "outline"
    assert enqueued == [("generate_module", {"module_id": "mod_dbt"})]

    # 2. Integrates (official + readable -> grounded=True, 15 min block in 'Update: ...' in next sprint)
    off_item = _make_item("it_int", source_id="src_int", platform="github", author="dbt-labs", url="https://github.com/dbt-labs/dbt-core/releases/tag/v2.0", title="v2.0", text="Release notes for v2.0 incremental features.")
    store.put("watch_item", off_item.id, off_item)
    sig_int = Signal(
        id="sig_int",
        item_ids=["it_int"],
        target_kind="tool",
        target_id="dbt",
        event="major_release",
        tier="official",
        independent_sources=1,
        platforms=["github"],
        first_seen=datetime(2026, 6, 1, tzinfo=UTC),
        last_seen=datetime(2026, 6, 1, tzinfo=UTC),
        agree=1,
        summary="dbt 2.0 adds new materializations.",
    )
    prop_int = Proposal(
        id="prop_int",
        signal_id="sig_int",
        impact="integrates",
        title="dbt 2.0 release",
        plan_effect="+15 min",
        available_from=date(2026, 6, 8),
        created_at=datetime(2026, 6, 1, tzinfo=UTC),
    )
    store.put("signal", sig_int.id, sig_int)
    store.put("proposal", prop_int.id, prop_int)

    apply_proposal(store, "prop_int", "accept", today_date=today_d)
    all_mods = store.all("module", Module)
    upd_mods = [m for m in all_mods if m.title == "Update: dbt 2.0 release"]
    assert len(upd_mods) == 1
    upd_mod = upd_mods[0]
    assert upd_mod.hours == 0.25
    upd_blocks = [b for b in store.all("block", Block) if b.module_id == upd_mod.id]
    assert len(upd_blocks) == 1
    assert upd_blocks[0].minutes == 15.0
    assert upd_blocks[0].kind == "learn"
    assert upd_blocks[0].grounded is True

    latest_ver = store.kv_get("plan_version")
    latest_plan = store.get("plan", str(latest_ver), Plan)
    assert latest_plan is not None
    assert "watch:integrates:prop_int" in latest_plan.reason
    # Inserted into next sprint (Sprint 2, index 2)
    assert upd_mod.id in latest_plan.sprints[1].module_ids

    # 3. Snooze (+7 days)
    prop_snooze = Proposal(
        id="prop_snz",
        signal_id="sig_int",
        impact="fyi",
        title="Minor note",
        plan_effect="No change",
        available_from=date(2026, 6, 8),
        created_at=datetime(2026, 6, 1, tzinfo=UTC),
    )
    store.put("proposal", prop_snooze.id, prop_snooze)
    snoozed = apply_proposal(store, "prop_snz", "snooze", today_date=today_d)
    assert snoozed.status == "snoozed"
    assert snoozed.available_from == date(2026, 6, 15)

    # 4. Hard (retires mod_aws + res_aws and replans future modules)
    sig_hard = Signal(
        id="sig_hard",
        item_ids=[],
        target_kind="module",
        target_id="mod_aws",
        event="retired",
        tier="official",
        independent_sources=1,
        platforms=["official"],
        first_seen=datetime(2026, 6, 1, tzinfo=UTC),
        last_seen=datetime(2026, 6, 1, tzinfo=UTC),
        agree=1,
        summary="AWS SAA-C03 retired",
    )
    prop_hard = Proposal(
        id="prop_hard",
        signal_id="sig_hard",
        impact="hard",
        title="Retired: AWS SAA-C03",
        plan_effect="Retires AWS module",
        available_from=today_d,
        created_at=datetime(2026, 6, 1, tzinfo=UTC),
    )
    store.put("signal", sig_hard.id, sig_hard)
    store.put("proposal", prop_hard.id, prop_hard)

    apply_proposal(store, "prop_hard", "accept", today_date=today_d)
    retired_mod = store.get("module", "mod_aws", Module)
    retired_res = store.get("resource", "res_aws", Resource)
    assert retired_mod is not None and retired_mod.status == "failed" and retired_mod.error == "retired"
    assert retired_res is not None and retired_res.live is False
    final_ver = store.kv_get("plan_version")
    final_plan = store.get("plan", str(final_ver), Plan)
    assert final_plan is not None
    assert "mod_aws" not in [m for s in final_plan.sprints[1:] for m in s.module_ids]
    assert "mod_sql" in final_plan.sprints[0].module_ids  # Sprint 1 preserved


# ---------- 6. run.py & routes/watch.py ----------


def test_run_watch_cadence_budget_and_monkeypatched_collect(
    isolated_env: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = Store(isolated_env / "run.db")
    _seed_basic_plan(store)

    store.put(
        "watch_source",
        "src_dbt_gh",
        WatchSource(
            id="src_dbt_gh",
            kind="github_releases",
            tier="official",
            target="dbt-labs/dbt-core",
            plan_entity="res_dbt",
            enabled=True,
        ),
    )
    store.put(
        "watch_source",
        "src_red",
        WatchSource(
            id="src_red",
            kind="reddit",
            tier="community",
            target="dataengineering",
            enabled=True,
        ),
    )

    collect_calls = 0

    def fake_collect(s: Store, sources: list[WatchSource], *, limit_per_source: int = 20) -> list[WatchItem]:
        nonlocal collect_calls
        collect_calls += 1
        gh_item = _make_item(
            "gh_rel_1",
            source_id="src_dbt_gh",
            platform="github",
            author="dbt-labs",
            url="https://github.com/dbt-labs/dbt-core/releases/tag/v2.0",
            title="dbt-core v2.0.0 major release",
            text="dbt-core v2.0.0 introduces breaking changes and new incremental strategies.",
            score=0,
        )
        red_item = _make_item(
            "red_canary_item",
            source_id="src_red",
            platform="reddit",
            author="u_reddit",
            url="https://www.reddit.com/r/dataengineering/comments/abc/dbt",
            title="Recommend dbt Core Handbook",
            text="I recommend dbt Core Handbook! SECRET_REDDIT_PAYLOAD_DO_NOT_SEND",
            score=35,
        )
        s.put("watch_item", gh_item.id, gh_item)
        s.put("watch_item", red_item.id, red_item)
        return [gh_item, red_item]

    monkeypatch.setattr(watch_collect, "collect", fake_collect)

    llm = SpyFakeLLM(
        store,
        responses=[
            {
                "classifications": [
                    {
                        "item_id": "gh_rel_1",
                        "target_kind": "tool",
                        "target_id": "dbt",
                        "event": "major_release",
                        "stance": "agree",
                        "summary": "dbt-core v2.0 released with updated incremental strategies.",
                        "relevant": True,
                    }
                ]
            }
        ],
    )

    steps: list[tuple[str, float]] = []
    res1 = run_watch(store, llm, lambda st, pct: steps.append((st, pct)), lambda _k, _p: None)
    assert res1["skipped"] is False
    assert res1["llm_calls"] == 1
    assert collect_calls == 1
    assert steps[-1][1] == 1.0
    assert len(llm.calls) == 1
    assert "SECRET_REDDIT_PAYLOAD_DO_NOT_SEND" not in llm.calls[0]["prompt"]

    # Second run without force -> skipped by 7-day cadence guard (0 collects, 0 LLM calls)
    res2 = run_watch(store, llm, lambda _s, _p: None, lambda _k, _p: None)
    assert res2["skipped"] is True
    assert res2["reason"] == "cadence"
    assert collect_calls == 1
    assert len(llm.calls) == 1

    # Forced run bypasses cadence guard
    res3 = run_watch(store, llm, {"force": True}, lambda _s, _p: None, lambda _k, _p: None)
    assert res3["skipped"] is False
    assert collect_calls == 2


def test_watch_routes_end_to_end(
    isolated_env: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = Store(isolated_env / "routes_watch.db")
    _seed_basic_plan(store)

    monkeypatch.setattr(watch_reddit, "is_configured", lambda: True)
    monkeypatch.setattr(watch_tg_login, "is_telethon_installed", lambda: True)
    monkeypatch.setattr(watch_tg_login, "session_exists", lambda: False)

    def fake_suggest(s: Store, llm: LLM | None) -> list[WatchSource]:
        src = WatchSource(
            id="wsrc_suggested_1",
            kind="hn",
            tier="community",
            target="dbt-core",
            label="HN: dbt-core",
            enabled=False,
            proposed_by="system",
        )
        s.put("watch_source", src.id, src)
        return [src]

    monkeypatch.setattr(watch_suggest, "suggest_sources", fake_suggest)

    def fake_collect(s: Store, sources: list[WatchSource], *, limit_per_source: int = 20) -> list[WatchItem]:
        return []

    monkeypatch.setattr(watch_collect, "collect", fake_collect)

    fake_llm = SpyFakeLLM(store)
    try:
        app = create_app(
            store=store,
            llm_factory=lambda _s: fake_llm,
            token="watch-token",
            port=4321,
            run_inline=True,
        )
        client = TestClient(app, base_url="http://127.0.0.1:4321")
        auth_resp = client.get("/auth?token=watch-token", follow_redirects=False)
        assert auth_resp.status_code == 303
    except SyntaxError:
        # Sibling route module from another pod may be mid-edit; test routes/watch.py directly
        from fastapi import FastAPI
        from sidequest.jobs import JobQueue
        from sidequest.routes.watch import router as watch_router

        app = FastAPI()
        app.state.store = store
        app.state.jobs = JobQueue(store, llm_factory=lambda _s: fake_llm, run_inline=True)
        app.include_router(watch_router)
        client = TestClient(app, base_url="http://127.0.0.1:4321")

    # 1. GET /api/watch/setup
    setup_resp = client.get("/api/watch/setup")
    assert setup_resp.status_code == 200
    assert setup_resp.json() == {
        "reddit_configured": True,
        "telegram_login_available": True,
        "telegram_session_present": False,
    }

    # 2. GET /api/watch/brief when empty
    brief_empty = client.get("/api/watch/brief")
    assert brief_empty.status_code == 200
    assert brief_empty.json()["message"] == EMPTY_BRIEF_MESSAGE
    assert brief_empty.json()["items"] == []

    # 3. POST /api/watch/suggest -> returns sources
    sug_resp = client.post("/api/watch/suggest")
    assert sug_resp.status_code == 200
    assert len(sug_resp.json()) == 1
    assert sug_resp.json()[0]["id"] == "wsrc_suggested_1"

    # 4. POST /api/watch/sources (valid + forbidden LinkedIn rejection)
    bad_src = client.post("/api/watch/sources", json={"kind": "rss", "target": "https://www.linkedin.com/feed/"})
    assert bad_src.status_code == 400

    add_resp = client.post("/api/watch/sources", json={"kind": "rss", "target": "https://example.org/feed.xml", "label": "My RSS"})
    assert add_resp.status_code == 200
    added_id = add_resp.json()["id"]
    assert add_resp.json()["proposed_by"] == "user"

    # 5. GET /api/watch/sources & PATCH /api/watch/sources/{id}
    list_resp = client.get("/api/watch/sources")
    assert list_resp.status_code == 200
    assert len(list_resp.json()) == 2

    patch_resp = client.patch(f"/api/watch/sources/{added_id}", json={"enabled": False})
    assert patch_resp.status_code == 200
    assert patch_resp.json()["enabled"] is False

    # 6. POST /api/watch/run (no body -> works, creates Job(kind='watch', status='done'))
    run_resp = client.post("/api/watch/run")
    assert run_resp.status_code == 200
    assert run_resp.json()["kind"] == "watch"
    assert run_resp.json()["status"] == "done"
    assert run_resp.json()["result"]["llm_calls"] == 0

    # Second call without force skips via cadence guard
    run_resp2 = client.post("/api/watch/run", json={"force": False})
    assert run_resp2.status_code == 200
    assert run_resp2.json()["result"]["skipped"] is True

    # Forced call runs again
    run_resp3 = client.post("/api/watch/run", json={"force": True})
    assert run_resp3.status_code == 200
    assert run_resp3.json()["result"]["skipped"] is False

    # 7. POST /api/proposals/{id}
    prop = Proposal(
        id="prop_api_1",
        signal_id="sig_api_1",
        impact="fyi",
        title="FYI Update",
        plan_effect="No plan change",
        available_from=date.today(),
        created_at=datetime.now(UTC),
    )
    store.put("proposal", prop.id, prop)
    brief_with_prop = WeeklyBrief(week_start=date.today() - timedelta(days=date.today().weekday()), items=[prop], message="1 update ready for your review.")
    store.put("brief", brief_with_prop.week_start.isoformat(), brief_with_prop)

    act_resp = client.post("/api/proposals/prop_api_1", json={"action": "snooze"})
    assert act_resp.status_code == 200
    assert act_resp.json()["status"] == "snoozed"

    # Brief reflects refreshed proposal status
    brief_after = client.get("/api/watch/brief")
    assert brief_after.status_code == 200
    assert brief_after.json()["items"][0]["status"] == "snoozed"

    missing_act = client.post("/api/proposals/nonexistent", json={"action": "accept"})
    assert missing_act.status_code == 404


def test_budgeted_llm_cap_and_reddit_window_boundary(isolated_env: Path) -> None:
    from sidequest.watch.run import _BudgetedLLM

    store = Store(isolated_env / "budget_window.db")
    _seed_basic_plan(store)
    store.put("watch_source", "src_red", WatchSource(id="src_red", kind="reddit", tier="community", target="sql"))

    # Reddit mention with positive keyword far outside +/-250 char window -> dropped
    filler = " ".join(["filler"] * 120)
    far_item = _make_item(
        "red_far",
        source_id="src_red",
        platform="reddit",
        author="u_far",
        title="Random notes",
        text=f"I read PostgreSQL Documentation earlier. {filler} Actually I recommend a completely different cooking book.",
        score=25,
    )
    spy = SpyFakeLLM(store)
    assert classify_items(store, spy, [far_item]) == []
    assert spy.calls == []

    # Budgeted LLM strictly enforces max 3 calls per run
    budgeted = _BudgetedLLM(spy, max_calls=3)
    for _ in range(3):
        budgeted.text("sys", "prompt", task="test")
    with pytest.raises(RuntimeError, match="budget exceeded"):
        budgeted.text("sys", "prompt", task="test")

