"""Per-role provider routing: task mapping, fallback, get_llm wiring, and GET/PUT /api/providers/roles."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from sidequest.api import create_app
from sidequest.db import Store
from sidequest.models import ProbeResult, ProviderConfig, SearchHit
from sidequest.providers import registry
from sidequest.providers.base import LLM
from sidequest.providers.llm import CachedLLM
from sidequest.providers.routing import ROLE_TASKS, RoutedLLM, role_for_task

RESEARCH_TASKS = sorted(ROLE_TASKS["research"])
ASSESS_TASKS = sorted(ROLE_TASKS["assess"])


class FakeProvider:
    def __init__(self, name: str, model: str = "") -> None:
        self.name = name
        self.model = model
        self.prompts: list[str] = []

    def probe(self) -> ProbeResult:
        return ProbeResult(name="claude_cli", installed=True, isolation_ok=True, status="ready")

    def complete(self, system: str, prompt: str, *, timeout_s: int = 300) -> str:
        self.prompts.append(prompt)
        return f'<<<JSON {{"who": "{self.name}"}} JSON>>>'

    def search(self, query: str, *, max_results: int = 8) -> list[SearchHit]:
        return []


class Who(BaseModel):
    who: str


class RecordingLLM(LLM):
    """Records which role LLM handled each call, without touching the cache."""

    def __init__(self, label: str, store: Store) -> None:
        super().__init__(FakeProvider(label), store)
        self.label = label
        self.calls: list[tuple[str, str]] = []

    def structured(self, system, prompt, schema, *, task):
        self.calls.append(("structured", task))
        return schema(who=self.label)

    def text(self, system, prompt, *, task):
        self.calls.append(("text", task))
        return self.label

    def search(self, query, *, max_results=8):
        self.calls.append(("search", query))
        return []


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "routing.db")


def test_role_for_task_maps_every_listed_task_and_defaults_others():
    for task in RESEARCH_TASKS:
        assert role_for_task(task) == "research"
    for task in ASSESS_TASKS:
        assert role_for_task(task) == "assess"
    assert role_for_task("something_else") is None


def test_routed_llm_sends_each_task_to_its_role(store: Store):
    main = RecordingLLM("main", store)
    research = RecordingLLM("research", store)
    assess = RecordingLLM("assess", store)
    routed = RoutedLLM(main, {"research": research, "assess": assess})

    for task in RESEARCH_TASKS:
        assert routed.structured("s", "p", Who, task=task).who == "research"
    for task in ASSESS_TASKS:
        assert routed.text("s", "p", task=task) == "assess"
    assert routed.structured("s", "p", Who, task="unlisted").who == "main"
    assert routed.text("s", "p", task="unlisted") == "main"
    assert main.calls == [("structured", "unlisted"), ("text", "unlisted")]


def test_null_role_falls_back_to_main(store: Store):
    main = RecordingLLM("main", store)
    assess = RecordingLLM("assess", store)
    routed = RoutedLLM(main, {"assess": assess})

    assert routed.structured("s", "p", Who, task="discover_propose").who == "main"
    assert routed.text("s", "p", task="grade") == "assess"
    assert main.calls == [("structured", "discover_propose")]


def test_search_uses_research_role_else_main(store: Store):
    main = RecordingLLM("main", store)
    assert RoutedLLM(main, {"assess": RecordingLLM("assess", store)}).search("q") == []
    assert main.calls == [("search", "q")]

    research = RecordingLLM("research", store)
    RoutedLLM(main, {"research": research}).search("q")
    assert research.calls == [("search", "q")]
    assert main.calls == [("search", "q")]


def test_provider_attribute_is_the_main_provider(store: Store):
    main = RecordingLLM("main", store)
    routed = RoutedLLM(main, {"research": RecordingLLM("research", store)})
    assert routed.provider is main.provider
    assert routed.store is store


def _set_provider(store: Store, name: str = "claude_cli", model: str = "") -> None:
    store.kv_set("provider", ProviderConfig(name=name, model=model).model_dump())


def test_get_llm_returns_plain_cached_llm_without_roles(store: Store, monkeypatch: pytest.MonkeyPatch):
    _set_provider(store)
    store.kv_set("provider_roles", {"research": None, "assess": None})
    monkeypatch.setattr(registry, "build_provider", lambda cfg: FakeProvider(cfg.name))
    llm = registry.get_llm(store)
    assert type(llm) is CachedLLM


def test_get_llm_routes_by_role_with_real_cached_llms(store: Store, monkeypatch: pytest.MonkeyPatch):
    _set_provider(store, "claude_cli")
    store.kv_set("provider_roles", {"research": {"name": "anthropic", "model": "", "base_url": "", "api_key_env": ""}, "assess": None})
    monkeypatch.setattr(registry, "build_provider", lambda cfg: FakeProvider(cfg.name))

    llm = registry.get_llm(store)
    assert isinstance(llm, RoutedLLM)
    assert llm.provider.name == "claude_cli"
    # Distinct prompts per call: CachedLLM keys its cache by prompt, not by provider.
    assert llm.structured("s", "prompt-a", Who, task="discover_propose").who == "anthropic"
    assert llm.structured("s", "prompt-b", Who, task="grade").who == "claude_cli"
    assert llm.structured("s", "prompt-c", Who, task="positioning").who == "claude_cli"


def test_get_llm_canary_runs_for_role_providers(store: Store, monkeypatch: pytest.MonkeyPatch):
    _set_provider(store, "claude_cli")
    store.kv_set("provider_roles", {"research": None, "assess": {"name": "openai_compat", "model": "m", "base_url": "", "api_key_env": ""}})
    monkeypatch.setattr(registry, "build_provider", lambda cfg: FakeProvider(cfg.name))
    checked: list[str] = []

    def fake_canary(provider):
        checked.append(provider.name)
        return True, "ok"

    monkeypatch.setattr(registry, "run_canary", fake_canary)
    assert isinstance(registry.get_llm(store, verify_canary=True), RoutedLLM)
    assert checked == ["claude_cli", "openai_compat"]


# --- GET / PUT /api/providers/roles -------------------------------------------------------------------------------

READY = {"anthropic", "openai_compat"}


def _authenticate(client: TestClient, token: str) -> None:
    resp = client.get(f"/auth?token={token}", follow_redirects=False)
    assert resp.status_code == 303


@pytest.fixture
def roles_client(store: Store, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    def fake_probe_all(saved=None):
        name = saved.name if saved is not None else "claude_cli"
        if name in READY:
            return [ProbeResult(name=name, installed=True, isolation_ok=True, status="ready", hint="Ready to use.")]
        return [ProbeResult(name=name, installed=True, status="needs_setup", hint="Not signed in.")]

    monkeypatch.setattr(registry, "probe_all", fake_probe_all)
    monkeypatch.setattr(registry, "_PROBE_CACHE", {})
    app = create_app(store=store, llm_factory=lambda s: RecordingLLM("main", s), port=4321, run_inline=True)
    client = TestClient(app, base_url="http://127.0.0.1:4321")
    _authenticate(client, app.state.auth_token)
    return client


def test_roles_get_defaults_to_nulls(roles_client: TestClient):
    assert roles_client.get("/api/providers/roles").json() == {"research": None, "assess": None}


def test_roles_put_then_get_round_trip(roles_client: TestClient):
    body = {
        "research": {"name": "anthropic", "model": "claude-haiku-5-5", "base_url": "", "api_key_env": "ANTHROPIC_API_KEY"},
        "assess": None,
    }
    resp = roles_client.put("/api/providers/roles", json=body)
    assert resp.status_code == 200
    assert resp.json() == body
    assert roles_client.get("/api/providers/roles").json() == body


def test_roles_put_rejects_unready_provider_and_stores_nothing(roles_client: TestClient):
    body = {
        "research": {"name": "anthropic", "model": "", "base_url": "", "api_key_env": ""},
        "assess": {"name": "claude_cli", "model": "", "base_url": "", "api_key_env": ""},
    }
    resp = roles_client.put("/api/providers/roles", json=body)
    assert resp.status_code == 400
    assert "assess" in resp.json()["detail"]
    assert roles_client.get("/api/providers/roles").json() == {"research": None, "assess": None}


def test_roles_put_rejects_invalid_provider_name(roles_client: TestClient):
    resp = roles_client.put("/api/providers/roles", json={"research": {"name": "bogus"}, "assess": None})
    assert resp.status_code == 422
