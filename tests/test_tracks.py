"""Tests for sidequest.tracks (FakeLLM + monkeypatched fetch, zero real network or model calls)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable, TypeVar

import pytest
from pydantic import BaseModel

from sidequest.db import Store
from sidequest.fetch import chunk, extract, index
from sidequest.models import Gap, Level, Module, Profile, Resource, SearchHit, Section
from sidequest.tracks import blocks, discover, mills, outline, user_resource

T = TypeVar("T", bound=BaseModel)


class FakeLLM:
    """Deterministic test double implementing the LLM facade (`structured`, `text`, `search`)."""

    def __init__(
        self,
        *,
        structured_handler: Callable[[str, str, type[BaseModel], str], Any] | None = None,
        search_handler: Callable[[str, int], list[SearchHit]] | None = None,
    ) -> None:
        self._structured_handler = structured_handler
        self._search_handler = search_handler
        self.structured_calls: list[dict[str, Any]] = []
        self.search_calls: list[str] = []

    def structured(self, system: str, prompt: str, schema: type[T], *, task: str) -> T:
        self.structured_calls.append(
            {"system": system, "prompt": prompt, "schema": schema, "task": task}
        )
        if self._structured_handler is None:
            raise AssertionError(f"Unexpected structured() call for task={task}")
        raw = self._structured_handler(system, prompt, schema, task)
        if isinstance(raw, schema):
            return raw
        return schema.model_validate(raw)

    def text(self, system: str, prompt: str, *, task: str) -> str:
        raise AssertionError(f"Unexpected text() call for task={task}")

    def search(self, query: str, *, max_results: int = 8) -> list[SearchHit]:
        self.search_calls.append(query)
        if self._search_handler is None:
            return []
        return self._search_handler(query, max_results)


def _sample_profile(region: str = "India") -> Profile:
    return Profile(
        background_text="2 years operations analyst",
        clean_text="2 years operations analyst",
        role="Tax Compliance Analyst",
        seniority="mid",
        region=region,
        hours_per_week=6.0,
    )


def _make_resource(
    rid: str,
    url: str,
    *,
    title: str = "Resource",
    publisher: str = "",
    kind: str = "docs",
    origin: str = "search",
    live: bool = True,
    readable: bool = True,
    words: int = 2400,
    duration_minutes: float = 0.0,
    duration_measured: bool = False,
    sections: list[Section] | None = None,
    skills: list[str] | None = None,
) -> Resource:
    return Resource(
        id=rid,
        title=title,
        publisher=publisher,
        url=url,
        kind=kind,  # type: ignore[arg-type]
        origin=origin,  # type: ignore[arg-type]
        live=live,
        readable=readable,
        words=words,
        duration_minutes=duration_minutes,
        duration_measured=duration_measured,
        sections=sections or [],
        skills=skills or [],
    )


# ---------- mills.py tests ----------


def test_content_mill_detection():
    assert mills.is_content_mill("https://www.geeksforgeeks.org/sql-tutorial/") is True
    assert mills.is_content_mill("https://quora.com/What-is-GST") is True
    assert mills.is_content_mill("https://www.tutorialspoint.com/sql/index.htm") is True
    assert mills.is_content_mill("https://www.classcentral.com/course/sql-123") is True
    assert mills.is_content_mill("https://medium.com/tag/sql") is True
    assert mills.is_content_mill("https://medium.com/topic/programming") is True
    # Individual technical post on medium is not a tag aggregator page
    assert mills.is_content_mill("https://medium.com/@eng/postgres-mvcc-internals") is False
    # Authoritative sources are never mills
    assert mills.is_content_mill("https://docs.python.org/3/library/sqlite3.html") is False
    assert mills.is_content_mill("https://www.nist.gov/cyberframework") is False
    assert mills.is_content_mill("https://ocw.mit.edu/courses/18-06/") is False


# ---------- discover.py tests ----------


def test_discover_scoring_mill_downrank_and_dead_discard(tmp_path, monkeypatch):
    monkeypatch.setenv("SIDEQUEST_HOME", str(tmp_path))
    gap = Gap(
        skill_id="gst-compliance",
        name="GST Compliance",
        current=Level.NEW,
        target=Level.CONFIDENT,
        must=True,
        category="skill",
        posting_count=3,
        total_postings=3,
    )
    profile = _sample_profile(region="India")

    proposed = {
        "candidates": [
            {"title": "GST Return Filing Manual", "publisher": "GST Council", "kind": "docs", "why": "Official India manual", "is_official": True},
            {"title": "GST Quick Tutorial", "publisher": "GeeksforGeeks", "kind": "article", "why": "Quick overview", "is_official": False},
            {"title": "Indian GST Open Guide", "publisher": "ICAI", "kind": "book", "why": "Structured guide", "is_official": True},
            {"title": "Broken Old Portal", "publisher": "Legacy Tax", "kind": "docs", "why": "Old link", "is_official": False},
            {"title": "General Tax Notes", "publisher": "Neutral Blog", "kind": "article", "why": "Plain article", "is_official": False},
        ]
    }

    url_map = {
        "GST Return Filing Manual": [
            SearchHit(title="Random Blog", url="https://randomtax.example/gst"),
            SearchHit(title="GST Official Portal", url="https://www.gst.gov.in/help/returns"),
        ],
        "GST Quick Tutorial": [
            SearchHit(title="GFG GST", url="https://www.geeksforgeeks.org/gst-india/"),
        ],
        "Indian GST Open Guide": [
            SearchHit(title="ICAI GST", url="https://www.icai.org/gst-handbook"),
        ],
        "Broken Old Portal": [
            SearchHit(title="Dead Page", url="https://legacytax.example/404"),
        ],
        "General Tax Notes": [
            SearchHit(title="Neutral Blog", url="https://neutralnotes.example/tax"),
        ],
    }

    def fake_search(query: str, _max_results: int) -> list[SearchHit]:
        for key, hits in url_map.items():
            if key in query:
                return hits
        return []

    pages = {
        "https://www.gst.gov.in/help/returns": _make_resource(
            "r_gov", "https://www.gst.gov.in/help/returns", title="GST Official Portal", publisher="GST Council", live=True, readable=True, words=4000
        ),
        "https://www.geeksforgeeks.org/gst-india/": _make_resource(
            "r_mill", "https://www.geeksforgeeks.org/gst-india/", title="GFG GST", publisher="GeeksforGeeks", live=True, readable=True, words=5000
        ),
        "https://www.icai.org/gst-handbook": _make_resource(
            "r_icai", "https://www.icai.org/gst-handbook", title="ICAI GST Handbook", publisher="ICAI", live=True, readable=True, words=3500
        ),
        "https://legacytax.example/404": _make_resource(
            "r_dead", "https://legacytax.example/404", title="Dead", live=False, readable=False, words=0
        ),
        "https://neutralnotes.example/tax": _make_resource(
            "r_neutral", "https://neutralnotes.example/tax", title="Neutral Tax Notes", publisher="Neutral Blog", live=True, readable=True, words=2000
        ),
    }

    monkeypatch.setattr(index, "lookup", lambda title, publisher: [])
    monkeypatch.setattr(extract, "read", lambda url: pages[url])

    llm = FakeLLM(
        structured_handler=lambda s, p, schema, task: proposed,
        search_handler=fake_search,
    )

    # Pass a missing catalog path so test isolates search/scoring deterministically
    results = discover.candidates(llm, gap, profile, catalog_path=tmp_path / "no_catalog.yaml")

    # Verify region was included in search queries and gap context was wrapped in data_block
    assert all("India" in q for q in llm.search_calls)
    assert "<gap_context-" in llm.structured_calls[0]["prompt"]

    # Dead link discarded; top 3 kept; mill down-ranked out of top 3
    assert len(results) == 3
    urls = [r.url for r in results]
    assert "https://legacytax.example/404" not in urls
    assert "https://www.geeksforgeeks.org/gst-india/" not in urls

    # Official gov + publisher match + region match beats neutral blog; publisher-domain match picked gst.gov.in over randomtax.example
    assert urls[0] == "https://www.gst.gov.in/help/returns"
    assert urls[1] == "https://www.icai.org/gst-handbook"
    assert urls[2] == "https://neutralnotes.example/tax"
    assert all(r.skills == ["gst-compliance"] for r in results)

    # Direct score_resource verification
    assert discover.score_resource(pages["https://www.gst.gov.in/help/returns"], publisher="GST Council", region="India") == 8  # +3 +2 +2 +1
    assert discover.score_resource(pages["https://www.geeksforgeeks.org/gst-india/"], publisher="GeeksforGeeks", region="India") == 3  # +3 +2(pub) +1(india) -3(mill)
    assert discover.score_resource(pages["https://www.geeksforgeeks.org/gst-india/"], publisher="Other", region="") == 0  # +3 -3


def test_discover_cert_guide_always_included(tmp_path, monkeypatch):
    monkeypatch.setenv("SIDEQUEST_HOME", str(tmp_path))
    gap = Gap(
        skill_id="cpc-certification",
        name="CPC Medical Coding",
        current=Level.NEW,
        target=Level.CONFIDENT,
        must=True,
        category="certification",
        posting_count=4,
        total_postings=4,
    )
    profile = _sample_profile(region="US")

    # LLM deliberately omits any exam guide candidate — code must inject one
    proposed = {
        "candidates": [
            {"title": "Medical Coding Basics", "publisher": "OpenStax", "kind": "book", "why": "Good textbook", "is_official": False},
            {"title": "Coding Practice Drills", "publisher": "MIT OCW", "kind": "course", "why": "Courseware", "is_official": False},
            {"title": "Healthcare Billing Guide", "publisher": "CMS", "kind": "docs", "why": "Gov docs", "is_official": True},
        ]
    }

    def fake_search(query: str, _max_results: int) -> list[SearchHit]:
        if "Exam Guide" in query:
            return [SearchHit(title="AAPC CPC Official Exam Guide", url="https://www.aapc.com/certification/cpc/exam-guide")]
        if "OpenStax" in query:
            return [SearchHit(title="OpenStax Medical", url="https://openstax.org/books/medical-coding")]
        if "MIT OCW" in query:
            return [SearchHit(title="MIT Course", url="https://ocw.mit.edu/courses/health-coding")]
        return [SearchHit(title="CMS Docs", url="https://www.cms.gov/billing-guide")]

    pages = {
        "https://www.aapc.com/certification/cpc/exam-guide": _make_resource(
            "r_cert", "https://www.aapc.com/certification/cpc/exam-guide", title="CPC Official Exam Guide", publisher="AAPC", live=True, readable=False, words=100
        ),
        "https://openstax.org/books/medical-coding": _make_resource(
            "r_stax", "https://openstax.org/books/medical-coding", title="OpenStax Medical", publisher="OpenStax", live=True, readable=True, words=8000
        ),
        "https://ocw.mit.edu/courses/health-coding": _make_resource(
            "r_mit", "https://ocw.mit.edu/courses/health-coding", title="MIT Course", publisher="MIT OCW", live=True, readable=True, words=6000
        ),
        "https://www.cms.gov/billing-guide": _make_resource(
            "r_cms", "https://www.cms.gov/billing-guide", title="CMS Guide", publisher="CMS", live=True, readable=True, words=7000
        ),
    }

    monkeypatch.setattr(index, "lookup", lambda title, publisher: [])
    monkeypatch.setattr(extract, "read", lambda url: pages[url])

    llm = FakeLLM(
        structured_handler=lambda s, p, schema, task: proposed,
        search_handler=fake_search,
    )

    results = discover.candidates(llm, gap, profile, catalog_path=tmp_path / "missing.yaml")
    assert len(results) == 3
    cert_items = [r for r in results if r.origin == "posting_cert" and r.kind == "exam_guide"]
    assert len(cert_items) == 1
    assert cert_items[0].url == "https://www.aapc.com/certification/cpc/exam-guide"


def test_discover_uses_index_and_optional_catalog_seed(tmp_path, monkeypatch):
    monkeypatch.setenv("SIDEQUEST_HOME", str(tmp_path))
    seed_file = tmp_path / "catalog_seed.yaml"
    seed_file.write_text(
        "- key: sql-official\n"
        "  title: PostgreSQL SQL Tutorial\n"
        "  provider: PostgreSQL\n"
        "  url: https://www.postgresql.org/docs/current/tutorial.html\n"
        "  kind: docs\n"
        "  skills: {SQL: 1.0}\n",
        encoding="utf-8",
    )

    gap = Gap(
        skill_id="sql",
        name="SQL",
        current=Level.NEW,
        target=Level.FAMILIAR,
        must=True,
        category="skill",
        posting_count=2,
        total_postings=2,
    )
    profile = _sample_profile(region="remote")

    proposed = {
        "candidates": [
            {"title": "SQL Wikibook", "publisher": "Wikibooks", "kind": "book", "why": "Open reference", "is_official": False}
        ]
    }

    monkeypatch.setattr(
        index,
        "lookup",
        lambda title, publisher: [SearchHit(title="SQL Wikibook", url="https://en.wikibooks.org/wiki/SQL")],
    )
    pages = {
        "https://en.wikibooks.org/wiki/SQL": _make_resource(
            "r_wiki", "https://en.wikibooks.org/wiki/SQL", title="SQL Wikibook", publisher="Wikibooks", live=True, readable=True, words=3000
        ),
        "https://www.postgresql.org/docs/current/tutorial.html": _make_resource(
            "r_pg", "https://www.postgresql.org/docs/current/tutorial.html", title="PostgreSQL SQL Tutorial", publisher="PostgreSQL", live=True, readable=True, words=5000
        ),
    }
    monkeypatch.setattr(extract, "read", lambda url: pages[url])

    llm = FakeLLM(structured_handler=lambda s, p, schema, task: proposed, search_handler=lambda q, n: [])
    results = discover.candidates(llm, gap, profile, catalog_path=seed_file)
    assert [r.origin for r in results] == ["catalog", "index"]
    assert results[0].url == "https://www.postgresql.org/docs/current/tutorial.html"


# ---------- outline.py tests ----------


def test_outline_hours_precedence_merge_and_depends_filtering(tmp_path, monkeypatch):
    monkeypatch.setenv("SIDEQUEST_HOME", str(tmp_path))
    profile = _sample_profile()

    gaps = [
        Gap(skill_id="sql", name="SQL", current=Level.NEW, target=Level.FAMILIAR, must=True, posting_count=3, total_postings=4),
        Gap(skill_id="postgres", name="PostgreSQL", current=Level.NEW, target=Level.CONFIDENT, must=False, posting_count=2, total_postings=4),
        Gap(skill_id="python", name="Python", current=Level.NEW, target=Level.FAMILIAR, must=True, posting_count=4, total_postings=4),
        Gap(skill_id="cpa-reg", name="CPA Regulation", current=Level.NEW, target=Level.CONFIDENT, must=True, category="certification", posting_count=1, total_postings=4),
    ]

    # 1) Measured duration takes precedence over words: 180 min -> 3.0 hours (even with words=99999)
    res_measured = _make_resource(
        "r_sql_pg",
        "https://www.postgresql.org/docs/",
        title="PostgreSQL Complete Manual",
        live=True,
        readable=True,
        words=99999,
        duration_minutes=180.0,
        duration_measured=True,
        skills=["sql", "postgres"],
    )
    # 2) Readable word count when duration not measured: 15000 / 200 * 1.6 / 60 = 2.0 hours
    res_words = _make_resource(
        "r_py",
        "https://docs.python.org/3/",
        title="Python Tutorial",
        live=True,
        readable=True,
        words=15000,
        duration_minutes=0.0,
        duration_measured=False,
        skills=["python"],
    )
    # 3) Unreadable & unmeasured -> LLM estimate with hours_measured=False
    res_unreadable = _make_resource(
        "r_cpa",
        "https://www.aicpa-cima.com/cpa-exam",
        title="CPA Regulation Blueprint",
        kind="exam_guide",
        origin="posting_cert",
        live=True,
        readable=False,
        words=0,
        duration_minutes=0.0,
        duration_measured=False,
        skills=["cpa-reg"],
    )

    def handler(system: str, prompt: str, schema: type[BaseModel], task: str):
        if task == "outline_depends":
            return {
                "dependencies": [
                    {"module_id": "mod-r-sql-pg", "depends_on": ["mod-r-py", "mod-unknown-999", "mod-r-sql-pg"]},
                    {"module_id": "mod-r-cpa", "depends_on": ["mod-r-sql-pg", "nonexistent"]},
                    {"module_id": "mod-ghost", "depends_on": ["mod-r-py"]},
                ]
            }
        raise AssertionError(f"Unexpected task {task}")

    llm = FakeLLM(structured_handler=handler)
    modules = outline.outline(llm, gaps, [res_measured, res_words, res_unreadable], profile)

    # sql + postgres merged into ONE module
    assert len(modules) == 3
    by_res = {m.resource_id: m for m in modules}

    m_sql = by_res["r_sql_pg"]
    assert m_sql.skills == ["sql", "postgres"]
    assert m_sql.reaches == Level.CONFIDENT  # max(FAMILIAR, CONFIDENT)
    assert m_sql.must is True  # any(True, False)
    # 3.0 h measured < 14.0 h floor (NEW -> CONFIDENT) -> floored to 14.0 h, hours_measured=False
    assert m_sql.hours == pytest.approx(14.0)
    assert m_sql.hours_measured is False

    m_py = by_res["r_py"]
    # 2.0 h from words < 6.0 h floor (NEW -> FAMILIAR) -> floored to 6.0 h, hours_measured=False
    assert m_py.hours == pytest.approx(6.0)
    assert m_py.hours_measured is False

    m_cpa = by_res["r_cpa"]
    # Certification with no stated hours defaults to 20.0 h, hours_measured=False
    assert m_cpa.hours == pytest.approx(20.0)
    assert m_cpa.hours_measured is False

    # Unknown IDs and self-dependency dropped; valid edges preserved
    assert m_sql.depends_on == [m_py.id]
    assert m_cpa.depends_on == [m_sql.id]
    assert m_py.depends_on == []

    # Cert default 20h avoids an outline_hours call when no non-cert module is unmeasured
    tasks = [c["task"] for c in llm.structured_calls]
    assert tasks == ["resource_fit", "outline_depends"]


# ---------- blocks.py tests ----------


def test_blocks_batching_single_call_truncation_and_data_blocks(tmp_path, monkeypatch):
    monkeypatch.setenv("SIDEQUEST_HOME", str(tmp_path))
    long_text = " ".join(f"word{i}" for i in range(3200))
    sections = [
        Section(title="Indexes", anchor_url="https://docs.example.org/sql#indexes", words=3200, minutes=25.6, text=long_text),
        Section(title="Joins", anchor_url="https://docs.example.org/sql#joins", words=2000, minutes=22.0, text="Hash join and nested loop join tradeoffs."),
        Section(title="Transactions", anchor_url="https://docs.example.org/sql#tx", words=2100, minutes=24.0, text="MVCC isolation levels and deadlocks."),
    ]
    resource = _make_resource(
        "r_sql",
        "https://docs.example.org/sql",
        title="SQL Internals",
        live=True,
        readable=True,
        words=7300,
        duration_minutes=71.6,
        duration_measured=True,
        sections=sections,
        skills=["sql"],
    )
    module = Module(
        id="mod-sql",
        title="SQL Internals",
        resource_id="r_sql",
        skills=["sql"],
        reaches=Level.CONFIDENT,
        hours=1.2,
        hours_measured=True,
    )

    # Monkeypatch chunk.split to return the 3 sections directly
    monkeypatch.setattr(chunk, "split", lambda res: sections)

    def handler(system: str, prompt: str, schema: type[BaseModel], task: str):
        assert task == "blocks_generate"
        return {
            "blocks": [
                {
                    "seq": 1,
                    "concepts": ["B-tree index", "selectivity", "index-only scan"],
                    "prompt": "You see a reporting query scanning 8M rows on orders(customer_id, created_at). Which index order do you build and why?",
                    "criteria": [
                        "Chooses equality column before range column in the composite index",
                        "Explains write overhead or selectivity trade-off",
                    ],
                    "worked_example": "Create an index on (customer_id, created_at) so equality filters narrow first before the date range scan, while accepting slower inserts.",
                    "drill_prompt": "You filter by status='open' and updated_at > now() - interval '7 days'. Pick the column order.",
                },
                {
                    "seq": 2,
                    "concepts": ["hash join", "nested loop", "work_mem"],
                    "prompt": "Your nightly join between two 2M-row tables suddenly spilled to disk. How do you diagnose and pick the right join strategy?",
                    "criteria": [
                        "Checks EXPLAIN ANALYZE for external merge or hash batches",
                        "Evaluates work_mem sizing vs adding an index for nested loop",
                    ],
                    "worked_example": "Inspect EXPLAIN (ANALYZE, BUFFERS) to spot multi-batch hash spill, raise session work_mem or pre-filter the build side.",
                    "drill_prompt": "You join a 50-row lookup table to a 10M-row fact table. Which join strategy do you expect?",
                },
                {
                    "seq": 3,
                    "concepts": ["MVCC", "read committed", "repeatable read", "deadlock"],
                    "prompt": "Two concurrent billing jobs update customer balances and intermittently deadlock. How do you change the transaction logic?",
                    "criteria": [
                        "Enforces a consistent lock acquisition ordering across jobs",
                        "Handles serialization or deadlock retry cleanly",
                    ],
                    "worked_example": "Sort account IDs before SELECT ... FOR UPDATE so both jobs lock rows in the same order, and add bounded retry on 40P01.",
                    "drill_prompt": "You need a consistent point-in-time export across three tables. Which isolation level do you pick?",
                },
            ]
        }

    monkeypatch.setattr(blocks, "MIN_GROUNDING", 0.0)
    llm = FakeLLM(structured_handler=handler)
    out = blocks.generate(llm, module, resource, profile=_sample_profile())

    # Exactly ONE batched structured call per module
    assert len(llm.structured_calls) == 1
    sent_prompt = llm.structured_calls[0]["prompt"]

    # Each section wrapped in its own data_block and truncated to <= 2,500 words
    for seq in (1, 2, 3):
        m = re.search(rf"<section_{seq}-[0-9a-f]+>\n(.*?)\n</section_{seq}-[0-9a-f]+>", sent_prompt, re.DOTALL)
        assert m is not None, f"Missing data_block for section_{seq}"
        assert len(m.group(1).split()) <= 2500

    assert "word2499" in sent_prompt
    assert "word2500" not in sent_prompt

    # Block metadata matches contract
    assert [b.id for b in out] == ["mod-sql-b1", "mod-sql-b2", "mod-sql-b3"]
    assert [b.seq for b in out] == [1, 2, 3]
    assert [b.url for b in out] == [s.anchor_url for s in sections]
    assert [b.minutes for b in out] == [25.6, 22.0, 24.0]
    assert all(b.grounded is True for b in out)
    assert all(b.minutes_measured is True for b in out)
    assert all(2 <= len(b.rubric.criteria) <= 4 for b in out)
    assert all(b.worked_example and b.drill_prompt for b in out)


def test_blocks_recall_verb_repair_single_turn(tmp_path, monkeypatch):
    monkeypatch.setenv("SIDEQUEST_HOME", str(tmp_path))
    sections = [
        Section(title="Auth", anchor_url="https://docs.example.org/sec#auth", words=1800, minutes=20.0, text="OAuth2 PKCE and token expiry."),
        Section(title="TLS", anchor_url="https://docs.example.org/sec#tls", words=1900, minutes=22.0, text="TLS 1.3 handshake and certificate pinning."),
        Section(title="RBAC", anchor_url="https://docs.example.org/sec#rbac", words=1850, minutes=21.0, text="Least privilege role design."),
    ]
    resource = _make_resource(
        "r_sec",
        "https://docs.example.org/sec",
        title="Security Guide",
        live=True,
        readable=True,
        words=5550,
        sections=sections,
        skills=["security"],
    )
    module = Module(
        id="mod-sec",
        title="Security Guide",
        resource_id="r_sec",
        skills=["security"],
        reaches=Level.CONFIDENT,
        hours=1.1,
        hours_measured=True,
    )
    monkeypatch.setattr(chunk, "split", lambda res: sections)

    def handler(system: str, prompt: str, schema: type[BaseModel], task: str):
        if task == "blocks_generate":
            return {
                "blocks": [
                    {
                        "seq": 1,
                        "concepts": ["PKCE", "access token", "refresh token"],
                        "prompt": "List the three steps of an OAuth2 PKCE flow.",
                        "criteria": ["Explains code_verifier and code_challenge", "Addresses token storage risk"],
                        "worked_example": "Example 1",
                        "drill_prompt": "Drill 1",
                    },
                    {
                        "seq": 2,
                        "concepts": ["TLS 1.3", "cipher suite", "HSTS"],
                        "prompt": "You are rotating an expired TLS certificate on an API serving mobile clients. How do you roll it out without downtime?",
                        "criteria": ["Deploys overlapping validity windows", "Checks pinning or trust store impact"],
                        "worked_example": "Example 2",
                        "drill_prompt": "Drill 2",
                    },
                    {
                        "seq": 3,
                        "concepts": ["least privilege", "role separation", "audit log"],
                        "prompt": "What is role-based access control?",
                        "criteria": ["Separates read and admin permissions", "Includes audit trail"],
                        "worked_example": "Example 3",
                        "drill_prompt": "Drill 3",
                    },
                ]
            }
        if task == "blocks_repair":
            # Only failing sections 1 and 3 should appear in the repair request
            assert "Section 1" in prompt
            assert "Section 3" in prompt
            assert "Section 2" not in prompt
            return {
                "repairs": [
                    {
                        "seq": 1,
                        "prompt": "You are shipping a public single-page app without a backend secret. How do you configure OAuth2 PKCE and handle token refresh safely?",
                        "worked_example": "Use Authorization Code + PKCE with short-lived access tokens and rotating refresh tokens.",
                        "drill_prompt": "You spot a client secret committed in a mobile app bundle. What flow replaces it?",
                    },
                    {
                        "seq": 3,
                        "prompt": "Your support team currently shares a single admin login to inspect billing tickets. How do you redesign their RBAC roles?",
                        "worked_example": "Split into read-only support and gated refund approver roles with individual audit logs.",
                        "drill_prompt": "An intern needs to view production metrics without changing alerts. Scope their role.",
                    },
                ]
            }
        raise AssertionError(f"Unexpected task {task}")

    llm = FakeLLM(structured_handler=handler)
    out = blocks.generate(llm, module, resource)

    assert [c["task"] for c in llm.structured_calls] == ["blocks_generate", "blocks_repair"]
    assert all(not blocks.starts_with_recall_verb(b.prompt) for b in out)
    assert "single-page app" in out[0].prompt
    assert "rotating an expired TLS certificate" in out[1].prompt  # untouched
    assert "redesign their RBAC roles" in out[2].prompt


def test_blocks_recall_verb_caps_at_one_repair_turn(tmp_path, monkeypatch):
    monkeypatch.setenv("SIDEQUEST_HOME", str(tmp_path))
    sections = [
        Section(title="Normalization", anchor_url="https://docs.example.org/db#nf", words=1600, minutes=20.0, text="1NF, 2NF, 3NF trade-offs."),
        Section(title="Sharding", anchor_url="https://docs.example.org/db#shard", words=1600, minutes=20.0, text="Hash vs range partitioning."),
    ]
    resource = _make_resource(
        "r_db",
        "https://docs.example.org/db",
        title="DB Design",
        live=True,
        readable=True,
        words=3200,
        sections=sections,
        skills=["databases"],
    )
    module = Module(
        id="mod-db",
        title="DB Design",
        resource_id="r_db",
        skills=["databases"],
        reaches=Level.FAMILIAR,
        hours=0.7,
        hours_measured=True,
    )
    monkeypatch.setattr(chunk, "split", lambda res: sections)

    def handler(system: str, prompt: str, schema: type[BaseModel], task: str):
        if task == "blocks_generate":
            return {
                "blocks": [
                    {
                        "seq": 1,
                        "concepts": ["3NF", "denormalization", "write amplification"],
                        "prompt": "Define third normal form.",
                        "criteria": ["Identifies transitive dependency", "Weighs read vs write trade-off"],
                        "worked_example": "Example",
                        "drill_prompt": "Drill",
                    },
                    {
                        "seq": 2,
                        "concepts": ["hash sharding", "range sharding", "hot partition"],
                        "prompt": "Name two sharding strategies.",
                        "criteria": ["Compares range vs hash hotspots", "Handles cross-shard queries"],
                        "worked_example": "Example",
                        "drill_prompt": "Drill",
                    },
                ]
            }
        if task == "blocks_repair":
            return {
                "repairs": [
                    {"seq": 1, "prompt": "Define 3NF in your own words."},  # still recall verb!
                    {"seq": 2, "prompt": "You see one shard taking 80% of traffic during peak checkout. How do you change the shard key?"},
                ]
            }
        raise AssertionError(f"Unexpected task {task}")

    llm = FakeLLM(structured_handler=handler)
    out = blocks.generate(llm, module, resource)

    # Strictly at most 1 repair turn even if the model stayed stubborn on seq 1
    assert [c["task"] for c in llm.structured_calls] == ["blocks_generate", "blocks_repair"]
    assert all(not blocks.starts_with_recall_verb(b.prompt) for b in out)


def test_blocks_ungrounded_path_30_min_slices(tmp_path, monkeypatch):
    monkeypatch.setenv("SIDEQUEST_HOME", str(tmp_path))
    resource = _make_resource(
        "r_paywall",
        "https://paywalled.example.com/cfa-ethics",
        title="CFA Ethics Handbook",
        kind="book",
        live=True,
        readable=False,
        words=0,
        sections=[],
        skills=["cfa-ethics"],
    )
    module = Module(
        id="mod-cfa",
        title="CFA Ethics Handbook",
        resource_id="r_paywall",
        skills=["cfa-ethics"],
        reaches=Level.CONFIDENT,
        hours=2.0,
        hours_measured=False,
    )

    def handler(system: str, prompt: str, schema: type[BaseModel], task: str):
        assert task == "blocks_generate"
        assert "objective-based" in prompt.lower()
        return {
            "blocks": [
                {
                    "seq": i,
                    "concepts": [f"standard-{i}", "fiduciary duty", "disclosure"],
                    "prompt": f"You uncover a potential conflict of interest in case {i}. What action do you take first?",
                    "criteria": [
                        "Identifies the specific conflict under the standard",
                        "States the disclosure and escalation step you take",
                    ],
                    "worked_example": f"Model decision for case {i}.",
                    "drill_prompt": f"Short drill for case {i}.",
                }
                for i in range(1, 5)
            ]
        }

    llm = FakeLLM(structured_handler=handler)
    out = blocks.generate(llm, module, resource)

    assert len(llm.structured_calls) == 1
    assert len(out) == 4  # 2.0 hours = four 30-min slices
    assert [b.id for b in out] == ["mod-cfa-b1", "mod-cfa-b2", "mod-cfa-b3", "mod-cfa-b4"]
    assert all(b.grounded is False for b in out)
    assert all(b.minutes_measured is False for b in out)
    assert all(b.minutes == 30.0 for b in out)
    assert all(b.url == "https://paywalled.example.com/cfa-ethics" for b in out)


# ---------- user_resource.py tests ----------


def test_add_user_resource_url_and_text(tmp_path, monkeypatch):
    store = Store(tmp_path / "tracks.db")

    fake_res = _make_resource(
        "res_user123",
        "https://example.org/my-guide",
        title="Fetched Guide",
        publisher="example.org",
        origin="search",
        live=True,
        readable=True,
        words=1500,
    )
    monkeypatch.setattr(extract, "read", lambda url: fake_res)

    saved_url = user_resource.add_user_resource(store, "sql", url="https://example.org/my-guide", title="My SQL Guide")
    assert saved_url.origin == "user"
    assert saved_url.title == "My SQL Guide"
    assert "sql" in saved_url.skills
    loaded_url = store.get("resource", saved_url.id, Resource)
    assert loaded_url is not None
    assert loaded_url.origin == "user"
    assert loaded_url.url == "https://example.org/my-guide"

    saved_text = user_resource.add_user_resource(
        store,
        "gst-compliance",
        text="# GSTR-1\nOutward supply reporting rules and due dates for monthly filers.",
        title="GST Notes",
    )
    assert saved_text.origin == "user"
    assert saved_text.kind == "user_text"
    assert saved_text.readable is True
    assert "gst-compliance" in saved_text.skills
    loaded_text = store.get("resource", saved_text.id, Resource)
    assert loaded_text is not None
    assert loaded_text.title == "GST Notes"

    with pytest.raises(ValueError):
        user_resource.add_user_resource(store, "sql")
    with pytest.raises(ValueError):
        user_resource.add_user_resource(store, "", text="some text")


def test_blocks_regenerates_draft_that_ignores_the_section(monkeypatch):
    from sidequest.models import Section
    from sidequest.tracks import blocks as B

    text = ("SELECT column FROM table retrieves rows. WHERE filters rows and ORDER BY sorts the result. " * 8)
    bad = B._BlockDraft(seq=1, prompt="You create a users table with a password hash column.",
                        concepts=["sql"], criteria=["creates the users table", "adds NOT NULL constraints"])
    good = B._BlockDraft(seq=1, prompt="You must list Pune customers with SELECT and WHERE, sorted by ORDER BY.",
                         concepts=["SELECT", "WHERE", "ORDER BY"], criteria=["uses SELECT FROM", "filters with WHERE"])
    assert B.grounding_ratio(bad, text) < B.MIN_GROUNDING <= B.grounding_ratio(good, text)

    calls = []

    def handler(system, prompt, schema, task):
        calls.append(task)
        return {"blocks": [good.model_dump()]}

    llm = FakeLLM(structured_handler=handler)
    sec = Section(title="SELECT queries", anchor_url="https://x.test/a", words=len(text.split()), minutes=20, text=text)
    fixes = B._regenerate_ungrounded(llm, [(1, sec)], "Role: analyst")
    assert fixes[1].prompt.startswith("You must list")


def test_junk_sections_dropped_and_module_budget_respected():
    from sidequest.tracks import blocks as blk
    from sidequest.tracks.mills import is_content_mill

    secs = [
        Section(title="Download", anchor_url="https://x.org/download/", words=199, minutes=1, text="d"),
        Section(title="Who are the scholarship partners?", anchor_url="https://x.org/a#faq", words=90, minutes=1, text="f"),
        Section(title="Joins", anchor_url="https://x.org/docs/joins", words=900, minutes=30, text="j"),
        Section(title="Joins again", anchor_url="https://x.org/docs/joins/", words=900, minutes=30, text="j"),
        Section(title="Windows", anchor_url="https://x.org/docs/windows", words=900, minutes=30, text="w"),
        Section(title="CTEs", anchor_url="https://x.org/docs/ctes", words=900, minutes=30, text="c"),
    ]
    kept = blk._drop_junk_sections(secs)
    assert [s.title for s in kept] == ["Joins", "Windows", "CTEs"]

    mod = Module(id="m", title="SQL", resource_id="r", skills=["sql"], reaches=Level.CONFIDENT, hours=1.0)
    assert len(blk._fit_to_module(kept, mod)) == 3  # must-have: 90 min budget (1.5x)
    assert len(blk._fit_to_module(kept, mod.model_copy(update={"must": False}))) == 2  # nice-to-have: 60 min

    assert is_content_mill("https://www.nist.gov/news-events/news/2002/06/handbook")
    assert not is_content_mill("https://pandas.pydata.org/docs/user_guide/10min.html")


def test_covered_lists_skills_already_met():
    from sidequest.models import Posting, Requirement, SkillState
    from sidequest.targets.gaps import covered

    req = lambda sid, n: Requirement(skill_id=sid, name=n, kind="must", category="skill", quote="q")  # noqa: E731
    p = Posting(id="p1", title="t", text="x", requirements=[req("excel", "Excel"), req("sql", "SQL")])
    states = [
        SkillState(skill_id="excel", name="Excel", level=Level.CONFIDENT),
        SkillState(skill_id="sql", name="SQL", level=Level.NEW),
    ]
    out = covered([p], states)
    assert [c["skill_id"] for c in out] == ["excel"]


def test_cert_prefers_readable_lesson_over_exam_guide():
    from sidequest.tracks.outline import _pick_best_resource_for_gap

    gap = Gap(skill_id="cams", name="CAMS", category="certification", current=Level.NEW, target=Level.CONFIDENT, must=True, posting_count=1, total_postings=1)
    guide = Resource(id="r-guide", title="CAMS Exam Guide", url="https://a.org/g", live=True, readable=True, kind="exam_guide", origin="posting_cert", skills=["cams"])
    lesson = Resource(id="r-lesson", title="AML Basics Course", url="https://b.org/l", live=True, readable=True, kind="course", skills=["cams"])
    assert _pick_best_resource_for_gap(gap, [guide, lesson]).id == "r-lesson"
    assert _pick_best_resource_for_gap(gap, [guide]).id == "r-guide"


def test_rescue_finds_pages_for_orphaned_skill_and_filters_front_pages(monkeypatch):
    from sidequest.fetch import extract
    from sidequest.models import SearchHit
    from sidequest.tracks import rescue

    gap = Gap(skill_id="storyboarding", name="Storyboarding", current=Level.NEW, target=Level.FAMILIAR,
              must=True, category="skill", posting_count=2, total_postings=2)
    profile = Profile(background_text="t", clean_text="t", role="Instructional Designer", seniority="mid", hours_per_week=5)

    class FakeLLM:
        def search(self, query, *, max_results=8):
            assert "Storyboarding" in query
            return [
                SearchHit(title="Articulate", url="https://www.articulate.com/", snippet="storyboarding"),
                SearchHit(title="Pricing", url="https://x.com/pricing", snippet="storyboarding"),
                SearchHit(title="Storyboarding guide", url="https://learn.example.edu/storyboarding-basics", snippet=""),
            ]

    def fake_read(url, **_k):
        return Resource(id="r1", url=url, title="Storyboarding guide", publisher="example", kind="docs",
                        live=True, readable=True, words=900)

    monkeypatch.setattr(extract, "read", fake_read)
    out = rescue.rescue_batch(FakeLLM(), [gap], profile)
    assert [r.url for r in out] == ["https://learn.example.edu/storyboarding-basics"]
    assert out[0].skills == ["storyboarding"]
    assert rescue.keep_url("https://github.com/x/sql-guide", "SQL guide", "", rescue._tokens("SQL"))


def test_rescue_lets_quota_errors_through():
    from sidequest.models import SearchHit  # noqa: F401
    from sidequest.providers.base import QuotaError
    from sidequest.tracks import rescue

    gap = Gap(skill_id="x", name="Xapi", current=Level.NEW, target=Level.FAMILIAR, must=True,
              category="skill", posting_count=1, total_postings=1)
    profile = Profile(background_text="t", clean_text="t", role="r", seniority="mid", hours_per_week=5)

    class Boom:
        def search(self, query, *, max_results=8):
            raise QuotaError("limit")

    import pytest

    with pytest.raises(QuotaError):
        rescue.rescue_batch(Boom(), [gap], profile)


def test_index_pages_are_not_usable_as_lessons():
    from sidequest.models import Section
    from sidequest.tracks.outline import looks_like_index

    def res(titles):
        return Resource(id="r", url="https://x.dev/cookbook", title="Cookbook", publisher="x", kind="docs", live=True,
                        readable=True, words=900, sections=[Section(title=t, anchor_url="https://x.dev/cookbook") for t in titles])

    assert looks_like_index(res(["Voice agents Nov 3, 2026", "Evals Oct 28, 2026", "Sign in Oct 2, 2026", "RAG Sep 9, 2026"]))
    assert not looks_like_index(res(["Introduction", "Delimiters", "Temperature", "Release notes Nov 3, 2026"]))
