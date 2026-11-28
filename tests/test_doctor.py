"""Tests for `sidequest doctor` exit codes."""

from __future__ import annotations

import shutil

import pytest

from sidequest import cli, doctor


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    # No real Ollama probe, no API keys leaking in from the developer's shell.
    monkeypatch.setattr(doctor, "_ollama_running", lambda: False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)


def test_doctor_exit_0_when_provider_found(monkeypatch, capsys):
    monkeypatch.setattr(shutil, "which", lambda name, *a, **k: "/usr/bin/claude" if name == "claude" else None)
    assert cli.main(["doctor"]) == 0
    out = capsys.readouterr().out
    assert "ok - AI provider" in out
    assert "claude" in out


def test_doctor_exit_1_when_no_provider(monkeypatch, capsys):
    monkeypatch.setattr(shutil, "which", lambda name, *a, **k: None)
    assert cli.main(["doctor"]) == 1
    out = capsys.readouterr().out
    assert "missing - AI provider" in out
    assert "ollama pull" in out
