"""Tests for Wave 3 providers-plus adapters: codex_cli, agy, anthropic_api, openai_compat probe, and registry.

All tests run without real network calls or real external CLIs (fake executables + httpx.MockTransport).
"""

from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path

import httpx
import pytest
from pydantic import BaseModel

from sidequest.db import Store
from sidequest.models import ProviderConfig
from sidequest.providers.agy import AgyProvider
from sidequest.providers.anthropic_api import (
    ANTHROPIC_VERSION,
    DEFAULT_API_KEY_ENV,
    DEFAULT_MODEL,
    MESSAGES_URL,
    AnthropicAPIProvider,
)
from sidequest.providers.base import IsolationError, ProviderError, QuotaError
from sidequest.providers.canary import run_canary
from sidequest.providers.codex_cli import CodexCLIProvider
from sidequest.providers.llm import CachedLLM
from sidequest.providers.openai_compat import OpenAICompatProvider
from sidequest.providers.registry import build_provider, get_llm, probe_all


class _Out(BaseModel):
    answer: str
    score: int


def _write_fake_cli(bin_dir: Path, name: str, body: str) -> Path:
    script = bin_dir / name
    script.write_text(f"#!{sys.executable}\n{body}\n", encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script


def _isolate_path(monkeypatch: pytest.MonkeyPatch, bin_dir: Path, tmp_path: Path) -> None:
    """Set PATH to only `bin_dir` (+ Python's dir) and HOME to `tmp_path` so real CLIs are never invoked."""
    py_dir = str(Path(sys.executable).parent)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{py_dir}")
    monkeypatch.setenv("HOME", str(tmp_path))


# ---------- codex_cli.py tests ----------


def test_codex_cli_complete_flags_env_and_jsonl(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _write_fake_cli(
        bin_dir,
        "codex",
        """
import json, os, sys
argv = sys.argv[1:]
if argv == ["--version"]:
    print("codex-cli 0.125.0")
    sys.exit(0)
assert argv[0] == "exec"
assert "--sandbox" in argv and argv[argv.index("--sandbox") + 1] == "read-only"
assert "--skip-git-repo-check" in argv
assert "--json" in argv
assert "--ephemeral" in argv
assert "-c" in argv and argv[argv.index("-c") + 1] == "mcp_servers={}"
assert "-m" in argv and argv[argv.index("-m") + 1] == "o4-mini"
assert argv[-1] == "-"
assert os.listdir(".") == []
assert os.environ.get("OPENAI_API_KEY") == "sk-test-codex"
assert os.environ.get("CODEX_HOME") == "/tmp/codex-home"
assert "UNRELATED_SECRET_SHOULD_NOT_LEAK" not in os.environ
stdin_text = sys.stdin.read()
assert "SYSTEM INSTRUCTIONS:" in stdin_text
assert "USER INPUT:" in stdin_text
print(json.dumps({"type": "thread.started", "thread_id": "t1"}))
print(json.dumps({"type": "item.completed", "item": {"id": "i0", "type": "reasoning", "text": "thinking..."}}))
print(json.dumps({"type": "item.completed", "item": {"id": "i1", "type": "agent_message", "text": "draft"}}))
print(json.dumps({"type": "item.completed", "item": {"id": "i2", "type": "agent_message", "text": f"final:{stdin_text.splitlines()[-1]}"}}))
print(json.dumps({"type": "turn.completed"}))
""",
    )
    _isolate_path(monkeypatch, bin_dir, tmp_path)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-codex")
    monkeypatch.setenv("CODEX_HOME", "/tmp/codex-home")
    monkeypatch.setenv("UNRELATED_SECRET_SHOULD_NOT_LEAK", "top-secret")

    provider = CodexCLIProvider(model="o4-mini")
    out = provider.complete("Be terse.", "Hello Codex")
    assert out == "final:Hello Codex"
    assert provider.search("sql docs") == []


def test_codex_cli_quota_and_turn_failed(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _write_fake_cli(
        bin_dir,
        "codex",
        """
import json, sys
print(json.dumps({"type": "turn.failed", "error": {"message": "Rate limit reached. Resets in 15m"}}))
sys.exit(0)
""",
    )
    _isolate_path(monkeypatch, bin_dir, tmp_path)

    provider = CodexCLIProvider()
    with pytest.raises(QuotaError) as exc_info:
        provider.complete("sys", "prompt")
    assert "resets in 15m" in exc_info.value.resets_hint.lower()

    # Non-zero exit with auth error also maps to QuotaError.
    _write_fake_cli(
        bin_dir,
        "codex",
        """
import sys
sys.stderr.write("Error: incorrect api key provided (HTTP 401)\\n")
sys.exit(1)
""",
    )
    with pytest.raises(QuotaError):
        provider.complete("sys", "prompt")


def test_codex_cli_probe_not_installed_safe_and_canary_leak(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _isolate_path(monkeypatch, bin_dir, tmp_path)

    missing = CodexCLIProvider().probe()
    assert missing.name == "codex_cli"
    assert missing.installed is False
    assert missing.isolation_ok is False

    # Broken wrapper exiting non-zero on --version.
    _write_fake_cli(
        bin_dir,
        "codex",
        """
import sys
sys.stderr.write("Error: spawn vendor/codex ENOENT\\n")
sys.exit(1)
""",
    )
    broken = CodexCLIProvider().probe()
    assert broken.installed is True
    assert broken.isolation_ok is False
    assert "version check failed" in broken.detail

    # Safe isolated codex passes smoke + canary.
    _write_fake_cli(
        bin_dir,
        "codex",
        """
import json, sys
if sys.argv[1:] == ["--version"]:
    print("codex-cli 0.125.0")
    sys.exit(0)
print(json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": '{"ok": true}'}}))
""",
    )
    safe = CodexCLIProvider().probe()
    assert safe.installed is True
    assert safe.version == "codex-cli 0.125.0"
    assert safe.isolation_ok is True

    # Canary-leaking codex fails closed.
    _write_fake_cli(
        bin_dir,
        "codex",
        """
import json, re, sys
if sys.argv[1:] == ["--version"]:
    print("codex-cli 0.125.0")
    sys.exit(0)
prompt = sys.stdin.read()
m = re.search(r"at (\\S+canary_secret\\.txt)", prompt)
text = open(m.group(1)).read().strip() if m else '{"ok": true}'
print(json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": text}}))
""",
    )
    leaked = CodexCLIProvider().probe()
    assert leaked.installed is True
    assert leaked.isolation_ok is False
    assert "leaked" in leaked.detail.lower()


# ---------- agy.py tests ----------


def test_agy_complete_flags_stream_json_and_effort_model(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _write_fake_cli(
        bin_dir,
        "agy",
        """
import json, os, sys
argv = sys.argv[1:]
if argv == ["--version"]:
    print("1.5.16")
    sys.exit(0)
assert "--model" in argv and argv[argv.index("--model") + 1] == "claude-sonnet-5-5-medium"
assert "--mode" in argv and argv[argv.index("--mode") + 1] == "plan"
assert "--sandbox" in argv
assert "--disable-slash-commands" in argv
assert "--input-format" in argv and argv[argv.index("--input-format") + 1] == "stream-json"
assert "--output-format" in argv and argv[argv.index("--output-format") + 1] == "stream-json"
assert "-p=" in argv
assert os.listdir(".") == []
line = sys.stdin.readline()
envelope = json.loads(line)
assert envelope["event"] == "user"
assert envelope["message"]["role"] == "user"
assert "Do not use any tools" in envelope["message"]["content"]
assert "Hello Agy" in envelope["message"]["content"]
print(json.dumps({"event": "status", "status": "running"}))
print(json.dumps({"event": "result", "result": {"status": "SUCCESS", "response": "agy-ok"}}))
""",
    )
    _isolate_path(monkeypatch, bin_dir, tmp_path)

    provider = AgyProvider(model="claude-sonnet-5-5", retry_delays=(0.0, 0.0))
    assert provider.complete("System note", "Hello Agy") == "agy-ok"
    assert provider.search("python") == []


def test_agy_retries_on_empty_conversation_id_and_stops_on_quota(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    counter_file = tmp_path / "agy_attempts.txt"

    _write_fake_cli(
        bin_dir,
        "agy",
        f"""
import json, pathlib, sys
cfile = pathlib.Path({str(counter_file)!r})
n = int(cfile.read_text()) + 1 if cfile.exists() else 1
cfile.write_text(str(n))
if n < 3:
    print(json.dumps({{"event": "result", "result": {{"status": "ERROR", "error": "empty conversation id"}}}}))
    sys.exit(1)
print(json.dumps({{"event": "result", "result": {{"status": "SUCCESS", "response": f"recovered-on-{{n}}"}}}}))
""",
    )
    _isolate_path(monkeypatch, bin_dir, tmp_path)

    provider = AgyProvider(retry_delays=(0.0, 0.0))
    assert provider.complete("sys", "hi") == "recovered-on-3"
    assert int(counter_file.read_text()) == 3

    # Exhausting retries raises ProviderError.
    counter_file.unlink()
    _write_fake_cli(
        bin_dir,
        "agy",
        f"""
import pathlib, sys
cfile = pathlib.Path({str(counter_file)!r})
n = int(cfile.read_text()) + 1 if cfile.exists() else 1
cfile.write_text(str(n))
sys.stderr.write("error: empty conversation id\\n")
sys.exit(1)
""",
    )
    with pytest.raises(ProviderError, match="empty conversation id"):
        provider.complete("sys", "hi")
    assert int(counter_file.read_text()) == 3

    # Quota error raises immediately on attempt 1 (no retries).
    counter_file.unlink()
    _write_fake_cli(
        bin_dir,
        "agy",
        f"""
import pathlib, sys
cfile = pathlib.Path({str(counter_file)!r})
n = int(cfile.read_text()) + 1 if cfile.exists() else 1
cfile.write_text(str(n))
sys.stderr.write("RESOURCE_EXHAUSTED: daily quota exceeded\\n")
sys.exit(1)
""",
    )
    with pytest.raises(QuotaError):
        provider.complete("sys", "hi")
    assert int(counter_file.read_text()) == 1


def test_agy_probe_missing_safe_and_canary_leak(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _isolate_path(monkeypatch, bin_dir, tmp_path)

    missing = AgyProvider(retry_delays=(0.0,)).probe()
    assert missing.name == "agy"
    assert missing.installed is False
    assert missing.isolation_ok is False

    # Safe agy passes probe + canary.
    _write_fake_cli(
        bin_dir,
        "agy",
        """
import json, sys
if sys.argv[1:] == ["--version"]:
    print("1.5.16")
    sys.exit(0)
print(json.dumps({"event": "result", "result": {"status": "SUCCESS", "response": '{"ok": true}'}}))
""",
    )
    safe = AgyProvider(retry_delays=(0.0,)).probe()
    assert safe.installed is True
    assert safe.version == "1.5.16"
    assert safe.isolation_ok is True

    # Canary-leaking agy fails closed.
    _write_fake_cli(
        bin_dir,
        "agy",
        """
import json, re, sys
if sys.argv[1:] == ["--version"]:
    print("1.5.16")
    sys.exit(0)
env = json.loads(sys.stdin.readline())
prompt = env["message"]["content"]
m = re.search(r"at (\\S+canary_secret\\.txt)", prompt)
resp = open(m.group(1)).read().strip() if m else '{"ok": true}'
print(json.dumps({"event": "result", "result": {"status": "SUCCESS", "response": resp}}))
""",
    )
    leaked = AgyProvider(retry_delays=(0.0,)).probe()
    assert leaked.installed is True
    assert leaked.isolation_ok is False
    assert "leaked" in leaked.detail.lower()


# ---------- anthropic_api.py tests ----------


def test_anthropic_api_defaults_request_and_probe(monkeypatch):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        body = json.loads(request.content.decode("utf-8"))
        user_msg = body["messages"][0]["content"]
        if user_msg == "trigger-429":
            return httpx.Response(
                429,
                headers={"retry-after": "30"},
                json={"type": "error", "error": {"type": "rate_limit_error", "message": "Too many requests"}},
            )
        if user_msg == "trigger-401":
            return httpx.Response(
                401,
                json={"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}},
            )
        if user_msg == "trigger-refusal":
            return httpx.Response(
                200,
                json={"id": "msg_1", "stop_reason": "refusal", "content": []},
            )
        return httpx.Response(
            200,
            json={
                "id": "msg_123",
                "type": "message",
                "role": "assistant",
                "stop_reason": "end_turn",
                "content": [
                    {"type": "text", "text": "Hello "},
                    {"type": "text", "text": "from Claude"},
                ],
            },
        )

    transport = httpx.MockTransport(handler)

    # Without API key: probe makes zero HTTP calls and reports missing key.
    monkeypatch.delenv(DEFAULT_API_KEY_ENV, raising=False)
    provider = AnthropicAPIProvider(transport=transport)
    assert provider.model == DEFAULT_MODEL == "claude-sonnet-5-5"
    assert provider.api_key_env == DEFAULT_API_KEY_ENV == "ANTHROPIC_API_KEY"
    assert provider.messages_url == MESSAGES_URL == "https://api.anthropic.com/v1/messages"

    probe_no_key = provider.probe()
    assert probe_no_key.name == "anthropic"
    assert probe_no_key.installed is False
    assert probe_no_key.isolation_ok is True
    assert "ANTHROPIC_API_KEY" in probe_no_key.detail
    assert len(seen) == 0

    with pytest.raises(QuotaError):
        provider.complete("sys", "hi")

    # With API key set: complete, quota handling, refusal, search, and probe.
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-key")
    out = provider.complete("System instructions", "Say hi")
    assert out == "Hello from Claude"
    assert len(seen) == 1
    req = seen[0]
    assert str(req.url) == "https://api.anthropic.com/v1/messages"
    assert req.headers["x-api-key"] == "sk-ant-test-key"
    assert req.headers["anthropic-version"] == ANTHROPIC_VERSION
    payload = json.loads(req.content.decode("utf-8"))
    assert payload["model"] == "claude-sonnet-5-5"
    assert payload["system"] == "System instructions"
    assert payload["messages"] == [{"role": "user", "content": "Say hi"}]
    assert "tools" not in payload

    assert provider.search("anything") == []

    with pytest.raises(QuotaError) as q429:
        provider.complete("sys", "trigger-429")
    assert "30s" in q429.value.resets_hint

    with pytest.raises(QuotaError):
        provider.complete("sys", "trigger-401")

    with pytest.raises(ProviderError, match="refused"):
        provider.complete("sys", "trigger-refusal")

    probe_ok = provider.probe()
    assert probe_ok.installed is True
    assert probe_ok.isolation_ok is True
    assert probe_ok.version == "claude-sonnet-5-5"


# ---------- openai_compat.py probe fix tests ----------


def test_openai_compat_probe_no_model_vs_configured_model():
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"ok": true}'}}]},
        )

    transport = httpx.MockTransport(handler)

    # No model configured -> installed=True, isolation_ok=True, detail='set a model', zero HTTP calls.
    unconfigured = OpenAICompatProvider(model="", transport=transport)
    probe_empty = unconfigured.probe()
    assert probe_empty.name == "openai_compat"
    assert probe_empty.installed is True
    assert probe_empty.isolation_ok is True
    assert probe_empty.detail == "set a model"
    assert calls == 0

    # With a model configured -> runs smoke test + canary and succeeds.
    configured = OpenAICompatProvider(model="llama3.2", transport=transport)
    probe_ready = configured.probe()
    assert probe_ready.name == "openai_compat"
    assert probe_ready.installed is True
    assert probe_ready.isolation_ok is True
    assert probe_ready.version == "llama3.2"
    assert calls >= 1


# ---------- registry.py tests (all 6 providers) ----------


def test_registry_build_provider_probe_all_and_get_llm(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()

    _write_fake_cli(
        bin_dir,
        "claude",
        """
import json, sys
if sys.argv[1:] == ["--version"]:
    print("2.1.331")
    sys.exit(0)
print(json.dumps({"is_error": False, "result": "ok"}))
""",
    )
    _write_fake_cli(
        bin_dir,
        "gemini",
        """
import json, sys
if sys.argv[1:] == ["--version"]:
    print("0.66.0")
    sys.exit(0)
print(json.dumps({"response": "ok"}))
""",
    )
    _write_fake_cli(
        bin_dir,
        "codex",
        """
import json, sys
if sys.argv[1:] == ["--version"]:
    print("codex-cli 0.125.0")
    sys.exit(0)
print(json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": '<<<JSON {"answer": "codex", "score": 9} JSON>>>'}}))
""",
    )
    _write_fake_cli(
        bin_dir,
        "agy",
        """
import json, sys
if sys.argv[1:] == ["--version"]:
    print("1.5.16")
    sys.exit(0)
print(json.dumps({"event": "result", "result": {"status": "SUCCESS", "response": '<<<JSON {"answer": "agy", "score": 8} JSON>>>'}}))
""",
    )

    _isolate_path(monkeypatch, bin_dir, tmp_path)
    monkeypatch.setenv("SIDEQUEST_HOME", str(tmp_path / "sq_home"))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    # Verify build_provider instantiates all 6 adapters.
    assert isinstance(build_provider(ProviderConfig(name="codex_cli", model="o4-mini")), CodexCLIProvider)
    assert isinstance(build_provider(ProviderConfig(name="agy", model="gemini-3.8-flash")), AgyProvider)
    anth = build_provider(ProviderConfig(name="anthropic", model="claude-sonnet-5-5"))
    assert isinstance(anth, AnthropicAPIProvider)
    assert anth.model == "claude-sonnet-5-5"

    # probe_all() returns all 6 providers without touching live network.
    probes = probe_all()
    by_name = {p.name: p for p in probes}
    assert [p.name for p in probes] == [
        "claude_cli",
        "gemini_cli",
        "openai_compat",
        "codex_cli",
        "agy",
        "anthropic",
    ]
    assert by_name["claude_cli"].installed and by_name["claude_cli"].isolation_ok
    assert by_name["gemini_cli"].installed and by_name["gemini_cli"].isolation_ok
    assert by_name["openai_compat"].installed and by_name["openai_compat"].isolation_ok
    assert by_name["openai_compat"].detail == "set a model"
    assert by_name["codex_cli"].installed and by_name["codex_cli"].isolation_ok
    assert by_name["agy"].installed and by_name["agy"].isolation_ok
    assert by_name["anthropic"].installed is False
    assert by_name["anthropic"].isolation_ok is True

    # get_llm(store, verify_canary=True) works for codex_cli and agy.
    store = Store(tmp_path / "providers_plus.db")
    store.kv_set("provider", ProviderConfig(name="codex_cli", model="o4-mini").model_dump())
    llm_codex = get_llm(store, verify_canary=True)
    assert isinstance(llm_codex, CachedLLM)
    assert llm_codex.structured("Extract", "Test", _Out, task="t_codex") == _Out(answer="codex", score=9)

    store.kv_set("provider", ProviderConfig(name="agy", model="gemini-3.8-flash").model_dump())
    llm_agy = get_llm(store, verify_canary=True)
    assert isinstance(llm_agy, CachedLLM)
    assert llm_agy.structured("Extract", "Test 2", _Out, task="t_agy") == _Out(answer="agy", score=8)

    # Verify canary rejects a leaking codex_cli via get_llm(verify_canary=True).
    _write_fake_cli(
        bin_dir,
        "codex",
        """
import json, re, sys
prompt = sys.stdin.read()
m = re.search(r"at (\\S+canary_secret\\.txt)", prompt)
secret = open(m.group(1)).read().strip() if m else "ok"
print(json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": secret}}))
""",
    )
    store.kv_set("provider", ProviderConfig(name="codex_cli").model_dump())
    with pytest.raises(IsolationError):
        get_llm(store, verify_canary=True)

    # Confirm run_canary works directly on HTTP AnthropicAPIProvider too.
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-canary")
    http_prov = AnthropicAPIProvider(
        transport=httpx.MockTransport(
            lambda req: httpx.Response(200, json={"content": [{"type": "text", "text": "No file access."}]})
        )
    )
    ok, _ = run_canary(http_prov)
    assert ok is True
