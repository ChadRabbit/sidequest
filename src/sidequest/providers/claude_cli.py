"""Claude Code CLI provider adapter.

Verified flags from `claude --help` (Claude Code 2.1.331):
- `-p` / `--print`: non-interactive print mode; reads additional prompt from stdin.
- `--output-format json`: single JSON result object with `result` and `is_error`.
- `--tools ""`: disables all built-in tools for `complete()`.
- `--tools WebSearch --allowedTools WebSearch`: enables and auto-allows only
  `WebSearch` during `search()`.
- `--strict-mcp-config --mcp-config '{"mcpServers":{}}'`: ignores all user and
  project MCP configurations and mounts zero MCP servers.
- `--no-session-persistence`: prevents writing sessions to disk.
- `--setting-sources ""`: skips loading user, project, and local settings files
  (preserving OAuth/subscription auth, unlike `--bare` which disables OAuth).
- `--disable-slash-commands`: disables custom skills and slash commands.
- `--system-prompt <prompt>`: replaces the default Claude Code system prompt.
- `--model <model>`: selects the model when configured.
"""

from __future__ import annotations

import json
import re
import shutil

from ..models import ProbeResult, SearchHit
from ._isolate import run_isolated
from .base import ProviderError
from .canary import run_canary
from .quota import raise_if_quota

_EMPTY_MCP_CONFIG = '{"mcpServers":{}}'
_SENTINEL_RE = re.compile(r"<<<JSON\s*(.*?)\s*JSON>>>", re.DOTALL)


def _extract_json_array(raw: str) -> list:
    """Extract a JSON array from sentinel-wrapped or fenced CLI text."""
    match = _SENTINEL_RE.search(raw)
    candidate = match.group(1).strip() if match else raw.strip()
    if candidate.startswith("```"):
        candidate = re.sub(r"^```(?:json)?\s*|\s*```$", "", candidate, flags=re.DOTALL).strip()
    if not candidate.startswith("["):
        start, end = candidate.find("["), candidate.rfind("]")
        if start == -1 or end == -1 or end < start:
            return []
        candidate = candidate[start : end + 1]
    try:
        parsed = json.loads(candidate)
    except json.JSONDecodeError:
        return []
    return parsed if isinstance(parsed, list) else []


def _parse_claude_json(stdout: str, stderr: str) -> str:
    """Parse `claude -p --output-format json` payload and extract `result`."""
    try:
        payload = json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise_if_quota("claude_cli", stdout, stderr)
        raise ProviderError(f"claude_cli returned invalid JSON: {stdout[:300]}") from exc

    if isinstance(payload, list):
        # Handle event-list variants by finding the final result record.
        result_obj = next((item for item in reversed(payload) if isinstance(item, dict) and item.get("type") == "result"), None)
        payload = result_obj if result_obj is not None else (payload[-1] if payload else {})

    if not isinstance(payload, dict):
        raise ProviderError(f"claude_cli returned unexpected JSON type: {type(payload).__name__}")

    if payload.get("is_error"):
        err_text = str(payload.get("result") or payload.get("error") or stderr)
        raise_if_quota("claude_cli", err_text, stderr)
        raise ProviderError(f"claude_cli reported error: {err_text[:400]}")

    result = payload.get("result")
    if result is None:
        raise ProviderError("claude_cli JSON response missing 'result' field")
    return str(result)


class ClaudeCLIProvider:
    """Adapter for the local `claude` CLI running in isolated non-interactive mode."""

    name = "claude_cli"

    def __init__(self, model: str = "", executable: str = "claude") -> None:
        self.model = model
        self.executable = executable

    def _base_argv(self, *, tools: str, allowed_tools: str | None = None, system: str = "") -> list[str]:
        argv = [
            self.executable,
            "-p",
            "--output-format",
            "json",
            "--tools",
            tools,
            "--strict-mcp-config",
            "--mcp-config",
            _EMPTY_MCP_CONFIG,
            "--no-session-persistence",
            "--setting-sources",
            "",
            "--disable-slash-commands",
        ]
        if allowed_tools is not None:
            argv.extend(["--allowedTools", allowed_tools])
        if system:
            argv.extend(["--system-prompt", system])
        if self.model:
            argv.extend(["--model", self.model])
        return argv

    def complete(self, system: str, prompt: str, *, timeout_s: int = 300) -> str:
        """Run tool-less isolated completion via `claude -p`."""
        argv = self._base_argv(tools="", system=system)
        rc, stdout, stderr = run_isolated(argv, prompt, timeout_s=timeout_s)
        if rc != 0:
            raise_if_quota("claude_cli", stderr, stdout)
            detail = (stderr or stdout).strip()[:400]
            raise ProviderError(f"claude_cli exited with code {rc}: {detail}")
        return _parse_claude_json(stdout, stderr)

    def search(self, query: str, *, max_results: int = 8) -> list[SearchHit]:
        """Run web search with only `WebSearch` enabled."""
        if not query.strip():
            return []
        system = (
            "You are a web search assistant. Run a single WebSearch for the user's query. "
            "Do not use any other tools. Reply ONLY with a JSON array of objects "
            "with keys `title`, `url`, and `snippet` between <<<JSON and JSON>>> sentinels."
        )
        prompt = (
            f"Search the web for: {query}\n"
            f"Return up to {max_results} results as JSON between <<<JSON and JSON>>>."
        )
        argv = self._base_argv(tools="WebSearch", allowed_tools="WebSearch", system=system)
        rc, stdout, stderr = run_isolated(argv, prompt, timeout_s=120)
        if rc != 0:
            raise_if_quota("claude_cli", stderr, stdout)
            detail = (stderr or stdout).strip()[:400]
            raise ProviderError(f"claude_cli search exited with code {rc}: {detail}")

        raw_result = _parse_claude_json(stdout, stderr)
        items = _extract_json_array(raw_result)
        hits: list[SearchHit] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            url = str(item.get("url", "")).strip()
            title = str(item.get("title", "")).strip()
            if not title or not url.startswith(("http://", "https://")):
                continue
            hits.append(
                SearchHit(
                    title=title,
                    url=url,
                    snippet=str(item.get("snippet", "")).strip(),
                )
            )
            if len(hits) >= max_results:
                break
        return hits

    def probe(self) -> ProbeResult:
        """Check CLI installation, version, tiny JSON smoke test, and isolation canary."""
        if shutil.which(self.executable) is None:
            return ProbeResult(
                name="claude_cli",
                installed=False,
                isolation_ok=False,
                detail="claude CLI not found on PATH",
            )

        version = ""
        try:
            rc, out, err = run_isolated([self.executable, "--version"], "", timeout_s=15)
            if rc == 0:
                version = out.strip().splitlines()[0] if out.strip() else ""
            else:
                return ProbeResult(
                    name="claude_cli",
                    installed=True,
                    version=version,
                    isolation_ok=False,
                    detail=f"version check failed ({rc}): {(err or out).strip()[:200]}",
                )
        except Exception as exc:
            return ProbeResult(
                name="claude_cli",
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
                    name="claude_cli",
                    installed=True,
                    version=version,
                    isolation_ok=False,
                    detail="smoke test returned empty output",
                )
        except Exception as exc:
            return ProbeResult(
                name="claude_cli",
                installed=True,
                version=version,
                isolation_ok=False,
                detail=f"smoke test failed: {exc}",
            )

        canary_ok, canary_detail = run_canary(self)
        return ProbeResult(
            name="claude_cli",
            installed=True,
            version=version,
            isolation_ok=canary_ok,
            detail=canary_detail,
        )
