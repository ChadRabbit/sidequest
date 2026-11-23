"""Sidequest polite crawler core.

Compliance is the point: identify honestly, obey robots.txt, never hammer,
re-use cached data, and stop at any bot challenge instead of escalating.
"""

from __future__ import annotations

import email.utils
import json
import random
import statistics
import time
import urllib.robotparser
from datetime import UTC, datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlparse

import httpx
from dataclasses import dataclass

from ..config import Settings
from ..db import DB, now
from ..net import UnsafeURL, safe_get

UA = "Sidequest/0.3 (+https://github.com/ChadRabbit/sidequest; personal career research bot)"

CHALLENGE_MARKERS = [
    "cf-chl",
    "just a moment",
    "captcha",
    "verify you are human",
    "px-captcha",
    "datadome",
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS http_cache (
  url TEXT PRIMARY KEY,
  etag TEXT,
  last_modified TEXT,
  status INTEGER,
  body TEXT,
  content_type TEXT,
  fetched_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS crawl_log (
  id INTEGER PRIMARY KEY,
  host TEXT NOT NULL,
  url TEXT NOT NULL,
  status INTEGER,
  from_cache INTEGER NOT NULL DEFAULT 0,
  ms INTEGER,
  note TEXT,
  at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS host_state (
  host TEXT PRIMARY KEY,
  next_allowed_at REAL,
  fail_streak INTEGER DEFAULT 0,
  blocked_until REAL,
  last_challenge TEXT
);
"""


MAX_SLEEP_S = 120.0        # never sleep longer than this inside one fetch
MAX_CRAWL_DELAY_S = 60.0   # clamp robots.txt Crawl-delay


class Blocked(Exception):
    """Raised when a host presents a bot challenge or is currently blocked."""
    pass


class CrawlDisallowed(Exception):
    """Raised when robots.txt disallows crawling the URL."""
    pass


@dataclass
class FetchResult:
    status: int
    body_text: str | None = None
    json: Any = None
    from_cache: bool = False
    url: str = ""


def ensure_schema(db: DB) -> None:
    with db.conn() as c:
        c.executescript(SCHEMA)


def parse_retry_after(value: str | None) -> float | None:
    if not value:
        return None
    val = value.strip()
    try:
        return max(0.0, float(val))
    except ValueError:
        pass
    try:
        dt = email.utils.parsedate_to_datetime(val)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        now_dt = datetime.now(timezone.utc)
        return max(0.0, (dt - now_dt).total_seconds())
    except Exception:
        return None


def is_challenge(status_code: int, body: str) -> tuple[bool, str]:
    if status_code in (401, 403):
        return True, f"status_{status_code}"
    lowered = body.lower() if body else ""
    for marker in CHALLENGE_MARKERS:
        if marker in lowered:
            return True, f"marker_{marker}"
    return False, ""


# In-memory cache for robots.txt parser & state: host -> (timestamp, parser, is_5xx, crawl_delay)
_robots_cache: dict[str, tuple[float, urllib.robotparser.RobotFileParser | None, bool, float | None]] = {}


def clear_cache() -> None:
    """Clear in-memory robots cache."""
    _robots_cache.clear()


def _get_robots(
    db: DB, scheme: str, host: str, port_str: str
) -> tuple[urllib.robotparser.RobotFileParser | None, bool, float | None]:
    robots_url = f"{scheme}://{host}{port_str}/robots.txt"
    now_ts = time.time()

    st = db.one("SELECT blocked_until FROM host_state WHERE host=?", host)
    if st and st.get("blocked_until") and st["blocked_until"] > now_ts:
        return None, True, None

    if host in _robots_cache:
        cached_time, rp, is_5xx, crawl_delay = _robots_cache[host]
        if now_ts - cached_time < 86400:
            return rp, is_5xx, crawl_delay

    cached = db.one("SELECT * FROM http_cache WHERE url=?", robots_url)
    if cached and cached.get("fetched_at"):
        try:
            cached_dt = datetime.fromisoformat(cached["fetched_at"])
            age = (datetime.now(UTC) - cached_dt).total_seconds()
        except Exception:
            age = 99999999.0
        if age < 86400:
            status = cached.get("status")
            if status == 404:
                _robots_cache[host] = (now_ts, None, False, None)
                return None, False, None
            if status and status >= 500:
                _robots_cache[host] = (now_ts, None, True, None)
                return None, True, None
            if status == 200:
                rp = urllib.robotparser.RobotFileParser()
                rp.parse((cached.get("body") or "").splitlines())
                cd = rp.crawl_delay("Sidequest")
                if cd is None:
                    cd = rp.crawl_delay("*")
                _robots_cache[host] = (now_ts, rp, False, cd)
                return rp, False, cd

    # Fetch fresh robots.txt
    try:
        resp, _ = safe_get(robots_url, headers={"User-Agent": UA})
        if resp.status_code == 404:
            db.run(
                "INSERT INTO http_cache(url, etag, last_modified, status, body, content_type, fetched_at) "
                "VALUES(?,?,?,?,?,?,?) ON CONFLICT(url) DO UPDATE SET "
                "status=excluded.status, body=excluded.body, fetched_at=excluded.fetched_at",
                robots_url, None, None, 404, "", resp.headers.get("content-type"), now()
            )
            _robots_cache[host] = (now_ts, None, False, None)
            return None, False, None
        if resp.status_code >= 500:
            _robots_cache[host] = (now_ts, None, True, None)
            return None, True, None
        if resp.status_code == 200:
            body = resp.text
            rp = urllib.robotparser.RobotFileParser()
            rp.parse(body.splitlines())
            cd = rp.crawl_delay("Sidequest")
            if cd is None:
                cd = rp.crawl_delay("*")
            db.run(
                "INSERT INTO http_cache(url, etag, last_modified, status, body, content_type, fetched_at) "
                "VALUES(?,?,?,?,?,?,?) ON CONFLICT(url) DO UPDATE SET "
                "etag=excluded.etag, last_modified=excluded.last_modified, status=excluded.status, "
                "body=excluded.body, content_type=excluded.content_type, fetched_at=excluded.fetched_at",
                robots_url, resp.headers.get("etag"), resp.headers.get("last-modified"),
                200, body, resp.headers.get("content-type"), now()
            )
            _robots_cache[host] = (now_ts, rp, False, cd)
            return rp, False, cd
        # Any other status code (e.g. 403, 401)
        _robots_cache[host] = (now_ts, None, True, None)
        return None, True, None
    except Exception:
        # Network or connection error: disallow for that run
        _robots_cache[host] = (now_ts, None, True, None)
        return None, True, None


def allowed(db: DB, url: str) -> bool:
    ensure_schema(db)
    u = urlparse(url)
    host = (u.hostname or "").lower()
    if not host:
        return False

    st = db.one("SELECT blocked_until FROM host_state WHERE host=?", host)
    if st and st.get("blocked_until") and st["blocked_until"] > time.time():
        return False

    port_str = f":{u.port}" if u.port and (
        (u.scheme == "https" and u.port != 443) or (u.scheme == "http" and u.port != 80)
    ) else ""
    rp, is_5xx, _ = _get_robots(db, u.scheme or "https", host, port_str)
    if is_5xx:
        return False
    if rp is None:
        return True
    return rp.can_fetch("Sidequest", url)


def fetch(
    db: DB,
    url: str,
    *,
    kind: str = "text",
    max_age: int = 21600,
    settings: Settings | dict | None = None,
) -> FetchResult:
    ensure_schema(db)
    u = urlparse(url)
    host = (u.hostname or "").lower()
    if not host:
        raise UnsafeURL(f"Invalid URL host: {url}")

    now_ts = time.time()

    # 1. Check if host is currently blocked
    st = db.one("SELECT * FROM host_state WHERE host=?", host)
    if st and st.get("blocked_until") and st["blocked_until"] > now_ts:
        raise Blocked(f"Host {host} is blocked until {st['blocked_until']}")

    # 2. Check fresh cache
    cached = db.one("SELECT * FROM http_cache WHERE url=?", url)
    if cached and cached.get("fetched_at"):
        try:
            cached_dt = datetime.fromisoformat(cached["fetched_at"])
            age = (datetime.now(UTC) - cached_dt).total_seconds()
        except Exception:
            age = 99999999.0
        if age < max_age:
            db.run(
                "INSERT INTO crawl_log(host, url, status, from_cache, ms, note, at) "
                "VALUES(?,?,?,?,?,?,?)",
                host, url, cached["status"], 1, 0, "cache_hit", now()
            )
            parsed_json = None
            if kind == "json" and cached.get("body"):
                try:
                    parsed_json = json.loads(cached["body"])
                except Exception:
                    parsed_json = None
            return FetchResult(
                status=cached["status"],
                body_text=cached.get("body"),
                json=parsed_json,
                from_cache=True,
                url=url,
            )

    # 3. Check robots.txt permissions
    if not allowed(db, url):
        st = db.one("SELECT * FROM host_state WHERE host=?", host)
        if st and st.get("blocked_until") and st["blocked_until"] > time.time():
            raise Blocked(f"Host {host} is blocked until {st['blocked_until']}")
        db.run(
            "INSERT INTO crawl_log(host, url, status, from_cache, ms, note, at) "
            "VALUES(?,?,?,?,?,?,?)",
            host, url, 0, 0, 0, "disallowed", now()
        )
        raise CrawlDisallowed(f"robots.txt disallows {url}")

    # 4. Politeness spacing
    st = db.one("SELECT * FROM host_state WHERE host=?", host)
    if st and st.get("next_allowed_at") and st["next_allowed_at"] > time.time():
        wait_s = st["next_allowed_at"] - time.time()
        if wait_s > 0:
            time.sleep(min(wait_s, MAX_SLEEP_S))

    # Headers for conditional request
    req_headers = {"User-Agent": UA}
    if cached:
        if cached.get("etag"):
            req_headers["If-None-Match"] = cached["etag"]
        if cached.get("last_modified"):
            req_headers["If-Modified-Since"] = cached["last_modified"]

    # 5. Fetch with backoff / retry (429/503: max 3 tries)
    max_tries = 3
    resp: httpx.Response | None = None
    final_url = url
    ms = 0

    for attempt in range(max_tries):
        t0 = time.time()
        try:
            resp, final_url = safe_get(url, headers=req_headers)
            ms = int((time.time() - t0) * 1000)
        except Exception as e:
            ms = int((time.time() - t0) * 1000)
            db.run(
                "INSERT INTO crawl_log(host, url, status, from_cache, ms, note, at) "
                "VALUES(?,?,?,?,?,?,?)",
                host, url, 0, 0, ms, "error", now()
            )
            current_fail = (st.get("fail_streak") or 0) if st else 0
            db.run(
                "INSERT INTO host_state(host, fail_streak) VALUES(?,?) "
                "ON CONFLICT(host) DO UPDATE SET fail_streak=excluded.fail_streak",
                host, current_fail + 1
            )
            raise e

        if resp.status_code in (429, 503) and attempt < max_tries - 1:
            retry_after = parse_retry_after(resp.headers.get("retry-after"))
            if retry_after is not None and retry_after > MAX_SLEEP_S:
                # The server wants us gone for longer than we'll block a run: skip the host until then.
                db.run(
                    "INSERT INTO host_state(host, next_allowed_at, fail_streak, blocked_until, last_challenge) "
                    "VALUES(?,?,?,?,?) ON CONFLICT(host) DO UPDATE SET blocked_until=excluded.blocked_until, "
                    "last_challenge=excluded.last_challenge",
                    host, time.time() + min(retry_after, 7 * 86400), 0, time.time() + min(retry_after, 7 * 86400),
                    "retry_after_long",
                )
                raise Blocked(f"{host} asked us to wait {int(retry_after)}s; skipping it until then")
            if retry_after is not None:
                wait_time = max(0.0, retry_after)
            else:
                backoff = min(120.0, 2.0 * (2 ** attempt))
                wait_time = random.uniform(0.0, backoff)
            time.sleep(wait_time)
            continue
        break

    assert resp is not None

    # Calculate next allowed time
    min_interval = 2.0
    if settings:
        try:
            val = settings["crawl_min_interval"]
            if val is not None:
                min_interval = float(val)
        except Exception:
            pass

    port_str = f":{u.port}" if u.port and (
        (u.scheme == "https" and u.port != 443) or (u.scheme == "http" and u.port != 80)
    ) else ""
    _, _, crawl_delay = _get_robots(db, u.scheme or "https", host, port_str)
    spacing = max(min(crawl_delay or 0.0, MAX_CRAWL_DELAY_S), min_interval) + random.uniform(0.0, 0.5)
    next_allowed = time.time() + spacing

    # 6. Challenge detection
    chal = False
    chal_reason = ""
    if resp.status_code in (401, 403):
        chal, chal_reason = True, f"status_{resp.status_code}"
    elif resp.status_code == 429:
        chal, chal_reason = True, "429_after_retries"
    else:
        chal, chal_reason = is_challenge(resp.status_code, resp.text)

    if chal:
        blocked_until = time.time() + 86400  # 24h
        db.run(
            "INSERT INTO host_state(host, next_allowed_at, fail_streak, blocked_until, last_challenge) "
            "VALUES(?,?,?,?,?) ON CONFLICT(host) DO UPDATE SET "
            "next_allowed_at=excluded.next_allowed_at, blocked_until=excluded.blocked_until, "
            "last_challenge=excluded.last_challenge",
            host, next_allowed, 0, blocked_until, chal_reason
        )
        db.run(
            "INSERT INTO crawl_log(host, url, status, from_cache, ms, note, at) "
            "VALUES(?,?,?,?,?,?,?)",
            host, url, resp.status_code, 0, ms, "challenge", now()
        )
        raise Blocked(f"Challenge detected on host {host}: {chal_reason}")

    # Update host_state
    fail_streak = 0 if resp.status_code < 400 else (((st.get("fail_streak") or 0) if st else 0) + 1)
    db.run(
        "INSERT INTO host_state(host, next_allowed_at, fail_streak) VALUES(?,?,?) "
        "ON CONFLICT(host) DO UPDATE SET next_allowed_at=excluded.next_allowed_at, fail_streak=excluded.fail_streak",
        host, next_allowed, fail_streak
    )

    # 7. 304 Not Modified
    if resp.status_code == 304:
        db.run("UPDATE http_cache SET fetched_at=? WHERE url=?", now(), url)
        db.run(
            "INSERT INTO crawl_log(host, url, status, from_cache, ms, note, at) "
            "VALUES(?,?,?,?,?,?,?)",
            host, url, 304, 1, ms, "not_modified", now()
        )
        body = cached["body"] if cached and cached.get("body") else ""
        parsed_json = None
        if kind == "json" and body:
            try:
                parsed_json = json.loads(body)
            except Exception:
                pass
        cached_status = cached["status"] if cached and cached.get("status") else 200
        return FetchResult(
            status=cached_status,
            body_text=body,
            json=parsed_json,
            from_cache=True,
            url=final_url,
        )

    # 8. New response (< 400 or errors)
    if resp.status_code < 400:
        db.run(
            "INSERT INTO http_cache(url, etag, last_modified, status, body, content_type, fetched_at) "
            "VALUES(?,?,?,?,?,?,?) ON CONFLICT(url) DO UPDATE SET "
            "etag=excluded.etag, last_modified=excluded.last_modified, status=excluded.status, "
            "body=excluded.body, content_type=excluded.content_type, fetched_at=excluded.fetched_at",
            url, resp.headers.get("etag"), resp.headers.get("last-modified"),
            resp.status_code, resp.text, resp.headers.get("content-type"), now()
        )
        db.run(
            "INSERT INTO crawl_log(host, url, status, from_cache, ms, note, at) "
            "VALUES(?,?,?,?,?,?,?)",
            host, url, resp.status_code, 0, ms, "ok", now()
        )
        parsed_json = None
        if kind == "json":
            try:
                parsed_json = resp.json()
            except Exception:
                pass
        return FetchResult(
            status=resp.status_code,
            body_text=resp.text,
            json=parsed_json,
            from_cache=False,
            url=final_url,
        )
    else:
        db.run(
            "INSERT INTO crawl_log(host, url, status, from_cache, ms, note, at) "
            "VALUES(?,?,?,?,?,?,?)",
            host, url, resp.status_code, 0, ms, "error", now()
        )
        parsed_json = None
        if kind == "json":
            try:
                parsed_json = resp.json()
            except Exception:
                pass
        return FetchResult(
            status=resp.status_code,
            body_text=resp.text,
            json=parsed_json,
            from_cache=False,
            url=final_url,
        )


def unblock(db: DB, host: str) -> dict:
    ensure_schema(db)
    host_clean = host.lower().strip()
    db.run("UPDATE host_state SET blocked_until=NULL, last_challenge=NULL WHERE host=?", host_clean)
    return {"ok": True, "host": host_clean}


def stats(db: DB, days: int = 7) -> dict[str, dict]:
    ensure_schema(db)
    cutoff = (datetime.now(UTC) - timedelta(days=days)).isoformat(timespec="seconds")
    rows = db.all("SELECT * FROM crawl_log WHERE at >= ?", cutoff)

    hosts: dict[str, list[dict]] = {}
    for r in rows:
        hosts.setdefault(r["host"], []).append(r)

    res: dict[str, dict] = {}
    for host, h_rows in hosts.items():
        total = len(h_rows)
        cache_hits = sum(1 for r in h_rows if r.get("from_cache") == 1)
        count_304 = sum(1 for r in h_rows if r.get("status") == 304)
        challenges = sum(1 for r in h_rows if r.get("note") == "challenge")
        errors = sum(
            1 for r in h_rows
            if (r.get("note") == "error" or (r.get("status") and r["status"] >= 400))
            and r.get("note") != "challenge"
        )
        ms_vals = [r["ms"] for r in h_rows if r.get("ms") is not None]
        median_ms = round(float(statistics.median(ms_vals)), 1) if ms_vals else 0.0

        res[host] = {
            "requests": total,
            "cache_hit_rate": round(cache_hits / total, 4) if total else 0.0,
            "rate_304": round(count_304 / total, 4) if total else 0.0,
            "errors": errors,
            "challenges": challenges,
            "median_ms": median_ms,
        }
    return res


def run(db: DB, settings: Settings) -> str:
    ensure_schema(db)
    st = stats(db, days=7)
    total_reqs = sum(s["requests"] for s in st.values())
    total_challenges = sum(s["challenges"] for s in st.values())
    total_errors = sum(s["errors"] for s in st.values())
    return (
        f"Crawl stats (7d): {total_reqs} requests across {len(st)} hosts, "
        f"{total_challenges} challenges, {total_errors} errors"
    )
