"""Tests for LLM provider fallback chain and Ollama options."""

from __future__ import annotations

import json
import logging
from typing import Any

import httpx
import pytest
from pydantic import BaseModel

from sidequest.config import Settings
from sidequest.llm import (
    DEFAULT_FALLBACK_CHAIN,
    LLM,
    LLMError,
    _is_retriable_error,
)


class DummyOutput(BaseModel):
    reply: str


def test_primary_success_no_fallback(monkeypatch):
    """Primary succeeds on chat and structured; fallback providers are never called."""
    llm = LLM("anthropic", "claude-opus-5-5", settings=Settings())
    calls: list[str] = []

    def fake_anthropic(system, messages, effort, schema):
        calls.append("anthropic")
        if schema:
            return json.dumps({"reply": "from anthropic"})
        return "chat from anthropic"

    def fake_agy(system, prompt, schema):
        calls.append("agy")
        return json.dumps({"reply": "from agy"})

    def fake_ollama(system, messages, schema):
        calls.append("ollama")
        return json.dumps({"reply": "from ollama"})

    monkeypatch.setattr(llm, "_anthropic", fake_anthropic)
    monkeypatch.setattr(llm, "_agy", fake_agy)
    monkeypatch.setattr(llm, "_ollama", fake_ollama)

    chat_res = llm.chat("sys", [{"role": "user", "content": "hi"}])
    assert chat_res == "chat from anthropic"
    assert llm.last_provider == "anthropic:claude-opus-5-5"
    assert calls == ["anthropic"]

    calls.clear()
    struct_res = llm.structured("sys", "tell me something", DummyOutput)
    assert struct_res.reply == "from anthropic"
    assert llm.last_provider == "anthropic:claude-opus-5-5"
    assert calls == ["anthropic"]


def test_fallback_on_rate_limit_and_quota(monkeypatch, caplog):
    """Primary raises 429 or quota exhausted; first fallback succeeds and caplog records it."""
    llm = LLM("anthropic", "claude-opus-5-5", settings=Settings())
    calls: list[str] = []

    # Case 1: 429 rate limit exceeded on chat
    def fake_anthropic_429(system, messages, effort, schema):
        calls.append("anthropic")
        raise LLMError("429 rate limit exceeded")

    def fake_agy(system, prompt, schema):
        calls.append("agy")
        if schema:
            return json.dumps({"reply": "from agy"})
        return "chat from agy"

    def fake_ollama(system, messages, schema):
        calls.append("ollama")
        return "chat from ollama"

    monkeypatch.setattr(llm, "_anthropic", fake_anthropic_429)
    monkeypatch.setattr(llm, "_agy", fake_agy)
    monkeypatch.setattr(llm, "_ollama", fake_ollama)

    with caplog.at_level(logging.INFO, logger="sidequest.llm"):
        res = llm.chat("sys", [{"role": "user", "content": "hello"}])
        assert res == "chat from agy"
        assert llm.last_provider == "agy:gemini-3.8-flash-medium"
        assert calls == ["anthropic", "agy"]
        assert "agy:gemini-3.8-flash-medium" in caplog.text
        assert "429 rate limit exceeded" in caplog.text

    # Case 2: quota exhausted on structured
    calls.clear()
    caplog.clear()

    def fake_anthropic_quota(system, messages, effort, schema):
        calls.append("anthropic")
        raise LLMError("quota exhausted")

    monkeypatch.setattr(llm, "_anthropic", fake_anthropic_quota)

    with caplog.at_level(logging.INFO, logger="sidequest.llm"):
        res_struct = llm.structured("sys", "prompt", DummyOutput)
        assert res_struct.reply == "from agy"
        assert llm.last_provider == "agy:gemini-3.8-flash-medium"
        assert calls == ["anthropic", "agy"]
        assert "agy:gemini-3.8-flash-medium" in caplog.text
        assert "quota exhausted" in caplog.text


def test_fallback_walks_chain_in_order(monkeypatch):
    """Primary fails with timeout, fb1 fails with empty response, fb2 succeeds."""
    llm = LLM("anthropic", "claude-opus-5-5", settings=Settings())
    calls: list[str] = []

    def fake_anthropic(system, messages, effort, schema):
        calls.append("anthropic")
        raise LLMError("connection timeout to anthropic")

    def fake_agy(system, prompt, schema):
        calls.append("agy")
        raise LLMError("empty response")

    def fake_ollama(system, messages, schema):
        calls.append("ollama")
        if schema:
            return json.dumps({"reply": "from ollama"})
        return "chat from ollama"

    monkeypatch.setattr(llm, "_anthropic", fake_anthropic)
    monkeypatch.setattr(llm, "_agy", fake_agy)
    monkeypatch.setattr(llm, "_ollama", fake_ollama)

    # Test chat
    chat_out = llm.chat("sys", [{"role": "user", "content": "hi"}])
    assert chat_out == "chat from ollama"
    assert llm.last_provider == "ollama:qwen2.5:14b"
    assert calls == ["anthropic", "agy", "ollama"]

    # Test structured
    calls.clear()
    struct_out = llm.structured("sys", "prompt", DummyOutput)
    assert struct_out.reply == "from ollama"
    assert llm.last_provider == "ollama:qwen2.5:14b"
    assert calls == ["anthropic", "agy", "ollama"]


def test_all_fallbacks_fail_raises_llm_error(monkeypatch):
    """Primary and every fallback raise retriable LLMError; error details are summarized."""
    llm = LLM("anthropic", "claude-opus-5-5", settings=Settings())
    calls: list[str] = []

    def fake_anthropic(system, messages, effort, schema):
        calls.append("anthropic")
        raise LLMError("503 server error")

    def fake_agy(system, prompt, schema):
        calls.append("agy")
        raise LLMError("timeout connecting")

    def fake_ollama(system, messages, schema):
        calls.append("ollama")
        raise LLMError("connection refused")

    monkeypatch.setattr(llm, "_anthropic", fake_anthropic)
    monkeypatch.setattr(llm, "_agy", fake_agy)
    monkeypatch.setattr(llm, "_ollama", fake_ollama)

    with pytest.raises(LLMError) as exc_info:
        llm.chat("sys", [{"role": "user", "content": "hi"}])

    err_msg = str(exc_info.value)
    assert "503 server error" in err_msg
    assert "fallbacks failed" in err_msg
    assert "agy:gemini-3.8-flash-medium" in err_msg
    assert "timeout connecting" in err_msg
    assert "ollama:qwen2.5:14b" in err_msg
    assert "connection refused" in err_msg
    assert calls == ["anthropic", "agy", "ollama"]


def test_non_retriable_error_does_not_fallback(monkeypatch):
    """Non-retriable LLMError must not trigger fallback and is re-raised immediately."""
    llm = LLM("anthropic", "claude-opus-5-5", settings=Settings())
    calls: list[str] = []

    def fake_anthropic(system, messages, effort, schema):
        calls.append("anthropic")
        raise LLMError("schema validation failed: missing field x", retriable=False)

    def fake_agy(system, prompt, schema):
        calls.append("agy")
        return "{}"

    monkeypatch.setattr(llm, "_anthropic", fake_anthropic)
    monkeypatch.setattr(llm, "_agy", fake_agy)

    with pytest.raises(LLMError) as exc_info:
        llm.structured("sys", "prompt", DummyOutput)

    assert "schema validation failed: missing field x" in str(exc_info.value)
    assert calls == ["anthropic"]

    # Test real Pydantic ValidationError on invalid JSON schema
    # Pydantic v2 includes 'https://errors.pydantic.dev/...' containing 'http',
    # which must NOT trigger fallback chain.
    calls.clear()

    def fake_anthropic_invalid_json(system, messages, effort, schema):
        calls.append("anthropic")
        return json.dumps({"wrong_field": 123})

    monkeypatch.setattr(llm, "_anthropic", fake_anthropic_invalid_json)

    with pytest.raises(LLMError) as exc_info2:
        llm.structured("sys", "prompt", DummyOutput)

    err_str = str(exc_info2.value)
    assert "DummyOutput" in err_str
    assert "Field required" in err_str or "wrong_field" in err_str
    assert calls == ["anthropic"]  # agy was NOT called

    # Test reply with no JSON object containing words that would otherwise trigger retry
    calls.clear()

    def fake_anthropic_no_json(system, messages, effort, schema):
        calls.append("anthropic")
        return "I cannot provide json. Visit http://example.com for info. Network connection down."

    monkeypatch.setattr(llm, "_anthropic", fake_anthropic_no_json)

    with pytest.raises(LLMError) as exc_info3:
        llm.structured("sys", "prompt", DummyOutput)

    assert "no JSON object in reply" in str(exc_info3.value)
    assert calls == ["anthropic"]  # agy was NOT called


def test_custom_and_empty_fallback_chain_from_settings(monkeypatch):
    """Custom fallback chain, empty chain disabling retries, and deduplication of primary."""
    # 1. Custom fallback chain from settings
    settings_custom = Settings({"fallback_chain": ["ollama:qwen3.5:7b"]})
    llm_custom = LLM("anthropic", "claude-opus-5-5", settings=settings_custom)
    assert llm_custom.fallback_chain == ["ollama:qwen3.5:7b"]

    calls: list[str] = []

    def fake_anthropic(system, messages, effort, schema):
        calls.append("anthropic")
        raise LLMError("rate limit 429")

    def fake_ollama(system, messages, schema):
        calls.append("ollama")
        return "custom ollama response"

    def fake_agy(system, prompt, schema):
        calls.append("agy")
        return "agy response"

    monkeypatch.setattr(llm_custom, "_anthropic", fake_anthropic)
    monkeypatch.setattr(llm_custom, "_ollama", fake_ollama)
    monkeypatch.setattr(llm_custom, "_agy", fake_agy)

    res = llm_custom.chat("sys", [{"role": "user", "content": "hi"}])
    assert res == "custom ollama response"
    assert llm_custom.last_provider == "ollama:qwen3.5:7b"
    assert calls == ["anthropic", "ollama"]  # agy was never called

    # 2. Empty fallback chain disables retries
    settings_empty = Settings({"fallback_chain": []})
    llm_empty = LLM("anthropic", "claude-opus-5-5", settings=settings_empty)
    assert llm_empty.fallback_chain == []

    calls.clear()
    monkeypatch.setattr(llm_empty, "_anthropic", fake_anthropic)
    monkeypatch.setattr(llm_empty, "_ollama", fake_ollama)

    with pytest.raises(LLMError) as exc_info:
        llm_empty.chat("sys", [{"role": "user", "content": "hi"}])
    assert "rate limit 429" in str(exc_info.value)
    assert calls == ["anthropic"]

    # 3. Primary matching a chain entry is skipped without duplicate calls
    llm_primary_agy = LLM("agy", "gemini-3.8-flash-medium", settings=Settings())
    calls.clear()

    def fake_agy_fail(system, prompt, schema):
        calls.append("agy")
        raise LLMError("overloaded 529")

    monkeypatch.setattr(llm_primary_agy, "_agy", fake_agy_fail)
    monkeypatch.setattr(llm_primary_agy, "_ollama", fake_ollama)

    res_skip = llm_primary_agy.chat("sys", [{"role": "user", "content": "hi"}])
    assert res_skip == "custom ollama response"
    assert llm_primary_agy.last_provider == "ollama:qwen2.5:14b"
    # agy called only once as primary; not retried as fallback
    assert calls == ["agy", "ollama"]


def test_ollama_sends_think_false(monkeypatch):
    """Verify Ollama payload sends 'think': False and correct model for chat and structured."""
    captured_payloads: list[dict[str, Any]] = []

    def fake_post(url, json=None, timeout=None):
        captured_payloads.append(json)
        # return dummy Ollama chat response
        return httpx.Response(
            200,
            json={
                "message": {
                    "role": "assistant",
                    "content": '{"reply": "ollama reply"}',
                }
            },
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx, "post", fake_post)

    llm = LLM("ollama", "qwen2.5:14b", settings=Settings())

    # 1. Test chat
    chat_res = llm.chat("sys", [{"role": "user", "content": "say hi"}])
    assert '{"reply": "ollama reply"}' in chat_res
    assert len(captured_payloads) == 1
    chat_payload = captured_payloads[0]
    assert chat_payload["think"] is False
    assert chat_payload["model"] == "qwen2.5:14b"
    assert chat_payload["stream"] is False

    # 2. Test structured
    captured_payloads.clear()
    struct_res = llm.structured("sys", "say hi", DummyOutput)
    assert struct_res.reply == "ollama reply"
    assert len(captured_payloads) == 1
    struct_payload = captured_payloads[0]
    assert struct_payload["think"] is False
    assert struct_payload["model"] == "qwen2.5:14b"
    assert struct_payload["stream"] is False
    # 3. Test model name without a colon (e.g. 'llama3') is preserved and not overwritten by default
    captured_payloads.clear()
    llm_untagged = LLM("ollama", "llama3", settings=Settings())
    llm_untagged.chat("sys", [{"role": "user", "content": "say hi"}])
    assert len(captured_payloads) == 1
    assert captured_payloads[0]["model"] == "llama3"


def test_entry_parsing_and_model_tags_with_colons():
    """Verify entry splitting on first colon preserves model tags like qwen2.5:14b."""
    llm = LLM(
        "anthropic",
        "claude-opus-5-5",
        fallback_chain=["ollama:qwen2.5:14b", "ollama:custom:model:tag", "malformed_entry"],
    )
    candidates = llm._get_fallback_candidates()
    assert candidates == [
        ("ollama", "qwen2.5:14b"),
        ("ollama", "custom:model:tag"),
    ]


def test_fallback_chain_string_input():
    """Verify fallback_chain provided as a comma-separated string or single string."""
    llm_single = LLM("anthropic", "claude-opus-5-5", fallback_chain="ollama:qwen2.5:14b")
    assert llm_single.fallback_chain == ["ollama:qwen2.5:14b"]

    llm_multi = LLM(
        "anthropic",
        "claude-opus-5-5",
        fallback_chain="ollama:qwen2.5:14b, agy:gemini-3.8-flash-medium",
    )
    assert llm_multi.fallback_chain == ["ollama:qwen2.5:14b", "agy:gemini-3.8-flash-medium"]


def test_empty_response_triggers_fallback(monkeypatch):
    """Empty or whitespace-only response from provider raises retriable error and falls back."""
    llm = LLM("anthropic", "claude-opus-5-5", settings=Settings())
    calls: list[str] = []

    def fake_anthropic_empty(system, messages, effort, schema):
        calls.append("anthropic")
        return "   "

    def fake_agy(system, prompt, schema):
        calls.append("agy")
        if schema:
            return json.dumps({"reply": "from agy"})
        return "chat from agy"

    monkeypatch.setattr(llm, "_anthropic", fake_anthropic_empty)
    monkeypatch.setattr(llm, "_agy", fake_agy)

    # chat empty
    chat_res = llm.chat("sys", [{"role": "user", "content": "hi"}])
    assert chat_res == "chat from agy"
    assert calls == ["anthropic", "agy"]

    # structured empty
    calls.clear()
    struct_res = llm.structured("sys", "prompt", DummyOutput)
    assert struct_res.reply == "from agy"
    assert calls == ["anthropic", "agy"]


def test_retriable_error_categories():
    """Test _is_retriable_error across all 4 categories and explicit attribute."""
    # 1. Rate limit / overload
    assert _is_retriable_error(LLMError("429 Too Many Requests"))
    assert _is_retriable_error(LLMError("rate_limit exceeded"))
    assert _is_retriable_error(LLMError("system overloaded 529"))
    assert _is_retriable_error(LLMError("request throttled"))

    # 2. Quota / capacity / billing
    assert _is_retriable_error(LLMError("insufficient_quota"))
    assert _is_retriable_error(LLMError("resource_exhausted"))
    assert _is_retriable_error(LLMError("credit limit exceeded"))
    assert _is_retriable_error(LLMError("402 payment required"))
    assert _is_retriable_error(LLMError("out of capacity"))

    # 3. Connection / timeout / 5xx / subprocess
    assert _is_retriable_error(LLMError("connection reset by peer"))
    assert _is_retriable_error(LLMError("gateway timeout 504"))
    assert _is_retriable_error(LLMError("service unavailable 503"))
    assert _is_retriable_error(LLMError("cannot reach the Anthropic API"))
    assert _is_retriable_error(LLMError("exit status 1"))

    # 4. Empty response
    assert _is_retriable_error(LLMError("Empty response from agy"))
    assert _is_retriable_error(LLMError("no content received"))
    assert _is_retriable_error(LLMError("blank reply"))

    # Explicit attribute
    assert _is_retriable_error(LLMError("custom message", retriable=True))
    assert not _is_retriable_error(LLMError("429 rate limit", retriable=False))

    # Non-retriable
    assert not _is_retriable_error(LLMError("unknown provider foo"))
    assert not _is_retriable_error(LLMError("model declined this request"))
    assert not _is_retriable_error(LLMError("no JSON object in reply: invalid syntax"))
