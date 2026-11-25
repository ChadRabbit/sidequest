"""Provider registry: probing installed providers and constructing `CachedLLM`."""

from __future__ import annotations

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


def probe_all() -> list[ProbeResult]:
    """Probe all supported providers without raising."""
    providers: list[Provider] = [
        ClaudeCLIProvider(),
        GeminiCLIProvider(),
        OpenAICompatProvider(),
        CodexCLIProvider(),
        AgyProvider(),
        AnthropicAPIProvider(),
    ]
    return [p.probe() for p in providers]


def get_llm(store: Store, *, verify_canary: bool = False) -> LLM:
    """Read `ProviderConfig` from `store.kv_get('provider')` and return `CachedLLM`."""
    raw = store.kv_get("provider")
    if raw is None:
        raise ProviderError("No provider configured in store ('provider' key is missing)")

    config = ProviderConfig.model_validate(raw)
    provider = build_provider(config)

    if verify_canary:
        ok, detail = run_canary(provider)
        if not ok:
            raise IsolationError(detail)

    return CachedLLM(provider, store)
