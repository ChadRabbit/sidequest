import pytest


@pytest.fixture(autouse=True)
def _clear_probe_cache():
    from sidequest.providers import registry

    registry._PROBE_CACHE.clear()
    yield
    registry._PROBE_CACHE.clear()
