"""OpenAI-compatible HTTP provider adapter (OpenAI, OpenRouter, Ollama, LM Studio)."""

from __future__ import annotations

import os
from pathlib import Path

import httpx

from ..models import ProbeResult, SearchHit
from ._isolate import ProcessTimeoutError
from .base import ProviderError, QuotaError
from .canary import run_canary
from .quota import raise_if_quota

DEFAULT_BASE_URL = "http://127.0.0.1:11434/v1"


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


class OpenAICompatProvider:
    """Adapter for OpenAI-compatible `/chat/completions` endpoints."""

    name = "openai_compat"

    def __init__(
        self,
        model: str = "",
        base_url: str = DEFAULT_BASE_URL,
        api_key_env: str = "",
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.model = model
        self.base_url = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self.api_key_env = api_key_env
        self._transport = transport

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key_env:
            api_key = _get_env_key(self.api_key_env)
            if api_key:
                headers["Authorization"] = f"Bearer {api_key}"
        return headers

    def complete(self, system: str, prompt: str, *, timeout_s: int = 300) -> str:
        """POST `{base_url}/chat/completions` with `temperature=0.2`."""
        messages: list[dict[str, str]] = []
        if system.strip():
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        body = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.2,
        }
        url = f"{self.base_url}/chat/completions"

        client_kwargs: dict = {"timeout": timeout_s}
        if self._transport is not None:
            client_kwargs["transport"] = self._transport

        try:
            with httpx.Client(**client_kwargs) as client:
                resp = client.post(url, json=body, headers=self._headers())
        except httpx.TimeoutException as exc:
            raise ProcessTimeoutError(f"openai_compat request timed out after {timeout_s}s") from exc
        except httpx.HTTPError as exc:
            raise ProviderError(f"openai_compat connection failed: {exc}") from exc

        if resp.status_code >= 400:
            raise_if_quota("openai_compat", f"HTTP {resp.status_code}", resp.text)
            if resp.status_code == 429:
                raise QuotaError("openai_compat HTTP 429 rate limit")
            raise ProviderError(f"openai_compat HTTP {resp.status_code}: {resp.text[:300]}")

        try:
            data = resp.json()
        except ValueError as exc:
            raise ProviderError(f"openai_compat returned invalid JSON: {resp.text[:300]}") from exc

        if isinstance(data, dict) and data.get("error"):
            err_text = str(data["error"])
            raise_if_quota("openai_compat", err_text)
            raise ProviderError(f"openai_compat error: {err_text[:300]}")

        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError(f"openai_compat response missing choices[0].message.content: {data}") from exc

        if content is None:
            raise ProviderError("openai_compat returned null content")
        return str(content)

    def search(self, query: str, *, max_results: int = 8) -> list[SearchHit]:
        """OpenAI-compatible chat endpoints have no built-in search tool."""
        return []

    def probe(self) -> ProbeResult:
        """Check endpoint reachability, run tiny JSON smoke test, and verify canary."""
        if not self.model.strip():
            return ProbeResult(
                name="openai_compat",
                installed=True,
                version="http",
                isolation_ok=True,
                detail="set a model",
                status="needs_setup",
                label="Ollama / OpenAI-compatible",
                hint="Pick a model below (for Ollama run `ollama pull qwen2.5:7b` first).",
            )

        try:
            smoke = self.complete(
                "Reply only with valid JSON.",
                'Return {"ok": true}',
                timeout_s=30,
            )
            if not smoke.strip():
                return ProbeResult(
                    name="openai_compat",
                    installed=True,
                    version=self.model or "http",
                    isolation_ok=False,
                    detail="smoke test returned empty output",
                    status="needs_setup",
                    label="Ollama / OpenAI-compatible",
                    hint="Pick a model below (for Ollama run `ollama pull qwen2.5:7b` first).",
                )
        except Exception as exc:
            # Connection/timeout errors imply endpoint is not reachable locally.
            err_low = str(exc).lower()
            unreachable = (
                not isinstance(exc, QuotaError)
                and any(tok in err_low for tok in ("connection failed", "connection refused", "timed out"))
            )
            installed = not unreachable
            hint = (
                "Ollama is not running. Start the Ollama app, then Re-check."
                if unreachable
                else "Pick a model below (for Ollama run `ollama pull qwen2.5:7b` first)."
            )
            return ProbeResult(
                name="openai_compat",
                installed=installed,
                version=self.model or "http",
                isolation_ok=False,
                detail=f"probe failed: {exc}",
                status="needs_setup",
                label="Ollama / OpenAI-compatible",
                hint=hint,
            )

        canary_ok, canary_detail = run_canary(self)
        return ProbeResult(
            name="openai_compat",
            installed=True,
            version=self.model or "http",
            isolation_ok=canary_ok,
            detail=canary_detail,
            status="ready" if canary_ok else "blocked",
            label="Ollama / OpenAI-compatible",
            hint="Ready to use." if canary_ok else "Blocked: this provider could not be run safely with tools off.",
        )
