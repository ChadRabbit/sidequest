"""Automated tests for the sidequest polite crawler core."""

import email.utils
from datetime import UTC, datetime, timedelta, timezone

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sidequest import net
from sidequest.agents import crawl
from sidequest.config import Settings
from sidequest.db import DB, now


@pytest.fixture(autouse=True)
def reset_crawl_cache():
    crawl.clear_cache()
    yield
    crawl.clear_cache()


@pytest.fixture
def db(tmp_path):
    d = DB(tmp_path / "t.db")
    crawl.ensure_schema(d)
    return d


def test_net_safe_get_passes_headers(monkeypatch):
    captured_request = []

    def mock_send(client, request):
        captured_request.append(request)
        return httpx.Response(200, request=request, text="ok")

    monkeypatch.setattr(net, "vetted_ip", lambda url: "93.184.216.34")
    monkeypatch.setattr(httpx.Client, "send", mock_send)

    resp, final_url = net.safe_get(
        "https://example.com/api/test",
        headers={"X-Test-Header": "foobar", "User-Agent": "CustomAgent/1.0"},
    )
    assert resp.status_code == 200
    assert len(captured_request) == 1
    req = captured_request[0]
    assert req.headers["x-test-header"] == "foobar"
    assert req.headers["user-agent"] == "CustomAgent/1.0"
    assert req.headers["host"] == "example.com"


def test_robots_disallow(db, monkeypatch):
    robots_txt = """
User-agent: Sidequest
Disallow: /sq-secret/
Disallow: /admin

User-agent: *
Disallow: /disallowed-all/
"""

    def mock_safe_get(url, hops=5, timeout=20, headers=None):
        if url.endswith("/robots.txt"):
            return httpx.Response(200, text=robots_txt), url
        return httpx.Response(200, text="content"), url

    monkeypatch.setattr(crawl, "safe_get", mock_safe_get)

    assert not crawl.allowed(db, "https://example.com/sq-secret/data")
    assert not crawl.allowed(db, "https://example.com/admin")
    assert crawl.allowed(db, "https://example.com/public")

    with pytest.raises(crawl.CrawlDisallowed):
        crawl.fetch(db, "https://example.com/sq-secret/data")

    log = db.one("SELECT * FROM crawl_log WHERE url='https://example.com/sq-secret/data'")
    assert log is not None
    assert log["note"] == "disallowed"


def test_robots_missing_404_allowed(db, monkeypatch):
    def mock_safe_get(url, hops=5, timeout=20, headers=None):
        if url.endswith("/robots.txt"):
            return httpx.Response(404, text="Not Found"), url
        return httpx.Response(200, text="hello"), url

    monkeypatch.setattr(crawl, "safe_get", mock_safe_get)

    assert crawl.allowed(db, "https://example.com/any/page")
    res = crawl.fetch(db, "https://example.com/any/page")
    assert res.status == 200
    assert res.body_text == "hello"


def test_robots_5xx_disallow(db, monkeypatch):
    def mock_safe_get(url, hops=5, timeout=20, headers=None):
        if url.endswith("/robots.txt"):
            return httpx.Response(500, text="Server Error"), url
        return httpx.Response(200, text="hello"), url

    monkeypatch.setattr(crawl, "safe_get", mock_safe_get)

    assert not crawl.allowed(db, "https://example.com/any/page")
    with pytest.raises(crawl.CrawlDisallowed):
        crawl.fetch(db, "https://example.com/any/page")


def test_fresh_cache_skip(db, monkeypatch):
    call_counts = {"count": 0}

    def mock_safe_get(url, hops=5, timeout=20, headers=None):
        if url.endswith("/robots.txt"):
            return httpx.Response(200, text="User-agent: *\nAllow: /"), url
        call_counts["count"] += 1
        return httpx.Response(200, json={"message": "ok"}, headers={"content-type": "application/json"}), url

    monkeypatch.setattr(crawl, "safe_get", mock_safe_get)

    # First fetch: hits network
    res1 = crawl.fetch(db, "https://example.com/data.json", kind="json", max_age=3600)
    assert not res1.from_cache
    assert res1.json == {"message": "ok"}
    assert call_counts["count"] == 1

    # Second fetch: within max_age -> skips network entirely
    res2 = crawl.fetch(db, "https://example.com/data.json", kind="json", max_age=3600)
    assert res2.from_cache
    assert res2.json == {"message": "ok"}
    assert call_counts["count"] == 1  # Network not called again

    logs = db.all("SELECT * FROM crawl_log WHERE url='https://example.com/data.json' ORDER BY id ASC")
    assert len(logs) == 2
    assert logs[1]["from_cache"] == 1
    assert logs[1]["note"] == "cache_hit"


def test_304_reuse(db, monkeypatch):
    sent_headers = []

    def mock_safe_get(url, hops=5, timeout=20, headers=None):
        if url.endswith("/robots.txt"):
            return httpx.Response(200, text="User-agent: *\nAllow: /"), url
        sent_headers.append(headers or {})
        if headers and headers.get("If-None-Match") == '"etag123"':
            return httpx.Response(304, headers={"ETag": '"etag123"'}), url
        return httpx.Response(200, text="Initial cached text", headers={"ETag": '"etag123"'}), url

    monkeypatch.setattr(crawl, "safe_get", mock_safe_get)

    # Initial request: stores etag in cache
    res1 = crawl.fetch(db, "https://example.com/doc", max_age=0)
    assert not res1.from_cache
    assert res1.body_text == "Initial cached text"

    # Subsequent request with max_age=0 forces revalidation: sends If-None-Match
    res2 = crawl.fetch(db, "https://example.com/doc", max_age=0)
    assert res2.from_cache
    assert res2.body_text == "Initial cached text"
    assert res2.status == 200

    assert any(h.get("If-None-Match") == '"etag123"' for h in sent_headers)
    log = db.one("SELECT * FROM crawl_log WHERE url='https://example.com/doc' AND status=304")
    assert log is not None
    assert log["from_cache"] == 1
    assert log["note"] == "not_modified"


def test_retry_after_handling_seconds(db, monkeypatch):
    attempts = []
    sleeps = []

    def mock_safe_get(url, hops=5, timeout=20, headers=None):
        if url.endswith("/robots.txt"):
            return httpx.Response(200, text="User-agent: *\nAllow: /"), url
        attempts.append(len(attempts) + 1)
        if len(attempts) == 1:
            return httpx.Response(429, headers={"Retry-After": "5"}), url
        return httpx.Response(200, text="recovered"), url

    monkeypatch.setattr(crawl, "safe_get", mock_safe_get)
    monkeypatch.setattr("time.sleep", lambda s: sleeps.append(s))

    res = crawl.fetch(db, "https://example.com/retry-test")
    assert res.status == 200
    assert res.body_text == "recovered"
    assert len(attempts) == 2
    assert 5.0 in sleeps


def test_retry_after_handling_http_date(db, monkeypatch):
    attempts = []
    sleeps = []
    future_date = email.utils.format_datetime(datetime.now(timezone.utc) + timedelta(seconds=12))

    def mock_safe_get(url, hops=5, timeout=20, headers=None):
        if url.endswith("/robots.txt"):
            return httpx.Response(200, text="User-agent: *\nAllow: /"), url
        attempts.append(len(attempts) + 1)
        if len(attempts) == 1:
            return httpx.Response(503, headers={"Retry-After": future_date}), url
        return httpx.Response(200, text="recovered"), url

    monkeypatch.setattr(crawl, "safe_get", mock_safe_get)
    monkeypatch.setattr("time.sleep", lambda s: sleeps.append(s))

    res = crawl.fetch(db, "https://example.com/retry-date-test")
    assert res.status == 200
    assert len(attempts) == 2
    assert any(10.0 <= s <= 13.0 for s in sleeps)


def test_backoff_without_retry_after(db, monkeypatch):
    attempts = []
    sleeps = []

    def mock_safe_get(url, hops=5, timeout=20, headers=None):
        if url.endswith("/robots.txt"):
            return httpx.Response(200, text="User-agent: *\nAllow: /"), url
        attempts.append(len(attempts) + 1)
        if len(attempts) == 1:
            return httpx.Response(503), url
        return httpx.Response(200, text="ok"), url

    monkeypatch.setattr(crawl, "safe_get", mock_safe_get)
    monkeypatch.setattr("time.sleep", lambda s: sleeps.append(s))

    res = crawl.fetch(db, "https://example.com/backoff-test")
    assert res.status == 200
    assert len(attempts) == 2
    assert len(sleeps) >= 1
    assert any(0.0 <= s <= 2.0 for s in sleeps)


def test_challenge_markers_block_host(db, monkeypatch):
    markers = [
        ("cf-chl", "<div id='cf-chl'></div>"),
        ("just a moment", "<title>Just a moment...</title>"),
        ("captcha", "Please solve the captcha below"),
        ("verify you are human", "<h3>verify you are human</h3>"),
        ("px-captcha", "<script src='https://captcha.px-cdn.net/px-captcha.js'></script>"),
        ("datadome", "datadome blocked request"),
    ]

    for name, html in markers:
        crawl.clear_cache()
        host = f"{name}.com"
        url = f"https://{host}/page"

        def mock_safe_get(u, hops=5, timeout=20, headers=None):
            if u.endswith("/robots.txt"):
                return httpx.Response(200, text="User-agent: *\nAllow: /"), u
            return httpx.Response(200, text=html), u

        monkeypatch.setattr(crawl, "safe_get", mock_safe_get)

        with pytest.raises(crawl.Blocked) as exc_info:
            crawl.fetch(db, url)
        assert "Challenge detected" in str(exc_info.value)

        # Host must be blocked in host_state
        st = db.one("SELECT * FROM host_state WHERE host=?", host)
        assert st is not None
        assert st["blocked_until"] is not None
        assert not crawl.allowed(db, url)

        # Subsequent fetch immediately raises Blocked
        with pytest.raises(crawl.Blocked):
            crawl.fetch(db, url)


def test_403_and_401_trigger_challenge(db, monkeypatch):
    for status_code in (401, 403):
        crawl.clear_cache()
        host = f"forbidden-{status_code}.com"
        url = f"https://{host}/secret"

        def mock_safe_get(u, hops=5, timeout=20, headers=None):
            if u.endswith("/robots.txt"):
                return httpx.Response(200, text="User-agent: *\nAllow: /"), u
            return httpx.Response(status_code, text="Denied"), u

        monkeypatch.setattr(crawl, "safe_get", mock_safe_get)

        with pytest.raises(crawl.Blocked):
            crawl.fetch(db, url)

        st = db.one("SELECT * FROM host_state WHERE host=?", host)
        assert st is not None
        assert st["blocked_until"] is not None
        assert st["last_challenge"] == f"status_{status_code}"


def test_429_after_retries_triggers_challenge(db, monkeypatch):
    sleeps = []

    def mock_safe_get(url, hops=5, timeout=20, headers=None):
        if url.endswith("/robots.txt"):
            return httpx.Response(200, text="User-agent: *\nAllow: /"), url
        return httpx.Response(429, text="Rate limited"), url

    monkeypatch.setattr(crawl, "safe_get", mock_safe_get)
    monkeypatch.setattr("time.sleep", lambda s: sleeps.append(s))

    with pytest.raises(crawl.Blocked) as exc_info:
        crawl.fetch(db, "https://hammered.com/api")
    assert "429_after_retries" in str(exc_info.value)

    st = db.one("SELECT * FROM host_state WHERE host='hammered.com'")
    assert st is not None
    assert st["blocked_until"] is not None
    assert st["last_challenge"] == "429_after_retries"


def test_unblock_clears_host(db, monkeypatch):
    def mock_safe_get(url, hops=5, timeout=20, headers=None):
        if url.endswith("/robots.txt"):
            return httpx.Response(200, text="User-agent: *\nAllow: /"), url
        return httpx.Response(403, text="forbidden"), url

    monkeypatch.setattr(crawl, "safe_get", mock_safe_get)

    with pytest.raises(crawl.Blocked):
        crawl.fetch(db, "https://blocked-host.com/p")

    assert not crawl.allowed(db, "https://blocked-host.com/p")

    # Clear via unblock
    res = crawl.unblock(db, "blocked-host.com")
    assert res == {"ok": True, "host": "blocked-host.com"}

    st = db.one("SELECT * FROM host_state WHERE host='blocked-host.com'")
    assert st["blocked_until"] is None
    assert st["last_challenge"] is None


def test_spacing_between_calls(db, monkeypatch):
    sleeps = []

    def mock_safe_get(url, hops=5, timeout=20, headers=None):
        if url.endswith("/robots.txt"):
            return httpx.Response(200, text="User-agent: *\nAllow: /"), url
        return httpx.Response(200, text="page"), url

    monkeypatch.setattr(crawl, "safe_get", mock_safe_get)
    monkeypatch.setattr("time.sleep", lambda s: sleeps.append(s))

    crawl.fetch(db, "https://example.com/p1")
    crawl.fetch(db, "https://example.com/p2")

    assert len(sleeps) >= 1
    # Minimum spacing default is 2.0s, so sleep must be >= 1.9s
    assert any(s >= 1.9 for s in sleeps)


def test_crawl_delay_from_robots(db, monkeypatch):
    sleeps = []
    robots_content = """
User-agent: Sidequest
Crawl-delay: 5
"""

    def mock_safe_get(url, hops=5, timeout=20, headers=None):
        if url.endswith("/robots.txt"):
            return httpx.Response(200, text=robots_content), url
        return httpx.Response(200, text="page"), url

    monkeypatch.setattr(crawl, "safe_get", mock_safe_get)
    monkeypatch.setattr("time.sleep", lambda s: sleeps.append(s))

    crawl.fetch(db, "https://slowhost.com/a")
    crawl.fetch(db, "https://slowhost.com/b")

    # Delay should honour 5s minimum crawl delay
    assert any(s >= 4.9 for s in sleeps)


def test_stats_and_run_summary(db):
    # Insert crawl_log entries
    t_now = now()
    db.run("INSERT INTO crawl_log(host, url, status, from_cache, ms, note, at) VALUES(?,?,?,?,?,?,?)",
           "site-a.com", "https://site-a.com/1", 200, 0, 100, "ok", t_now)
    db.run("INSERT INTO crawl_log(host, url, status, from_cache, ms, note, at) VALUES(?,?,?,?,?,?,?)",
           "site-a.com", "https://site-a.com/2", 304, 1, 20, "not_modified", t_now)
    db.run("INSERT INTO crawl_log(host, url, status, from_cache, ms, note, at) VALUES(?,?,?,?,?,?,?)",
           "site-a.com", "https://site-a.com/3", 200, 1, 0, "cache_hit", t_now)
    db.run("INSERT INTO crawl_log(host, url, status, from_cache, ms, note, at) VALUES(?,?,?,?,?,?,?)",
           "site-a.com", "https://site-a.com/4", 500, 0, 80, "error", t_now)
    db.run("INSERT INTO crawl_log(host, url, status, from_cache, ms, note, at) VALUES(?,?,?,?,?,?,?)",
           "site-a.com", "https://site-a.com/5", 403, 0, 40, "challenge", t_now)

    st = crawl.stats(db, days=7)
    assert "site-a.com" in st
    h = st["site-a.com"]
    assert h["requests"] == 5
    assert h["cache_hit_rate"] == 0.4  # 2 of 5
    assert h["rate_304"] == 0.2        # 1 of 5
    assert h["errors"] == 1            # status 500 error
    assert h["challenges"] == 1        # note challenge
    assert h["median_ms"] == 40.0      # median of [0, 20, 40, 80, 100] is 40.0

    summary = crawl.run(db, Settings())
    assert "Crawl stats (7d): 5 requests across 1 hosts" in summary
    assert "1 challenges" in summary
    assert "1 errors" in summary


def test_routes(db, monkeypatch):
    from sidequest.routes import crawl as routes

    monkeypatch.setattr(routes, "open_db", lambda: (db, {}))

    # Seed log and blocked host
    db.run(
        "INSERT INTO host_state(host, blocked_until, last_challenge) VALUES(?,?,?)",
        "badsite.com", 9999999999.0, "status_403"
    )
    db.run(
        "INSERT INTO crawl_log(host, url, status, from_cache, ms, note, at) VALUES(?,?,?,?,?,?,?)",
        "goodsite.com", "https://goodsite.com/1", 200, 0, 50, "ok", now()
    )

    app = FastAPI()
    app.include_router(routes.router)
    client = TestClient(app)

    res_stats = client.get("/api/crawl/stats")
    assert res_stats.status_code == 200
    data = res_stats.json()
    assert "goodsite.com" in data
    assert data["goodsite.com"]["requests"] == 1

    res_unblock = client.post("/api/crawl/unblock/badsite.com")
    assert res_unblock.status_code == 200
    assert res_unblock.json() == {"ok": True, "host": "badsite.com"}

    st = db.one("SELECT * FROM host_state WHERE host='badsite.com'")
    assert st["blocked_until"] is None


def test_long_retry_after_blocks_instead_of_sleeping(tmp_path, monkeypatch):
    import pytest

    from sidequest.agents import crawl
    from sidequest.db import DB

    db = DB(tmp_path / "c.db")
    crawl.ensure_schema(db)
    slept = []
    monkeypatch.setattr(crawl.time, "sleep", lambda s: slept.append(s))
    monkeypatch.setattr(crawl, "_get_robots", lambda *a, **k: (None, True, None), raising=False)
    monkeypatch.setattr(crawl, "allowed", lambda *a, **k: True, raising=False)

    class R:
        status_code = 429
        headers = {"retry-after": "999999"}
        text = ""
        content = b""

    monkeypatch.setattr(crawl, "safe_get", lambda url, **k: (R(), url))
    with pytest.raises(crawl.Blocked):
        crawl.fetch(db, "https://example.com/jobs")
    assert all(s <= crawl.MAX_SLEEP_S for s in slept)
