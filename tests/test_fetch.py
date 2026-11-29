"""Comprehensive offline tests for sidequest.fetch (polite, extract, chunk, index)."""

from __future__ import annotations

import email.utils
import io
import json
import socket
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from sidequest.db import Store
from sidequest.fetch import chunk, extract, index, polite
from sidequest.models import Resource, Section

FIXTURES = Path(__file__).parent / "fixtures" / "fetch"


def _make_fake_getaddrinfo(ip_map: dict[str, list[str]], default_ip: str = "93.184.216.34"):
    def fake_getaddrinfo(host, port, *args, **kwargs):
        h = (host or "").lower()
        ips = ip_map.get(h, [default_ip])
        if not ips:
            raise socket.gaierror(-2, "Name or service not known")
        out = []
        for ip in ips:
            fam = socket.AF_INET6 if ":" in ip else socket.AF_INET
            sockaddr = (ip, port or 443, 0, 0) if fam == socket.AF_INET6 else (ip, port or 443)
            out.append((fam, socket.SOCK_STREAM, 6, "", sockaddr))
        return out

    return fake_getaddrinfo


def _build_pdf_bytes(pages_text: list[str], *, outline: list[tuple[str, int]] | None = None, title: str = "") -> bytes:
    """Create a real multi-page PDF with embedded searchable text using pypdf only."""
    writer = PdfWriter()
    if title:
        writer.add_metadata({"/Title": title})

    font_dict = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    font_ref = writer._add_object(font_dict)

    for text in pages_text:
        page = writer.add_blank_page(width=612, height=792)
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref})}
        )
        # Wrap text into lines so PDF text extraction stays clean
        words = text.split()
        lines: list[str] = []
        for i in range(0, len(words), 12):
            line = " ".join(words[i : i + 12])
            escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            lines.append(escaped)

        ops = ["BT", "/F1 10 Tf", "50 740 Td", "14 TL"]
        for idx, ln in enumerate(lines):
            if idx == 0:
                ops.append(f"({ln}) Tj")
            else:
                ops.append(f"T* ({ln}) Tj")
        ops.append("ET")

        stream = DecodedStreamObject()
        stream.set_data("\n".join(ops).encode("latin-1", errors="ignore"))
        page[NameObject("/Contents")] = writer._add_object(stream)

    if outline:
        for heading, page_idx in outline:
            writer.add_outline_item(title=heading, page_number=page_idx)

    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


@pytest.fixture
def store(tmp_path, monkeypatch):
    s = Store(tmp_path / "fetch.db")
    polite.clear_cache()
    monkeypatch.setattr(polite, "get_store", lambda: s)
    yield s
    polite.set_transport(None)
    polite.clear_cache()


# ==================== polite.py tests ====================


def test_vetted_ip_rejects_private_and_non_http(monkeypatch):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        _make_fake_getaddrinfo(
            {
                "public.example": ["93.184.216.34"],
                "local.example": ["127.0.0.1"],
                "lan.example": ["10.0.0.5"],
                "meta.example": ["169.254.169.254"],
                "mixed.example": ["93.184.216.34", "192.168.1.1"],
                "v6local.example": ["::1"],
                "v4mapped.example": ["::ffff:127.0.0.1"],
                "dead.example": [],
            }
        ),
    )

    assert polite.vetted_ip("https://public.example/page") == "93.184.216.34"

    for bad in (
        "file:///etc/passwd",
        "ftp://public.example/file",
        "javascript:alert(1)",
        "https://local.example/x",
        "https://lan.example/x",
        "https://meta.example/latest/meta-data",
        "https://mixed.example/x",
        "https://v6local.example/x",
        "https://v4mapped.example/x",
        "https://dead.example/x",
        "http://127.0.0.1/admin",
        "http://169.254.169.254/latest",
    ):
        with pytest.raises(polite.UnsafeURL):
            polite.vetted_ip(bad)


def test_forbidden_hosts_refused(store, monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", _make_fake_getaddrinfo({}))

    forbidden_urls = [
        "https://linkedin.com/jobs/1",
        "https://www.linkedin.com/in/someone",
        "https://in.linkedin.com/jobs",
        "https://naukri.com/job-listings",
        "https://www.naukri.com/jobs",
        "https://indeed.com/viewjob",
        "https://www.indeed.com/jobs",
        "https://in.indeed.com/jobs",
        "https://indeed.co.uk/jobs",
        "https://uk.indeed.co.uk/jobs",
        "https://indeed.co.in/jobs",
        "https://indeed.com.au/jobs",
        "https://indeed.de/jobs",
    ]
    for url in forbidden_urls:
        with pytest.raises(polite.ForbiddenHost):
            polite.fetch(url, store=store)
        assert not polite.allowed(url, store=store)
        assert not polite.is_live(url, store=store)


def test_pinned_ip_sni_and_user_agent(store, monkeypatch):
    seen_requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(request)
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /\n", headers={"content-type": "text/plain"})
        return httpx.Response(200, text="<h1>Hello</h1>", headers={"content-type": "text/html; charset=utf-8"})

    monkeypatch.setattr(socket, "getaddrinfo", _make_fake_getaddrinfo({"docs.example.org": ["93.184.216.34"]}))
    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(polite, "_transport", transport)

    res = polite.fetch("https://docs.example.org/guide", accept="text/html")
    assert res.status == 200
    assert res.final_url == "https://docs.example.org/guide"
    assert res.text == "<h1>Hello</h1>"
    assert res.bytes_ == b"<h1>Hello</h1>"
    assert not res.from_cache

    page_req = [r for r in seen_requests if r.url.path == "/guide"][0]
    assert page_req.url.host == "93.184.216.34"
    assert page_req.headers["host"] == "docs.example.org"
    assert page_req.extensions.get("sni_hostname") == "docs.example.org"
    assert page_req.headers["user-agent"] == polite.UA
    assert page_req.headers["accept"] == "text/html"


def test_redirect_to_private_ip_and_forbidden_host_refused(store, monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        if request.url.path == "/to-private":
            return httpx.Response(302, headers={"Location": "http://internal.corp/secret"})
        if request.url.path == "/to-forbidden":
            return httpx.Response(302, headers={"Location": "https://www.linkedin.com/jobs/123"})
        if request.url.path == "/to-public":
            return httpx.Response(301, headers={"Location": "https://dest.example/final"})
        if request.url.path == "/final":
            return httpx.Response(200, text="reached", headers={"content-type": "text/plain"})
        return httpx.Response(404)

    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        _make_fake_getaddrinfo(
            {
                "src.example": ["93.184.216.34"],
                "dest.example": ["93.184.216.35"],
                "internal.corp": ["10.10.0.1"],
            }
        ),
    )
    monkeypatch.setattr(polite, "_transport", httpx.MockTransport(handler))
    monkeypatch.setattr(polite.time, "sleep", lambda _s: None)

    with pytest.raises(polite.UnsafeURL):
        polite.fetch("https://src.example/to-private", store=store)

    with pytest.raises(polite.ForbiddenHost):
        polite.fetch("https://src.example/to-forbidden", store=store)

    res = polite.fetch("https://src.example/to-public", store=store)
    assert res.status == 200
    assert res.final_url == "https://dest.example/final"
    assert res.text == "reached"


def test_robots_rfc9309_rules_and_crawl_delay_clamp(store, monkeypatch):
    robots_body = """
User-agent: *
Disallow: /

User-agent: Sidequest
Disallow: /private/
Allow: /private/public-doc
Disallow: /*.secret$
Crawl-delay: 120
"""
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        host = request.headers.get("host", "")
        if request.url.path == "/robots.txt":
            if host == "err500.example":
                return httpx.Response(500, text="err")
            if host == "norobots.example":
                return httpx.Response(404, text="missing")
            return httpx.Response(200, text=robots_body, headers={"content-type": "text/plain"})
        return httpx.Response(200, text="ok", headers={"content-type": "text/plain"})

    monkeypatch.setattr(socket, "getaddrinfo", _make_fake_getaddrinfo({}))
    monkeypatch.setattr(polite, "_transport", httpx.MockTransport(handler))
    monkeypatch.setattr(polite.time, "sleep", lambda s: sleeps.append(s))

    # Specific agent overrides *; longest-match Allow beats shorter Disallow; wildcard+$ works
    assert not polite.allowed("https://site.example/private/secret", store=store)
    assert polite.allowed("https://site.example/private/public-doc", store=store)
    assert not polite.allowed("https://site.example/foo/bar.secret", store=store)
    assert polite.allowed("https://site.example/open/page", store=store)

    with pytest.raises(polite.CrawlDisallowed):
        polite.fetch("https://site.example/private/secret", store=store)

    # Crawl-delay 120 must be clamped to 60s
    polite.fetch("https://site.example/open/p1", store=store)
    polite.fetch("https://site.example/open/p2", store=store)
    assert sleeps, "Expected spacing sleep between consecutive fetches"
    assert 59.0 <= sleeps[-1] <= 61.0

    # 404 robots -> allowed; 500 robots -> disallowed
    assert polite.allowed("https://norobots.example/anything", store=store)
    assert not polite.allowed("https://err500.example/anything", store=store)
    with pytest.raises(polite.CrawlDisallowed):
        polite.fetch("https://err500.example/anything", store=store)


def test_per_host_one_second_spacing(store, monkeypatch):
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(200, text="ok", headers={"content-type": "text/plain"})

    monkeypatch.setattr(socket, "getaddrinfo", _make_fake_getaddrinfo({}))
    monkeypatch.setattr(polite, "_transport", httpx.MockTransport(handler))
    monkeypatch.setattr(polite.time, "sleep", lambda s: sleeps.append(s))

    polite.fetch("https://pace.example/a", store=store)
    polite.fetch("https://pace.example/b", store=store)
    assert any(0.9 <= s <= 1.5 for s in sleeps)


def test_cache_hit_and_304_revalidation(store, monkeypatch):
    net_calls = 0
    seen_if_none_match: list[str | None] = []
    seen_if_modified: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal net_calls
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        net_calls += 1
        inm = request.headers.get("if-none-match")
        ims = request.headers.get("if-modified-since")
        seen_if_none_match.append(inm)
        seen_if_modified.append(ims)
        if inm == '"v1-etag"':
            return httpx.Response(304, headers={"ETag": '"v1-etag"'})
        return httpx.Response(
            200,
            text="Cached article body",
            headers={
                "content-type": "text/html",
                "ETag": '"v1-etag"',
                "Last-Modified": "Wed, 21 Oct 2026 07:28:00 GMT",
            },
        )

    monkeypatch.setattr(socket, "getaddrinfo", _make_fake_getaddrinfo({}))
    monkeypatch.setattr(polite, "_transport", httpx.MockTransport(handler))
    monkeypatch.setattr(polite.time, "sleep", lambda _s: None)

    r1 = polite.fetch("https://cache.example/doc", max_age=3600, store=store)
    assert not r1.from_cache
    assert r1.text == "Cached article body"
    assert net_calls == 1

    # Fresh cache hit: no network request
    r2 = polite.fetch("https://cache.example/doc", max_age=3600, store=store)
    assert r2.from_cache
    assert r2.text == "Cached article body"
    assert net_calls == 1

    # Force conditional revalidation (max_age=0) -> 304 Not Modified reuses cached body
    r3 = polite.fetch("https://cache.example/doc", max_age=0, store=store)
    assert r3.from_cache
    assert r3.status == 200
    assert r3.text == "Cached article body"
    assert net_calls == 2
    assert seen_if_none_match[-1] == '"v1-etag"'
    assert seen_if_modified[-1] == "Wed, 21 Oct 2026 07:28:00 GMT"


def test_retry_after_and_clamp_120s(store, monkeypatch):
    sleeps: list[float] = []
    attempts = {"short": 0, "date": 0}
    future_http_date = email.utils.format_datetime(datetime.now(UTC) + timedelta(seconds=10))

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        if request.url.path == "/short":
            attempts["short"] += 1
            if attempts["short"] == 1:
                return httpx.Response(429, headers={"Retry-After": "4"})
            return httpx.Response(200, text="recovered")
        if request.url.path == "/date":
            attempts["date"] += 1
            if attempts["date"] == 1:
                return httpx.Response(503, headers={"Retry-After": future_http_date})
            return httpx.Response(200, text="recovered-date")
        if request.url.path == "/long":
            return httpx.Response(429, headers={"Retry-After": "9999"})
        return httpx.Response(404)

    monkeypatch.setattr(socket, "getaddrinfo", _make_fake_getaddrinfo({}))
    monkeypatch.setattr(polite, "_transport", httpx.MockTransport(handler))
    monkeypatch.setattr(polite.time, "sleep", lambda s: sleeps.append(s))

    r1 = polite.fetch("https://retry-a.example/short", store=store)
    assert r1.status == 200 and r1.text == "recovered"
    assert 4.0 in sleeps

    r2 = polite.fetch("https://retry-b.example/date", store=store)
    assert r2.status == 200 and r2.text == "recovered-date"
    assert any(8.0 <= s <= 11.5 for s in sleeps)

    # Retry-After > 120s must NOT sleep > 120s; blocks the host instead
    with pytest.raises(polite.Blocked):
        polite.fetch("https://retry-long.example/long", store=store)
    assert all(s <= polite.MAX_SLEEP_S for s in sleeps)


def test_challenge_blocks_host_for_24h(store, monkeypatch):
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        calls += 1
        return httpx.Response(
            200,
            text="<html><title>Just a moment...</title><div id='cf-chl'>Checking</div></html>",
            headers={"content-type": "text/html"},
        )

    monkeypatch.setattr(socket, "getaddrinfo", _make_fake_getaddrinfo({}))
    monkeypatch.setattr(polite, "_transport", httpx.MockTransport(handler))
    monkeypatch.setattr(polite.time, "sleep", lambda _s: None)

    before = time.time()
    with pytest.raises(polite.Blocked):
        polite.fetch("https://shielded.example/page", store=store)
    assert calls == 1

    # Host is persisted in host_state with ~24h block
    rows = store.raw("SELECT * FROM host_state WHERE host = ?", ("shielded.example",))
    assert len(rows) == 1
    assert rows[0]["blocked_until"] >= before + 86300
    assert not polite.allowed("https://shielded.example/page", store=store)

    # Second fetch fails immediately without touching transport
    with pytest.raises(polite.Blocked):
        polite.fetch("https://shielded.example/other", store=store)
    assert calls == 1

    # Unblocking clears state
    polite.unblock("shielded.example", store=store)
    assert polite.allowed("https://shielded.example/page", store=store)


def test_size_cap_2mb_and_is_live(store, monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        if request.url.path == "/huge":
            return httpx.Response(200, content=b"x" * (polite.MAX_BYTES + 1024), headers={"content-type": "text/plain"})
        if request.url.path == "/ok":
            return httpx.Response(200, text="fine", headers={"content-type": "text/plain"})
        return httpx.Response(404, text="not found")

    monkeypatch.setattr(socket, "getaddrinfo", _make_fake_getaddrinfo({}))
    monkeypatch.setattr(polite, "_transport", httpx.MockTransport(handler))
    monkeypatch.setattr(polite.time, "sleep", lambda _s: None)

    with pytest.raises(polite.ResponseTooLarge):
        polite.fetch("https://cap.example/huge", store=store)

    assert polite.is_live("https://cap.example/ok", store=store)
    assert not polite.is_live("https://cap.example/missing", store=store)


# ==================== extract.py tests ====================


def test_extract_html_article_js_shell_and_paywall(store, monkeypatch):
    article_html = (FIXTURES / "article.html").read_text(encoding="utf-8")
    js_shell_html = (FIXTURES / "js_shell.html").read_text(encoding="utf-8")
    paywall_html = (FIXTURES / "paywall.html").read_text(encoding="utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        if request.url.path == "/docs/indexing":
            return httpx.Response(200, text=article_html, headers={"content-type": "text/html"})
        if request.url.path == "/spa":
            return httpx.Response(200, text=js_shell_html, headers={"content-type": "text/html"})
        if request.url.path == "/paywalled":
            return httpx.Response(200, text=paywall_html, headers={"content-type": "text/html"})
        if request.url.path == "/gone":
            return httpx.Response(404, text="not found")
        return httpx.Response(404)

    monkeypatch.setattr(socket, "getaddrinfo", _make_fake_getaddrinfo({}))
    monkeypatch.setattr(polite, "_transport", httpx.MockTransport(handler))
    monkeypatch.setattr(polite.time, "sleep", lambda _s: None)

    art = extract.read("https://docs.example.org/docs/indexing", store=store)
    assert art.live is True
    assert art.readable is True
    assert art.kind == "docs"
    assert art.words >= 300
    assert art.duration_measured is True
    assert art.duration_minutes > 0
    assert len(art.sections) >= 4
    anchors = {s.title: s.anchor_url for s in art.sections}
    assert anchors["Database Indexing Fundamentals"] == "https://docs.example.org/docs/indexing#database-indexing"
    assert anchors["B-Tree Index Structure"] == "https://docs.example.org/docs/indexing#b-tree-structure"
    assert anchors["Composite Indexes and Column Order"] == "https://docs.example.org/docs/indexing#composite-indexes"
    # Heading without id falls back to base URL without fragment
    assert anchors["Monitoring and Maintenance Notes"] == "https://docs.example.org/docs/indexing"

    shell = extract.read("https://app.example.org/spa", store=store)
    assert shell.live is True
    assert shell.readable is False

    pay = extract.read("https://news.example.org/paywalled", store=store)
    assert pay.live is True
    assert pay.readable is False

    gone = extract.read("https://docs.example.org/gone", store=store)
    assert gone.live is False
    assert gone.readable is False


def test_extract_pdf_with_outline_and_five_page_fallback(store, monkeypatch):
    para = (
        "Accounting principles require consistent revenue recognition across reporting periods, careful matching "
        "of expenses to the period in which economic benefits are consumed, and transparent disclosure of contingent "
        "liabilities so investors and auditors can evaluate solvency and operating cash generation accurately. "
    )
    pages = [f"Page {i + 1} content. " + (para * 3) for i in range(7)]

    pdf_with_outline = _build_pdf_bytes(
        pages,
        outline=[("Chapter 1 Foundations", 0), ("Chapter 2 Cash Flows", 3)],
        title="Accounting Guide",
    )
    pdf_no_outline = _build_pdf_bytes(pages, title="No Outline Handbook")
    pdf_empty = _build_pdf_bytes(["Short scan."], title="Scanned")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        if request.url.path == "/outlined.pdf":
            return httpx.Response(200, content=pdf_with_outline, headers={"content-type": "application/pdf"})
        if request.url.path == "/plain.pdf":
            return httpx.Response(200, content=pdf_no_outline, headers={"content-type": "application/pdf"})
        if request.url.path == "/empty.pdf":
            return httpx.Response(200, content=pdf_empty, headers={"content-type": "application/pdf"})
        return httpx.Response(404)

    monkeypatch.setattr(socket, "getaddrinfo", _make_fake_getaddrinfo({}))
    monkeypatch.setattr(polite, "_transport", httpx.MockTransport(handler))
    monkeypatch.setattr(polite.time, "sleep", lambda _s: None)

    r_out = extract.read("https://files.example.org/outlined.pdf", store=store)
    assert r_out.kind == "pdf"
    assert r_out.live is True
    assert r_out.readable is True
    assert r_out.title == "Accounting Guide"
    assert r_out.words >= 300
    assert [s.title for s in r_out.sections] == ["Chapter 1 Foundations", "Chapter 2 Cash Flows"]
    assert [s.anchor_url for s in r_out.sections] == [
        "https://files.example.org/outlined.pdf#page=1",
        "https://files.example.org/outlined.pdf#page=4",
    ]

    r_plain = extract.read("https://files.example.org/plain.pdf", store=store)
    assert r_plain.kind == "pdf"
    assert r_plain.readable is True
    assert len(r_plain.sections) == 2
    assert r_plain.sections[0].anchor_url == "https://files.example.org/plain.pdf#page=1"
    assert r_plain.sections[1].anchor_url == "https://files.example.org/plain.pdf#page=6"

    r_empty = extract.read("https://files.example.org/empty.pdf", store=store)
    assert r_empty.kind == "pdf"
    assert r_empty.live is True
    assert r_empty.readable is False


def test_extract_video_youtube_and_vimeo(store, monkeypatch):
    yt_html = (FIXTURES / "video_youtube.html").read_text(encoding="utf-8")
    vimeo_html = (FIXTURES / "video_vimeo.html").read_text(encoding="utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        host = request.headers.get("host", "")
        if "youtube.com" in host:
            return httpx.Response(200, text=yt_html, headers={"content-type": "text/html"})
        if "vimeo.com" in host:
            return httpx.Response(200, text=vimeo_html, headers={"content-type": "text/html"})
        return httpx.Response(404)

    monkeypatch.setattr(socket, "getaddrinfo", _make_fake_getaddrinfo({}))
    monkeypatch.setattr(polite, "_transport", httpx.MockTransport(handler))
    monkeypatch.setattr(polite.time, "sleep", lambda _s: None)

    yt = extract.read("https://www.youtube.com/watch?v=raft101", store=store)
    assert yt.kind == "video"
    assert yt.live is True
    assert yt.duration_measured is True
    assert yt.duration_minutes == pytest.approx(52.5)
    assert len(yt.sections) == 3
    assert yt.sections[0].title == "Introduction and Motivation"
    assert yt.sections[0].anchor_url == "https://www.youtube.com/watch?v=raft101&t=0"
    assert yt.sections[1].anchor_url == "https://www.youtube.com/watch?v=raft101&t=720"
    assert yt.sections[2].anchor_url == "https://www.youtube.com/watch?v=raft101&t=2100"
    assert yt.sections[0].minutes == pytest.approx(12.0)
    assert yt.sections[1].minutes == pytest.approx(23.0)
    assert yt.sections[2].minutes == pytest.approx(17.5)

    vm = extract.read("https://vimeo.com/123456", store=store)
    assert vm.kind == "video"
    assert vm.duration_measured is True
    assert vm.duration_minutes == pytest.approx(40.0)
    assert len(vm.sections) == 3
    assert vm.sections[1].anchor_url == "https://vimeo.com/123456?t=1080"


def _html_page(title: str, body: str) -> str:
    return f"<html><head><title>{title}</title></head><body><main><h1>{title}</h1><p>{body}</p></main></body></html>"


def test_soft_404_page_is_not_live(store, monkeypatch):
    page = _html_page("Oops, page not found", "Sorry, this page does not exist any more. " + ("Try the home page. " * 20))

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(200, text=page, headers={"content-type": "text/html"})

    monkeypatch.setattr(socket, "getaddrinfo", _make_fake_getaddrinfo({}))
    monkeypatch.setattr(polite, "_transport", httpx.MockTransport(handler))
    monkeypatch.setattr(polite.time, "sleep", lambda _s: None)
    res = extract.read("https://example.com/removed-course", store=store)
    assert res.live is False
    assert res.readable is False


def test_normal_900_word_article_not_flagged():
    assert extract.looks_like_soft_404("A long guide", "word " * 900, 900) is False
    # a 404 mention deep in a real article must not flag it either
    text = ("lorem ipsum dolor " * 100) + " see error 404 in the logs"
    assert extract.looks_like_soft_404("Debugging guide", text, 900) is False


def test_short_valid_page_storyboarding_basics_not_flagged():
    text = "Storyboarding basics: sketch each shot, note the camera move and the timing. " * 4
    assert extract.looks_like_soft_404("Storyboarding basics", text, len(text.split())) is False


def test_extract_read_text_and_kind_heuristics():
    md = "# Module 1\n" + ("word " * 120) + "\n\n## Module 2\n" + ("term " * 140)
    res = extract.read_text("My Study Notes", md)
    assert res.kind == "user_text"
    assert res.origin == "user"
    assert res.live is True
    assert res.readable is True
    assert res.words == 260
    assert len(res.sections) == 2
    assert res.sections[0].title == "Module 1"
    assert res.sections[1].title == "Module 2"

    assert extract.detect_kind("https://ocw.mit.edu/courses/6-006/") == "course"
    assert extract.detect_kind("https://openstax.org/details/books/calculus-1") == "book"
    assert extract.detect_kind("https://docs.python.org/3/library/sqlite3.html") == "docs"
    assert extract.detect_kind("https://aws.amazon.com/certification/exam-guide/") == "exam_guide"


# ==================== chunk.py tests ====================


def test_chunk_merges_small_adjacent_sections():
    # Six 600-word sections (4.8 min each, total 3,600 words = 28.8 min)
    sections = [
        Section(
            title=f"Part {i}",
            anchor_url=f"https://docs.example.org/guide#part-{i}",
            words=600,
            minutes=chunk.minutes_for_words(600),
            text=("concept " * 600).strip(),
        )
        for i in range(1, 7)
    ]
    res = Resource(
        id="r1",
        title="Guide",
        url="https://docs.example.org/guide",
        kind="docs",
        live=True,
        readable=True,
        words=3600,
        duration_minutes=chunk.minutes_for_words(3600),
        duration_measured=True,
        sections=sections,
    )
    out = chunk.split(res, min_minutes=20, max_minutes=45)
    assert len(out) == 1
    assert out[0].anchor_url == "https://docs.example.org/guide#part-1"
    assert out[0].words == 3600
    assert out[0].minutes == pytest.approx(3600 / 200.0 * 1.6, abs=0.1)
    assert 20.0 <= out[0].minutes <= 45.0


def test_chunk_splits_long_section_on_paragraphs():
    # Build a single 7,500-word section (60 min > 45 min) of 30 paragraphs x 250 words
    paras = [f"Paragraph {i}: " + " ".join(["analysis"] * 248) for i in range(30)]
    long_text = "\n\n".join(paras)
    res = Resource(
        id="r2",
        title="Long Chapter",
        url="https://book.example.org/ch1",
        kind="book",
        live=True,
        readable=True,
        words=7500,
        duration_minutes=60.0,
        duration_measured=True,
        sections=[
            Section(
                title="Chapter 1",
                anchor_url="https://book.example.org/ch1#start",
                words=7500,
                minutes=60.0,
                text=long_text,
            )
        ],
    )
    out = chunk.split(res, min_minutes=20, max_minutes=45)
    assert len(out) >= 3
    for s in out:
        assert 1500 <= s.words <= 2500
        assert s.minutes == pytest.approx(s.words / 200.0 * 1.6, abs=0.1)
        assert s.anchor_url == "https://book.example.org/ch1#start"
    assert sum(s.words for s in out) == 7500


def test_chunk_video_slices_15_to_20_min():
    # Video with one long 45-min chapter and two short 7-min chapters
    res = Resource(
        id="v1",
        title="Systems Lecture",
        url="https://www.youtube.com/watch?v=abc",
        kind="video",
        live=True,
        readable=False,
        duration_minutes=59.0,
        duration_measured=True,
        sections=[
            Section(title="Intro", anchor_url="https://www.youtube.com/watch?v=abc&t=0", minutes=7.0, text="Intro"),
            Section(title="Setup", anchor_url="https://www.youtube.com/watch?v=abc&t=420", minutes=7.0, text="Setup"),
            Section(
                title="Core Lecture",
                anchor_url="https://www.youtube.com/watch?v=abc&t=840",
                minutes=45.0,
                text="Core Lecture",
            ),
        ],
    )
    out = chunk.split(res)
    # 7+7=14 (merged), 45 split into 3 x 15 min
    assert len(out) == 4
    assert out[0].minutes == pytest.approx(14.0)
    assert out[0].anchor_url == "https://www.youtube.com/watch?v=abc&t=0"
    for s in out[1:]:
        assert 15.0 <= s.minutes <= 20.0
        assert "&t=" in s.anchor_url

    # Video without chapters -> 15-20 min slices from duration
    res_no_ch = Resource(
        id="v2",
        title="Full Talk",
        url="https://www.youtube.com/watch?v=xyz",
        kind="video",
        live=True,
        duration_minutes=54.0,
        duration_measured=True,
    )
    slices = chunk.split(res_no_ch)
    assert len(slices) == 3
    assert all(15.0 <= s.minutes <= 20.0 for s in slices)
    assert slices[0].anchor_url == "https://www.youtube.com/watch?v=xyz&t=0"
    assert slices[1].anchor_url == "https://www.youtube.com/watch?v=xyz&t=1080"


def test_chunk_unreadable_fallback_and_measured_flag():
    unreadable = Resource(id="u1", title="Paywalled Book", url="https://x.example/b", live=True, readable=False)
    assert not chunk.is_measured(unreadable)
    out = chunk.split(unreadable, min_minutes=20, max_minutes=45)
    assert len(out) == 1
    assert out[0].minutes == 20.0


def test_read_course_follows_toc_respects_robots_and_stops_on_challenge(store, monkeypatch):
    lesson_body = " ".join(["select", "from", "where", "join", "group", "order"] * 30)  # 180 words per lesson
    landing_html = """
    <html><head><title>SQLBolt Interactive</title></head><body>
      <header><a href="/about">About</a><a href="/pricing">Pricing</a></header>
      <main>
        <h1>Learn SQL</h1>
        <p>Interactive SQL lessons.</p>
        <ol>
          <li><a href="/lesson/1">Lesson 1: SELECT queries</a></li>
          <li><a href="/lesson/2">Lesson 2: Constraints</a></li>
          <li><a href="/lesson/3">Lesson 3: Filtering</a></li>
          <li><a href="/lesson/4">Lesson 4: Joins</a></li>
        </ol>
      </main>
    </body></html>
    """
    visited: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /lesson/2\n", headers={"content-type": "text/plain"})
        visited.append(path)
        if path == "/":
            return httpx.Response(200, text=landing_html, headers={"content-type": "text/html"})
        if path == "/lesson/1":
            return httpx.Response(200, text=f"<html><body><main><h1>SELECT</h1><p>{lesson_body}</p></main></body></html>", headers={"content-type": "text/html"})
        if path == "/lesson/3":
            return httpx.Response(200, text=f"<html><body><main><h1>Filtering</h1><p>{lesson_body}</p></main></body></html>", headers={"content-type": "text/html"})
        if path == "/lesson/4":
            return httpx.Response(200, text="<html><title>Just a moment...</title><div id='cf-chl'></div></html>", headers={"content-type": "text/html"})
        return httpx.Response(404)

    monkeypatch.setattr(socket, "getaddrinfo", _make_fake_getaddrinfo({}))
    monkeypatch.setattr(polite, "_transport", httpx.MockTransport(handler))
    monkeypatch.setattr(polite.time, "sleep", lambda _s: None)

    res = extract.read_course("https://course.example/", max_pages=40, store=store)
    assert res.live is True
    assert res.readable is True  # 180 + 180 = 360 >= 300
    assert [s.title for s in res.sections] == ["Lesson 1: SELECT queries", "Lesson 3: Filtering"]
    assert [s.anchor_url for s in res.sections] == [
        "https://course.example/lesson/1",
        "https://course.example/lesson/3",
    ]
    assert "/lesson/2" not in visited  # disallowed by robots.txt
    assert "/lesson/4" in visited  # stopped cleanly on challenge without failing whole course


def test_chunk_merges_across_lessons_and_enforces_20_to_45_min():
    # 6 lessons x 1,000 words (8 min each) -> total 48 min -> two 24-min blocks
    lessons = [
        Section(
            title=f"Lesson {i}: Topic {i}",
            anchor_url=f"https://sql.example/lesson/{i}",
            words=1000,
            minutes=8.0,
            text=("query " * 1000).strip(),
        )
        for i in range(1, 7)
    ]
    res = Resource(
        id="r_lessons",
        title="SQL Lessons",
        url="https://sql.example/",
        kind="practice",
        live=True,
        readable=True,
        words=6000,
        duration_minutes=48.0,
        duration_measured=True,
        sections=lessons,
    )
    out = chunk.split(res)
    assert len(out) == 2
    assert all(20.0 <= b.minutes <= 45.0 for b in out)
    assert out[0].anchor_url == "https://sql.example/lesson/1"
    assert out[0].title.startswith("Lesson 1-3:")
    assert out[1].anchor_url == "https://sql.example/lesson/4"
    assert out[1].title.startswith("Lesson 4-6:")

    # Resource whose total is under 20 min yields one shorter block
    tiny = Resource(
        id="r_tiny",
        title="Quick Note",
        url="https://sql.example/tiny",
        kind="article",
        live=True,
        readable=True,
        words=1000,
        duration_minutes=8.0,
        duration_measured=True,
        sections=[
            Section(title="Lesson 1: Intro", anchor_url="https://sql.example/l1", words=500, minutes=4.0, text=("word " * 500).strip()),
            Section(title="Lesson 2: End", anchor_url="https://sql.example/l2", words=500, minutes=4.0, text=("word " * 500).strip()),
        ],
    )
    tiny_out = chunk.split(tiny)
    assert len(tiny_out) == 1
    assert tiny_out[0].minutes == pytest.approx(8.0)


# ==================== index.py tests ====================


def test_index_lookup_uses_polite_fetch_across_sources(store, monkeypatch):
    ocw_html = (FIXTURES / "mit_ocw_search.html").read_text(encoding="utf-8")
    seen_hosts: set[str] = set()

    def handler(request: httpx.Request) -> httpx.Response:
        host = request.headers.get("host", "")
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /\n", headers={"content-type": "text/plain"})
        seen_hosts.add(host)
        assert request.headers.get("user-agent") == polite.UA

        if host == "en.wikipedia.org":
            payload = {
                "pages": [
                    {
                        "key": "Raft_(algorithm)",
                        "title": "Raft (algorithm)",
                        "excerpt": "<span>Raft</span> is a consensus algorithm.",
                    }
                ]
            }
            return httpx.Response(200, text=json.dumps(payload), headers={"content-type": "application/json"})
        if host == "en.wikibooks.org":
            payload = {
                "pages": [
                    {
                        "key": "Distributed_Systems",
                        "title": "Distributed Systems",
                        "description": "Open textbook on distributed systems",
                    }
                ]
            }
            return httpx.Response(200, text=json.dumps(payload), headers={"content-type": "application/json"})
        if host == "openlibrary.org":
            payload = {
                "docs": [
                    {
                        "key": "/works/OL17930368W",
                        "title": "Designing Data-Intensive Applications",
                        "author_name": ["Martin Kleppmann"],
                        "publisher": ["O'Reilly Media"],
                        "first_publish_year": 2017,
                    }
                ]
            }
            return httpx.Response(200, text=json.dumps(payload), headers={"content-type": "application/json"})
        if host == "ocw.mit.edu":
            return httpx.Response(200, text=ocw_html, headers={"content-type": "text/html"})
        return httpx.Response(404)

    monkeypatch.setattr(socket, "getaddrinfo", _make_fake_getaddrinfo({}))
    monkeypatch.setattr(polite, "_transport", httpx.MockTransport(handler))
    monkeypatch.setattr(polite.time, "sleep", lambda _s: None)

    hits = index.lookup("Distributed Systems", "MIT", store=store)
    urls = [h.url for h in hits]
    assert "https://en.wikipedia.org/wiki/Raft_(algorithm)" in urls
    assert "https://en.wikibooks.org/wiki/Distributed_Systems" in urls
    assert "https://openlibrary.org/works/OL17930368W" in urls
    assert "https://ocw.mit.edu/courses/6-824-distributed-computer-systems-engineering-spring-2020/" in urls
    assert seen_hosts == {"en.wikipedia.org", "en.wikibooks.org", "openlibrary.org", "ocw.mit.edu"}
    # HTML tags stripped from Wikipedia excerpt
    wiki_hit = [h for h in hits if "wikipedia.org" in h.url][0]
    assert "<span>" not in wiki_hit.snippet
    assert "Raft is a consensus algorithm." in wiki_hit.snippet


def test_index_lookup_resilient_to_partial_failures_and_openstax(store, monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        host = request.headers.get("host", "")
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        if host == "en.wikipedia.org":
            return httpx.Response(500, text="server error")
        if host == "en.wikibooks.org":
            return httpx.Response(403, text="blocked")
        if host == "openlibrary.org":
            return httpx.Response(200, text=json.dumps({"docs": []}), headers={"content-type": "application/json"})
        if host == "ocw.mit.edu":
            return httpx.Response(200, text="<html><body></body></html>", headers={"content-type": "text/html"})
        if host == "openstax.org":
            payload = {
                "items": [
                    {
                        "title": "Calculus Volume 1",
                        "slug": "calculus-volume-1",
                        "description": "<p>Open textbook for first-semester calculus.</p>",
                    }
                ]
            }
            return httpx.Response(200, text=json.dumps(payload), headers={"content-type": "application/json"})
        return httpx.Response(404)

    monkeypatch.setattr(socket, "getaddrinfo", _make_fake_getaddrinfo({}))
    monkeypatch.setattr(polite, "_transport", httpx.MockTransport(handler))
    monkeypatch.setattr(polite.time, "sleep", lambda _s: None)

    hits = index.lookup("Calculus Volume 1", "OpenStax", store=store)
    assert len(hits) == 1
    assert hits[0].url == "https://openstax.org/details/books/calculus-volume-1"
    assert hits[0].title == "Calculus Volume 1"


def test_status_401_403_and_exhausted_429_block_host(store, monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        host = request.headers.get("host", "")
        if host == "unauth.example":
            return httpx.Response(401, text="Unauthorized")
        if host == "forbid.example":
            return httpx.Response(403, text="Forbidden")
        if host == "rate.example":
            return httpx.Response(429, text="Too Many Requests")
        return httpx.Response(200, text="ok")

    monkeypatch.setattr(socket, "getaddrinfo", _make_fake_getaddrinfo({}))
    monkeypatch.setattr(polite, "_transport", httpx.MockTransport(handler))
    monkeypatch.setattr(polite.time, "sleep", lambda _s: None)

    for host, expected_reason in (
        ("unauth.example", "status_401"),
        ("forbid.example", "status_403"),
        ("rate.example", "429_after_retries"),
    ):
        with pytest.raises(polite.Blocked):
            polite.fetch(f"https://{host}/p", store=store)
        row = store.raw("SELECT last_challenge, blocked_until FROM host_state WHERE host = ?", (host,))[0]
        assert row["last_challenge"] == expected_reason
        assert row["blocked_until"] > time.time()



def test_course_links_ignore_site_top_menu_and_find_body_toc():
    from lxml import html as lxml_html

    from sidequest.fetch.extract import _extract_course_links

    page = """<html><body>
    <nav><ul><li><a href="/download/">Download</a></li><li><a href="/community/">Community</a></li>
    <li><a href="/developer/">Developers</a></li><li><a href="/about/">About us</a></li></ul></nav>
    <div id="docContent"><div class="toc">
    <a href="/docs/current/sql-syntax.html">SQL Syntax</a>
    <a href="/docs/current/ddl.html">Data Definition</a>
    <a href="/docs/current/dml.html">Data Manipulation</a>
    <a href="/docs/current/queries.html">Queries</a></div></div></body></html>"""
    links = _extract_course_links(lxml_html.fromstring(page), "https://example.org/docs/current/sql.html")
    assert [t for _u, t in links] == ["SQL Syntax", "Data Definition", "Data Manipulation", "Queries"]


def test_reach_clean_markdown_and_guards(monkeypatch):
    from sidequest.fetch import reach

    md = "[Home](https://x.org)\n# Joins\nA join combines rows from two tables using a related column between them.\n![img](a.png)\nMenu"
    out = reach.clean_markdown(md)
    assert "https://" not in out and "Menu" not in out and "# Joins" in out
    assert reach._public_http("http://127.0.0.1:4321/x") is False
    assert reach._public_http("https://www.linkedin.com/jobs/view/1") is False
    assert reach._public_http("http://169.254.169.254/latest/meta-data") is False
    monkeypatch.delenv("SIDEQUEST_REACH_BROWSER", raising=False)
    assert reach._browser_available() is False
    monkeypatch.setenv("SIDEQUEST_NO_REACH", "1")
    assert reach.available() is False


def test_real_chrome_needs_recorded_consent(monkeypatch, tmp_path):
    from sidequest.fetch import reach

    monkeypatch.setenv("SIDEQUEST_HOME", str(tmp_path))
    monkeypatch.delenv("SIDEQUEST_NO_REACH", raising=False)
    monkeypatch.setattr(reach.shutil, "which", lambda _n: "/bin/x")
    monkeypatch.setattr(reach, "chrome_path", lambda: "/chrome")
    assert reach.real_browser_enabled() is False
    reach.set_consent(True)
    assert reach.real_browser_enabled() is True
    reach.set_consent(False)
    assert reach.real_browser_enabled() is False


def test_market_find_postings_filters_boards_and_non_postings(monkeypatch):
    from sidequest.fetch import extract
    from sidequest.models import Profile, Resource, SearchHit, Section
    from sidequest.tracks import rescue  # noqa: F401  (ensures package import path is fine)
    from sidequest.targets import market

    profile = Profile(background_text="t", clean_text="t", role="Forward Deployed Engineer", seniority="mid", hours_per_week=5)

    class FakeLLM:
        def search(self, query, *, max_results=8):
            return [
                SearchHit(title="x", url="https://www.linkedin.com/jobs/view/1"),
                SearchHit(title="x", url="https://jobs.lever.co/acme/abc"),
                SearchHit(title="x", url="https://blog.example.com/what-is-a-fde"),
            ]

    assert not market.looks_like_posting("What is a forward deployed engineer? A guide", "Responsibilities requirements apply " * 60, "Forward Deployed Engineer")
    posting_text = ("About the role. Apply now. Responsibilities: build and ship AI features with customers. " * 12
                    + " Requirements: Python, LLM APIs. Nice to have: agents. " * 6)

    def fake_read(url, **_k):
        if "lever.co" in url:
            return Resource(id="r1", url=url, title="Forward Deployed Engineer - Acme", publisher="Acme", kind="docs",
                            live=True, readable=True, words=400, sections=[Section(title="t", anchor_url=url, text=posting_text)])
        return Resource(id="r2", url=url, title="What is a FDE", publisher="blog", kind="article", live=True,
                        readable=True, words=300, sections=[Section(title="t", anchor_url=url, text="A long essay " * 100)])

    monkeypatch.setattr(extract, "read", fake_read)
    out = market.find_postings(FakeLLM(), profile, set())
    assert [p.url for p in out] == ["https://jobs.lever.co/acme/abc"]
    assert out[0].source == "market" and out[0].company == ""
    assert not market.keep_url("https://www.linkedin.com/jobs/view/1", set())
    assert not market.keep_url("https://www.indeed.com/viewjob?jk=1", set())
