import pytest


@pytest.fixture(autouse=True)
def _clear_probe_cache():
    from sidequest.providers import registry

    registry._PROBE_CACHE.clear()
    yield
    registry._PROBE_CACHE.clear()


@pytest.fixture(autouse=True)
def _no_retry_pause(monkeypatch):
    from sidequest.providers import llm as _llm

    monkeypatch.setattr(_llm, "_RETRY_PAUSES_S", (0.0, 0.0))


@pytest.fixture(autouse=True)
def _no_reach(monkeypatch):
    """Tests never shell out to agent-reach or touch the network through it."""
    monkeypatch.setenv("SIDEQUEST_NO_REACH", "1")
