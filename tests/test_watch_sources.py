"""Offline unit & integration tests for Sidequest v2 watch-sources (fixtures + MockTransport, zero network)."""

from __future__ import annotations

import json
import socket
import stat
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, TypeVar, get_args

import httpx
import pytest
from pydantic import BaseModel

from sidequest.db import Store
from sidequest.fetch import polite
from sidequest.models import (
    Module,
    Posting,
    Profile,
    Resource,
    Skill,
    SourceKind,
    WatchItem,
    WatchSource,
)
from sidequest.watch import collect as watch_collect
from sidequest.watch import sources as watch_sources
from sidequest.watch import suggest as watch_suggest
from sidequest.watch import telegram_login as tg_login_cli
from sidequest.watch.sources import (
    github_releases,
    hn,
    page_diff,
    reddit,
    registry,
    rss,
    saved_posting,
    telegram_login,
    telegram_public,
    vendor_rss,
    youtube,
)

FIXTURES = Path(__file__).parent / "fixtures" / "watch"
T = TypeVar("T", bound=BaseModel)


def _fake_getaddrinfo(host, port, *args, **kwargs):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port or 443))]


class FakeLLM:
    """Offline LLM double implementing structured/text/search."""

    def __init__(self, handler: Callable[[str, str, type[BaseModel], str], Any]):
        self._handler = handler
        self.calls: list[dict[str, Any]] = []

    def structured(self, system: str, prompt: str, schema: type[T], *, task: str) -> T:
        self.calls.append({"system": system, "prompt": prompt, "schema": schema, "task": task})
        raw = self._handler(system, prompt, schema, task)
        return raw if isinstance(raw, schema) else schema.model_validate(raw)

    def text(self, system: str, prompt: str, *, task: str) -> str:
        raise AssertionError("Unexpected text() call")

    def search(self, query: str, *, max_results: int = 8):
        return []


@pytest.fixture
def env_store(tmp_path, monkeypatch):
    monkeypatch.setenv("SIDEQUEST_HOME", str(tmp_path))
    s = Store(tmp_path / "watch.db")
    polite.clear_cache()
    reddit.clear_token_cache()
    monkeypatch.setattr(polite, "get_store", lambda: s)
    monkeypatch.setattr(socket, "getaddrinfo", _fake_getaddrinfo)
    monkeypatch.setattr(polite.time, "sleep", lambda _secs: None)
    yield s
    polite.set_transport(None)
    polite.clear_cache()
    reddit.clear_token_cache()


def _src(kind: SourceKind, target: str, *, tier: str = "official", sid: str = "s1", label: str = "", enabled: bool = True) -> WatchSource:
    return WatchSource(
        id=sid,
        kind=kind,
        tier=tier,  # type: ignore[arg-type]
        target=target,
        label=label,
        enabled=enabled,
    )


# ==================== Registry completeness ====================


def test_every_source_kind_has_a_collector_module():
    all_kinds = set(get_args(SourceKind))
    assert set(watch_sources.COLLECTORS.keys()) == all_kinds


# ==================== page_diff ====================


def test_page_diff_ignores_dates_numbers_boilerplate_and_emits_unified_diff(env_store):
    v1 = (FIXTURES / "exam_guide_v1.html").read_text("utf-8")
    v1_noise = (FIXTURES / "exam_guide_v1_noise.html").read_text("utf-8")
    v2 = (FIXTURES / "exam_guide_v2.html").read_text("utf-8")
    state = {"body": v1}

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(200, text=state["body"], headers={"content-type": "text/html; charset=utf-8"})

    polite.set_transport(httpx.MockTransport(handler))
    src = _src("page_diff", "https://examboard.example.org/cloud-exam-guide", sid="src_exam", label="Cloud Exam Guide")

    # 1. Baseline run: stores outline hash, emits no item
    first = page_diff.collect(src, env_store)
    assert first == []
    assert src.state["status"] == "baseline"
    baseline_hash = src.state["outline_hash"]
    assert baseline_hash

    # Expire http_cache so next fetch re-reads the updated page
    env_store.raw("DELETE FROM http_cache")

    # 2. Only dates, percentages, candidate counts, copyright changed -> identical hash, no item
    state["body"] = v1_noise
    second = page_diff.collect(src, env_store)
    assert second == []
    assert src.state["status"] == "unchanged"
    assert src.state["outline_hash"] == baseline_hash

    env_store.raw("DELETE FROM http_cache")

    # 3. Structural change (new domain + list items) -> emits 1 item with unified diff
    state["body"] = v2
    third = page_diff.collect(src, env_store)
    assert len(third) == 1
    item = third[0]
    assert item.platform == "official"
    assert src.state["status"] == "changed"
    assert "--- previous" in item.text
    assert "+++ current" in item.text
    assert "+Operate Inference and AI Workloads" in item.text
    assert "+Isolate untrusted inputs in inference pipelines" in item.text
    assert len(item.text) <= 4000


def test_page_diff_truncates_diff_at_4000_chars(env_store):
    filler = " ".join(["architecture"] * 320)
    many_v1 = "\n".join(f"<li>Objective alpha topic item {chr(65 + (i % 26)) * 5} section</li>" for i in range(120))
    many_v2 = "\n".join(f"<li>Completely revised syllabus objective beta topic {chr(65 + ((i + 3) % 26)) * 6}</li>" for i in range(180))
    html_v1 = f"<html><body><main><h1>Syllabus</h1><p>{filler}</p><ul>{many_v1}</ul></main></body></html>"
    html_v2 = f"<html><body><main><h1>Syllabus</h1><p>{filler}</p><ul>{many_v2}</ul></main></body></html>"
    current = {"html": html_v1}

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(200, text=current["html"], headers={"content-type": "text/html"})

    polite.set_transport(httpx.MockTransport(handler))
    src = _src("page_diff", "https://examboard.example.org/huge-syllabus", sid="src_big")

    assert page_diff.collect(src, env_store) == []
    env_store.raw("DELETE FROM http_cache")
    current["html"] = html_v2
    changed = page_diff.collect(src, env_store)
    assert len(changed) == 1
    assert len(changed[0].text) == 4000


# ==================== github_releases ====================


def test_github_releases_atom_collector(env_store):
    atom_xml = (FIXTURES / "github_releases.atom").read_text("utf-8")
    seen_paths: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        seen_paths.append(req.url.path)
        return httpx.Response(200, text=atom_xml, headers={"content-type": "application/atom+xml"})

    polite.set_transport(httpx.MockTransport(handler))
    src = _src("github_releases", "tiangolo/fastapi", sid="src_gh")
    items = github_releases.collect(src, env_store, limit=5)

    assert seen_paths == ["/tiangolo/fastapi/releases.atom"]
    assert len(items) == 2
    assert items[0].platform == "github"
    assert items[0].title == "0.120.0"
    assert items[0].url == "https://github.com/tiangolo/fastapi/releases/tag/0.120.0"
    assert items[0].author == "tiangolo"
    assert "Pydantic v1" in items[0].text
    assert items[0].published_at == datetime(2026, 11, 20, 12, 0, tzinfo=UTC)


# ==================== registry (PyPI + npm) ====================


def test_registry_pypi_and_npm_latest_yanked_deprecated(env_store):
    pypi_ok = (FIXTURES / "pypi_package.json").read_text("utf-8")
    pypi_yanked = (FIXTURES / "pypi_yanked.json").read_text("utf-8")
    npm_ok = (FIXTURES / "npm_package.json").read_text("utf-8")
    npm_dep = (FIXTURES / "npm_deprecated.json").read_text("utf-8")

    def handler(req: httpx.Request) -> httpx.Response:
        host = req.headers.get("host", "")
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        if host == "pypi.org" and req.url.path == "/pypi/fastapi/json":
            return httpx.Response(200, text=pypi_ok, headers={"content-type": "application/json"})
        if host == "pypi.org" and req.url.path == "/pypi/legacy-sdk/json":
            return httpx.Response(200, text=pypi_yanked, headers={"content-type": "application/json"})
        if host == "registry.npmjs.org" and req.url.path == "/react":
            return httpx.Response(200, text=npm_ok, headers={"content-type": "application/json"})
        if host == "registry.npmjs.org" and req.url.path == "/old-router":
            return httpx.Response(200, text=npm_dep, headers={"content-type": "application/json"})
        return httpx.Response(404)

    polite.set_transport(httpx.MockTransport(handler))

    # PyPI normal + idempotent second call
    s_pypi = _src("registry", "pypi:fastapi", sid="r_pypi")
    items = registry.collect(s_pypi, env_store)
    assert len(items) == 1
    assert items[0].platform == "pypi"
    assert "0.120.0" in items[0].title
    assert "Yanked: no" in items[0].text
    assert registry.collect(s_pypi, env_store) == []

    # PyPI yanked + inactive
    s_yank = _src("registry", "pypi:legacy-sdk", sid="r_yank")
    y_items = registry.collect(s_yank, env_store)
    assert len(y_items) == 1
    assert "yanked" in y_items[0].title.lower()
    assert "Yanked: yes" in y_items[0].text
    assert "Broken TLS verification" in y_items[0].text
    assert s_yank.state["last_yanked"] is True

    # npm normal
    s_npm = _src("registry", "npm:react", sid="r_npm")
    n_items = registry.collect(s_npm, env_store)
    assert len(n_items) == 1
    assert n_items[0].platform == "npm"
    assert "19.2.0" in n_items[0].title
    assert "Deprecated: no" in n_items[0].text

    # npm deprecated
    s_dep = _src("registry", "npm:old-router", sid="r_dep")
    d_items = registry.collect(s_dep, env_store)
    assert len(d_items) == 1
    assert "deprecated" in d_items[0].title.lower()
    assert "Deprecated: yes" in d_items[0].text
    assert "modern-router v5" in d_items[0].text
    assert s_dep.state["last_deprecated"] is True


# ==================== vendor_rss & rss ====================


def test_vendor_rss_and_community_atom_feeds(env_store):
    rss_xml = (FIXTURES / "vendor_changelog.xml").read_text("utf-8")
    atom_xml = (FIXTURES / "community_atom.xml").read_text("utf-8")

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        if req.url.path == "/news.rss":
            return httpx.Response(200, text=rss_xml, headers={"content-type": "application/rss+xml"})
        if req.url.path == "/atom.xml":
            return httpx.Response(200, text=atom_xml, headers={"content-type": "application/atom+xml"})
        return httpx.Response(404)

    polite.set_transport(httpx.MockTransport(handler))

    v_src = _src("vendor_rss", "https://www.postgresql.org/news.rss", tier="official", sid="s_vrss")
    v_items = vendor_rss.collect(v_src, env_store)
    assert len(v_items) == 2
    assert v_items[0].platform == "official"
    assert v_items[0].title == "PostgreSQL 18.1 Released"
    assert v_items[0].author == "PostgreSQL Global Development Group"
    assert v_items[0].published_at == datetime(2026, 11, 19, 14, 0, tzinfo=UTC)

    c_src = _src("rss", "https://sysweekly.example.org/atom.xml", tier="community", sid="s_rss")
    c_items = rss.collect(c_src, env_store)
    assert len(c_items) == 1
    assert c_items[0].platform == "rss"
    assert c_items[0].title == "Why SQLite WAL Mode Changed Our Local Apps"
    assert c_items[0].author == "Maya Lin"


# ==================== saved_posting ====================


def test_saved_posting_404_410_closed_phrase_open_and_js_shell(env_store):
    open_html = (FIXTURES / "posting_open.html").read_text("utf-8")
    closed_html = (FIXTURES / "posting_closed.html").read_text("utf-8")
    js_html = (FIXTURES / "posting_js_shell.html").read_text("utf-8")

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        if req.url.path == "/jobs/open":
            return httpx.Response(200, text=open_html, headers={"content-type": "text/html"})
        if req.url.path == "/jobs/closed":
            return httpx.Response(200, text=closed_html, headers={"content-type": "text/html"})
        if req.url.path == "/jobs/js":
            return httpx.Response(200, text=js_html, headers={"content-type": "text/html"})
        if req.url.path == "/jobs/gone":
            return httpx.Response(410, text="Gone", headers={"content-type": "text/html"})
        return httpx.Response(404, text="Not found", headers={"content-type": "text/html"})

    polite.set_transport(httpx.MockTransport(handler))

    s_open = _src("saved_posting", "https://careers.example.org/jobs/open", sid="p_open")
    assert saved_posting.collect(s_open, env_store) == []
    assert s_open.state["status"] == "open"

    s_404 = _src("saved_posting", "https://careers.example.org/jobs/missing", sid="p_404", label="Backend Eng")
    items_404 = saved_posting.collect(s_404, env_store)
    assert len(items_404) == 1
    assert "404" in items_404[0].title
    assert s_404.state["status"] == "closed_404"

    s_410 = _src("saved_posting", "https://careers.example.org/jobs/gone", sid="p_410")
    items_410 = saved_posting.collect(s_410, env_store)
    assert len(items_410) == 1
    assert "410" in items_410[0].title

    s_phrase = _src("saved_posting", "https://careers.example.org/jobs/closed", sid="p_phrase")
    items_phrase = saved_posting.collect(s_phrase, env_store)
    assert len(items_phrase) == 1
    assert "no longer accepting" in items_phrase[0].text.lower()
    assert s_phrase.state["status"] == "closed_phrase"

    s_js = _src("saved_posting", "https://careers.example.org/jobs/js", sid="p_js")
    assert saved_posting.collect(s_js, env_store) == []
    assert s_js.state["status"] == "check_manually"


# ==================== hn ====================


def test_hn_algolia_points_floor(env_store):
    hn_json = (FIXTURES / "hn_search.json").read_text("utf-8")
    seen_queries: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        assert req.headers.get("host") == "hn.algolia.com"
        seen_queries.append(str(req.url.query))
        return httpx.Response(200, text=hn_json, headers={"content-type": "application/json"})

    polite.set_transport(httpx.MockTransport(handler))
    src = _src("hn", "postgresql async", tier="community", sid="s_hn")
    items = hn.collect(src, env_store, limit=10)

    assert len(seen_queries) == 1
    assert "tags=story" in seen_queries[0]
    # 145 pts and 62 pts kept; 7 pts dropped
    assert len(items) == 2
    assert all(it.platform == "hn" and it.score >= 20 for it in items)
    assert items[0].canonical_url.startswith("https://blog.example.org/pg18-aio/")
    assert items[1].canonical_url == "https://news.ycombinator.com/item?id=420003"


# ==================== reddit ====================


def test_reddit_skips_silently_when_credentials_missing(env_store, monkeypatch):
    for var in ("REDDIT_CLIENT_ID", "REDDIT_CLIENT_SECRET", "REDDIT_USERNAME", "REDDIT_PASSWORD", "REDDIT_USER_AGENT"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(reddit, "reach_available", lambda: False)

    called = {"count": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        called["count"] += 1
        return httpx.Response(500)

    polite.set_transport(httpx.MockTransport(handler))
    src = _src("reddit", "Python:fastapi", tier="community", sid="s_red")
    assert reddit.collect(src, env_store) == []
    assert src.state["status"] == "skipped_missing_credentials"
    assert called["count"] == 0


def test_reddit_oauth_only_fetches_oauth_reddit_com_and_filters_score(env_store, monkeypatch):
    reddit_json = (FIXTURES / "reddit_search.json").read_text("utf-8")
    monkeypatch.setenv("REDDIT_CLIENT_ID", "cid_test_123")
    monkeypatch.setenv("REDDIT_CLIENT_SECRET", "csec_super_secret")
    monkeypatch.setenv("REDDIT_USERNAME", "sidequest_user")
    monkeypatch.setenv("REDDIT_PASSWORD", "pw_super_secret")
    monkeypatch.setenv("REDDIT_USER_AGENT", "python:sidequest:2.0 (by /u/sidequest_user)")

    seen: list[tuple[str, str, str, str]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        host = req.headers.get("host", "")
        seen.append((req.method, host, req.url.path, req.headers.get("authorization", "")))
        if req.method == "POST" and host == "www.reddit.com" and req.url.path == "/api/v1/access_token":
            assert req.headers.get("authorization", "").startswith("Basic ")
            assert "sidequest_user" in req.headers.get("user-agent", "")
            return httpx.Response(
                200,
                text=json.dumps({"access_token": "tok_secret_xyz", "token_type": "bearer", "expires_in": 3600}),
                headers={"content-type": "application/json"},
            )
        if req.method == "GET" and host == "oauth.reddit.com" and req.url.path == "/r/Python/search":
            assert req.headers.get("authorization") == "Bearer tok_secret_xyz"
            assert "restrict_sr=1" in str(req.url.query)
            assert "sort=new" in str(req.url.query)
            assert "t=month" in str(req.url.query)
            return httpx.Response(200, text=reddit_json, headers={"content-type": "application/json"})
        return httpx.Response(404)

    polite.set_transport(httpx.MockTransport(handler))
    src = _src("reddit", "r/Python:fastapi", tier="community", sid="s_red_ok")
    items = reddit.collect(src, env_store, limit=10)

    assert len(seen) == 2
    assert seen[0][1] == "www.reddit.com" and seen[0][0] == "POST"
    assert seen[1][1] == "oauth.reddit.com" and seen[1][0] == "GET"

    # Score 84 and 31 kept; score 4 filtered out
    assert len(items) == 2
    assert all(it.platform == "reddit" and it.score >= 10 for it in items)
    assert "recommend" in items[0].text.lower()
    assert "docs.sqlalchemy.org/en/20/tutorial/" in items[1].canonical_url

    # Ensure no credentials or tokens leaked into source state
    state_dump = json.dumps(src.state)
    for secret in ("csec_super_secret", "pw_super_secret", "tok_secret_xyz"):
        assert secret not in state_dump


# ==================== telegram_public ====================


def test_telegram_public_parses_blocks_and_respects_robots_and_preview_disabled(env_store):
    tg_html = (FIXTURES / "telegram_public.html").read_text("utf-8")
    tg_disabled = (FIXTURES / "telegram_preview_disabled.html").read_text("utf-8")
    robots_mode = {"allow": True}

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/robots.txt":
            body = "User-agent: *\nAllow: /\n" if robots_mode["allow"] else "User-agent: *\nDisallow: /s/\n"
            return httpx.Response(200, text=body, headers={"content-type": "text/plain"})
        if req.url.path == "/s/dataeng_news":
            return httpx.Response(200, text=tg_html, headers={"content-type": "text/html"})
        if req.url.path == "/s/private_preview_off":
            return httpx.Response(200, text=tg_disabled, headers={"content-type": "text/html"})
        return httpx.Response(404)

    polite.set_transport(httpx.MockTransport(handler))

    # 1. Allowed + preview enabled
    src = _src("telegram_public", "@dataeng_news", tier="community", sid="s_tg")
    items = telegram_public.collect(src, env_store, limit=10)
    assert len(items) == 2
    assert items[0].platform == "telegram"
    # Newest message first (post 102 before 101)
    assert items[0].url == "https://t.me/dataeng_news/102"
    assert items[0].score == 820
    assert items[0].published_at == datetime(2026, 11, 22, 18, 30, tzinfo=UTC)
    assert items[1].url == "https://t.me/dataeng_news/101"
    assert items[1].score == 1400
    assert "duckdb.org" in items[1].canonical_url

    # 2. Preview disabled
    src_off = _src("telegram_public", "private_preview_off", tier="community", sid="s_tg_off")
    assert telegram_public.collect(src_off, env_store) == []
    assert src_off.state["status"] == "preview_disabled"

    # 3. Disallowed by robots.txt
    robots_mode["allow"] = False
    polite.clear_cache()
    env_store.raw("DELETE FROM http_cache")
    src_blocked = _src("telegram_public", "dataeng_news", tier="community", sid="s_tg_rob")
    assert telegram_public.collect(src_blocked, env_store) == []
    assert src_blocked.state["status"] == "disallowed"


# ==================== telegram_login (source + CLI helper) ====================


class _FakeTelethonClient:
    def __init__(self, session_base: str, api_id: int, api_hash: str, *, messages=None, need_2fa: bool = False):
        self.session_base = session_base
        self.api_id = api_id
        self.api_hash = api_hash
        self._messages = messages or []
        self._need_2fa = need_2fa
        self.authorized = messages is not None
        self.calls: list[str] = []

    async def connect(self):
        self.calls.append("connect")

    async def disconnect(self):
        self.calls.append("disconnect")

    async def is_user_authorized(self) -> bool:
        self.calls.append("is_user_authorized")
        return self.authorized

    async def send_code_request(self, phone: str):
        self.calls.append(f"send_code:{phone}")

    async def sign_in(self, *, phone: str | None = None, code: str | None = None, password: str | None = None):
        if password is not None:
            self.calls.append("sign_in_password")
            self.authorized = True
            Path(f"{self.session_base}.session").write_bytes(b"sqlite-session")
            return
        self.calls.append(f"sign_in:{phone}:{code}")
        if self._need_2fa:
            class SessionPasswordNeededError(Exception):
                pass
            raise SessionPasswordNeededError("2FA required")
        self.authorized = True
        Path(f"{self.session_base}.session").write_bytes(b"sqlite-session")

    async def iter_messages(self, channel: str, limit: int = 20):
        self.calls.append(f"iter_messages:{channel}:{limit}")
        for m in self._messages[:limit]:
            yield m


def test_telegram_login_source_guards_readonly_and_6h_cooldown(env_store, tmp_path, monkeypatch):
    src = _src("telegram_login", "@ml_channel", tier="community", sid="s_tgl")

    # 1. Missing session -> skips silently
    assert telegram_login.collect(src, env_store) == []
    assert src.state["status"] == "skipped_no_session"

    # 2. Session exists, valid credentials, fake read-only Telethon client
    sess = tmp_path / "telegram.session"
    sess.write_bytes(b"fake-session")
    monkeypatch.setenv("TELEGRAM_API_ID", "123456")
    monkeypatch.setenv("TELEGRAM_API_HASH", "deadbeefhash")

    fake_msgs = [
        SimpleNamespace(
            id=501,
            message="New PyTorch 2.6 release notes https://pytorch.org/blog/2-6/?utm_source=tg",
            date=datetime(2026, 11, 24, 10, 0, tzinfo=UTC),
            views=530,
        )
    ]
    created_clients: list[_FakeTelethonClient] = []

    def factory(base, aid, ahash):
        c = _FakeTelethonClient(base, aid, ahash, messages=fake_msgs)
        created_clients.append(c)
        return c

    items = telegram_login.collect(src, env_store, limit=5, client_factory=factory)
    assert len(items) == 1
    assert items[0].platform == "telegram"
    assert items[0].author == "ml_channel"
    assert "pytorch.org/blog/2-6/" in items[0].canonical_url
    assert src.state["status"] == "ok"
    # Strictly read-only: no send/write calls
    assert not any("send_message" in c for c in created_clients[0].calls)

    # 3. Immediate second call within 6 hours -> skipped_cooldown
    assert telegram_login.collect(src, env_store, limit=5, client_factory=factory) == []
    assert src.state["status"] == "skipped_cooldown"
    assert len(created_clients) == 1

    # 4. After 6+ hours -> allowed again
    src.state["last_login_fetch"] = (datetime.now(UTC) - timedelta(hours=7)).isoformat()
    items_again = telegram_login.collect(src, env_store, limit=5, client_factory=factory)
    assert len(items_again) == 1
    assert len(created_clients) == 2


def test_telegram_login_cli_saves_0600_session_with_2fa(tmp_path, monkeypatch):
    monkeypatch.setenv("SIDEQUEST_HOME", str(tmp_path))
    monkeypatch.setenv("TELEGRAM_API_ID", "98765")
    monkeypatch.setenv("TELEGRAM_API_HASH", "hashvalue")

    prompts = iter(["+14155550199", "12345"])
    printed: list[str] = []
    clients: list[_FakeTelethonClient] = []

    def factory(base, aid, ahash):
        c = _FakeTelethonClient(base, aid, ahash, messages=None, need_2fa=True)
        clients.append(c)
        return c

    sess_path = tg_login_cli.run_login(
        client_factory=factory,
        input_fn=lambda _p: next(prompts),
        getpass_fn=lambda _p: "my-2fa-pass",
        print_fn=printed.append,
    )

    assert sess_path == tmp_path / "telegram.session"
    assert sess_path.is_file()
    mode = stat.S_IMODE(sess_path.stat().st_mode)
    assert mode == 0o600
    assert any("risk" in line.lower() for line in printed)
    assert "sign_in_password" in clients[0].calls


def test_telegram_login_cli_requires_env_vars(tmp_path, monkeypatch):
    monkeypatch.setenv("SIDEQUEST_HOME", str(tmp_path))
    monkeypatch.delenv("TELEGRAM_API_ID", raising=False)
    monkeypatch.delenv("TELEGRAM_API_HASH", raising=False)
    with pytest.raises(RuntimeError, match="TELEGRAM_API_ID"):
        tg_login_cli.run_login(print_fn=lambda _s: None)


# ==================== youtube ====================


def test_youtube_atom_feed_title_and_description_only(env_store):
    yt_xml = (FIXTURES / "youtube_feed.xml").read_text("utf-8")
    seen_paths: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        seen_paths.append(f"{req.url.path}?{req.url.query.decode('utf-8')}")
        return httpx.Response(200, text=yt_xml, headers={"content-type": "application/atom+xml"})

    polite.set_transport(httpx.MockTransport(handler))
    src = _src("youtube", "UC_x5XG1OV2P6uZZ5FSM9Ttw", tier="community", sid="s_yt")
    items = youtube.collect(src, env_store, limit=5)

    assert seen_paths == ["/feeds/videos.xml?channel_id=UC_x5XG1OV2P6uZZ5FSM9Ttw"]
    assert len(items) == 2
    assert items[0].platform == "youtube"
    assert items[0].title == "Raft Consensus Explained in 25 Minutes"
    assert "leader election" in items[0].text
    assert items[0].url == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


# ==================== collect.py (canonicalise_url, simhash, dedupe, state) ====================


def test_canonicalise_url_strips_tracking_fragments_slashes_and_unwraps_redirectors():
    assert (
        watch_collect.canonicalise_url("HTTPS://Docs.Example.ORG:443/guide/sql/?utm_source=hn&id=7&fbclid=xyz#intro")
        == "https://docs.example.org/guide/sql?id=7"
    )
    assert (
        watch_collect.canonicalise_url(
            "https://out.reddit.com/t3_abc?url=https%3A%2F%2Fdocs.example.org%2Ffastapi-0120%2F%3Futm_source%3Dreddit%23top"
        )
        == "https://docs.example.org/fastapi-0120"
    )
    assert (
        watch_collect.canonicalise_url(
            "https://t.co/redirect?url=https%3A%2F%2Fdocs.getdbt.com%2Fguides%2Fmigration-v110%2F"
        )
        == "https://docs.getdbt.com/guides/migration-v110"
    )
    assert (
        watch_collect.canonicalise_url(
            "https://www.google.com/url?q=https%3A%2F%2Fexample.org%2Fpage%2F%3Futm_campaign%3D1"
        )
        == "https://example.org/page"
    )
    # Opaque shortener stays normalized without making any network call
    assert watch_collect.canonicalise_url("https://t.co/AbCdEf123/#frag") == "https://t.co/AbCdEf123"


def test_simhash64_and_distance():
    a = watch_collect.simhash64("PostgreSQL 18 introduces asynchronous I/O for sequential scans and vacuum workloads")
    b = watch_collect.simhash64("PostgreSQL 18 introduces asynchronous I/O for sequential scans and vacuum workloads!")
    c = watch_collect.simhash64("Financial accounting IFRS revenue recognition lease liabilities balance sheet audit")
    assert len(a) == 16
    assert watch_collect.simhash_distance(a, a) == 0
    assert watch_collect.simhash_distance(a, b) <= 6
    assert watch_collect.simhash_distance(a, c) > 10


def test_collect_orchestrator_skips_disabled_canonicalises_dedupes_and_persists(env_store):
    hn_json = (FIXTURES / "hn_search.json").read_text("utf-8")
    tg_html = (FIXTURES / "telegram_public.html").read_text("utf-8")

    def handler(req: httpx.Request) -> httpx.Response:
        host = req.headers.get("host", "")
        if req.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /\n", headers={"content-type": "text/plain"})
        if host == "hn.algolia.com":
            return httpx.Response(200, text=hn_json, headers={"content-type": "application/json"})
        if host == "t.me":
            return httpx.Response(200, text=tg_html, headers={"content-type": "text/html"})
        return httpx.Response(404)

    polite.set_transport(httpx.MockTransport(handler))

    s_hn = _src("hn", "postgres", tier="community", sid="src_hn", enabled=True)
    s_tg = _src("telegram_public", "dataeng_news", tier="community", sid="src_tg", enabled=True)
    s_off = _src("rss", "https://should-not-run.example/feed.xml", tier="community", sid="src_off", enabled=False)

    new_items = watch_collect.collect(env_store, [s_hn, s_tg, s_off], limit_per_source=10)
    assert len(new_items) == 4  # 2 from HN + 2 from Telegram; disabled RSS skipped

    # Verify canonicalisation & 64-bit simhash populated on stored items
    by_src = {it.source_id: it for it in new_items}
    hn_pg = [it for it in new_items if it.source_id == "src_hn" and "pg18-aio" in it.canonical_url][0]
    assert hn_pg.canonical_url == "https://blog.example.org/pg18-aio"
    assert len(hn_pg.simhash) == 16

    tg_dbt = [it for it in new_items if it.source_id == "src_tg" and "getdbt" in it.canonical_url][0]
    assert tg_dbt.canonical_url == "https://docs.getdbt.com/guides/migration-v110"

    # Stored in DB + source state & last_checked updated
    stored_items = env_store.all("watch_item", WatchItem)
    assert len(stored_items) == 4
    stored_hn_src = env_store.get("watch_source", "src_hn", WatchSource)
    assert stored_hn_src is not None and stored_hn_src.last_checked is not None
    assert env_store.get("watch_source", "src_off", WatchSource) is None

    # Running again dedupes all 4 items -> returns []
    env_store.raw("DELETE FROM http_cache")
    second_run = watch_collect.collect(env_store, [s_hn, s_tg], limit_per_source=10)
    assert second_run == []
    assert len(env_store.all("watch_item", WatchItem)) == 4


def test_collect_dedupes_repost_with_same_canonical_url_or_near_identical_simhash(env_store):
    # Two different feeds carrying the exact same canonical URL and a forwarded near-duplicate text
    feed_a = """<?xml version="1.0"?><rss version="2.0"><channel><title>A</title>
      <item><title>Guide One</title><link>https://docs.example.org/post/?utm_source=a</link><guid>a1</guid>
      <description>Detailed analysis of Kubernetes gateway API migration and ingress controller retirement timelines across clusters.</description></item>
    </channel></rss>"""
    feed_b = """<?xml version="1.0"?><rss version="2.0"><channel><title>B</title>
      <item><title>Guide One Repost</title><link>https://docs.example.org/post/?utm_source=b#top</link><guid>b1</guid>
      <description>Different summary text but identical canonical link.</description></item>
      <item><title>Guide One</title><link>https://mirror.example.org/repost-copy</link><guid>b2</guid>
      <description>Detailed analysis of Kubernetes gateway API migration and ingress controller retirement timelines across clusters.</description></item>
    </channel></rss>"""

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/robots.txt":
            return httpx.Response(404)
        if req.url.path == "/a.xml":
            return httpx.Response(200, text=feed_a, headers={"content-type": "application/rss+xml"})
        if req.url.path == "/b.xml":
            return httpx.Response(200, text=feed_b, headers={"content-type": "application/rss+xml"})
        return httpx.Response(404)

    polite.set_transport(httpx.MockTransport(handler))
    sa = _src("rss", "https://feed-a.example/a.xml", tier="community", sid="fa")
    sb = _src("rss", "https://feed-b.example/b.xml", tier="community", sid="fb")

    items = watch_collect.collect(env_store, [sa, sb])
    assert len(items) == 1
    assert items[0].canonical_url == "https://docs.example.org/post"


# ==================== suggest.py ====================


def test_suggest_sources_official_deterministic_plus_one_llm_community_batch(env_store):
    env_store.put(
        "profile",
        "me",
        Profile(
            background_text="3 years backend Python",
            clean_text="3 years backend Python",
            role="Backend Platform Engineer",
            region="Germany",
        ),
    )
    env_store.put("skill", "fastapi", Skill(id="fastapi", name="FastAPI"))
    env_store.put("skill", "aws-saa", Skill(id="aws-saa", name="AWS Solutions Architect"))

    resources = [
        Resource(id="r_exam", title="AWS SAA Exam Guide", url="https://aws.amazon.com/certification/exam-guide/", kind="exam_guide"),
        Resource(id="r_docs", title="FastAPI Docs", url="https://fastapi.tiangolo.com/tutorial/", kind="docs"),
        Resource(id="r_gh", title="FastAPI Repo", url="https://github.com/tiangolo/fastapi", kind="docs"),
        Resource(id="r_pypi", title="Pydantic PyPI", url="https://pypi.org/project/pydantic/", kind="article"),
        Resource(id="r_npm", title="React npm", url="https://www.npmjs.com/package/react", kind="article"),
    ]
    for r in resources:
        env_store.put("resource", r.id, r)

    modules = [
        Module(id="m1", title="Exam Prep", resource_id="r_exam", skills=["aws-saa"], hours=4.0),
        Module(id="m2", title="FastAPI Core", resource_id="r_docs", skills=["fastapi"], hours=3.0),
        Module(id="m3", title="FastAPI Source", resource_id="r_gh", skills=["fastapi"], hours=2.0),
        Module(id="m4", title="Pydantic", resource_id="r_pypi", skills=["fastapi"], hours=1.5),
        Module(id="m5", title="React UI", resource_id="r_npm", skills=["react"], hours=2.0),
    ]
    for m in modules:
        env_store.put("module", m.id, m)

    env_store.put(
        "posting",
        "post_1",
        Posting(id="post_1", title="Backend Eng", company="Acme", url="https://acme.example.org/jobs/42", text="FastAPI"),
    )
    # Forbidden host posting must NOT become a watch source
    env_store.put(
        "posting",
        "post_2",
        Posting(id="post_2", title="Ignored LinkedIn", company="Corp", url="https://www.linkedin.com/jobs/99", text="SQL"),
    )

    llm = FakeLLM(
        lambda _sys, _prompt, _schema, _task: {
            "sources": [
                {"kind": "reddit", "target": "r/Python", "label": "r/Python"},
                {"kind": "telegram_public", "target": "@backend_digest", "label": "Backend Digest"},
                {"kind": "hn", "target": "fastapi postgresql", "label": "HN FastAPI & Postgres"},
                {"kind": "rss", "target": "https://pycoders.com/feed", "label": "PyCoder's Weekly"},
                {"kind": "youtube", "target": "UC_x5XG1OV2P6uZZ5FSM9Ttw", "label": "Official Dev Channel"},
            ]
        }
    )

    suggested = watch_suggest.suggest_sources(env_store, llm)

    # Exactly ONE LLM call, with plan context wrapped in data_block
    assert len(llm.calls) == 1
    assert "<plan_context-" in llm.calls[0]["prompt"]

    by_kind: dict[str, list[WatchSource]] = {}
    for s in suggested:
        by_kind.setdefault(s.kind, []).append(s)

    # Official deterministic sources
    assert len(by_kind["page_diff"]) == 3  # r_exam, r_docs, r_gh (kind='docs')
    assert [s.target for s in by_kind["github_releases"]] == ["tiangolo/fastapi"]
    assert {s.target for s in by_kind["registry"]} == {"pypi:pydantic", "npm:react"}
    assert [s.target for s in by_kind["saved_posting"]] == ["https://acme.example.org/jobs/42"]
    for k in ("page_diff", "github_releases", "registry", "saved_posting"):
        assert all(s.tier == "official" and s.enabled is True and s.proposed_by == "system" for s in by_kind[k])

    # Community LLM-proposed sources: all enabled=False and proposed_by='system'
    for k in ("reddit", "telegram_public", "hn", "rss", "youtube"):
        assert len(by_kind[k]) == 1
        src = by_kind[k][0]
        assert src.tier == "community"
        assert src.enabled is False
        assert src.proposed_by == "system"
    assert by_kind["reddit"][0].target == "Python"
    assert by_kind["telegram_public"][0].target == "backend_digest"

    # Re-running preserves user's manual enabled=True toggle on an existing source
    reddit_src = by_kind["reddit"][0].model_copy(update={"enabled": True})
    env_store.put("watch_source", reddit_src.id, reddit_src)
    suggested_again = watch_suggest.suggest_sources(env_store, llm)
    reddit_again = [s for s in suggested_again if s.kind == "reddit"][0]
    assert reddit_again.enabled is True


def test_reddit_falls_back_to_agent_reach_without_credentials(env_store, monkeypatch):
    import json as _json
    import subprocess as _sp

    for var in ("REDDIT_CLIENT_ID", "REDDIT_CLIENT_SECRET"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(reddit.shutil, "which", lambda name: "/bin/agent-reach")
    out = {"ok": True, "items": [
        {"title": "SQL tips : r/learnSQL", "url": "https://www.reddit.com/r/learnSQL/comments/1/x/",
         "author": "u/a", "published_at": "2026-09-11T10:25:28.000Z", "text": "Posted by u/a in r/learnSQL · 43 points · 3 comments"},
        {"title": "low : r/learnSQL", "url": "https://www.reddit.com/r/learnSQL/comments/2/y/",
         "author": "u/b", "published_at": "2026-09-11T10:25:28.000Z", "text": "2 points"},
        {"title": "spoof : r/learnSQL", "url": "https://evil.example/?x=/r/learnSQL/comments/9/",
         "author": "u/d", "published_at": "2026-09-11T10:25:28.000Z", "text": "99 points"},
        {"title": "other sub : r/other", "url": "https://www.reddit.com/r/other/comments/3/z/",
         "author": "u/c", "published_at": "2026-09-11T10:25:28.000Z", "text": "90 points"},
    ]}
    monkeypatch.setattr(reddit.subprocess, "run", lambda *a, **k: _sp.CompletedProcess(a, 0, _json.dumps(out), ""))
    src = _src("reddit", "learnSQL:SQL", tier="community", sid="s_red2")
    items = reddit.collect(src, env_store)
    assert [i.title for i in items] == ["SQL tips"]
    assert items[0].score == 43 and src.state["status"] == "ok"
