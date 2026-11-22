"""Settings. Everything is local: data lives in ~/.sidequest unless SIDEQUEST_HOME says otherwise."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

HOME = Path(os.environ.get("SIDEQUEST_HOME", Path.home() / ".sidequest"))
CONFIG_PATH = HOME / "config.json"

DEFAULTS: dict = {
    # anthropic | ollama | claude_cli | agy
    "provider": "anthropic",
    "model": "claude-opus-5-5",
    "ollama_model": "qwen2.5:14b",
    "ollama_url": "http://127.0.0.1:11434",
    # per-agent overrides, e.g. {"market": {"provider": "ollama", "model": "qwen2.5:14b"}}
    "agents": {},
    # where the Evidence agent looks
    "repo_roots": [str(Path.home() / "workplace")],
    "session_roots": [str(Path.home() / ".claude" / "projects")],
    "evidence_days": 30,
    # which public job boards the Market agent reads: {"greenhouse": [...], "lever": [...], "ashby": [...]}
    "job_boards": {
        "greenhouse": ["anthropic", "scaleai", "databricks"],
        "lever": ["palantir"],
        "ashby": ["openai", "cohere", "sierra", "decagon"],
    },
    "max_postings": 60,
    # Saransh's own Playwright career-site scraper (read-only integration)
    "career_scraper_dir": str(Path.home() / "workplace" / "career-site-scraper"),
    "career_fetch_limit": 15,
}


@dataclass
class Settings:
    data: dict = field(default_factory=dict)

    def __getitem__(self, key: str):
        return self.data.get(key, DEFAULTS.get(key))

    def agent(self, name: str) -> dict:
        """Provider/model for one agent, falling back to the global setting."""
        override = (self["agents"] or {}).get(name, {})
        return {
            "provider": override.get("provider", self["provider"]),
            "model": override.get("model", self["model"]),
        }

    @property
    def db_path(self) -> Path:
        return HOME / "sidequest.db"


def load() -> Settings:
    HOME.mkdir(parents=True, exist_ok=True)
    data = {}
    if CONFIG_PATH.exists():
        data = json.loads(CONFIG_PATH.read_text())
    env_provider = os.environ.get("SIDEQUEST_PROVIDER")
    if env_provider:
        data["provider"] = env_provider
    return Settings({**DEFAULTS, **data})


def save(settings: Settings) -> None:
    HOME.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(settings.data, indent=2))
