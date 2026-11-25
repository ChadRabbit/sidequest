"""Tests for UX v3 setup, provider probing, keys, watch guards, planner, requirements, and outline."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
import json
import os
from pathlib import Path
import stat
from typing import Any, TypeVar

from fastapi.testclient import TestClient
import httpx
from pydantic import BaseModel
import pytest

from sidequest.api import create_app
from sidequest.db import Store, now
from sidequest.models import (
    Feasibility,
    Gap,
    Level,
    Module,
    Plan,
    Posting,
    ProbeResult,
    Profile,
    Resource,
    SearchHit,
    Sprint,
    WatchSource,
)
from sidequest.planner.order import order_modules
from sidequest.planner.plan import feasibility
from sidequest.providers.anthropic_api import AnthropicAPIProvider
from sidequest.providers.base import LLM
from sidequest.providers.openai_compat import OpenAICompatProvider
from sidequest.providers.registry import enrich_probe, probe_all, scrub_home_paths
from sidequest.routes import setup as setup_routes
from sidequest.targets.requirements import (
    _ExtractedRequirement,
    _ExtractedRequirementsResponse,
    extract,
    extract_with_meta,
)
from sidequest.tracks import outline
import sidequest.watch.collect as watch_collect
from sidequest.watch.run import run_watch

T = TypeVar("T", bound=BaseModel)


class _StubLLM(LLM):
    """Minimal offline LLM double."""

    def __init__(self, handler) -> None:
        self._handler = handler
        self.calls: list[dict[str, Any]] = []

    def structured(self, system: str, prompt: str, schema: type[T], *, task: str) -> T:
        self.calls.append({"system": system, "prompt": prompt, "schema": schema, "task": task})
        raw = self._handler(system, prompt, schema, task)
        if isinstance(raw, schema):
            return raw
        return schema.model_validate(raw)

    def text(self, system: str, prompt: str, *, task: str) -> str:
        raise AssertionError("Unexpected text() call")

    def search(self, query: str, *, max_results: int = 8) -> list[SearchHit]:
        return []


def _authed_client(tmp_path: Path) -> tuple[TestClient, Store]:
    store = Store(tmp_path / "ux_setup.db")
    app = create_app(store=store, token="ux-setup-token", port=4321, run_inline=True)
    client = TestClient(app, base_url="http://127.0.0.1:4321")
    resp = client.get("/auth?token=ux-setup-token", follow_redirects=False)
    assert resp.status_code == 303
    return client, store


# ---------- 1. Provider probe status, label, hint, and home-path scrubbing ----------


def test_probe_enrich_status_hint_and_home_path_scrubbing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_home = str(tmp_path / "home_alice")
    monkeypatch.setenv("HOME", fake_home)

    # Gemini CLI with 'Authentication cancelled' + stack trace + home directory path
    gemini_raw = ProbeResult(
        name="gemini_cli",
        installed=True,
        version="0.66.0",
        isolation_ok=False,
        detail=(
            f"smoke test failed: Authentication cancelled\n"
            f"    at login ({fake_home}/.npm-global/lib/gemini/auth.js:42:11)"
        ),
    )
    gemini = enrich_probe(gemini_raw)
    assert gemini.label == "Gemini CLI"
    assert gemini.status == "needs_setup"
    assert gemini.hint == "Not signed in. Run `gemini` once in a terminal to sign in, then press Re-check."
    assert fake_home not in gemini.detail
    assert "~/" in gemini.detail
    assert fake_home not in gemini.hint
    assert "at login" not in gemini.hint

    # Claude CLI not installed -> install command hint
    claude_missing = enrich_probe(
        ProbeResult(name="claude_cli", installed=False, isolation_ok=False, detail="claude CLI not found")
    )
    assert claude_missing.label == "Claude Code"
    assert claude_missing.status == "not_installed"
    assert "claude-code" in claude_missing.hint

    # Codex CLI blocked by isolation canary leak
    codex_blocked = enrich_probe(
        ProbeResult(
            name="codex_cli",
            installed=True,
            version="0.125.0",
            isolation_ok=False,
            detail=f"isolation canary failed: secret token from {fake_home}/tmp/canary_secret.txt leaked",
        )
    )
    assert codex_blocked.label == "Codex CLI"
    assert codex_blocked.status == "blocked"
    assert codex_blocked.hint == "Blocked: this CLI could not be run safely with tools off."
    assert fake_home not in codex_blocked.detail
    assert "~/" in codex_blocked.detail

    # Antigravity ready
    agy_ready = enrich_probe(
        ProbeResult(name="agy", installed=True, version="1.5.16", isolation_ok=True, detail="isolation canary passed")
    )
    assert agy_ready.label == "Antigravity"
    assert agy_ready.status == "ready"

    # Anthropic without key -> needs_setup (never ready even though isolation_ok=True)
    anth_no_key = enrich_probe(
        ProbeResult(name="anthropic", installed=False, version="claude-sonnet-5-5", isolation_ok=True, detail="set ANTHROPIC_API_KEY")
    )
    assert anth_no_key.label == "Anthropic API key"
    assert anth_no_key.status == "needs_setup"
    assert anth_no_key.hint == "Paste your Anthropic API key below."

    # OpenAI-compatible without model -> needs_setup (never ready even though isolation_ok=True)
    oai_no_model = enrich_probe(
        ProbeResult(name="openai_compat", installed=True, version="http", isolation_ok=True, detail="set a model")
    )
    assert oai_no_model.label == "Ollama / OpenAI-compatible"
    assert oai_no_model.status == "needs_setup"
    assert "ollama pull qwen2.5:7b" in oai_no_model.hint

    # Ollama unreachable -> needs_setup with Ollama start hint
    oai_offline = enrich_probe(
        ProbeResult(
            name="openai_compat",
            installed=False,
            version="qwen2.5:7b",
            isolation_ok=False,
            detail="probe failed: openai_compat connection failed: Connection refused",
        )
    )
    assert oai_offline.status == "needs_setup"
    assert oai_offline.hint == "Ollama is not running. Start the Ollama app, then Re-check."

    # Direct home scrub helper sanity
    assert scrub_home_paths(f"Error in {fake_home}/project/a.py") == "Error in ~/project/a.py"


def test_probe_all_preserves_order_and_http_unconfigured_not_ready(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SIDEQUEST_HOME", str(tmp_path / "sq_home"))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(
        "sidequest.providers.registry.ClaudeCLIProvider.probe",
        lambda self: ProbeResult(name="claude_cli", installed=True, version="2.1", isolation_ok=True, detail="isolation canary passed"),
    )
    monkeypatch.setattr(
        "sidequest.providers.registry.GeminiCLIProvider.probe",
        lambda self: ProbeResult(name="gemini_cli", installed=False, detail="missing"),
    )
    monkeypatch.setattr(
        "sidequest.providers.registry.CodexCLIProvider.probe",
        lambda self: ProbeResult(name="codex_cli", installed=False, detail="missing"),
    )
    monkeypatch.setattr(
        "sidequest.providers.registry.AgyProvider.probe",
        lambda self: ProbeResult(name="agy", installed=False, detail="missing"),
    )

    probes = probe_all()
    assert [p.name for p in probes] == [
        "claude_cli",
        "gemini_cli",
        "openai_compat",
        "codex_cli",
        "agy",
        "anthropic",
    ]
    by_name = {p.name: p for p in probes}
    assert by_name["claude_cli"].status == "ready"
    assert by_name["gemini_cli"].status == "not_installed"
    assert by_name["openai_compat"].status == "needs_setup"
    assert by_name["anthropic"].status == "needs_setup"


# ---------- 2. Keys (.env fallback + POST /api/providers/key) & Ollama loopback ----------


def test_provider_key_endpoint_0600_atomic_preserves_lines_and_dotenv_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sq_home = tmp_path / "sq_home"
    sq_home.mkdir()
    monkeypatch.setenv("SIDEQUEST_HOME", str(sq_home))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    env_path = sq_home / ".env"
    env_path.write_text("# user config\nOTHER_VAR=keep_me\n", encoding="utf-8")

    client, _ = _authed_client(tmp_path)

    # Rejects empty, spaces, newlines, and > 300 chars
    for bad_key in ("", "   ", "sk-bad\nINJECTED=1", "sk-bad\r\nfoo", "sk-has space", "x" * 301):
        bad = client.post("/api/providers/key", json={"provider": "anthropic", "key": bad_key})
        assert bad.status_code == 400
        if bad_key.strip():
            assert bad_key not in bad.text

    secret_anth = "sk-ant-secret-999"
    res = client.post("/api/providers/key", json={"provider": "anthropic", "key": secret_anth})
    assert res.status_code == 200
    assert res.json() == {"ok": True, "env_name": "ANTHROPIC_API_KEY"}
    assert secret_anth not in res.text
    assert os.environ.get("ANTHROPIC_API_KEY") == secret_anth

    # Check 0600 permissions and preserved lines
    mode = stat.S_IMODE(env_path.stat().st_mode)
    assert mode == 0o600
    lines = env_path.read_text(encoding="utf-8").splitlines()
    assert "# user config" in lines
    assert "OTHER_VAR=keep_me" in lines
    assert f"ANTHROPIC_API_KEY={secret_anth}" in lines

    # Update existing key in-place (no duplicate entries)
    secret_anth_2 = "sk-ant-updated-777"
    res2 = client.post("/api/providers/key", json={"provider": "anthropic", "key": secret_anth_2})
    assert res2.status_code == 200
    lines2 = env_path.read_text(encoding="utf-8").splitlines()
    assert sum(1 for ln in lines2 if ln.startswith("ANTHROPIC_API_KEY=")) == 1
    assert f"ANTHROPIC_API_KEY={secret_anth_2}" in lines2

    # Save OpenAI key too
    secret_oai = "sk-oai-secret-456"
    res_oai = client.post("/api/providers/key", json={"provider": "openai_compat", "key": secret_oai})
    assert res_oai.status_code == 200
    assert res_oai.json() == {"ok": True, "env_name": "OPENAI_API_KEY"}
    assert secret_oai not in res_oai.text

    # Verify both providers fall back to SIDEQUEST_HOME/.env when os.environ is unset
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    seen_headers: list[dict[str, str]] = []

    def anth_handler(request: httpx.Request) -> httpx.Response:
        seen_headers.append(dict(request.headers))
        return httpx.Response(200, json={"content": [{"type": "text", "text": "ok"}]})

    anth = AnthropicAPIProvider(transport=httpx.MockTransport(anth_handler))
    assert anth.complete("sys", "hi") == "ok"
    assert seen_headers[-1]["x-api-key"] == secret_anth_2

    def oai_handler(request: httpx.Request) -> httpx.Response:
        seen_headers.append(dict(request.headers))
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    oai = OpenAICompatProvider(
        model="gpt-4o-mini",
        base_url="https://api.example.test/v1",
        api_key_env="OPENAI_API_KEY",
        transport=httpx.MockTransport(oai_handler),
    )
    assert oai.complete("sys", "hi") == "ok"
    assert seen_headers[-1]["authorization"] == f"Bearer {secret_oai}"


def test_ollama_models_loopback_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SIDEQUEST_HOME", str(tmp_path))
    client, _ = _authed_client(tmp_path)

    seen_urls: list[str] = []

    def ok_handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        return httpx.Response(
            200,
            json={"models": [{"name": "qwen2.5:7b"}, {"name": "llama3.2:latest"}]},
        )

    monkeypatch.setattr(setup_routes, "_ollama_transport", httpx.MockTransport(ok_handler))

    # Loopback hosts succeed and query /api/tags
    for base, expected_tags in (
        ("http://127.0.0.1:11434/v1", "http://127.0.0.1:11434/api/tags"),
        ("http://localhost:11434/v1", "http://localhost:11434/api/tags"),
        ("http://[::1]:11434/v1", "http://[::1]:11434/api/tags"),
    ):
        resp = client.get("/api/providers/ollama-models", params={"base_url": base})
        assert resp.status_code == 200
        assert resp.json() == {"models": ["qwen2.5:7b", "llama3.2:latest"], "reachable": True}
        assert seen_urls[-1] == expected_tags

    # Non-loopback hosts and bad schemes return 400
    for forbidden in (
        "http://example.com:11434/v1",
        "http://192.168.1.50:11434/v1",
        "http://169.254.169.254/latest",
        "http://10.0.0.1:11434",
        "ftp://127.0.0.1:11434",
        "http://user:pass@127.0.0.1:11434",
    ):
        resp = client.get("/api/providers/ollama-models", params={"base_url": forbidden})
        assert resp.status_code == 400, f"expected 400 for {forbidden}"

    # Unreachable loopback returns reachable=False cleanly
    def fail_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    monkeypatch.setattr(setup_routes, "_ollama_transport", httpx.MockTransport(fail_handler))
    offline = client.get("/api/providers/ollama-models", params={"base_url": "http://127.0.0.1:11434/v1"})
    assert offline.status_code == 200
    assert offline.json() == {"models": [], "reachable": False}


# ---------- 3. DELETE /api/watch/sources/{id} & watch auto-run 6-day age gate ----------


def test_delete_watch_source_rules(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SIDEQUEST_HOME", str(tmp_path))
    client, store = _authed_client(tmp_path)

    sys_src = WatchSource(
        id="wsrc_sys_1",
        kind="github_releases",
        tier="official",
        target="dbt-labs/dbt-core",
        proposed_by="system",
    )
    user_src = WatchSource(
        id="wsrc_user_1",
        kind="rss",
        tier="community",
        target="https://example.org/feed.xml",
        proposed_by="user",
    )
    store.put("watch_source", sys_src.id, sys_src)
    store.put("watch_source", user_src.id, user_src)

    # 404 unknown
    assert client.delete("/api/watch/sources/wsrc_unknown").status_code == 404

    # 400 for system source (kept in store)
    res_sys = client.delete(f"/api/watch/sources/{sys_src.id}")
    assert res_sys.status_code == 400
    assert store.get("watch_source", sys_src.id, WatchSource) is not None

    # 200 for user source (deleted from store)
    res_user = client.delete(f"/api/watch/sources/{user_src.id}")
    assert res_user.status_code == 200
    assert store.get("watch_source", user_src.id, WatchSource) is None


def test_watch_auto_run_age_gate_and_force_bypass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SIDEQUEST_HOME", str(tmp_path))
    store = Store(tmp_path / "watch_age.db")

    collect_calls = 0

    def fake_collect(s: Store, sources: list[WatchSource], *, limit_per_source: int = 20):
        nonlocal collect_calls
        collect_calls += 1
        return []

    monkeypatch.setattr(watch_collect, "collect", fake_collect)

    # Plan v1 created 2 days ago -> automatic run skipped, forced run proceeds
    recent = now() - timedelta(days=2)
    store.put(
        "plan",
        "1",
        Plan(
            version=1,
            created_at=recent,
            reason="initial",
            module_order=[],
            sprints=[],
            feasibility=Feasibility(needed_hours=0.0, available_hours=40.0, fits=True),
        ),
    )

    auto_res = run_watch(store, None)
    assert auto_res["skipped"] is True
    assert auto_res["reason"] == "plan_too_new"
    assert collect_calls == 0

    forced_res = run_watch(store, None, force=True)
    assert forced_res["skipped"] is False
    assert collect_calls == 1

    # Reset last run and age plan v1 to 6+ days -> automatic run proceeds
    store.delete("kv", "watch_last_run")
    old_plan = Plan(
        version=1,
        created_at=now() - timedelta(days=6, hours=1),
        reason="initial",
        module_order=[],
        sprints=[],
        feasibility=Feasibility(needed_hours=0.0, available_hours=40.0, fits=True),
    )
    store.put("plan", "1", old_plan)
    aged_res = run_watch(store, None)
    assert aged_res["skipped"] is False
    assert collect_calls == 2

    # Fallback to Profile.created_at when no Plan exists yet
    store2 = Store(tmp_path / "watch_age_profile.db")
    store2.put(
        "profile",
        "me",
        Profile(
            background_text="bg",
            role="Engineer",
            created_at=now() - timedelta(days=3),
        ),
    )
    prof_res = run_watch(store2, None)
    assert prof_res["skipped"] is True
    assert prof_res["reason"] == "plan_too_new"


# ---------- 4. Planner ordering and feasibility actions ----------


def test_order_modules_must_skill_before_nice_cert_and_cert_after_shared_skill() -> None:
    m_nice_cert = Module(
        id="mod-a-nice-cert",
        title="Nice Cert",
        resource_id="r1",
        skills=["cert-nice"],
        hours=10.0,
        must=False,
        category="certification",
        posting_count=5,
    )
    m_must_cert = Module(
        id="mod-b-must-cert",
        title="AWS Cert",
        resource_id="r2",
        skills=["aws"],
        hours=20.0,
        must=True,
        category="certification",
        posting_count=4,
    )
    m_must_skill_hi = Module(
        id="mod-z-sql",
        title="SQL",
        resource_id="r3",
        skills=["sql"],
        hours=6.0,
        must=True,
        category="skill",
        posting_count=3,
    )
    m_must_skill_aws = Module(
        id="mod-y-aws-skill",
        title="AWS Core",
        resource_id="r4",
        skills=["aws"],
        hours=6.0,
        must=True,
        category="skill",
        posting_count=1,
    )
    # Even a nice-to-have skill shared with a must cert gets placed before the cert via soft rule
    m_cert_shared_nice = Module(
        id="mod-c-shared-cert",
        title="Shared Cert",
        resource_id="r5",
        skills=["dbt"],
        hours=15.0,
        must=True,
        category="certification",
        posting_count=5,
    )
    m_nice_dbt = Module(
        id="mod-d-dbt-skill",
        title="dbt Skill",
        resource_id="r6",
        skills=["dbt"],
        hours=6.0,
        must=False,
        category="skill",
        posting_count=1,
    )

    ordered = order_modules([
        m_nice_cert,
        m_must_cert,
        m_must_skill_hi,
        m_must_skill_aws,
        m_cert_shared_nice,
        m_nice_dbt,
    ])
    # Must skills come before certs, higher posting_count first (SQL:3 before AWS Core:1)
    assert ordered.index("mod-z-sql") < ordered.index("mod-y-aws-skill")
    assert ordered.index("mod-y-aws-skill") < ordered.index("mod-b-must-cert")
    # Must skill before nice cert
    assert ordered.index("mod-z-sql") < ordered.index("mod-a-nice-cert")
    # Soft rule: cert sharing skill 'dbt' comes after dbt skill module even without explicit depends_on
    assert ordered.index("mod-d-dbt-skill") < ordered.index("mod-c-shared-cert")


def test_feasibility_populates_structured_actions() -> None:
    today_d = date(2026, 11, 25)
    profile = Profile(
        background_text="bg",
        role="Engineer",
        hours_per_week=5.0,
        deadline=today_d + timedelta(days=28),  # 4 weeks -> 5*4*0.85 = 17.0 h
    )
    mods = [
        Module(id="m1", title="M1", resource_id="r1", skills=["s1"], hours=10.0, must=True),
        Module(id="m2", title="M2", resource_id="r2", skills=["s2"], hours=18.0, must=True),
        Module(id="m3", title="M3", resource_id="r3", skills=["s3"], hours=4.0, must=False),
    ]
    f = feasibility(mods, profile, today_d)
    assert f.fits is False
    # Needed = 28h; needed_weeks = ceil(28 / (5*0.85)) = 7 -> 2026-11-25 + 49 days = 2027-01-13
    expected_date = date(2027, 1, 13)
    assert f"extend deadline to {expected_date.isoformat()}" in f.options
    assert "add 3.5 h/week" in f.options

    by_choice = {a.choice: a for a in f.actions}
    assert set(by_choice.keys()) == {"extend", "add_hours", "narrow"}
    assert by_choice["extend"].value == "2027-01-13"
    assert by_choice["extend"].label == "Move deadline to 13 Jan 2027"
    assert by_choice["add_hours"].value == "8.5"
    assert by_choice["add_hours"].label == "Study 8.5 h/week instead of 5"
    assert by_choice["narrow"].value == ""
    assert by_choice["narrow"].label == "Drop nice-to-have skills"

    # When everything fits (including nice-to-haves), actions is empty
    profile_plenty = Profile(background_text="bg", role="Engineer", hours_per_week=10.0)
    f_ok = feasibility(mods, profile_plenty, today_d)
    assert f_ok.fits is True
    assert f_ok.actions == []


# ---------- 5. targets/requirements.py extract_with_meta + cert naming ----------


def test_extract_with_meta_title_company_and_cert_naming(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SIDEQUEST_HOME", str(tmp_path))

    # Case 1: First-line 'Title - City' + 'About <Company>' + bare vendor cert from LLM upgraded to full cert name
    posting1 = Posting(
        id="p1",
        text=(
            "Senior Cloud Engineer - Bengaluru\n"
            "About Razorpay\n"
            "We build payment infrastructure at scale.\n"
            "Requirements: strong AWS experience and AWS Certified Solutions Architect - Associate."
        ),
    )
    llm1 = _StubLLM(
        lambda s, p, schema, task: _ExtractedRequirementsResponse(
            title="",
            company="",
            requirements=[
                _ExtractedRequirement(name="AWS", kind="must", category="tool", quote="strong AWS experience"),
                _ExtractedRequirement(
                    name="AWS",
                    kind="must",
                    category="certification",
                    quote="AWS Certified Solutions Architect - Associate",
                ),
            ],
        )
    )
    reqs1, title1, company1 = extract_with_meta(llm1, posting1)
    assert len(llm1.calls) == 1  # single LLM call!
    assert title1 == "Senior Cloud Engineer"
    assert company1 == "Razorpay"

    # Vendor skill and certification have distinct names & non-colliding skill_ids
    cert_reqs = [r for r in reqs1 if r.category == "certification"]
    tool_reqs = [r for r in reqs1 if r.category == "tool"]
    assert len(tool_reqs) == 1 and tool_reqs[0].skill_id == "aws"
    assert len(cert_reqs) == 1
    assert cert_reqs[0].name == "AWS Certified Solutions Architect - Associate"
    assert cert_reqs[0].skill_id == "aws-certified-solutions-architect-associate"
    assert cert_reqs[0].skill_id != tool_reqs[0].skill_id

    # Case 2: 'Company is hiring' pattern + unverified LLM hallucination overridden by verified posting text
    posting2 = Posting(
        id="p2",
        text="Stripe is hiring a Staff Data Analyst in Dublin.\nRequires SQL.",
    )
    llm2 = _StubLLM(
        lambda s, p, schema, task: _ExtractedRequirementsResponse(
            title="Invented VP Title",
            company="Hallucinated Corp",
            requirements=[_ExtractedRequirement(name="SQL", kind="must", category="skill", quote="Requires SQL")],
        )
    )
    reqs2, title2, company2 = extract_with_meta(llm2, posting2)
    assert title2 == "Staff Data Analyst"
    assert company2 == "Stripe"
    assert [r.skill_id for r in reqs2] == ["sql"]

    # Case 3: extract() wrapper returns only requirements
    llm3 = _StubLLM(
        lambda s, p, schema, task: _ExtractedRequirementsResponse(
            title="Staff Data Analyst",
            company="Stripe",
            requirements=[_ExtractedRequirement(name="SQL", kind="must", category="skill", quote="Requires SQL")],
        )
    )
    only_reqs = extract(llm3, posting2)
    assert isinstance(only_reqs, list)
    assert len(only_reqs) == 1 and only_reqs[0].skill_id == "sql"


# ---------- 6. tracks/outline.py category, posting_count, human titles ----------


def test_outline_sets_category_posting_count_and_cleans_module_titles(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SIDEQUEST_HOME", str(tmp_path))
    profile = Profile(background_text="bg", clean_text="bg", role="Data Engineer", hours_per_week=8.0)

    gaps = [
        Gap(skill_id="sql", name="SQL", current=Level.NEW, target=Level.CONFIDENT, must=True, category="skill", posting_count=4, total_postings=5),
        Gap(skill_id="aws-saa", name="AWS Solutions Architect", current=Level.NEW, target=Level.CONFIDENT, must=True, category="certification", posting_count=2, total_postings=5),
        Gap(skill_id="data-modeling", name="data-modeling", current=Level.NEW, target=Level.FAMILIAR, must=False, category="skill", posting_count=1, total_postings=5),
        Gap(skill_id="dbt", name="dbt", current=Level.NEW, target=Level.FAMILIAR, must=True, category="tool", posting_count=3, total_postings=5),
        Gap(skill_id="docker", name="Docker", current=Level.NEW, target=Level.FAMILIAR, must=False, category="tool", posting_count=1, total_postings=5),
    ]
    resources = [
        Resource(
            id="r_sql",
            title="PostgreSQL Tutorial | Feedback",
            url="https://www.postgresql.org/docs/",
            live=True,
            readable=True,
            words=20000,
            skills=["sql"],
        ),
        Resource(
            id="r_cert",
            title="Did you find what you were looking for today?",
            publisher="AWS Training",
            url="https://aws.amazon.com/certification/",
            kind="exam_guide",
            origin="posting_cert",
            live=True,
            readable=False,
            skills=["aws-saa"],
        ),
        Resource(
            id="r_dm",
            title="star-schema-basics",
            url="https://example.org/dm",
            live=True,
            readable=True,
            words=10000,
            skills=["data-modeling"],
        ),
        Resource(
            id="r_dbt",
            title="Was this page helpful?",
            publisher="",
            url="https://docs.getdbt.com/",
            live=True,
            readable=True,
            words=12000,
            skills=["dbt"],
        ),
        Resource(
            id="r_docker",
            title="What's new | Cookie Settings | Sign in",
            publisher="",
            url="https://docs.docker.com/",
            live=True,
            readable=True,
            words=12000,
            skills=["docker"],
        ),
    ]

    llm = _StubLLM(lambda s, p, schema, task: {"dependencies": []} if task == "outline_depends" else {})
    mods = outline.outline(llm, gaps, resources, profile)
    by_skill = {m.skills[0]: m for m in mods}

    assert by_skill["sql"].category == "skill"
    assert by_skill["sql"].posting_count == 4
    assert by_skill["sql"].title == "SQL: PostgreSQL Tutorial"

    assert by_skill["aws-saa"].category == "certification"
    assert by_skill["aws-saa"].posting_count == 2
    assert "Did you find" not in by_skill["aws-saa"].title
    assert by_skill["aws-saa"].title == "AWS Solutions Architect: AWS Training"

    # Raw slug skill + raw slug resource title both humanized (no raw slugs)
    assert by_skill["data-modeling"].category == "skill"
    assert by_skill["data-modeling"].posting_count == 1
    assert by_skill["data-modeling"].title == "Data Modeling: Star Schema Basics"

    # Boilerplate-only titles stripped cleanly
    assert by_skill["dbt"].category == "tool"
    assert by_skill["dbt"].posting_count == 3
    assert by_skill["dbt"].title == "dbt"
    assert "helpful" not in by_skill["dbt"].title.lower()

    assert by_skill["docker"].title == "Docker"
    assert "cookie" not in by_skill["docker"].title.lower()
    assert "sign in" not in by_skill["docker"].title.lower()
