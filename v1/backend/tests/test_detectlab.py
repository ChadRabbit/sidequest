"""Tests for the bot-detection transparency lab (detectlab)."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from sidequest.agents.detectlab import BOTD_CDN_URL, run
from sidequest.db import DB
from sidequest.routes import detectlab as detectlab_routes


def _make_client(tmp_path: Path, monkeypatch) -> tuple[TestClient, DB]:
    db = DB(tmp_path / "t.db")
    monkeypatch.setattr(detectlab_routes, "open_db", lambda: (db, {}))
    app = FastAPI()
    app.include_router(detectlab_routes.router)
    return TestClient(app), db


def test_page_serves_pinned_botd_and_checks(tmp_path: Path, monkeypatch) -> None:
    client, _ = _make_client(tmp_path, monkeypatch)
    resp = client.get("/api/detectlab/page", params={"label": "playwright-headless"})
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]
    body = resp.text
    assert BOTD_CDN_URL in body
    assert "navigator.webdriver" in body
    assert "navigator.plugins" in body
    assert "navigator.languages" in body
    assert "WEBGL_debug_renderer_info" in body
    assert "/api/detectlab/report" in body
    assert "playwright-headless" in body

    xss_resp = client.get("/api/detectlab/page", params={"label": '<script>alert("x")</script>'})
    assert xss_resp.status_code == 200
    assert '<script>alert("x")</script>' not in xss_resp.text
    assert "&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;" in xss_resp.text


def test_report_flags_headless_vs_headed_and_builds_cards(tmp_path: Path, monkeypatch) -> None:
    client, _ = _make_client(tmp_path, monkeypatch)

    headless_resp = client.post(
        "/api/detectlab/report",
        json={
            "label": "playwright-headless",
            "botd_bot": True,
            "botd_kind": "HeadlessChrome",
            "webdriver": True,
            "user_agent": "Mozilla/5.0 HeadlessChrome/124.0",
            "plugins_len": 0,
            "languages": [],
            "webgl_vendor": "Google Inc. (Google SwiftShader)",
        },
    )
    assert headless_resp.status_code == 200
    h_data = headless_resp.json()
    assert h_data["headless_ua"] is True
    assert h_data["signals_flagged"] == 6
    assert h_data["flagged_reasons"] == [
        "botd",
        "navigator.webdriver",
        "headless_ua",
        "no_plugins",
        "no_languages",
        "software_webgl",
    ]

    headed_resp = client.post(
        "/api/detectlab/report",
        json={
            "label": "chrome-headed",
            "botd_bot": False,
            "webdriver": False,
            "user_agent": "Mozilla/5.0 Chrome/124.0",
            "plugins_len": 4,
            "languages": ["en-US", "en"],
            "webgl_vendor": "Apple Inc.",
        },
    )
    assert headed_resp.status_code == 200
    c_data = headed_resp.json()
    assert c_data["headless_ua"] is False
    assert c_data["signals_flagged"] == 0
    assert c_data["flagged_reasons"] == []

    cards_resp = client.get("/api/detectlab/cards")
    assert cards_resp.status_code == 200
    cards = cards_resp.json()["cards"]
    assert [c["label"] for c in cards] == ["chrome-headed", "playwright-headless"]
    assert cards[0]["report_count"] == 1
    assert cards[0]["latest_report"]["signals_flagged"] == 0
    assert cards[1]["report_count"] == 1
    assert cards[1]["latest_report"]["signals_flagged"] == 6

    filtered_resp = client.get("/api/detectlab/cards", params={"label": "chrome-headed"})
    assert filtered_resp.status_code == 200
    filtered = filtered_resp.json()["cards"]
    assert len(filtered) == 1
    assert filtered[0]["label"] == "chrome-headed"


def test_header_echo_records_fetcher_headers(tmp_path: Path, monkeypatch) -> None:
    client, _ = _make_client(tmp_path, monkeypatch)

    echo_resp = client.get(
        "/api/detectlab/echo",
        params={"label": "httpx"},
        headers={"User-Agent": "Sidequest/0.3", "Accept-Language": "en-US"},
    )
    assert echo_resp.status_code == 200
    data = echo_resp.json()
    assert data["label"] == "httpx"
    assert data["method"] == "GET"
    assert data["has_accept_language"] is True
    assert data["has_sec_ch_ua"] is False
    assert data["user_agent"] == "Sidequest/0.3"

    cards_resp = client.get("/api/detectlab/cards", params={"label": "httpx"})
    assert cards_resp.status_code == 200
    cards = cards_resp.json()["cards"]
    assert len(cards) == 1
    assert cards[0]["label"] == "httpx"
    assert cards[0]["header_echo_count"] == 1
    assert cards[0]["report_count"] == 0
    assert cards[0]["latest_report"] is None
    assert cards[0]["latest_headers"]["user_agent"] == "Sidequest/0.3"
    assert cards[0]["latest_headers"]["has_accept_language"] is True
    assert cards[0]["latest_headers"]["has_sec_ch_ua"] is False


def test_run_returns_summary(tmp_path: Path, monkeypatch) -> None:
    client, db = _make_client(tmp_path, monkeypatch)

    client.post(
        "/api/detectlab/report",
        json={
            "label": "playwright-headless",
            "botd_bot": True,
            "botd_kind": "HeadlessChrome",
            "webdriver": True,
            "user_agent": "Mozilla/5.0 HeadlessChrome/124.0",
            "plugins_len": 0,
            "languages": [],
            "webgl_vendor": "Google Inc. (Google SwiftShader)",
        },
    )
    client.post(
        "/api/detectlab/report",
        json={
            "label": "chrome-headed",
            "botd_bot": False,
            "webdriver": False,
            "user_agent": "Mozilla/5.0 Chrome/124.0",
            "plugins_len": 4,
            "languages": ["en-US", "en"],
            "webgl_vendor": "Apple Inc.",
        },
    )
    client.get(
        "/api/detectlab/echo",
        params={"label": "httpx"},
        headers={"User-Agent": "Sidequest/0.3", "Accept-Language": "en-US"},
    )

    assert run(db, {}) == "detectlab: 3 labels, 2 reports, 1 header echoes"
