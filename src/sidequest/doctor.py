"""`sidequest doctor`: a quick, offline checklist for a fresh install.

Only checks presence. It never calls a model, and the only network call is a 1 second probe of the local Ollama port.
"""

from __future__ import annotations

import os
import shutil
import sys
from collections.abc import Callable

import httpx

OLLAMA_URL = "http://127.0.0.1:11434/api/tags"
CLI_PROVIDERS = (
    ("claude", "Claude Code: install it, then run `claude` once to sign in"),
    ("agy", "Antigravity: install it, then run `agy` once to sign in"),
    ("codex", "Codex CLI: install it, then run `codex` once to sign in"),
    ("gemini", "Gemini CLI: install it, then run `gemini` once to sign in"),
)
API_KEYS = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY")


def _ollama_running() -> bool:
    try:
        return httpx.get(OLLAMA_URL, timeout=1.0).status_code == 200
    except httpx.HTTPError:
        return False


def _chrome_present() -> bool:
    from .fetch.reach import chrome_path

    return chrome_path() is not None or shutil.which("google-chrome") is not None


def run_doctor(
    out: Callable[[str], None] = print,
    probe_ollama: Callable[[], bool] | None = None,
) -> int:
    """Print the checklist and return the exit code (0 when a provider is usable, else 1)."""
    if probe_ollama is None:
        probe_ollama = _ollama_running
    lines: list[str] = []

    py = sys.version_info
    if py >= (3, 11):
        lines.append(f"ok - Python {py.major}.{py.minor}")
    else:
        lines.append(f"missing - Python {py.major}.{py.minor} is too old; install Python 3.11 or newer (`uv python install 3.12`)")

    providers_ok = []
    for name, hint in CLI_PROVIDERS:
        if shutil.which(name):
            providers_ok.append(f"AI CLI `{name}`")
    if probe_ollama():
        providers_ok.append("Ollama at 127.0.0.1:11434")
    for key in API_KEYS:
        if os.environ.get(key):
            providers_ok.append(key)

    if providers_ok:
        lines.append("ok - AI provider: " + ", ".join(providers_ok))
    else:
        lines.append(
            "missing - AI provider: install one of `claude`, `agy`, `codex`, `gemini`, or start Ollama "
            "(`ollama pull qwen2.5:14b`), or set ANTHROPIC_API_KEY / OPENAI_API_KEY"
        )

    optional = [
        ("agent-reach", shutil.which("agent-reach") is not None, "optional - install it to read pages our fetcher cannot (see README)"),
        ("agent-browser", shutil.which("agent-browser") is not None, "optional - install it for rendered-browser fallback (`npm i -g agent-browser`)"),
        ("Google Chrome", _chrome_present(), "optional - install Google Chrome for the rendered-browser fallback"),
    ]
    for label, present, hint in optional:
        lines.append(f"ok - {label} (optional)" if present else hint.replace("optional - ", f"optional, not found - {label}: ", 1))

    for line in lines:
        out(line)
    return 0 if providers_ok else 1
