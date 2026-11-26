"""Explore: directions for users with no target job. Service call with a fake LLM, plus API round trip."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from sidequest import service
from sidequest.api import create_app
from sidequest.db import Store
from sidequest.models import Direction

POSTING = "Required: Python, SQL, stakeholder communication. Preferred: dbt, Airflow. " + " ".join(["word"] * 70)


def _direction(role: str, seniority: str = "mid") -> Direction:
    return Direction(
        role=role,
        seniority=seniority,  # type: ignore[arg-type]
        why_it_fits="Your operations background maps to this work.",
        day_to_day="You turn messy operational data into weekly decisions.",
        typical_skills=["SQL", "Python", "Dashboards", "Stakeholder management", "Excel"],
        sample_posting=POSTING,
    )


class FakeExploreLLM:
    """Duck-typed LLM: records calls and returns a fixed wrapper for explore_directions."""

    def __init__(self, count: int = 3) -> None:
        self.count = count
        self.calls: list[dict[str, Any]] = []

    def structured(self, system: str, prompt: str, schema: type[BaseModel], *, task: str) -> Any:
        self.calls.append({"system": system, "prompt": prompt, "task": task})
        assert task == "explore_directions"
        roles = ["Operations Analyst", "Data Analyst", "Product Ops Lead", "Solutions Consultant", "Growth Analyst"]
        dirs = [_direction(roles[i], "entry" if i == 0 else "mid") for i in range(self.count)]
        return schema.model_validate({"directions": [d.model_dump() for d in dirs]})

    def text(self, system: str, prompt: str, *, task: str) -> str:
        raise AssertionError("text() should not be called by explore")

    def search(self, query: str, *, max_results: int = 8) -> list[Any]:
        return []


def _authenticate(client: TestClient, token: str) -> None:
    resp = client.get(f"/auth?token={token}", follow_redirects=False)
    assert resp.status_code == 303


@pytest.fixture
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("SIDEQUEST_HOME", str(tmp_path))
    return tmp_path


def test_service_explore_strips_contacts_wraps_user_text_and_stores(isolated_env: Path) -> None:
    store = Store(isolated_env / "explore.db")
    llm = FakeExploreLLM(count=4)
    background = "Ana Rao\nana.rao@example.com\n+91 98765 43210\nRan warehouse operations for 6 years and built SQL reports."

    out = service.explore(
        store,
        llm,  # type: ignore[arg-type]
        {"background_text": background, "region": "Bengaluru", "interests": "data, operations"},
    )

    assert len(out["directions"]) == 4
    assert out["directions"][0]["role"] == "Operations Analyst"
    assert out["directions"][0]["seniority"] == "entry"
    assert store.kv_get("explore_directions") == out["directions"]

    prompt = llm.calls[0]["prompt"]
    assert "ana.rao@example.com" not in prompt
    assert "98765 43210" not in prompt
    assert "warehouse operations" in prompt
    assert "<background-" in prompt and "<region-" in prompt and "<interests-" in prompt


def test_service_explore_rejects_wrapper_outside_3_to_5(isolated_env: Path) -> None:
    store = Store(isolated_env / "explore_bad.db")
    with pytest.raises(Exception):
        service.explore(store, FakeExploreLLM(count=2), {"background_text": "SQL analyst"})  # type: ignore[arg-type]
    assert store.kv_get("explore_directions") is None


def test_explore_api_round_trip_runs_inline(isolated_env: Path) -> None:
    store = Store(isolated_env / "explore_api.db")
    app = create_app(store=store, llm_factory=lambda s: FakeExploreLLM(count=3), run_inline=True)
    client = TestClient(app, base_url="http://127.0.0.1:4321")
    _authenticate(client, app.state.auth_token)

    assert client.get("/api/explore").json() == {"directions": []}

    resp = client.post("/api/explore", json={"background_text": "Nurse, 5 years in ICU", "region": "Pune"})
    assert resp.status_code == 200
    job = resp.json()
    assert job["kind"] == "explore"
    assert job["status"] == "done"
    assert len(job["result"]["directions"]) == 3

    body = client.get("/api/explore").json()
    assert [d["role"] for d in body["directions"]] == ["Operations Analyst", "Data Analyst", "Product Ops Lead"]
    assert all(d["sample_posting"] == POSTING for d in body["directions"])


def test_explore_api_rejects_empty_background(isolated_env: Path) -> None:
    store = Store(isolated_env / "explore_empty.db")
    app = create_app(store=store, llm_factory=lambda s: FakeExploreLLM(), run_inline=True)
    client = TestClient(app, base_url="http://127.0.0.1:4321")
    _authenticate(client, app.state.auth_token)
    assert client.post("/api/explore", json={"background_text": "   "}).status_code == 400
