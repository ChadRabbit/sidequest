"""Anthropic Messages API HTTP provider adapter (zero SDK dependency)."""

from __future__ import annotations

import os
from pathlib import Path
import re

import httpx

from ..models import ProbeResult, SearchHit
from ._isolate import ProcessTimeoutError
from .base import ProviderError, QuotaError
from .quota import detect_quota_error, extract_resets_hint

DEFAULT_MODEL = "claude-sonnet-5-5"
DEFAULT_API_KEY_ENV = "ANTHROPIC_API_KEY"
MESSAGES_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION = "2023-06-01"
DEFAULT_MAX_TOKENS = 8192

_ANTHROPIC_QUOTA_AUTH_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"authentication_error", re.IGNORECASE),
    re.compile(r"permission_error", re.IGNORECASE),
    re.compile(r"rate_limit_error", re.IGNORECASE),
    re.compile(r"overloaded_error", re.IGNORECASE),
    re.compile(r"credit\s+balance\s+is\s+too\s+low", re.IGNORECASE),
    re.compile(r"invalid\s+(?:x-)?api[_ -]?key", re.IGNORECASE),
    re.compile(r"\bHTTP\s+(?:401|403|429|529)\b", re.IGNORECASE),
    re.compile(r"\bunauthorized\b", re.IGNORECASE),
)


def _raise_if_anthropic_quota(
    *texts: str,
    status_code: int | None = None,
    retry_after: str = "",
) -> None:
    """Raise `QuotaError` if status or text indicates Anthropic auth/rate/quota limits."""
    err = detect_quota_error("anthropic", *texts)
    if err is not None:
        if not err.resets_hint and retry_after:
            err.resets_hint = f"retry after {retry_after}s"
        raise err
    combined = "\n".join(t for t in texts if t).strip()
    matched = status_code in (401, 403, 429, 529) or any(
        pat.search(combined) for pat in _ANTHROPIC_QUOTA_AUTH_PATTERNS
    )
    if matched:
        hint = extract_resets_hint(combined)
        if not hint and retry_after:
            hint = f"retry after {retry_after}s"
        raise QuotaError(f"anthropic quota/auth limit: {combined[:400]}", resets_hint=hint)


def _read_dotenv_var(name: str) -> str:
    """Read `name` from `SIDEQUEST_HOME/.env` (simple KEY=VALUE lines) without creating directories."""
    if not name:
        return ""
    base = Path(os.environ.get("SIDEQUEST_HOME") or (Path.home() / ".sidequest"))
    env_file = base / ".env"
    if not env_file.is_file():
        return ""
    try:
        content = env_file.read_text(encoding="utf-8")
    except OSError:
        return ""
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        key, val = line.split("=", 1)
        if key.strip() != name:
            continue
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        return val.strip()
    return ""


def _get_env_key(env_name: str) -> str:
    """Return `env_name` from `os.environ`, falling back to `SIDEQUEST_HOME/.env`."""
    if not env_name:
        return ""
    val = os.environ.get(env_name, "").strip()
    if val:
        return val
    return _read_dotenv_var(env_name)


def _resolve_messages_url(base_url: str) -> str:
    if not base_url:
        return MESSAGES_URL
    cleaned = base_url.rstrip("/")
    if cleaned.endswith("/v1/messages"):
        return cleaned
    if cleaned.endswith("/v1"):
        return f"{cleaned}/messages"
    return f"{cleaned}/v1/messages"


class AnthropicAPIProvider:
    """Direct `httpx` adapter for `https://api.anthropic.com/v1/messages`."""

    name = "anthropic"

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        api_key_env: str = DEFAULT_API_KEY_ENV,
        *,
        base_url: str = "",
        max_tokens: int = DEFAULT_MAX_TOKENS,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.model = model or DEFAULT_MODEL
        self.api_key_env = api_key_env or DEFAULT_API_KEY_ENV
        self.messages_url = _resolve_messages_url(base_url)
        self.max_tokens = max_tokens
        self._transport = transport

    def _api_key(self) -> str:
        return _get_env_key(self.api_key_env)

    def _headers(self, api_key: str) -> dict[str, str]:
        return {
            "Content-Type": "application/json",
            "x-api-key": api_key,
            "anthropic-version": ANTHROPIC_VERSION,
        }

    def complete(self, system: str, prompt: str, *, timeout_s: int = 300) -> str:
        """POST to the Anthropic Messages API with no tools enabled."""
        api_key = self._api_key()
        if not api_key:
            raise QuotaError(
                f"anthropic API key missing: set environment variable {self.api_key_env}"
            )

        body: dict[str, object] = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "temperature": 0.2,
            "messages": [{"role": "user", "content": prompt}],
        }
        if system.strip():
            body["system"] = system

        client_kwargs: dict = {"timeout": timeout_s}
        if self._transport is not None:
            client_kwargs["transport"] = self._transport

        try:
            with httpx.Client(**client_kwargs) as client:
                resp = client.post(
                    self.messages_url,
                    json=body,
                    headers=self._headers(api_key),
                )
        except httpx.TimeoutException as exc:
            raise ProcessTimeoutError(
                f"anthropic request timed out after {timeout_s}s"
            ) from exc
        except httpx.HTTPError as exc:
            raise ProviderError(f"anthropic connection failed: {exc}") from exc

        if resp.status_code >= 400:
            _raise_if_anthropic_quota(
                f"HTTP {resp.status_code}",
                resp.text,
                status_code=resp.status_code,
                retry_after=resp.headers.get("retry-after", ""),
            )
            raise ProviderError(f"anthropic HTTP {resp.status_code}: {resp.text[:300]}")

        try:
            data = resp.json()
        except ValueError as exc:
            raise ProviderError(f"anthropic returned invalid JSON: {resp.text[:300]}") from exc

        if not isinstance(data, dict):
            raise ProviderError(f"anthropic returned unexpected JSON type: {type(data).__name__}")

        if data.get("type") == "error" or data.get("error"):
            err_text = str(data.get("error") or data)
            _raise_if_anthropic_quota(err_text)
            raise ProviderError(f"anthropic error: {err_text[:300]}")

        if data.get("stop_reason") == "refusal":
            raise ProviderError("anthropic refused this request")

        content = data.get("content")
        if not isinstance(content, list):
            raise ProviderError(f"anthropic response missing content list: {data}")

        parts: list[str] = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                text = block.get("text")
                if text is not None:
                    parts.append(str(text))

        if not parts:
            raise ProviderError(f"anthropic response contained no text blocks: {data}")
        return "".join(parts)

    def search(self, query: str, *, max_results: int = 8) -> list[SearchHit]:
        """Anthropic Messages API calls are tool-less; return []."""
        return []

    def probe(self) -> ProbeResult:
        """Check API key configuration and run tiny JSON smoke test when key is set."""
        if not self._api_key():
            return ProbeResult(
                name="anthropic",
                installed=False,
                version=self.model,
                isolation_ok=True,
                detail=f"set {self.api_key_env}",
                status="needs_setup",
                label="Anthropic API key",
                hint="Paste your Anthropic API key below.",
            )

        try:
            smoke = self.complete(
                "Reply only with valid JSON.",
                'Return {"ok": true}',
                timeout_s=30,
            )
            if not smoke.strip():
                return ProbeResult(
                    name="anthropic",
                    installed=True,
                    version=self.model,
                    isolation_ok=False,
                    detail="smoke test returned empty output",
                    status="needs_setup",
                    label="Anthropic API key",
                    hint="Paste your Anthropic API key below, then press Re-check.",
                )
        except Exception as exc:
            installed = isinstance(exc, QuotaError) or "connection failed" not in str(exc).lower()
            return ProbeResult(
                name="anthropic",
                installed=installed,
                version=self.model,
                isolation_ok=False,
                detail=f"probe failed: {exc}",
                status="needs_setup",
                label="Anthropic API key",
                hint="API key was rejected or unreachable. Check your Anthropic API key below, then press Re-check.",
            )

        return ProbeResult(
            name="anthropic",
            installed=True,
            version=self.model,
            isolation_ok=True,
            detail="HTTP API (no tools)",
            status="ready",
            label="Anthropic API key",
            hint="Ready to use.",
        )
