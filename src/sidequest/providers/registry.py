"""Provider registry: probing installed providers and constructing `CachedLLM`."""

from __future__ import annotations

import os
from pathlib import Path
import re
from typing import Literal

from ..db import Store
from ..models import ProbeResult, ProviderConfig
from .agy import AgyProvider
from .anthropic_api import AnthropicAPIProvider
from .base import LLM, IsolationError, Provider, ProviderError
from .canary import run_canary
from .claude_cli import ClaudeCLIProvider
from .codex_cli import CodexCLIProvider
from .gemini_cli import GeminiCLIProvider
from .llm import CachedLLM
from .openai_compat import OpenAICompatProvider
from .routing import ROLES, RoutedLLM

_PROVIDER_LABELS: dict[str, str] = {
    "claude_cli": "Claude Code",
    "gemini_cli": "Gemini CLI",
    "codex_cli": "Codex CLI",
    "agy": "Antigravity",
    "anthropic": "Anthropic API key",
    "openai_compat": "Ollama / OpenAI-compatible",
}

_CLI_COMMANDS: dict[str, str] = {
    "claude_cli": "claude",
    "gemini_cli": "gemini",
    "codex_cli": "codex",
    "agy": "agy",
}

_INSTALL_HINTS: dict[str, str] = {
    "claude_cli": "Install with: npm install -g @anthropic-ai/claude-code",
    "gemini_cli": "Install with: npm install -g @google/gemini-cli",
    "codex_cli": "Install with: npm install -g @openai/codex",
    "agy": "Install Antigravity CLI from https://antigravity.google",
}

_AUTH_DETAIL_RE = re.compile(
    r"authentication|not\s+signed\s+in|not\s+logged\s+in|sign\s*in|log\s*in|login|"
    r"unauthenticated|unauthorized|oauth|credential|api[_ ]?key|401|403|consent",
    re.IGNORECASE,
)

_CANARY_BLOCK_RE = re.compile(
    r"isolation\s+canary\s+failed|secret\s+token|leaked",
    re.IGNORECASE,
)

_QUOTA_DETAIL_RE = re.compile(
    r"quota|rate\s+limit|usage\s+limit|resource_exhausted|\b429\b",
    re.IGNORECASE,
)

_UNREACHABLE_RE = re.compile(
    r"connection\s+failed|connection\s+refused|unreachable|offline|timed\s+out|connect\s+error",
    re.IGNORECASE,
)

ProbeStatus = Literal["ready", "needs_setup", "not_installed", "blocked"]


def scrub_home_paths(text: str) -> str:
    """Replace the user's home directory path in `text` with `~`."""
    if not text:
        return ""
    candidates: list[str] = []
    for raw in (str(Path.home()), os.environ.get("HOME", "")):
        cleaned = raw.rstrip("/\\")
        if cleaned and cleaned not in ("/", "\\") and cleaned not in candidates:
            candidates.append(cleaned)
    candidates.sort(key=len, reverse=True)
    out = text
    for home_str in candidates:
        out = out.replace(home_str, "~")
    return out


def enrich_probe(result: ProbeResult) -> ProbeResult:
    """Fill friendly `label`, `status`, and plain `hint`, and scrub home paths from `detail`."""
    label = _PROVIDER_LABELS.get(result.name, result.label or result.name)
    detail = scrub_home_paths(result.detail)
    detail_lower = detail.lower()

    status: ProbeStatus
    hint: str

    if result.name == "anthropic":
        missing_key = (
            not result.installed
            or "api key missing" in detail_lower
            or detail_lower.startswith("set ")
        )
        if missing_key:
            status = "needs_setup"
            hint = "Paste your Anthropic API key below."
        elif result.installed and result.isolation_ok:
            status = "ready"
            hint = "Ready to use."
        elif _UNREACHABLE_RE.search(detail):
            status = "needs_setup"
            hint = "Could not reach the Anthropic API. Check your internet connection, then press Re-check."
        elif _AUTH_DETAIL_RE.search(detail):
            status = "needs_setup"
            hint = "API key was rejected. Paste a valid Anthropic API key below, then press Re-check."
        else:
            status = "needs_setup"
            hint = "Paste your Anthropic API key below, then press Re-check."

    elif result.name == "openai_compat":
        missing_model = "set a model" in detail_lower or "no model" in detail_lower
        if missing_model:
            status = "needs_setup"
            hint = "Pick a model below (for Ollama run `ollama pull qwen2.5:7b` first)."
        elif not result.installed or _UNREACHABLE_RE.search(detail):
            status = "needs_setup"
            hint = "Ollama is not running. Start the Ollama app, then Re-check."
        elif result.installed and result.isolation_ok:
            status = "ready"
            hint = "Ready to use."
        elif _CANARY_BLOCK_RE.search(detail):
            status = "blocked"
            hint = "Blocked: this provider could not be run safely with tools off."
        elif _AUTH_DETAIL_RE.search(detail):
            status = "needs_setup"
            hint = "API key required or rejected. Paste your API key below, then press Re-check."
        else:
            status = "needs_setup"
            hint = "Pick a model below (for Ollama run `ollama pull qwen2.5:7b` first)."

    else:
        cmd = _CLI_COMMANDS.get(result.name, result.name)
        if not result.installed:
            status = "not_installed"
            hint = _INSTALL_HINTS.get(result.name, f"Install `{cmd}` and press Re-check.")
        elif result.isolation_ok:
            status = "ready"
            hint = "Ready to use."
        elif _CANARY_BLOCK_RE.search(detail):
            status = "blocked"
            hint = "Blocked: this CLI could not be run safely with tools off."
        elif _AUTH_DETAIL_RE.search(detail):
            status = "needs_setup"
            hint = f"Not signed in. Run `{cmd}` once in a terminal to sign in, then press Re-check."
        elif "canary" in detail_lower:
            status = "blocked"
            hint = "Blocked: this CLI could not be run safely with tools off."
        elif _QUOTA_DETAIL_RE.search(detail):
            status = "needs_setup"
            hint = "Usage limit reached. Wait for reset or pick another provider, then press Re-check."
        else:
            status = "needs_setup"
            hint = f"Not ready yet. Run `{cmd}` once in a terminal to sign in, then press Re-check."

    return result.model_copy(
        update={
            "label": label,
            "status": status,
            "hint": scrub_home_paths(hint),
            "detail": detail,
        }
    )


def build_provider(config: ProviderConfig) -> Provider:
    """Instantiate the provider adapter described by `config`."""
    if config.name == "claude_cli":
        return ClaudeCLIProvider(model=config.model)
    if config.name == "gemini_cli":
        return GeminiCLIProvider(model=config.model)
    if config.name == "openai_compat":
        return OpenAICompatProvider(
            model=config.model,
            base_url=config.base_url,
            api_key_env=config.api_key_env,
        )
    if config.name == "codex_cli":
        return CodexCLIProvider(model=config.model)
    if config.name == "agy":
        return AgyProvider(model=config.model)
    if config.name == "anthropic":
        return AnthropicAPIProvider(
            model=config.model,
            api_key_env=config.api_key_env,
            base_url=config.base_url,
        )
    raise ProviderError(f"Unknown provider: {config.name}")


def probe_all(saved: "ProviderConfig | None" = None) -> list[ProbeResult]:
    """Probe all supported providers without raising, keeping the canonical order.

    A saved OpenAI-compatible config (model, base URL, key env) is probed as configured, so a working
    Ollama setup shows Ready instead of asking the user to pick a model again."""
    # Gemini CLI is deprecated in favour of Antigravity (agy): its adapter stays so an old saved
    # config still runs, but it is no longer offered in setup.
    providers: list[Provider] = [
        ClaudeCLIProvider(),
        AgyProvider(),
        (
            OpenAICompatProvider(model=saved.model, base_url=saved.base_url, api_key_env=saved.api_key_env)
            if saved is not None and saved.name == "openai_compat" and saved.model.strip()
            else OpenAICompatProvider()
        ),
        CodexCLIProvider(),
        AnthropicAPIProvider(),
    ]
    from concurrent.futures import ThreadPoolExecutor

    def _one(p: Provider) -> ProbeResult:
        return enrich_probe(p.probe())

    with ThreadPoolExecutor(max_workers=len(providers)) as pool:
        return list(pool.map(_one, providers))


_PROBE_CACHE: dict[str, tuple[float, list[ProbeResult]]] = {}
_PROBE_TTL_S = 600.0


def probe_all_cached(saved: "ProviderConfig | None" = None, *, refresh: bool = False) -> list[ProbeResult]:
    """probe_all with a 10-minute cache: real probes call each CLI and can take 30 s in total."""
    import time

    key = saved.model_dump_json() if saved is not None else ""
    hit = _PROBE_CACHE.get(key)
    if hit is not None and not refresh and time.monotonic() - hit[0] < _PROBE_TTL_S:
        return hit[1]
    results = probe_all(saved)
    _PROBE_CACHE[key] = (time.monotonic(), results)
    return results


def get_llm(store: Store, *, verify_canary: bool = False) -> LLM:
    """Read `ProviderConfig` from `store.kv_get('provider')` and return `CachedLLM`.

    When `provider_roles` sets a research or assess provider, returns a `RoutedLLM` that sends those tasks to it."""
    raw = store.kv_get("provider")
    if raw is None:
        raise ProviderError("No provider configured in store ('provider' key is missing)")

    config = ProviderConfig.model_validate(raw)
    provider = build_provider(config)

    if verify_canary:
        ok, detail = run_canary(provider)
        if not ok:
            raise IsolationError(detail)

    main = CachedLLM(provider, store)

    roles_raw = store.kv_get("provider_roles") or {}
    if not isinstance(roles_raw, dict):
        roles_raw = {}
    role_llms: dict[str, LLM] = {}
    for role in ROLES:
        role_raw = roles_raw.get(role)
        if role_raw is None:
            continue
        role_config = ProviderConfig.model_validate(role_raw)
        role_provider = build_provider(role_config)
        if verify_canary:
            ok, detail = run_canary(role_provider)
            if not ok:
                raise IsolationError(f"{role} provider: {detail}")
        role_llms[role] = CachedLLM(role_provider, store)

    if not role_llms:
        return main
    return RoutedLLM(main, role_llms)
