"""End-to-end quality tests reproducing the Data Analyst local-LLM discovery/outline/chunking scenario."""

from __future__ import annotations

import socket
from pathlib import Path
from typing import Any, Callable, TypeVar

import httpx
import pytest
from pydantic import BaseModel

from sidequest import service
from sidequest.db import Store
from sidequest.fetch import chunk, extract, index, polite
from sidequest.models import (
    Block,
    Gap,
    Level,
    Module,
    Posting,
    Profile,
    Requirement,
    Resource,
    SearchHit,
    Section,
    SkillState,
)
from sidequest.tracks import discover, outline

T = TypeVar("T", bound=BaseModel)


class FakeLocalLLM:
    """Simulates local qwen2.5:14b via openai_compat: structured works, search() always returns []."""

    def __init__(self, structured_handler: Callable[[str, str, type[BaseModel], str], Any]) -> None:
        self._handler = structured_handler
        self.calls: list[dict[str, Any]] = []
        self.search_calls: list[str] = []

    def structured(self, system: str, prompt: str, schema: type[T], *, task: str) -> T:
        self.calls.append({"system": system, "prompt": prompt, "schema": schema, "task": task})
        raw = self._handler(system, prompt, schema, task)
        if isinstance(raw, schema):
            return raw
        return schema.model_validate(raw)

    def text(self, system: str, prompt: str, *, task: str) -> str:
        raise AssertionError(f"Unexpected text() call for task={task}")

    def search(self, query: str, *, max_results: int = 8) -> list[SearchHit]:
        self.search_calls.append(query)
        return []


def _fake_getaddrinfo(host, port, *args, **kwargs):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port or 443))]


def _make_words(prefix: str, count: int) -> str:
    return " ".join(f"{prefix}{i}" for i in range(count))


def test_cert_gap_never_matches_unrelated_catalog_entry(tmp_path, monkeypatch):
    monkeypatch.setenv("SIDEQUEST_HOME", str(tmp_path))
    real_catalog = Path(__file__).resolve().parents[1] / "v1" / "backend" / "src" / "sidequest" / "data" / "catalog_seed.yaml"
    assert real_catalog.is_file()

    cert_gap = Gap(
        skill_id="google-data-analytics-certificate",
        name="Google Data Analytics Certificate",
        current=Level.NEW,
        target=Level.CONFIDENT,
        must=True,
        category="certification",
        posting_count=2,
        total_postings=2,
    )
    matches = discover._load_v1_catalog_matches(cert_gap, real_catalog)
    assert matches == []

    # Even if a synthetic catalog has both Databricks and Google Data Analytics, only Google matches
    synthetic_catalog = tmp_path / "catalog.yaml"
    synthetic_catalog.write_text(
        "- key: databricks-de\n"
        "  title: Databricks Certified Data Engineer Associate\n"
        "  provider: Databricks\n"
        "  url: https://www.databricks.com/learn/certification/data-engineer-associate\n"
        "  kind: certification\n"
        "  skills: {Data engineering: 0.8, SQL: 0.4}\n"
        "  aliases: [Data Analytics]\n"
        "- key: google-da\n"
        "  title: Google Data Analytics Professional Certificate\n"
        "  provider: Google\n"
        "  url: https://grow.google/certificates/data-analytics/\n"
        "  kind: certification\n"
        "  skills: {Data analytics: 0.9, SQL: 0.5}\n",
        encoding="utf-8",
    )
    filtered = discover._load_v1_catalog_matches(cert_gap, synthetic_catalog)
    assert len(filtered) == 1
    assert filtered[0].url == "https://grow.google/certificates/data-analytics/"

    # Non-cert SQL gap matches SQL catalog entries cleanly, not Databricks cert
    sql_gap = Gap(
        skill_id="sql",
        name="SQL",
        current=Level.NEW,
        target=Level.FAMILIAR,
        must=True,
        category="skill",
        posting_count=2,
        total_postings=2,
    )
    sql_matches = discover._load_v1_catalog_matches(sql_gap, real_catalog)
    assert sql_matches
    assert all("databricks.com" not in m.url for m in sql_matches)
    assert any("sqlbolt.com" in m.url or "postgresql.org" in m.url or "mode.com" in m.url for m in sql_matches)


def test_data_analyst_end_to_end_local_llm_quality(tmp_path, monkeypatch):
    """Reproduce the Data Analyst run with FakeLocalLLM (search=[]), SQLBolt 10-lesson course,
    unreachable Power BI/Tableau -> guided module, Google Data Analytics cert isolation,
    hours floors, and discovery logging."""
    monkeypatch.setenv("SIDEQUEST_HOME", str(tmp_path))
    store = Store(tmp_path / "quality.db")
    polite.clear_cache()
    monkeypatch.setattr(polite, "get_store", lambda: store)
    monkeypatch.setattr(socket, "getaddrinfo", _fake_getaddrinfo)
    monkeypatch.setattr(polite.time, "sleep", lambda _s: None)
    monkeypatch.setattr(index, "lookup", lambda title, publisher: [])

    # Build SQLBolt-like landing page (519 words) with 10 lesson links (each 650 words -> ~5.2 min each, 52 min total)
    landing_intro = _make_words("sqlintro", 500)
    lesson_links_html = "\n".join(
        f'<li><a href="/lesson/{i}">Lesson {i}: SQL Concept {i}</a></li>'
        for i in range(1, 11)
    )
    sqlbolt_landing_html = (
        f"<html><head><title>SQLBolt Interactive SQL Lessons</title></head><body>"
        f"<main><h1>Learn SQL</h1><p>{landing_intro}</p><ol>{lesson_links_html}</ol></main>"
        f"</body></html>"
    )
    sqlbolt_lessons = {
        f"/lesson/{i}": (
            f"<html><head><title>Lesson {i}</title></head><body><main>"
            f"<h1>Lesson {i}: SQL Concept {i}</h1>"
            f"<p>{_make_words(f'lesson{i}p1', 350)}</p>"
            f"<p>{_make_words(f'lesson{i}p2', 300)}</p>"
            f"</main></body></html>"
        )
        for i in range(1, 11)
    }
    python_docs_html = (
        "<html><head><title>Python Data Analysis Docs</title></head><body><main>"
        f"<h1>Python Pandas</h1><p>{_make_words('pydoc', 900)}</p>"
        "</main></body></html>"
    )
    stats_docs_html = (
        "<html><head><title>Applied Statistics Guide</title></head><body><main>"
        f"<h1>Hypothesis Testing</h1><p>{_make_words('statdoc', 800)}</p>"
        "</main></body></html>"
    )
    cert_guide_html = (
        "<html><head><title>Google Data Analytics Certificate Official Exam Guide</title></head><body><main>"
        "<h1>Google Data Analytics Certificate</h1>"
        "<p>Recommended preparation: 32 hours of study and applied spreadsheet and SQL projects. "
        f"{_make_words('certinfo', 400)}</p>"
        "</main></body></html>"
    )

    def http_handler(request: httpx.Request) -> httpx.Response:
        host = request.headers.get("host", "")
        path = request.url.path
        if path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /\n", headers={"content-type": "text/plain"})
        if host == "sqlbolt.com":
            if path == "/":
                return httpx.Response(200, text=sqlbolt_landing_html, headers={"content-type": "text/html"})
            if path in sqlbolt_lessons:
                return httpx.Response(200, text=sqlbolt_lessons[path], headers={"content-type": "text/html"})
            return httpx.Response(404)
        if host == "pandas.pydata.org" and path == "/docs/getting_started/":
            return httpx.Response(200, text=python_docs_html, headers={"content-type": "text/html"})
        if host == "openstats.example" and path == "/guide":
            return httpx.Response(200, text=stats_docs_html, headers={"content-type": "text/html"})
        if host == "grow.google" and path == "/certificates/data-analytics/":
            return httpx.Response(200, text=cert_guide_html, headers={"content-type": "text/html"})
        return httpx.Response(404, text="Not found")

    monkeypatch.setattr(polite, "_transport", httpx.MockTransport(http_handler))

    # Populate store with Data Analyst profile, postings, and 5 skill gaps
    profile = Profile(
        background_text="Operations coordinator with Excel experience",
        clean_text="Operations coordinator with Excel experience",
        role="Data Analyst",
        seniority="entry",
        region="US",
        hours_per_week=10.0,
    )
    store.put("profile", "me", profile)

    reqs = [
        Requirement(skill_id="sql", name="SQL", kind="must", category="skill", quote="Strong SQL"),
        Requirement(skill_id="power-bi-tableau", name="Power BI/Tableau", kind="must", category="tool", quote="Power BI/Tableau dashboards"),
        Requirement(skill_id="python", name="Python", kind="must", category="skill", quote="Python for analysis"),
        Requirement(skill_id="statistics", name="Statistics", kind="nice", category="skill", quote="A/B testing and statistics"),
        Requirement(
            skill_id="google-data-analytics-certificate",
            name="Google Data Analytics Certificate",
            kind="must",
            category="certification",
            quote="Google Data Analytics Certificate",
        ),
    ]
    store.put("posting", "post_1", Posting(id="post_1", title="Data Analyst", text="SQL Power BI/Tableau Python Statistics Google Data Analytics Certificate", requirements=reqs))
    store.put("posting", "post_2", Posting(id="post_2", title="Junior Data Analyst", text="SQL Power BI/Tableau Python Google Data Analytics Certificate", requirements=reqs[:3] + [reqs[4]]))

    store.put("skill_state", "sql", SkillState(skill_id="sql", name="SQL", level=Level.NEW))
    store.put("skill_state", "power-bi-tableau", SkillState(skill_id="power-bi-tableau", name="Power BI/Tableau", level=Level.NEW))
    store.put("skill_state", "python", SkillState(skill_id="python", name="Python", level=Level.FAMILIAR))
    store.put("skill_state", "statistics", SkillState(skill_id="statistics", name="Statistics", level=Level.NEW))
    store.put(
        "skill_state",
        "google-data-analytics-certificate",
        SkillState(skill_id="google-data-analytics-certificate", name="Google Data Analytics Certificate", level=Level.NEW),
    )

    def llm_handler(system: str, prompt: str, schema: type[BaseModel], task: str):
        if task == "discover_propose":
            if "sql" in prompt.lower() and "id: sql" in prompt.lower():
                return {
                    "candidates": [
                        {
                            "title": "SQLBolt Interactive Lessons",
                            "publisher": "SQLBolt",
                            "url": "https://sqlbolt.com/",
                            "publisher_url": "https://sqlbolt.com/",
                            "kind": "practice",
                            "why": "Interactive SQL exercises you can practice step by step.",
                            "is_official": False,
                        },
                        {
                            "title": "Hallucinated SQL Link",
                            "publisher": "SQLBolt",
                            "url": "https://sqlbolt.com/does-not-exist",
                            "publisher_url": "https://sqlbolt.com/",
                            "kind": "docs",
                            "why": "Broken URL check.",
                            "is_official": False,
                        },
                    ]
                }
            if "power-bi-tableau" in prompt.lower():
                # Hallucinated URLs that all 404 -> tests retry & fallback to guided module
                return {
                    "candidates": [
                        {
                            "title": "Power BI Hallucinated Docs",
                            "publisher": "Microsoft",
                            "url": "https://learn.microsoft.com/en-us/power-bi/missing-page",
                            "publisher_url": "https://learn.microsoft.com/en-us/power-bi/missing-home",
                            "kind": "docs",
                            "why": "Covers Power BI dashboards for you.",
                            "is_official": True,
                        }
                    ]
                }
            if "id: python" in prompt.lower():
                return {
                    "candidates": [
                        {
                            "title": "Pandas Getting Started",
                            "publisher": "Pandas",
                            "url": "https://pandas.pydata.org/docs/getting_started/",
                            "publisher_url": "https://pandas.pydata.org/",
                            "kind": "docs",
                            "why": "Official pandas guide for tabular data analysis.",
                            "is_official": True,
                        }
                    ]
                }
            if "id: statistics" in prompt.lower():
                return {
                    "candidates": [
                        {
                            "title": "Applied Statistics Guide",
                            "publisher": "OpenStats",
                            "url": "https://openstats.example/guide",
                            "publisher_url": "https://openstats.example/",
                            "kind": "docs",
                            "why": "Covers hypothesis testing for you.",
                            "is_official": False,
                        }
                    ]
                }
            if "google-data-analytics-certificate" in prompt.lower():
                return {
                    "candidates": [
                        {
                            "title": "Google Data Analytics Certificate Official Exam Guide",
                            "publisher": "Google",
                            "url": "https://grow.google/certificates/data-analytics/",
                            "publisher_url": "https://grow.google/",
                            "kind": "exam_guide",
                            "why": "Official certificate curriculum and syllabus.",
                            "is_official": True,
                        }
                    ]
                }
            return {"candidates": []}

        if task == "outline_hours":
            return {"estimates": [{"module_id": "mod-res-guided-power-bi-tableau", "hours": 3.0}]}

        if task == "outline_depends":
            return {"dependencies": []}

        if task == "blocks_generate":
            # Count how many sections were passed
            import re

            seqs = [int(m) for m in re.findall(r"Section (\d+):", prompt)]
            return {
                "blocks": [
                    {
                        "seq": seq,
                        "concepts": ["concept-a", "concept-b", "concept-c"],
                        "prompt": f"You are analyzing a customer dataset in scenario {seq}. Which step do you take next and why?",
                        "criteria": [
                            "Explains the exact method chosen for the dataset",
                            "Identifies one concrete pitfall or trade-off",
                        ],
                        "worked_example": f"Worked example for scenario {seq}.",
                        "drill_prompt": f"Quick drill for scenario {seq}.",
                    }
                    for seq in (seqs or [1])
                ]
            }

        raise AssertionError(f"Unexpected task={task}")

    llm = FakeLocalLLM(llm_handler)
    summary = service.build_plan(store, llm)

    # 1. All 5 gaps got modules (none silently dropped)
    modules = store.all("module", Module)
    assert summary["modules"] == 5
    assert len(modules) == 5
    mod_by_skill = {sid: m for m in modules for sid in m.skills}
    assert set(mod_by_skill.keys()) == {
        "sql",
        "power-bi-tableau",
        "python",
        "statistics",
        "google-data-analytics-certificate",
    }

    # 2. SQLBolt landing page (519 words) expanded via read_course into 10-lesson Resource & 20-45 min blocks
    sql_mod = mod_by_skill["sql"]
    sql_res = store.get("resource", sql_mod.resource_id, Resource)
    assert sql_res is not None
    assert sql_res.url == "https://sqlbolt.com/"
    assert len(sql_res.sections) == 10
    assert sql_res.words >= 6500
    assert sql_res.readable is True
    sql_chunks = chunk.split(sql_res)
    assert len(sql_chunks) >= 2
    assert all(20.0 <= s.minutes <= 45.0 for s in sql_chunks)
    assert sql_chunks[0].anchor_url == "https://sqlbolt.com/lesson/1"
    assert sql_chunks[0].title.startswith("Lesson 1-")

    # 3. Power BI/Tableau got a guided module with UI hint in Module.error and objective-based blocks
    pbi_mod = mod_by_skill["power-bi-tableau"]
    pbi_res = store.get("resource", pbi_mod.resource_id, Resource)
    assert pbi_res is not None
    assert pbi_res.kind == "user_text"
    assert pbi_res.origin == "search"
    assert pbi_res.readable is False
    assert pbi_res.title == "Guided: Power BI/Tableau"
    assert pbi_mod.title == "Guided: Power BI/Tableau"
    assert pbi_mod.error == "Add your own resource for this skill"
    assert pbi_mod.hours == pytest.approx(14.0)  # NEW -> CONFIDENT floor (must in 2/2 postings)
    assert pbi_mod.hours_measured is False

    # If Power BI/Tableau was in Sprint 1, generate_module already ran; otherwise run it now and verify error preserved & blocks ungrounded
    if pbi_mod.status != "ready":
        service.generate_module(store, llm, pbi_mod.id)
    pbi_mod_after = store.get("module", pbi_mod.id, Module)
    assert pbi_mod_after is not None
    assert pbi_mod_after.error == "Add your own resource for this skill"
    pbi_blocks = [b for b in store.all("block", Block) if b.module_id == pbi_mod.id]
    assert len(pbi_blocks) >= 1
    assert all(b.grounded is False for b in pbi_blocks)

    # 4. Google Data Analytics Certificate did NOT match Databricks; used official guide stated hours (32 h)
    cert_mod = mod_by_skill["google-data-analytics-certificate"]
    cert_res = store.get("resource", cert_mod.resource_id, Resource)
    assert cert_res is not None
    assert "databricks" not in cert_res.url.lower()
    assert cert_res.url == "https://grow.google/certificates/data-analytics/"
    assert cert_mod.hours == pytest.approx(32.0)

    # 5. Hours floors are capped by what the blocks can schedule (45 min per section, at least 1.5 h)
    py_mod = mod_by_skill["python"]  # FAMILIAR -> CONFIDENT floor 8h, but the resource has one section
    assert py_mod.hours == pytest.approx(1.5)
    assert py_mod.hours_measured is False

    stats_mod = mod_by_skill["statistics"]  # NEW -> FAMILIAR floor 6h (800 words < 6h)
    assert stats_mod.hours == pytest.approx(1.5)
    assert stats_mod.hours_measured is False

    # 6. Discovery log saved under kv 'last_discovery' with candidate trials & rejections
    last_disc = store.kv_get("last_discovery")
    assert isinstance(last_disc, list) and len(last_disc) == 5
    by_gap_log = {item["skill_id"]: item for item in last_disc}
    sql_rejected = [c for c in by_gap_log["sql"]["candidates"] if c["status"] == "rejected"]
    assert any(c["url"] == "https://sqlbolt.com/does-not-exist" and c["reason"] == "unreachable_or_not_live" for c in sql_rejected)
    assert by_gap_log["power-bi-tableau"]["selected_count"] == 0
    assert len(by_gap_log["power-bi-tableau"]["candidates"]) >= 2


def test_outline_hours_floors_and_cert_defaults(tmp_path, monkeypatch):
    monkeypatch.setenv("SIDEQUEST_HOME", str(tmp_path))
    profile = Profile(background_text="bg", clean_text="bg", role="Analyst", hours_per_week=8.0)

    gaps = [
        Gap(skill_id="s1", name="Skill 1", current=Level.NEW, target=Level.FAMILIAR, must=True, posting_count=1, total_postings=3),
        Gap(skill_id="s2", name="Skill 2", current=Level.FAMILIAR, target=Level.CONFIDENT, must=True, posting_count=2, total_postings=3),
        Gap(skill_id="s3", name="Skill 3", current=Level.NEW, target=Level.CONFIDENT, must=True, posting_count=3, total_postings=3),
        Gap(skill_id="c1", name="Cert 1", current=Level.NEW, target=Level.CONFIDENT, must=True, category="certification", posting_count=1, total_postings=3),
    ]
    # Thin resources (1 hour each) + cert without stated hours
    resources = [
        Resource(id="r1", title="R1", url="https://ex.org/1", live=True, readable=True, words=7500, duration_minutes=60.0, duration_measured=True, skills=["s1"]),
        Resource(id="r2", title="R2", url="https://ex.org/2", live=True, readable=True, words=7500, duration_minutes=60.0, duration_measured=True, skills=["s2"]),
        Resource(id="r3", title="R3", url="https://ex.org/3", live=True, readable=True, words=7500, duration_minutes=60.0, duration_measured=True, skills=["s3"]),
        Resource(id="rc", title="Cert Guide", url="https://ex.org/cert", kind="exam_guide", origin="posting_cert", live=True, readable=False, skills=["c1"]),
    ]

    llm = FakeLocalLLM(lambda s, p, schema, task: {"dependencies": []} if task == "outline_depends" else {})
    mods = outline.outline(llm, gaps, resources, profile)
    by_id = {m.skills[0]: m for m in mods}

    assert by_id["s1"].hours == pytest.approx(6.0)
    assert by_id["s1"].hours_measured is False
    assert by_id["s2"].hours == pytest.approx(8.0)
    assert by_id["s2"].hours_measured is False
    assert by_id["s3"].hours == pytest.approx(14.0)
    assert by_id["s3"].hours_measured is False
    assert by_id["c1"].hours == pytest.approx(20.0)
    assert by_id["c1"].hours_measured is False


def test_must_gap_exhausts_fallbacks_and_chunk_splits_oversized_cleanly(tmp_path, monkeypatch):
    monkeypatch.setenv("SIDEQUEST_HOME", str(tmp_path))
    store = Store(tmp_path / "retry.db")
    polite.clear_cache()
    monkeypatch.setattr(polite, "get_store", lambda: store)
    monkeypatch.setattr(socket, "getaddrinfo", _fake_getaddrinfo)
    monkeypatch.setattr(polite.time, "sleep", lambda _s: None)

    pbi_html = f"<html><body><main><h1>Power BI Modeling</h1><p>{_make_words('pbimodel', 600)}</p></main></body></html>"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        if request.url.path == "/wiki/Power_BI":
            return httpx.Response(200, text=pbi_html, headers={"content-type": "text/html"})
        return httpx.Response(404)

    monkeypatch.setattr(polite, "_transport", httpx.MockTransport(handler))
    monkeypatch.setattr(
        index,
        "lookup",
        lambda title, publisher: [SearchHit(title="Power BI", url="https://en.wikipedia.org/wiki/Power_BI")]
        if title == "Power BI"
        else [],
    )

    gap = Gap(
        skill_id="power-bi-tableau",
        name="Power BI/Tableau",
        current=Level.NEW,
        target=Level.CONFIDENT,
        must=True,
        category="tool",
        posting_count=2,
        total_postings=2,
    )
    profile = Profile(background_text="bg", clean_text="bg", role="Data Analyst", hours_per_week=8.0)

    def propose_handler(system: str, prompt: str, schema: type[BaseModel], task: str):
        return {
            "candidates": [
                {
                    "title": "Dead BI Guide",
                    "publisher": "Example",
                    "url": "https://dead.example/bi-guide",
                    "publisher_url": "https://dead.example/",
                    "kind": "docs",
                    "why": "Dead URL first pass.",
                    "is_official": False,
                }
            ]
        }

    llm = FakeLocalLLM(propose_handler)
    log: list[dict[str, Any]] = []
    results = discover.candidates(llm, gap, profile, catalog_path=tmp_path / "none.yaml", log=log)
    assert len(results) == 1
    assert results[0].url == "https://en.wikipedia.org/wiki/Power_BI"
    assert results[0].readable is True
    assert any(entry["status"] == "rejected" and entry["reason"] == "unreachable_or_not_live" for entry in log)
    assert any(entry["status"] == "selected" for entry in log)

    # Chunking a 6,000-word section (48 min > 45 min) produces two 24-min blocks, never < 20 min
    paras = [_make_words(f"p{i}", 200) for i in range(30)]
    big_res = Resource(
        id="r_big",
        title="Big Chapter",
        url="https://docs.example/big",
        kind="docs",
        live=True,
        readable=True,
        words=6000,
        duration_minutes=48.0,
        duration_measured=True,
        sections=[Section(title="Big Chapter", anchor_url="https://docs.example/big", words=6000, minutes=48.0, text="\n\n".join(paras))],
    )
    chunks = chunk.split(big_res)
    assert len(chunks) == 2
    assert all(20.0 <= c.minutes <= 45.0 for c in chunks)



def test_curated_cert_list_matches_known_certificates():
    from sidequest.models import Level
    from sidequest.tracks import discover

    def gap(name):
        return Gap(skill_id=name.lower().replace(" ", "-"), name=name, current=Level.NEW, target=Level.CONFIDENT,
                   must=True, category="certification", posting_count=2, total_postings=2)

    hits = discover._load_v1_catalog_matches(gap("CAMS certification"), discover._CURATED_CERTS)
    assert any("acams.org" in h.url for h in hits)
    hits = discover._load_v1_catalog_matches(gap("Google Data Analytics Certificate"), discover._CURATED_CERTS)
    assert hits and hits[0].url.startswith("https://www.coursera.org/professional-certificates/google-data")
    assert discover._load_v1_catalog_matches(gap("Underwater Basket Weaving Certificate"), discover._CURATED_CERTS) == []


def test_curated_cert_matches_wordier_gap_names():
    from sidequest.models import Level
    from sidequest.tracks import discover

    g = Gap(skill_id="cipd-5", name="CIPD Level 5 qualification or equivalent accredited UK HR practitioner status",
            current=Level.NEW, target=Level.CONFIDENT, must=True, category="certification", posting_count=2, total_postings=2)
    hits = discover._load_v1_catalog_matches(g, discover._CURATED_CERTS)
    assert any("cipd.org" in h.url for h in hits)
