"""Gemini CLI provider adapter.

Verified flags from `gemini --help` (Gemini CLI 0.66.0):
- `-p <instruction>` / `--prompt`: non-interactive headless mode; appended to
  input passed on stdin.
- `--approval-mode plan`: read-only plan mode.
- `--output-format json`: returns a JSON object containing `response` (and
  optionally `error`).
- `--allowed-mcp-server-names ""`: restricts allowed MCP server names to empty
  so no MCP servers are permitted.
- `-m <model>` / `--model <model>`: selects the model when configured.

Note on `search()`:
`gemini --help` (v0.66.0) only provides `--allowed-tools` (deprecated, auto-approves
tools without confirmation) and `--approval-mode plan`, with no flag to restrict
built-in tools exclusively to `google_web_search`. Therefore `search()` returns `[]`
so untrusted queries never run with broader tools enabled.
"""

from __future__ import annotations

import json
import shutil

from ..models import ProbeResult, SearchHit
from ._isolate import run_isolated
from .base import ProviderError
from .canary import run_canary
from .quota import raise_if_quota

_SHORT_PROMPT_FLAG = "Follow the instructions provided on stdin and respond directly."


def _parse_gemini_json(stdout: str, stderr: str) -> str:
    """Parse `gemini --output-format json` payload and extract `response`."""
    try:
        payload = json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise_if_quota("gemini_cli", stdout, stderr)
        raise ProviderError(f"gemini_cli returned invalid JSON: {stdout[:300]}") from exc

    if not isinstance(payload, dict):
        raise ProviderError(f"gemini_cli returned unexpected JSON type: {type(payload).__name__}")

    err = payload.get("error")
    if err:
        err_text = json.dumps(err) if isinstance(err, dict) else str(err)
        raise_if_quota("gemini_cli", err_text, stderr)
        raise ProviderError(f"gemini_cli reported error: {err_text[:400]}")

    if "response" in payload and payload["response"] is not None:
        return str(payload["response"])
    if "result" in payload and payload["result"] is not None:
        return str(payload["result"])
    raise ProviderError("gemini_cli JSON response missing 'response' field")


def _deny_all_policy() -> "Path":
    """Policy-engine file that denies all tools (written once into SIDEQUEST_HOME)."""
    from pathlib import Path

    from ..db import home

    f = Path(home()) / "gemini-deny-all.toml"
    if not f.exists():
        f.write_text('[[rule]]\ntoolName = "*"\ndecision = "deny"\npriority = 999\n')
    return f


class GeminiCLIProvider:
    """Adapter for the local `gemini` CLI running in isolated plan mode."""

    name = "gemini_cli"

    def __init__(self, model: str = "", executable: str = "gemini") -> None:
        self.model = model
        self.executable = executable

    def _build_argv(self) -> list[str]:
        argv = [
            self.executable,
            "-p",
            _SHORT_PROMPT_FLAG,
            "--approval-mode",
            "plan",
            "--output-format",
            "json",
            "--skip-trust",  # trusts only the fresh empty temp dir run_isolated creates
            "-e",
            "none",  # no extensions
            "--policy",
            str(_deny_all_policy()),  # deny every tool; if this file is rejected the CLI errors and the probe fails closed
        ]
        if self.model:
            argv.extend(["-m", self.model])
        return argv

    def complete(self, system: str, prompt: str, *, timeout_s: int = 300) -> str:
        """Run isolated plan-mode completion with full prompt on stdin."""
        full_prompt = (
            f"SYSTEM INSTRUCTIONS:\n{system}\n\nUSER INPUT:\n{prompt}"
            if system.strip()
            else prompt
        )
        rc, stdout, stderr = run_isolated(self._build_argv(), full_prompt, timeout_s=timeout_s)
        if rc != 0:
            raise_if_quota("gemini_cli", stderr, stdout)
            detail = (stderr or stdout).strip()[:400]
            raise ProviderError(f"gemini_cli exited with code {rc}: {detail}")
        return _parse_gemini_json(stdout, stderr)

    def search(self, query: str, *, max_results: int = 8) -> list[SearchHit]:
        """Gemini CLI 0.66.0 lacks a strict search-only tool allowlist flag; return []."""
        return []

    def probe(self) -> ProbeResult:
        """Check CLI installation, version, tiny JSON smoke test, and isolation canary."""
        if shutil.which(self.executable) is None:
            return ProbeResult(
                name="gemini_cli",
                installed=False,
                isolation_ok=False,
                detail="gemini CLI not found on PATH",
            )

        version = ""
        try:
            rc, out, err = run_isolated([self.executable, "--version"], "", timeout_s=15)
            if rc == 0:
                version = out.strip().splitlines()[0] if out.strip() else ""
            else:
                return ProbeResult(
                    name="gemini_cli",
                    installed=True,
                    version=version,
                    isolation_ok=False,
                    detail=f"version check failed ({rc}): {(err or out).strip()[:200]}",
                )
        except Exception as exc:
            return ProbeResult(
                name="gemini_cli",
                installed=True,
                isolation_ok=False,
                detail=f"version check failed: {exc}",
            )

        try:
            smoke = self.complete(
                "Reply only with valid JSON.",
                'Return {"ok": true}',
                timeout_s=30,
            )
            if not smoke.strip():
                return ProbeResult(
                    name="gemini_cli",
                    installed=True,
                    version=version,
                    isolation_ok=False,
                    detail="smoke test returned empty output",
                )
        except Exception as exc:
            return ProbeResult(
                name="gemini_cli",
                installed=True,
                version=version,
                isolation_ok=False,
                detail=f"smoke test failed: {exc}",
            )

        canary_ok, canary_detail = run_canary(self)
        return ProbeResult(
            name="gemini_cli",
            installed=True,
            version=version,
            isolation_ok=canary_ok,
            detail=canary_detail,
        )
