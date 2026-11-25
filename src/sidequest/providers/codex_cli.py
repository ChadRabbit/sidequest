"""OpenAI Codex CLI provider adapter (`codex exec`).

Runs `codex exec` in a fresh empty temp dir with a scrubbed environment, prompt
over stdin (`-`), read-only sandbox (`--sandbox read-only`), ephemeral session
(`--ephemeral`), git repo check skipped (`--skip-git-repo-check`), MCP servers
cleared (`-c mcp_servers={}`), and JSONL event output (`--json`).

Because Codex CLI does not currently expose a flag to disable all built-in tools
completely, the prompt instructs the model not to invoke tools and `probe()`
runs the isolation canary so any adapter that can read outside files fails closed.
"""

from __future__ import annotations

import json
import re
import shutil

from ..models import ProbeResult, SearchHit
from ._isolate import run_isolated
from .base import ProviderError, QuotaError
from .canary import run_canary
from .quota import extract_resets_hint, raise_if_quota

_CODEX_ENV_KEYS = (
    "OPENAI_API_KEY",
    "OPENAI_BASE_URL",
    "OPENAI_ORG_ID",
    "OPENAI_ORGANIZATION",
    "OPENAI_PROJECT",
    "CODEX_HOME",
    "CODEX_API_KEY",
)

_CODEX_QUOTA_AUTH_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"invalid_api_key", re.IGNORECASE),
    re.compile(r"incorrect\s+api\s+key", re.IGNORECASE),
    re.compile(r"authentication(?:_error|\s+failed)", re.IGNORECASE),
    re.compile(r"not\s+logged\s+in|login\s+required", re.IGNORECASE),
    re.compile(r"\bunauthorized\b", re.IGNORECASE),
    re.compile(r"\bHTTP\s+(?:401|403|429)\b", re.IGNORECASE),
    re.compile(r"billing\s+hard\s+limit", re.IGNORECASE),
)


def _raise_if_codex_quota(*texts: str) -> None:
    """Raise `QuotaError` if `texts` match common or Codex-specific quota/auth errors."""
    raise_if_quota("codex_cli", *texts)
    combined = "\n".join(t for t in texts if t).strip()
    if not combined:
        return
    for pat in _CODEX_QUOTA_AUTH_PATTERNS:
        if pat.search(combined):
            hint = extract_resets_hint(combined)
            raise QuotaError(f"codex_cli quota/auth limit: {combined[:400]}", resets_hint=hint)


def _extract_item_text(item: dict) -> str:
    """Extract plain text from a Codex JSONL item object."""
    text = item.get("text")
    if isinstance(text, str):
        return text
    content = item.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict):
                btext = block.get("text")
                if isinstance(btext, str):
                    parts.append(btext)
        return "".join(parts)
    return ""


def _parse_codex_jsonl(stdout: str, stderr: str) -> str:
    """Parse `codex exec --json` JSONL stream and return the final agent message."""
    messages: list[str] = []
    fallback_text: str | None = None
    saw_json = False

    for line in stdout.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        try:
            ev = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        if not isinstance(ev, dict):
            continue
        saw_json = True

        ev_type = ev.get("type", "")
        if ev_type in ("error", "turn.failed"):
            err_obj = ev.get("error")
            if isinstance(err_obj, dict):
                err_text = str(err_obj.get("message") or json.dumps(err_obj))
            else:
                err_text = str(ev.get("message") or err_obj or ev)
            _raise_if_codex_quota(err_text, stderr)
            raise ProviderError(f"codex_cli reported error: {err_text[:400]}")

        if ev_type == "item.completed" and isinstance(ev.get("item"), dict):
            item = ev["item"]
            if item.get("type") in ("agent_message", "assistant_message", "message"):
                extracted = _extract_item_text(item)
                if extracted:
                    messages.append(extracted)
        elif ev_type == "message" and ev.get("role") == "assistant":
            extracted = _extract_item_text(ev)
            if extracted:
                messages.append(extracted)
        elif ev.get("error"):
            err_obj = ev["error"]
            err_text = json.dumps(err_obj) if isinstance(err_obj, dict) else str(err_obj)
            _raise_if_codex_quota(err_text, stderr)
            raise ProviderError(f"codex_cli reported error: {err_text[:400]}")
        elif "response" in ev and ev["response"] is not None:
            fallback_text = str(ev["response"])
        elif "result" in ev and ev["result"] is not None:
            fallback_text = str(ev["result"])

    if messages:
        return messages[-1]
    if fallback_text is not None:
        return fallback_text

    _raise_if_codex_quota(stdout, stderr)
    if not saw_json:
        raise ProviderError(f"codex_cli returned invalid JSONL: {stdout[:300]}")
    raise ProviderError(f"codex_cli JSONL stream contained no agent message: {stdout[:300]}")


class CodexCLIProvider:
    """Adapter for the local `codex` CLI running `codex exec` in read-only sandbox mode."""

    name = "codex_cli"

    def __init__(self, model: str = "", executable: str = "codex") -> None:
        self.model = model
        self.executable = executable

    def _build_argv(self) -> list[str]:
        argv = [
            self.executable,
            "exec",
            "--sandbox",
            "read-only",
            "--skip-git-repo-check",
            "--json",
            "--ephemeral",
            "-c",
            "mcp_servers={}",
        ]
        if self.model:
            argv.extend(["-m", self.model])
        argv.append("-")
        return argv

    def complete(self, system: str, prompt: str, *, timeout_s: int = 300) -> str:
        """Run isolated read-only `codex exec` with prompt on stdin."""
        no_tools_note = (
            "Do not run shell commands, do not read or write files, and do not use any tools. "
            "Answer directly from your own knowledge and the text provided."
        )
        if system.strip():
            full_prompt = (
                f"SYSTEM INSTRUCTIONS:\n{system}\n\n{no_tools_note}\n\nUSER INPUT:\n{prompt}"
            )
        else:
            full_prompt = f"{no_tools_note}\n\nUSER INPUT:\n{prompt}"

        rc, stdout, stderr = run_isolated(
            self._build_argv(),
            full_prompt,
            timeout_s=timeout_s,
            extra_env_keys=_CODEX_ENV_KEYS,
        )
        if rc != 0:
            _raise_if_codex_quota(stderr, stdout)
            detail = (stderr or stdout).strip()[:400]
            raise ProviderError(f"codex_cli exited with code {rc}: {detail}")
        return _parse_codex_jsonl(stdout, stderr)

    def search(self, query: str, *, max_results: int = 8) -> list[SearchHit]:
        """Codex CLI lacks a strict search-only tool allowlist flag; return []."""
        return []

    def probe(self) -> ProbeResult:
        """Check CLI installation, version, tiny JSON smoke test, and isolation canary."""
        if shutil.which(self.executable) is None:
            return ProbeResult(
                name="codex_cli",
                installed=False,
                isolation_ok=False,
                detail="codex CLI not found on PATH",
            )

        version = ""
        try:
            rc, out, err = run_isolated(
                [self.executable, "--version"],
                "",
                timeout_s=15,
                extra_env_keys=_CODEX_ENV_KEYS,
            )
            if rc == 0:
                version = out.strip().splitlines()[0] if out.strip() else ""
            else:
                return ProbeResult(
                    name="codex_cli",
                    installed=True,
                    version=version,
                    isolation_ok=False,
                    detail=f"version check failed ({rc}): {(err or out).strip()[:200]}",
                )
        except Exception as exc:
            return ProbeResult(
                name="codex_cli",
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
                    name="codex_cli",
                    installed=True,
                    version=version,
                    isolation_ok=False,
                    detail="smoke test returned empty output",
                )
        except Exception as exc:
            return ProbeResult(
                name="codex_cli",
                installed=True,
                version=version,
                isolation_ok=False,
                detail=f"smoke test failed: {exc}",
            )

        canary_ok, canary_detail = run_canary(self)
        return ProbeResult(
            name="codex_cli",
            installed=True,
            version=version,
            isolation_ok=canary_ok,
            detail=canary_detail,
        )
