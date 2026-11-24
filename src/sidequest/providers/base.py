"""Model layer interface. Adapters live beside this file; everything else calls only `LLM`."""

from __future__ import annotations

from typing import Protocol, TypeVar

from pydantic import BaseModel

from ..models import ProbeResult, SearchHit

T = TypeVar("T", bound=BaseModel)


class ProviderError(Exception):
    """Any adapter failure that is not quota or isolation."""


class QuotaError(ProviderError):
    """The user's subscription/API limit is hit. Jobs pause and can resume or switch provider."""

    def __init__(self, message: str, resets_hint: str = ""):
        super().__init__(message)
        self.resets_hint = resets_hint


class IsolationError(ProviderError):
    """The adapter failed the isolation canary; it must not receive untrusted text."""


class Provider(Protocol):
    name: str
    model: str

    def probe(self) -> ProbeResult:
        """Version check + tiny JSON smoke test + isolation canary. Never raises."""

    def complete(self, system: str, prompt: str, *, timeout_s: int = 300) -> str:
        """Tool-less completion. Runs isolated (empty temp dir, scrubbed env, no tools/MCP/hooks/settings, prompt on
        stdin then closed, process-group kill on timeout). Returns raw text. Raises QuotaError / ProviderError."""

    def search(self, query: str, *, max_results: int = 8) -> list[SearchHit]:
        """Web search with ONLY the provider's search tool enabled. `query` must already be sanitised by the caller
        (LLM.search does it). Providers without search return []."""


class LLM:
    """Facade used by all modules. Adds caching, JSON sentinels, validation with one repair turn, and pacing.

    structured(): returns a validated `schema` instance. The prompt asks for JSON between the sentinels
    <<<JSON and JSON>>>; text outside them is ignored. On validation failure, one repair turn sends only the
    validation error and the bad JSON. Results are cached by (prompt_version, sha256(system+prompt+schema)).
    Untrusted text must be wrapped by the caller with `data_block(label, text)`.
    """

    def __init__(self, provider: Provider, store, *, prompt_version: str = "v1"):
        self.provider = provider
        self.store = store
        self.prompt_version = prompt_version

    def structured(self, system: str, prompt: str, schema: type[T], *, task: str) -> T:  # implemented in llm.py
        raise NotImplementedError

    def text(self, system: str, prompt: str, *, task: str) -> str:
        raise NotImplementedError

    def search(self, query: str, *, max_results: int = 8) -> list[SearchHit]:
        raise NotImplementedError


def _salt() -> bytes:
    """Per-install secret (in SIDEQUEST_HOME), so block tags are unpredictable to content authors yet stable
    for the same text, which keeps the LLM cache effective."""
    import secrets

    from ..db import home

    f = home() / ".tag_salt"
    if not f.exists():
        f.write_bytes(secrets.token_bytes(32))
        f.chmod(0o600)
    return f.read_bytes()


def data_block(label: str, text: str) -> str:
    """Wrap untrusted text so models treat it as data.

    The tag carries a keyed hash of the text that the text's author cannot predict, and every '<' and '>' inside
    the text is escaped, so no content can close or forge the block."""
    import hashlib
    import hmac

    nonce = hmac.new(_salt(), f"{label}\0{text}".encode(), hashlib.sha256).hexdigest()[:12]
    tag = f"{label}-{nonce}"
    safe = text.replace("<", "&lt;").replace(">", "&gt;")
    return f"<{tag}>\n{safe}\n</{tag}>"
