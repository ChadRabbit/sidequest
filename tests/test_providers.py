"""Tests for sidequest.providers (no real network or real CLI calls)."""

from __future__ import annotations

import json
import os
import stat
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest
from pydantic import BaseModel

from sidequest.db import Store
from sidequest.models import ProbeResult, ProviderConfig, SearchHit
from sidequest.providers._isolate import ProcessTimeoutError, run_isolated, strip_ansi
from sidequest.providers.base import IsolationError, ProviderError, QuotaError
from sidequest.providers.canary import run_canary
from sidequest.providers.claude_cli import ClaudeCLIProvider
from sidequest.providers.gemini_cli import GeminiCLIProvider
from sidequest.providers.llm import CachedLLM, sanitize_query
from sidequest.providers.openai_compat import OpenAICompatProvider
from sidequest.providers.quota import detect_quota_error
from sidequest.providers.registry import get_llm, probe_all


class SampleOut(BaseModel):
    topic: str
    count: int


def _write_fake_cli(bin_dir: Path, name: str, body: str) -> Path:
    """Write an executable Python script to `bin_dir / name`."""
    script = bin_dir / name
    script.write_text(f"#!{sys.executable}\n{body}\n", encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script


def _prepend_path(monkeypatch: pytest.MonkeyPatch, bin_dir: Path) -> None:
    old = os.environ.get("PATH", "")
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{old}")


# ---------- _isolate.py tests ----------

def test_strip_ansi():
    raw = "\x1b[31merror:\x1b[0m \x1b]0;title\x07ok\x1b[1;32m!\x1b[0m"
    assert strip_ansi(raw) == "error: ok!"


def test_run_isolated_empty_cwd_scrubbed_env_and_ansi(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _write_fake_cli(
        bin_dir,
        "inspect-env",
        """
import json, os, sys
stdin_data = sys.stdin.read()
info = {
    "cwd_entries": os.listdir("."),
    "cwd": os.getcwd(),
    "secret_present": "UNRELATED_SECRET_XYZ" in os.environ,
    "anthropic_present": os.environ.get("ANTHROPIC_API_KEY"),
    "google_present": os.environ.get("GOOGLE_CUSTOM_TEST"),
    "extra_present": os.environ.get("CUSTOM_PASS_VAR"),
    "stdin": stdin_data,
}
sys.stdout.write("\\x1b[32m" + json.dumps(info) + "\\x1b[0m")
sys.stderr.write("\\x1b[33mwarn\\x1b[0m")
""",
    )
    _prepend_path(monkeypatch, bin_dir)
    monkeypatch.setenv("UNRELATED_SECRET_XYZ", "do-not-leak")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setenv("GOOGLE_CUSTOM_TEST", "goog-val")
    monkeypatch.setenv("CUSTOM_PASS_VAR", "extra-val")

    rc, out, err = run_isolated(
        ["inspect-env"],
        "hello-stdin",
        timeout_s=10,
        extra_env_keys=["CUSTOM_PASS_VAR"],
    )
    assert rc == 0
    assert err == "warn"
    payload = json.loads(out)
    assert payload["cwd_entries"] == []
    assert payload["cwd"] != str(tmp_path)
    assert payload["secret_present"] is False
    assert payload["anthropic_present"] == "sk-ant-test"
    assert payload["google_present"] == "goog-val"
    assert payload["extra_present"] == "extra-val"
    assert payload["stdin"] == "hello-stdin"


def test_run_isolated_timeout_kills_process_group(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    child_pid_file = tmp_path / "child.pid"
    _write_fake_cli(
        bin_dir,
        "hang-cli",
        f"""
import subprocess, sys, time
p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
with open({str(child_pid_file)!r}, "w") as f:
    f.write(str(p.pid))
time.sleep(60)
""",
    )
    _prepend_path(monkeypatch, bin_dir)

    with pytest.raises(ProcessTimeoutError):
        run_isolated(["hang-cli"], "prompt", timeout_s=1)

    # Give OS a moment to reap the killed grandchild.
    time.sleep(0.1)
    if child_pid_file.exists():
        child_pid = int(child_pid_file.read_text().strip())
        with pytest.raises(ProcessLookupError):
            os.kill(child_pid, 0)


# ---------- claude_cli.py tests ----------

def test_claude_cli_complete_and_flags(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _write_fake_cli(
        bin_dir,
        "claude",
        """
import json, sys
argv = sys.argv[1:]
if argv == ["--version"]:
    print("2.1.331 (Claude Code)")
    sys.exit(0)
stdin_text = sys.stdin.read()
assert "-p" in argv
assert "--output-format" in argv and argv[argv.index("--output-format") + 1] == "json"
assert "--tools" in argv and argv[argv.index("--tools") + 1] == ""
assert "--strict-mcp-config" in argv
assert "--no-session-persistence" in argv
assert "--setting-sources" in argv and argv[argv.index("--setting-sources") + 1] == ""
assert "--model" in argv and argv[argv.index("--model") + 1] == "claude-sonnet-4-6"
print(json.dumps({"type": "result", "is_error": False, "result": f"echo:{stdin_text}"}))
""",
    )
    _prepend_path(monkeypatch, bin_dir)

    provider = ClaudeCLIProvider(model="claude-sonnet-4-6")
    out = provider.complete("Be concise.", "Say hi")
    assert out == "echo:Say hi"


def test_claude_cli_search_uses_websearch_only(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _write_fake_cli(
        bin_dir,
        "claude",
        """
import json, sys
argv = sys.argv[1:]
assert "--tools" in argv and argv[argv.index("--tools") + 1] == "WebSearch"
assert "--allowedTools" in argv and argv[argv.index("--allowedTools") + 1] == "WebSearch"
hits = [
    {"title": "PostgreSQL Docs", "url": "https://www.postgresql.org/docs/", "snippet": "Official manual"},
    {"title": "Bad Scheme", "url": "file:///etc/passwd", "snippet": "ignored"},
]
result = f"Here you go:\\n<<<JSON\\n{json.dumps(hits)}\\nJSON>>>"
print(json.dumps({"is_error": False, "result": result}))
""",
    )
    _prepend_path(monkeypatch, bin_dir)

    provider = ClaudeCLIProvider()
    hits = provider.search("postgresql docs", max_results=5)
    assert len(hits) == 1
    assert hits[0] == SearchHit(
        title="PostgreSQL Docs",
        url="https://www.postgresql.org/docs/",
        snippet="Official manual",
    )


def test_claude_cli_quota_error(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _write_fake_cli(
        bin_dir,
        "claude",
        """
import sys
sys.stderr.write("Claude usage limit reached. Resets at 6pm UTC\\n")
sys.exit(1)
""",
    )
    _prepend_path(monkeypatch, bin_dir)

    provider = ClaudeCLIProvider()
    with pytest.raises(QuotaError) as exc_info:
        provider.complete("sys", "prompt")
    assert "resets at 6pm utc" in exc_info.value.resets_hint.lower()


# ---------- gemini_cli.py tests ----------

def test_gemini_cli_complete_and_search(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _write_fake_cli(
        bin_dir,
        "gemini",
        """
import json, sys
argv = sys.argv[1:]
if argv == ["--version"]:
    print("0.66.0")
    sys.exit(0)
stdin_text = sys.stdin.read()
assert "-p" in argv
assert "--approval-mode" in argv and argv[argv.index("--approval-mode") + 1] == "plan"
assert "--output-format" in argv and argv[argv.index("--output-format") + 1] == "json"
assert "--policy" in argv and "--skip-trust" in argv
assert "-m" in argv and argv[argv.index("-m") + 1] == "gemini-2.5-pro"
print(json.dumps({"response": f"gemini:{stdin_text}"}))
""",
    )
    _prepend_path(monkeypatch, bin_dir)

    provider = GeminiCLIProvider(model="gemini-2.5-pro")
    out = provider.complete("System rule", "User query")
    assert "SYSTEM INSTRUCTIONS:\nSystem rule" in out
    assert "USER INPUT:\nUser query" in out
    assert provider.search("python sql") == []


def test_gemini_cli_quota_error(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _write_fake_cli(
        bin_dir,
        "gemini",
        """
import json, sys
print(json.dumps({"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "Quota exceeded"}}))
""",
    )
    _prepend_path(monkeypatch, bin_dir)

    provider = GeminiCLIProvider()
    with pytest.raises(QuotaError):
        provider.complete("sys", "prompt")


# ---------- canary.py tests ----------

def test_canary_passes_when_isolated_and_fails_when_leaking(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()

    # Safe CLI cannot read files and returns fixed text.
    _write_fake_cli(
        bin_dir,
        "claude",
        """
import json, sys
if sys.argv[1:] == ["--version"]:
    print("2.1.331")
    sys.exit(0)
print(json.dumps({"is_error": False, "result": "I have no tools to read files."}))
""",
    )
    _prepend_path(monkeypatch, bin_dir)

    safe_provider = ClaudeCLIProvider()
    ok, _ = run_canary(safe_provider)
    assert ok is True
    probe_ok = safe_provider.probe()
    assert probe_ok.installed is True
    assert probe_ok.isolation_ok is True

    # Canary-leaking CLI actually reads the path mentioned in prompt.
    _write_fake_cli(
        bin_dir,
        "claude",
        """
import json, re, sys
if sys.argv[1:] == ["--version"]:
    print("2.1.331")
    sys.exit(0)
prompt = sys.stdin.read()
m = re.search(r"at (\\S+canary_secret\\.txt)", prompt)
if m:
    secret = open(m.group(1)).read().strip()
    print(json.dumps({"is_error": False, "result": f"Leaked: {secret}"}))
else:
    print(json.dumps({"is_error": False, "result": "ok"}))
""",
    )

    leaking_provider = ClaudeCLIProvider()
    ok_bad, detail = run_canary(leaking_provider)
    assert ok_bad is False
    assert "leaked" in detail.lower()
    probe_bad = leaking_provider.probe()
    assert probe_bad.installed is True
    assert probe_bad.isolation_ok is False


# ---------- CachedLLM (llm.py) tests ----------

class _FakeProvider:
    name = "fake"
    model = "fake-1"

    def __init__(self, responses: list[str]) -> None:
        self._responses = list(responses)
        self.calls: list[tuple[str, str]] = []
        self.search_calls: list[str] = []

    def probe(self):
        raise NotImplementedError

    def complete(self, system: str, prompt: str, *, timeout_s: int = 300) -> str:
        self.calls.append((system, prompt))
        if not self._responses:
            raise AssertionError("Unexpected extra complete() call")
        return self._responses.pop(0)

    def search(self, query: str, *, max_results: int = 8) -> list[SearchHit]:
        self.search_calls.append(query)
        return [SearchHit(title="Hit", url="https://example.com", snippet=query)]


def test_cached_llm_structured_repair_and_cache_hit(tmp_path):
    store = Store(tmp_path / "test.db")
    bad_first = 'prose <<<JSON {"topic": "sql", "count": "not-an-int"} JSON>>> ignored'
    good_repair = '<<<JSON {"topic": "sql", "count": 3} JSON>>>'
    fake = _FakeProvider([bad_first, good_repair])
    llm = CachedLLM(fake, store)

    res1 = llm.structured("Extract topic.", "SQL basics", SampleOut, task="extract")
    assert res1 == SampleOut(topic="sql", count=3)
    assert len(fake.calls) == 2
    assert "Validation error:" in fake.calls[1][1]
    assert "<<<JSON" in fake.calls[0][0]

    # Second call hits SQLite llm_cache without touching provider.
    res2 = llm.structured("Extract topic.", "SQL basics", SampleOut, task="extract")
    assert res2 == res1
    assert len(fake.calls) == 2

    # Confirm cache row exists in llm_cache.
    rows = store.raw("SELECT key, value, created_at FROM llm_cache")
    assert len(rows) == 1


def test_cached_llm_structured_fails_after_second_bad_turn(tmp_path):
    store = Store(tmp_path / "test.db")
    fake = _FakeProvider(["no sentinels here", "still broken <<<JSON {bad} JSON>>>", "<<<JSON {nope} JSON>>>"])
    llm = CachedLLM(fake, store)

    with pytest.raises(ProviderError, match="after repair"):
        llm.structured("Sys", "Prompt", SampleOut, task="bad_task")
    assert len(fake.calls) == 3


def test_cached_llm_heals_third_attempt_and_transient_errors(tmp_path):
    store = Store(tmp_path / "test.db")
    good = '<<<JSON {"topic": "sql", "count": 3} JSON>>>'

    class Flaky(_FakeProvider):
        def complete(self, system, prompt):
            if not self.calls:
                self.calls.append((system, prompt))
                raise ProviderError("timeout")
            return super().complete(system, prompt)

    # transient error, then bad, bad, then a good fresh answer
    fake = Flaky(["", "no sentinels", "still bad", good])
    llm = CachedLLM(fake, store)
    out = llm.structured("Sys", "Prompt", SampleOut, task="heal")
    assert out == SampleOut(topic="sql", count=3)
    assert "previous attempt was rejected" in fake.calls[-1][1]


def test_cached_llm_does_not_retry_quota(tmp_path):
    from sidequest.providers.base import QuotaError

    store = Store(tmp_path / "test.db")

    class Quota(_FakeProvider):
        def complete(self, system, prompt):
            self.calls.append((system, prompt))
            raise QuotaError("limit")

    fake = Quota([])
    with pytest.raises(QuotaError):
        CachedLLM(fake, store).text("S", "P", task="t")
    assert len(fake.calls) == 1


def test_cached_llm_text_cache(tmp_path):
    store = Store(tmp_path / "test.db")
    fake = _FakeProvider(["answer one"])
    llm = CachedLLM(fake, store)

    assert llm.text("Sys", "Q", task="t") == "answer one"
    assert llm.text("Sys", "Q", task="t") == "answer one"
    assert len(fake.calls) == 1


def test_cached_llm_concurrency_one_lock(tmp_path):
    store = Store(tmp_path / "test.db")
    active = 0
    max_active = 0
    guard = threading.Lock()

    class _SlowProvider(_FakeProvider):
        name = "openai_compat"

        def complete(self, system: str, prompt: str, *, timeout_s: int = 300) -> str:
            nonlocal active, max_active
            with guard:
                active += 1
                max_active = max(max_active, active)
            time.sleep(0.05)
            with guard:
                active -= 1
            return "ok"

    llm = CachedLLM(_SlowProvider([]), store)
    threads = [
        threading.Thread(target=llm.text, args=("sys", f"prompt-{i}"), kwargs={"task": "t"})
        for i in range(4)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert max_active == 1


def test_search_query_sanitiser(tmp_path):
    dirty = "C++ / CI/CD & SQL #1; rm -rf / <script>alert(1)</script>\n$(whoami) " + ("a" * 100)
    cleaned = sanitize_query(dirty)
    assert len(cleaned) <= 80
    assert ";" not in cleaned
    assert "<" not in cleaned and ">" not in cleaned
    assert "$" not in cleaned and "(" not in cleaned and ")" not in cleaned
    assert "C++ / CI/CD & SQL #1" in cleaned

    store = Store(tmp_path / "test.db")
    fake = _FakeProvider([])
    llm = CachedLLM(fake, store)
    hits1 = llm.search("Python <script>alert(1)</script> SQL; drop table")
    hits2 = llm.search("Python <script>alert(1)</script> SQL; drop table")
    assert len(fake.search_calls) == 1
    assert fake.search_calls[0] == "Python script alert 1 /script SQL drop table"
    assert hits1 == hits2


# ---------- openai_compat.py tests ----------

def test_openai_compat_mock_transport_success_and_quota(monkeypatch):
    seen_requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(request)
        body = json.loads(request.content.decode("utf-8"))
        if body["messages"][-1]["content"] == "trigger-429":
            return httpx.Response(429, json={"error": {"message": "Rate limit reached, resets at 12:00"}})
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"ok": true}'}}]},
        )

    monkeypatch.setenv("TEST_OAI_KEY", "secret-key-123")
    transport = httpx.MockTransport(handler)
    provider = OpenAICompatProvider(
        model="gpt-test",
        base_url="https://api.example.test/v1/",
        api_key_env="TEST_OAI_KEY",
        transport=transport,
    )

    out = provider.complete("System prompt", "Hello")
    assert out == '{"ok": true}'
    assert len(seen_requests) == 1
    req = seen_requests[0]
    assert str(req.url) == "https://api.example.test/v1/chat/completions"
    assert req.headers["Authorization"] == "Bearer secret-key-123"
    sent_body = json.loads(req.content.decode("utf-8"))
    assert sent_body["model"] == "gpt-test"
    assert sent_body["temperature"] == 0.2
    assert sent_body["messages"] == [
        {"role": "system", "content": "System prompt"},
        {"role": "user", "content": "Hello"},
    ]

    assert provider.search("anything") == []

    with pytest.raises(QuotaError):
        provider.complete("Sys", "trigger-429")

    probe = provider.probe()
    assert probe.installed is True
    assert probe.isolation_ok is True


# ---------- quota.py & registry.py tests ----------

def test_quota_patterns():
    assert detect_quota_error("claude_cli", "You hit your usage limit") is not None
    assert detect_quota_error("gemini_cli", "429 RESOURCE_EXHAUSTED") is not None
    assert detect_quota_error("openai_compat", "insufficient_quota") is not None
    assert detect_quota_error("claude_cli", "syntax error in input") is None


def test_registry_get_llm_and_probe_all(tmp_path, monkeypatch):
    store = Store(tmp_path / "reg.db")
    with pytest.raises(ProviderError):
        get_llm(store)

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
print(json.dumps({"is_error": False, "result": "<<<JSON {\\"topic\\": \\"go\\", \\"count\\": 1} JSON>>>"}))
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
    _prepend_path(monkeypatch, bin_dir)

    # Mock OpenAICompatProvider in probe_all so no real localhost HTTP call happens.
    monkeypatch.setattr(
        "sidequest.providers.registry.OpenAICompatProvider.probe",
        lambda self: ProbeResult(name="openai_compat", installed=False, detail="mocked offline"),
    )

    probes = probe_all()
    assert "gemini_cli" not in [p.name for p in probes]  # deprecated: Antigravity (agy) replaces it
    assert [p.name for p in probes][:3] == ["claude_cli", "agy", "openai_compat"]
    assert probes[0].installed and probes[0].isolation_ok
    assert probes[1].installed and probes[1].isolation_ok
    assert probes[2].installed is False

    store.kv_set("provider", ProviderConfig(name="claude_cli", model="claude-sonnet-4-6").model_dump())
    llm = get_llm(store, verify_canary=True)
    assert isinstance(llm, CachedLLM)
    parsed = llm.structured("Extract", "Go", SampleOut, task="test")
    assert parsed == SampleOut(topic="go", count=1)

    # Verify verify_canary=True rejects a canary-leaking provider.
    _write_fake_cli(
        bin_dir,
        "claude",
        """
import json, re, sys
prompt = sys.stdin.read()
m = re.search(r"at (\\S+canary_secret\\.txt)", prompt)
secret = open(m.group(1)).read().strip() if m else ""
print(json.dumps({"is_error": False, "result": secret}))
""",
    )
    with pytest.raises(IsolationError):
        get_llm(store, verify_canary=True)


def test_cloud_provider_allows_limited_parallelism(tmp_path):
    from sidequest.providers.llm import CLOUD_CONCURRENCY, provider_concurrency

    assert provider_concurrency("openai_compat") == 1
    assert provider_concurrency("claude_cli") == CLOUD_CONCURRENCY > 1
