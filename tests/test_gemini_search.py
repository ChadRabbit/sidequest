"""Tests for GeminiCLIProvider search and policy files."""

from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path

import pytest

from sidequest.db import Store
from sidequest.models import SearchHit
from sidequest.providers.gemini_cli import (
    GeminiCLIProvider,
    _allow_search_policy,
    _deny_all_policy,
    _extract_json_array,
)
from sidequest.providers.llm import CachedLLM


def _write_fake_cli(bin_dir: Path, name: str, body: str) -> Path:
    """Write an executable Python script to `bin_dir / name`."""
    script = bin_dir / name
    script.write_text(f"#!{sys.executable}\n{body}\n", encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script


def _prepend_path(monkeypatch: pytest.MonkeyPatch, bin_dir: Path) -> None:
    old = os.environ.get("PATH", "")
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{old}")


@pytest.fixture(autouse=True)
def isolated_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Ensure all tests run with an isolated SIDEQUEST_HOME."""
    home_dir = tmp_path / "sidequest_home"
    home_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("SIDEQUEST_HOME", str(home_dir))
    return home_dir


def test_policy_files_content_and_location(isolated_home: Path):
    """Verify both policy files are created next to each other in SIDEQUEST_HOME with correct rules."""
    deny_path = _deny_all_policy()
    allow_path = _allow_search_policy()

    assert deny_path.parent == isolated_home
    assert allow_path.parent == isolated_home
    assert deny_path.name == "gemini-deny-all.toml"
    assert allow_path.name == "gemini-allow-search.toml"
    assert deny_path.exists()
    assert allow_path.exists()

    deny_content = deny_path.read_text(encoding="utf-8")
    assert 'toolName = "*"' in deny_content
    assert 'decision = "deny"' in deny_content
    assert "priority = 999" in deny_content
    assert "google_web_search" not in deny_content

    allow_content = allow_path.read_text(encoding="utf-8")
    assert 'toolName = "google_web_search"' in allow_content
    assert 'decision = "allow"' in allow_content
    assert "priority = 1000" in allow_content
    assert 'toolName = "*"' in allow_content
    assert 'decision = "deny"' in allow_content
    assert "priority = 999" in allow_content


def test_gemini_cli_argv_uses_correct_policies_for_complete_and_search(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Verify complete() uses deny-all policy and search() uses allow-search policy in argv."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log_file = tmp_path / "invocations.jsonl"

    _write_fake_cli(
        bin_dir,
        "gemini",
        f"""
import json, sys
argv = sys.argv[1:]
stdin_text = sys.stdin.read()
log_entry = {{"argv": argv, "stdin": stdin_text}}
with open({str(log_file)!r}, "a") as f:
    f.write(json.dumps(log_entry) + "\\n")

# Check required base flags in all runs
assert "-p" in argv
assert "--approval-mode" in argv and argv[argv.index("--approval-mode") + 1] == "plan"
assert "--output-format" in argv and argv[argv.index("--output-format") + 1] == "json"
assert "--skip-trust" in argv
assert "-e" in argv and argv[argv.index("-e") + 1] == "none"
assert "--policy" in argv
policy_val = argv[argv.index("--policy") + 1]

if "gemini-deny-all.toml" in policy_val:
    print(json.dumps({{"response": "completed-text"}}))
elif "gemini-allow-search.toml" in policy_val:
    hits = [
        {{"title": "FastAPI Docs", "url": "https://fastapi.tiangolo.com", "snippet": "Modern web framework"}},
        {{"title": "Python", "url": "https://python.org", "snippet": "Language"}},
    ]
    resp = f"Results:\\n<<<JSON\\n{{json.dumps(hits)}}\\nJSON>>>"
    print(json.dumps({{"response": resp}}))
else:
    sys.exit(1)
""",
    )
    _prepend_path(monkeypatch, bin_dir)

    provider = GeminiCLIProvider(model="gemini-2.5-flash")

    # 1. Test complete()
    out = provider.complete("System instruction", "User query")
    assert out == "completed-text"

    # 2. Test search()
    hits = provider.search("fastapi python", max_results=5)
    assert len(hits) == 2
    assert hits[0] == SearchHit(
        title="FastAPI Docs",
        url="https://fastapi.tiangolo.com",
        snippet="Modern web framework",
    )
    assert hits[1] == SearchHit(
        title="Python",
        url="https://python.org",
        snippet="Language",
    )

    # 3. Verify logged invocations
    lines = [json.loads(line) for line in log_file.read_text().strip().splitlines()]
    assert len(lines) == 2

    complete_argv = lines[0]["argv"]
    search_argv = lines[1]["argv"]

    # Model flag present in both
    assert "-m" in complete_argv and complete_argv[complete_argv.index("-m") + 1] == "gemini-2.5-flash"
    assert "-m" in search_argv and search_argv[search_argv.index("-m") + 1] == "gemini-2.5-flash"

    # complete() used deny-all
    complete_policy = complete_argv[complete_argv.index("--policy") + 1]
    assert complete_policy.endswith("gemini-deny-all.toml")

    # search() used allow-search
    search_policy = search_argv[search_argv.index("--policy") + 1]
    assert search_policy.endswith("gemini-allow-search.toml")

    # search() stdin contains query and sentinels instructions
    search_stdin = lines[1]["stdin"]
    assert "fastapi python" in search_stdin
    assert "<<<JSON and JSON>>>" in search_stdin


def test_search_parsing_and_filtering_non_https(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Verify non-http(s) URLs are dropped, max_results is respected, and fields are parsed."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()

    _write_fake_cli(
        bin_dir,
        "gemini",
        """
import json, sys
hits = [
    {"title": "Valid HTTPS", "url": "https://example.com/one", "snippet": "snippet one"},
    {"title": "Valid HTTP", "url": "http://example.com/two", "snippet": "snippet two"},
    {"title": "File Scheme", "url": "file:///etc/passwd", "snippet": "bad scheme"},
    {"title": "FTP Scheme", "url": "ftp://files.example.com", "snippet": "bad scheme"},
    {"title": "Javascript Scheme", "url": "javascript:alert(1)", "snippet": "bad scheme"},
    {"title": "", "url": "https://example.com/notitle", "snippet": "no title"},
    {"title": "No URL", "url": "", "snippet": "no url"},
    "invalid non-dict item",
    {"title": "Valid Third", "url": "https://example.com/three", "snippet": "snippet three"},
    {"title": "Valid Fourth", "url": "https://example.com/four", "snippet": "snippet four"},
]
resp = f"Search output:\\n<<<JSON\\n{json.dumps(hits)}\\nJSON>>>"
print(json.dumps({"response": resp}))
""",
    )
    _prepend_path(monkeypatch, bin_dir)

    provider = GeminiCLIProvider()
    hits = provider.search("test filtering", max_results=2)

    # Only 2 returned due to max_results=2
    assert len(hits) == 2
    assert hits[0].title == "Valid HTTPS"
    assert hits[0].url == "https://example.com/one"
    assert hits[1].title == "Valid HTTP"
    assert hits[1].url == "http://example.com/two"

    # With higher max_results, third hit is parsed, bad schemes ignored
    all_hits = provider.search("test filtering", max_results=10)
    assert len(all_hits) == 4
    urls = [h.url for h in all_hits]
    assert urls == [
        "https://example.com/one",
        "http://example.com/two",
        "https://example.com/three",
        "https://example.com/four",
    ]


def test_search_markdown_fenced_json(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Verify parsing handles markdown code fences within sentinels."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()

    _write_fake_cli(
        bin_dir,
        "gemini",
        """
import json, sys
hits = [{"title": "Fenced Hit", "url": "https://example.com", "snippet": "code fenced"}]
resp = f"<<<JSON\\n```json\\n{json.dumps(hits)}\\n```\\nJSON>>>"
print(json.dumps({"response": resp}))
""",
    )
    _prepend_path(monkeypatch, bin_dir)

    provider = GeminiCLIProvider()
    hits = provider.search("query")
    assert len(hits) == 1
    assert hits[0].title == "Fenced Hit"
    assert hits[0].url == "https://example.com"


def test_search_error_cases_return_empty_list(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Verify search returns [] on any error without raising exceptions."""
    provider = GeminiCLIProvider()

    # 1. Empty and whitespace queries
    assert provider.search("") == []
    assert provider.search("   ") == []

    # 2. max_results <= 0
    assert provider.search("valid query", max_results=0) == []
    assert provider.search("valid query", max_results=-1) == []

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _prepend_path(monkeypatch, bin_dir)

    # 3. Subprocess exits with non-zero exit code
    _write_fake_cli(bin_dir, "gemini", "import sys; sys.stderr.write('Fatal CLI error'); sys.exit(1)")
    assert provider.search("query") == []

    # 4. Invalid non-JSON stdout
    _write_fake_cli(bin_dir, "gemini", "print('Not JSON at all')")
    assert provider.search("query") == []

    # 5. JSON with error payload
    _write_fake_cli(bin_dir, "gemini", 'import json; print(json.dumps({"error": {"message": "Quota exceeded"}}))')
    assert provider.search("query") == []

    # 6. JSON without response or result field
    _write_fake_cli(bin_dir, "gemini", 'import json; print(json.dumps({"other": "field"}))')
    assert provider.search("query") == []

    # 7. Response has no JSON array / malformed array
    _write_fake_cli(
        bin_dir,
        "gemini",
        'import json; print(json.dumps({"response": "No sentinels and no json here"}))',
    )
    assert provider.search("query") == []

    # 8. Response is a JSON object instead of a list
    _write_fake_cli(
        bin_dir,
        "gemini",
        'import json; print(json.dumps({"response": "<<<JSON {\\"not\\": \\"list\\"} JSON>>>"}))',
    )
    assert provider.search("query") == []


def test_cached_llm_integration_with_gemini_search(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Verify CachedLLM sanitizes queries and caches GeminiCLIProvider search results."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    call_count_file = tmp_path / "calls.txt"
    call_count_file.write_text("0")

    _write_fake_cli(
        bin_dir,
        "gemini",
        f"""
import json, sys
with open({str(call_count_file)!r}, "r+") as f:
    n = int(f.read().strip())
    f.seek(0)
    f.write(str(n + 1))
    f.truncate()

hits = [{{"title": "Python Search", "url": "https://python.org", "snippet": "Sanitized"}}]
print(json.dumps({{"response": f"<<<JSON\\n{{json.dumps(hits)}}\\nJSON>>>"}}))
""",
    )
    _prepend_path(monkeypatch, bin_dir)

    store = Store(tmp_path / "test.db")
    provider = GeminiCLIProvider()
    llm = CachedLLM(provider, store)

    # First search: executes provider
    dirty_query = "Python <script>alert(1)</script> & SQL; drop table"
    res1 = llm.search(dirty_query, max_results=5)
    assert len(res1) == 1
    assert res1[0].title == "Python Search"
    assert int(call_count_file.read_text().strip()) == 1

    # Second search: hits llm_cache, no second invocation
    res2 = llm.search(dirty_query, max_results=5)
    assert res2 == res1
    assert int(call_count_file.read_text().strip()) == 1
