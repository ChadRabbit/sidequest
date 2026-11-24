"""Polite, SSRF-safe HTTP fetcher for Sidequest v2.

Ports v1 net.py (vetted_ip, pinned-IP SNI requests, re-vetted redirects) and
agents/crawl.py (RFC 9309 robots.txt, 1 s per-host spacing, ETag/Last-Modified
cache, Retry-After clamp, challenge detection -> 24 h host block) onto
sidequest.db.Store.
"""

from __future__ import annotations

import email.utils
import ipaddress
import random
import re
import socket
import time
import weakref
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urljoin, urlparse

import httpx

from ..db import Store, now

UA = "Sidequest/2 (+https://github.com/sidequest-app/sidequest; polite research crawler)"
BOT_TOKEN = "sidequest"

MAX_BYTES = 2 * 1024 * 1024  # 2 MiB hard response cap
DEFAULT_TIMEOUT_S = 20.0
MAX_REDIRECTS = 5
MIN_SPACING_S = 1.0
MAX_SLEEP_S = 120.0
MAX_CRAWL_DELAY_S = 60.0
ROBOTS_TTL_S = 86400.0
BLOCK_DURATION_S = 86400.0
DEFAULT_MAX_AGE_S = 21600

CHALLENGE_MARKERS: tuple[str, ...] = (
    "cf-chl",
    "just a moment",
    "verify you are human",
    "px-captcha",
    "datadome",
    "captcha",
)

_FORBIDDEN_EXACT = frozenset({"linkedin.com", "naukri.com"})
_INDEED_RE = re.compile(r"(?:^|\.)indeed\.(?:com|org|net|[a-z]{2}|(?:co|com|org|net)\.[a-z]{2})$")


class FetchError(Exception):
    """Base error for polite fetch failures."""


class UnsafeURL(FetchError, ValueError):
    """Raised for non-http(s), unresolvable, private-IP, or excessive-redirect URLs."""


class ForbiddenHost(UnsafeURL):
    """Raised when a URL targets a forbidden job-board host (LinkedIn, Naukri, Indeed)."""


class Blocked(FetchError):
    """Raised when a host presents a bot challenge or is currently blocked."""


class CrawlDisallowed(FetchError):
    """Raised when robots.txt disallows crawling the URL."""


class ResponseTooLarge(FetchError, ValueError):
    """Raised when a response exceeds MAX_BYTES."""


@dataclass
class FetchResult:
    status: int
    final_url: str
    content_type: str
    text: str
    bytes_: bytes
    from_cache: bool = False


# ---------- store & transport hooks (injectable in tests) ----------

_default_store: Store | None = None
_transport: httpx.BaseTransport | None = None
# Keyed weakly by Store -> {origin: (cached_ts, rules_or_none, unreachable_bool)}
_robots_cache: weakref.WeakKeyDictionary[Store, dict[str, tuple[float, RobotsRules | None, bool]]] = (
    weakref.WeakKeyDictionary()
)


def get_store() -> Store:
    """Return the active Store. Tests can monkeypatch this or call set_store()."""
    global _default_store
    if _default_store is None:
        _default_store = Store()
    return _default_store


def set_store(store: Store | None) -> None:
    global _default_store
    _default_store = store


def set_transport(transport: httpx.BaseTransport | None) -> None:
    global _transport
    _transport = transport


def clear_cache() -> None:
    """Clear in-memory robots.txt cache."""
    _robots_cache.clear()


def ensure_schema(store: Store) -> None:
    if getattr(store, "_fetch_schema_ready", False):
        return
    store.raw(
        """
        CREATE TABLE IF NOT EXISTS http_cache (
            url TEXT PRIMARY KEY,
            final_url TEXT,
            etag TEXT,
            last_modified TEXT,
            status INTEGER,
            body BLOB,
            content_type TEXT,
            fetched_at TEXT NOT NULL
        )
        """
    )
    store.raw(
        """
        CREATE TABLE IF NOT EXISTS host_state (
            host TEXT PRIMARY KEY,
            next_allowed_at REAL,
            fail_streak INTEGER DEFAULT 0,
            blocked_until REAL,
            last_challenge TEXT
        )
        """
    )
    setattr(store, "_fetch_schema_ready", True)


# ---------- SSRF & forbidden-host guards ----------

def is_forbidden_host(host: str | None) -> bool:
    if not host:
        return False
    h = host.lower().strip().rstrip(".")
    for base in _FORBIDDEN_EXACT:
        if h == base or h.endswith("." + base):
            return True
    return bool(_INDEED_RE.search(h))


def _is_public_ip(raw_ip: str) -> bool:
    try:
        ip = ipaddress.ip_address(raw_ip.split("%")[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return bool(ip.is_global) and not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def vetted_ip(url: str) -> str:
    """Validate scheme/host, reject forbidden hosts, resolve once, verify all IPs are public."""
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise UnsafeURL(f"{url} is not a public http(s) address")
    if is_forbidden_host(u.hostname):
        raise ForbiddenHost(f"Host {u.hostname} is forbidden")
    # If hostname is already an IP literal, validate it directly without DNS lookup
    try:
        ipaddress.ip_address(u.hostname.split("%")[0])
    except ValueError:
        pass
    else:
        if not _is_public_ip(u.hostname):
            raise UnsafeURL(f"{url} is a non-public IP literal")
        return u.hostname
    port = u.port or (443 if u.scheme == "https" else 80)
    try:
        infos = socket.getaddrinfo(u.hostname, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise UnsafeURL(f"{url} does not resolve") from exc
    addrs = [ai[4][0] for ai in infos if ai and ai[4]]
    if not addrs or not all(_is_public_ip(a) for a in addrs):
        raise UnsafeURL(f"{url} resolves to a non-public address")
    return addrs[0]


def _make_client(timeout: float, transport: httpx.BaseTransport | None = None) -> httpx.Client:
    eff_transport = transport if transport is not None else _transport
    kwargs: dict = {"timeout": timeout, "follow_redirects": False}
    if eff_transport is not None:
        kwargs["transport"] = eff_transport
    return httpx.Client(**kwargs)


def _is_text_content_type(content_type: str) -> bool:
    ct = (content_type or "").split(";", 1)[0].strip().lower()
    if not ct:
        return True
    if ct.startswith("text/"):
        return True
    if ct in ("application/json", "application/xml", "application/xhtml+xml", "application/javascript"):
        return True
    return ct.endswith("+json") or ct.endswith("+xml")


def _decode_bytes(raw: bytes, content_type: str) -> str:
    if not _is_text_content_type(content_type):
        return ""
    charset = "utf-8"
    m = re.search(r"charset=([^\s;\"']+)", content_type or "", re.IGNORECASE)
    if m:
        charset = m.group(1).strip()
    try:
        return raw.decode(charset, errors="replace")
    except LookupError:
        return raw.decode("utf-8", errors="replace")


def _request_pinned(
    client: httpx.Client,
    url: str,
    ip: str,
    headers: dict[str, str] | None = None,
) -> httpx.Response:
    u = urlparse(url)
    assert u.hostname is not None
    host_ip = f"[{ip}]" if ":" in ip else ip
    default_port = 443 if u.scheme == "https" else 80
    port_suffix = f":{u.port}" if u.port and u.port != default_port else ""
    host_header = f"{u.hostname}{port_suffix}"
    pinned_netloc = f"{host_ip}:{u.port}" if u.port else host_ip
    pinned_url = u._replace(netloc=pinned_netloc, fragment="").geturl()

    req_headers: dict[str, str] = {"Host": host_header, "User-Agent": UA}
    if headers:
        for k, v in headers.items():
            for existing_k in list(req_headers.keys()):
                if existing_k.lower() == k.lower():
                    del req_headers[existing_k]
            req_headers[k] = v

    req = client.build_request(
        "GET",
        pinned_url,
        headers=req_headers,
        extensions={"sni_hostname": u.hostname},
    )
    return client.send(req, stream=True)


def _read_bounded(resp: httpx.Response, max_bytes: int) -> bytes:
    cl_header = resp.headers.get("content-length")
    if cl_header:
        try:
            if int(cl_header.strip()) > max_bytes:
                raise ResponseTooLarge(f"Response Content-Length {cl_header} exceeds {max_bytes} bytes")
        except ValueError:
            pass
    buf = bytearray()
    for chunk in resp.iter_bytes():
        buf.extend(chunk)
        if len(buf) > max_bytes:
            raise ResponseTooLarge(f"Response exceeded {max_bytes} bytes")
    return bytes(buf)


def safe_get(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: float = DEFAULT_TIMEOUT_S,
    hops: int = MAX_REDIRECTS,
    max_bytes: int = MAX_BYTES,
    transport: httpx.BaseTransport | None = None,
) -> tuple[int, str, httpx.Headers, bytes]:
    """GET a public URL with pinned-IP SNI, redirect re-vetting, and a 2 MiB body cap."""
    current_url = url
    req_headers = dict(headers) if headers else {}
    orig_host = (urlparse(url).hostname or "").lower()

    with _make_client(timeout, transport=transport) as client:
        for _ in range(hops + 1):
            ip = vetted_ip(current_url)
            cur_host = (urlparse(current_url).hostname or "").lower()
            hop_headers = dict(req_headers)
            if cur_host != orig_host:
                for h in list(hop_headers.keys()):
                    if h.lower() in ("if-none-match", "if-modified-since", "authorization", "cookie"):
                        del hop_headers[h]

            resp = _request_pinned(client, current_url, ip, headers=hop_headers)
            try:
                if resp.is_redirect and resp.headers.get("location"):
                    next_url = urljoin(current_url, resp.headers["location"])
                    current_url = next_url
                    continue
                body = _read_bounded(resp, max_bytes)
                return resp.status_code, current_url, resp.headers, body
            finally:
                resp.close()

    raise UnsafeURL(f"Too many redirects (>{hops}) for {url}")


# ---------- RFC 9309 robots.txt parser ----------

class RobotsRules:
    """RFC 9309 compliant robots.txt rule matcher with longest-match precedence."""

    def __init__(self, rules: list[tuple[str, str]], crawl_delay: float | None = None):
        self._compiled: list[tuple[re.Pattern[str], int, bool]] = []
        for kind, pattern in rules:
            if not pattern:
                continue
            self._compiled.append((_compile_robots_pattern(pattern), len(pattern), kind == "allow"))
        self.crawl_delay: float | None = (
            min(max(0.0, crawl_delay), MAX_CRAWL_DELAY_S) if crawl_delay is not None else None
        )

    def allows(self, url: str) -> bool:
        u = urlparse(url)
        target = u.path or "/"
        if u.query:
            target = f"{target}?{u.query}"
        best: tuple[int, int] | None = None  # (pattern_len, 1 if allow else 0)
        for regex, pat_len, is_allow in self._compiled:
            if regex.match(target):
                score = (pat_len, 1 if is_allow else 0)
                if best is None or score > best:
                    best = score
        if best is None:
            return True
        return best[1] == 1


def _compile_robots_pattern(pattern: str) -> re.Pattern[str]:
    anchored_end = pattern.endswith("$")
    core = pattern[:-1] if anchored_end else pattern
    parts = [re.escape(part) for part in core.split("*")]
    regex_str = "^" + ".*".join(parts) + ("$" if anchored_end else "")
    return re.compile(regex_str)


def parse_robots(text: str, agent: str = BOT_TOKEN) -> RobotsRules:
    """Parse robots.txt per RFC 9309, selecting specific agent groups over '*'."""
    cleaned = text.lstrip("\ufeff")
    groups: list[tuple[list[str], list[tuple[str, str]], float | None]] = []
    cur_agents: list[str] = []
    cur_rules: list[tuple[str, str]] = []
    cur_delay: float | None = None
    in_rules = False

    for raw_line in cleaned.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        field, value = line.split(":", 1)
        field = field.strip().lower()
        value = value.strip()

        if field == "user-agent":
            if in_rules and cur_agents:
                groups.append((cur_agents, cur_rules, cur_delay))
                cur_agents = []
                cur_rules = []
                cur_delay = None
                in_rules = False
            if value:
                cur_agents.append(value.lower())
        elif field in ("allow", "disallow"):
            if cur_agents:
                in_rules = True
                cur_rules.append((field, value))
        elif field == "crawl-delay":
            if cur_agents:
                in_rules = True
                try:
                    val = float(value)
                    if val >= 0:
                        cur_delay = val
                except ValueError:
                    pass

    if cur_agents:
        groups.append((cur_agents, cur_rules, cur_delay))

    agent_l = agent.lower()
    specific_rules: list[tuple[str, str]] = []
    specific_delay: float | None = None
    matched_specific = False

    wild_rules: list[tuple[str, str]] = []
    wild_delay: float | None = None

    for agents, rules, delay in groups:
        is_spec = any(
            a == agent_l or a.split("/", 1)[0] == agent_l or agent_l.startswith(a + "/")
            for a in agents
            if a != "*"
        )
        if is_spec:
            matched_specific = True
            specific_rules.extend(rules)
            if delay is not None:
                specific_delay = delay if specific_delay is None else max(specific_delay, delay)
        elif "*" in agents:
            wild_rules.extend(rules)
            if delay is not None:
                wild_delay = delay if wild_delay is None else max(wild_delay, delay)

    if matched_specific:
        return RobotsRules(specific_rules, specific_delay)
    return RobotsRules(wild_rules, wild_delay)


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
            dt = dt.replace(tzinfo=UTC)
        return max(0.0, (dt - datetime.now(UTC)).total_seconds())
    except Exception:
        return None


def is_challenge(status_code: int, body_text: str, content_type: str = "text/html") -> tuple[bool, str]:
    if status_code in (401, 403):
        return True, f"status_{status_code}"
    if not body_text or not _is_text_content_type(content_type):
        return False, ""
    lowered = body_text.lower()
    for marker in CHALLENGE_MARKERS:
        if marker == "captcha" and len(lowered) > 20000:
            # Avoid false-positives on long encyclopedic articles that mention CAPTCHA.
            continue
        if marker in lowered:
            return True, f"marker_{marker}"
    return False, ""


def _origin(url: str) -> tuple[str, str, str]:
    u = urlparse(url)
    scheme = u.scheme or "https"
    host = (u.hostname or "").lower()
    default_port = 443 if scheme == "https" else 80
    port_str = f":{u.port}" if u.port and u.port != default_port else ""
    return scheme, host, f"{scheme}://{host}{port_str}"


def _host_state(store: Store, host: str) -> dict | None:
    rows = store.raw("SELECT * FROM host_state WHERE host = ?", (host,))
    return dict(rows[0]) if rows else None


def _http_cache_get(store: Store, url: str) -> dict | None:
    rows = store.raw("SELECT * FROM http_cache WHERE url = ?", (url,))
    return dict(rows[0]) if rows else None


def _row_bytes(raw: bytes | str | None) -> bytes:
    if raw is None:
        return b""
    if isinstance(raw, bytes):
        return raw
    return raw.encode("utf-8", errors="replace")


def _get_robots(
    store: Store,
    url: str,
    *,
    timeout: float = DEFAULT_TIMEOUT_S,
    transport: httpx.BaseTransport | None = None,
) -> tuple[RobotsRules | None, bool]:
    """Return (RobotsRules | None, unreachable). unreachable=True means disallow."""
    scheme, host, origin = _origin(url)
    robots_url = f"{origin}/robots.txt"
    now_ts = time.time()

    st = _host_state(store, host)
    if st and st.get("blocked_until") and float(st["blocked_until"]) > now_ts:
        return None, True

    store_cache = _robots_cache.setdefault(store, {})
    if origin in store_cache:
        cached_ts, rules, unreachable = store_cache[origin]
        if now_ts - cached_ts < ROBOTS_TTL_S:
            return rules, unreachable

    cached = _http_cache_get(store, robots_url)
    if cached and cached.get("fetched_at"):
        try:
            age = (datetime.now(UTC) - datetime.fromisoformat(cached["fetched_at"])).total_seconds()
        except Exception:
            age = ROBOTS_TTL_S + 1.0
        if age < ROBOTS_TTL_S:
            st_code = int(cached.get("status") or 0)
            if 200 <= st_code < 300:
                body_text = _decode_bytes(_row_bytes(cached.get("body")), "text/plain")
                rules = parse_robots(body_text)
                store_cache[origin] = (now_ts, rules, False)
                return rules, False
            if 400 <= st_code < 500 and st_code != 429:
                store_cache[origin] = (now_ts, None, False)
                return None, False
            store_cache[origin] = (now_ts, None, True)
            return None, True

    try:
        status, final_url, resp_headers, body = safe_get(
            robots_url,
            headers={"User-Agent": UA, "Accept": "text/plain,*/*;q=0.5"},
            timeout=timeout,
            transport=transport,
        )
    except ForbiddenHost:
        raise
    except Exception:
        # RFC 9309: unreachable robots.txt -> disallow temporarily
        store_cache[origin] = (now_ts, None, True)
        return None, True

    if 200 <= status < 300:
        body_text = _decode_bytes(body, resp_headers.get("content-type", "text/plain"))
        rules = parse_robots(body_text)
        store.raw(
            """
            INSERT INTO http_cache(url, final_url, etag, last_modified, status, body, content_type, fetched_at)
            VALUES(?,?,?,?,?,?,?,?)
            ON CONFLICT(url) DO UPDATE SET
              final_url=excluded.final_url,
              etag=excluded.etag,
              last_modified=excluded.last_modified,
              status=excluded.status,
              body=excluded.body,
              content_type=excluded.content_type,
              fetched_at=excluded.fetched_at
            """,
            (
                robots_url,
                final_url,
                resp_headers.get("etag"),
                resp_headers.get("last-modified"),
                status,
                body,
                resp_headers.get("content-type", "text/plain"),
                now().isoformat(),
            ),
        )
        store_cache[origin] = (now_ts, rules, False)
        return rules, False

    if 400 <= status < 500 and status != 429:
        # RFC 9309 Section 2.3.1.3: 4xx (except 429) means unavailable -> allow all
        store.raw(
            """
            INSERT INTO http_cache(url, final_url, etag, last_modified, status, body, content_type, fetched_at)
            VALUES(?,?,?,?,?,?,?,?)
            ON CONFLICT(url) DO UPDATE SET
              status=excluded.status,
              body=excluded.body,
              fetched_at=excluded.fetched_at
            """,
            (robots_url, final_url, None, None, status, b"", resp_headers.get("content-type", ""), now().isoformat()),
        )
        store_cache[origin] = (now_ts, None, False)
        return None, False

    # 5xx or 429: RFC 9309 Section 2.3.1.4 -> disallow temporarily
    store_cache[origin] = (now_ts, None, True)
    return None, True


def allowed(
    url: str,
    *,
    store: Store | None = None,
    transport: httpx.BaseTransport | None = None,
) -> bool:
    """Return True if URL is public, non-forbidden, host unblocked, and allowed by robots.txt."""
    s = store or get_store()
    ensure_schema(s)
    u = urlparse(url)
    host = (u.hostname or "").lower()
    if u.scheme not in ("http", "https") or not host:
        return False
    if is_forbidden_host(host):
        return False

    st = _host_state(s, host)
    if st and st.get("blocked_until") and float(st["blocked_until"]) > time.time():
        return False

    rules, unreachable = _get_robots(s, url, transport=transport)
    if unreachable:
        return False
    if rules is None:
        return True
    return rules.allows(url)


def unblock(host: str, *, store: Store | None = None) -> None:
    s = store or get_store()
    ensure_schema(s)
    h = host.lower().strip()
    s.raw("UPDATE host_state SET blocked_until = NULL, last_challenge = NULL WHERE host = ?", (h,))
    store_cache = _robots_cache.get(s)
    if store_cache:
        for origin in [o for o in store_cache if h in o]:
            del store_cache[origin]


def fetch(
    url: str,
    *,
    accept: str = "text/html",
    max_age: int = DEFAULT_MAX_AGE_S,
    timeout: float = DEFAULT_TIMEOUT_S,
    store: Store | None = None,
    transport: httpx.BaseTransport | None = None,
) -> FetchResult:
    """Polite, cached, SSRF-safe GET.

    Enforces:
    - http(s) + forbidden-host block + pinned-IP public-address vetting on every hop
    - 24 h host block on challenge markers or 401/403/exhausted 429
    - Fresh cache hit within max_age, ETag/Last-Modified 304 revalidation after
    - RFC 9309 robots.txt and Crawl-delay (clamped to 60 s)
    - Minimum 1 s per-host spacing
    - Retry-After (clamped to 120 s; longer blocks the host instead of sleeping)
    - 2 MiB body cap and 20 s timeout
    """
    s = store or get_store()
    ensure_schema(s)

    u = urlparse(url)
    host = (u.hostname or "").lower()
    if u.scheme not in ("http", "https") or not host:
        raise UnsafeURL(f"{url} is not a public http(s) address")
    if is_forbidden_host(host):
        raise ForbiddenHost(f"Host {host} is forbidden")

    now_ts = time.time()

    # 1. Check host block state
    st = _host_state(s, host)
    if st and st.get("blocked_until") and float(st["blocked_until"]) > now_ts:
        raise Blocked(f"Host {host} is blocked until {st['blocked_until']}")

    # 2. Check fresh HTTP cache
    cached = _http_cache_get(s, url)
    if cached and cached.get("fetched_at") and max_age > 0:
        try:
            age = (datetime.now(UTC) - datetime.fromisoformat(cached["fetched_at"])).total_seconds()
        except Exception:
            age = float(max_age) + 1.0
        if age < max_age:
            raw = _row_bytes(cached.get("body"))
            ct = cached.get("content_type") or ""
            return FetchResult(
                status=int(cached.get("status") or 200),
                final_url=cached.get("final_url") or url,
                content_type=ct,
                text=_decode_bytes(raw, ct),
                bytes_=raw,
                from_cache=True,
            )

    # 3. Check robots.txt
    rules, unreachable = _get_robots(s, url, timeout=timeout, transport=transport)
    if unreachable:
        st = _host_state(s, host)
        if st and st.get("blocked_until") and float(st["blocked_until"]) > time.time():
            raise Blocked(f"Host {host} is blocked until {st['blocked_until']}")
        raise CrawlDisallowed(f"robots.txt unreachable for {url}")
    if rules is not None and not rules.allows(url):
        raise CrawlDisallowed(f"robots.txt disallows {url}")

    # 4. Enforce per-host spacing
    st = _host_state(s, host)
    if st and st.get("next_allowed_at"):
        wait_s = float(st["next_allowed_at"]) - time.time()
        if wait_s > 0:
            time.sleep(min(wait_s, MAX_SLEEP_S))

    # 5. Build headers (including conditional cache validators)
    req_headers: dict[str, str] = {"User-Agent": UA}
    if accept:
        req_headers["Accept"] = accept
    if cached:
        if cached.get("etag"):
            req_headers["If-None-Match"] = str(cached["etag"])
        if cached.get("last_modified"):
            req_headers["If-Modified-Since"] = str(cached["last_modified"])

    # 6. Execute with 429/503 Retry-After & exponential backoff
    max_tries = 3
    status = 0
    final_url = url
    resp_headers = httpx.Headers()
    body = b""

    for attempt in range(max_tries):
        try:
            status, final_url, resp_headers, body = safe_get(
                url,
                headers=req_headers,
                timeout=timeout,
                transport=transport,
            )
        except FetchError:
            raise
        except Exception:
            fail_streak = int((st.get("fail_streak") or 0) if st else 0) + 1
            s.raw(
                """
                INSERT INTO host_state(host, fail_streak) VALUES(?, ?)
                ON CONFLICT(host) DO UPDATE SET fail_streak=excluded.fail_streak
                """,
                (host, fail_streak),
            )
            raise

        if status in (429, 503) and attempt < max_tries - 1:
            retry_after = parse_retry_after(resp_headers.get("retry-after"))
            if retry_after is not None and retry_after > MAX_SLEEP_S:
                block_for = min(retry_after, 7 * BLOCK_DURATION_S)
                until = time.time() + block_for
                s.raw(
                    """
                    INSERT INTO host_state(host, next_allowed_at, fail_streak, blocked_until, last_challenge)
                    VALUES(?, ?, 0, ?, 'retry_after_long')
                    ON CONFLICT(host) DO UPDATE SET
                      next_allowed_at=excluded.next_allowed_at,
                      blocked_until=excluded.blocked_until,
                      last_challenge=excluded.last_challenge
                    """,
                    (host, until, until),
                )
                raise Blocked(f"Host {host} requested Retry-After {int(retry_after)}s (> {int(MAX_SLEEP_S)}s)")
            if retry_after is not None:
                wait_time = min(max(0.0, retry_after), MAX_SLEEP_S)
            else:
                backoff = min(MAX_SLEEP_S, 2.0 * (2**attempt))
                wait_time = random.uniform(0.0, backoff)
            time.sleep(wait_time)
            continue
        break

    # 7. Schedule next allowed timestamp
    crawl_delay = rules.crawl_delay if rules is not None else None
    spacing = max(min(crawl_delay or 0.0, MAX_CRAWL_DELAY_S), MIN_SPACING_S) + random.uniform(0.0, 0.25)
    next_allowed = time.time() + spacing

    content_type = resp_headers.get("content-type", "")
    text = _decode_bytes(body, content_type)

    # 8. Challenge detection -> 24 h block
    if status == 429:
        chal, reason = True, "429_after_retries"
    else:
        chal, reason = is_challenge(status, text, content_type)

    if chal:
        blocked_until = time.time() + BLOCK_DURATION_S
        s.raw(
            """
            INSERT INTO host_state(host, next_allowed_at, fail_streak, blocked_until, last_challenge)
            VALUES(?, ?, 0, ?, ?)
            ON CONFLICT(host) DO UPDATE SET
              next_allowed_at=excluded.next_allowed_at,
              blocked_until=excluded.blocked_until,
              last_challenge=excluded.last_challenge
            """,
            (host, next_allowed, blocked_until, reason),
        )
        raise Blocked(f"Challenge detected on host {host}: {reason}")

    # Update host_state spacing/fail_streak
    fail_streak = 0 if status < 400 else (int((st.get("fail_streak") or 0) if st else 0) + 1)
    s.raw(
        """
        INSERT INTO host_state(host, next_allowed_at, fail_streak)
        VALUES(?, ?, ?)
        ON CONFLICT(host) DO UPDATE SET
          next_allowed_at=excluded.next_allowed_at,
          fail_streak=excluded.fail_streak
        """,
        (host, next_allowed, fail_streak),
    )

    # 9. Handle 304 Not Modified
    if status == 304 and cached is not None:
        new_etag = resp_headers.get("etag") or cached.get("etag")
        new_lm = resp_headers.get("last-modified") or cached.get("last_modified")
        s.raw(
            "UPDATE http_cache SET fetched_at = ?, etag = ?, last_modified = ? WHERE url = ?",
            (now().isoformat(), new_etag, new_lm, url),
        )
        cached_raw = _row_bytes(cached.get("body"))
        cached_ct = cached.get("content_type") or content_type
        return FetchResult(
            status=int(cached.get("status") or 200),
            final_url=cached.get("final_url") or final_url,
            content_type=cached_ct,
            text=_decode_bytes(cached_raw, cached_ct),
            bytes_=cached_raw,
            from_cache=True,
        )

    # 10. Cache successful responses (< 400)
    if 200 <= status < 400:
        s.raw(
            """
            INSERT INTO http_cache(url, final_url, etag, last_modified, status, body, content_type, fetched_at)
            VALUES(?,?,?,?,?,?,?,?)
            ON CONFLICT(url) DO UPDATE SET
              final_url=excluded.final_url,
              etag=excluded.etag,
              last_modified=excluded.last_modified,
              status=excluded.status,
              body=excluded.body,
              content_type=excluded.content_type,
              fetched_at=excluded.fetched_at
            """,
            (
                url,
                final_url,
                resp_headers.get("etag"),
                resp_headers.get("last-modified"),
                status,
                body,
                content_type,
                now().isoformat(),
            ),
        )

    return FetchResult(
        status=status,
        final_url=final_url,
        content_type=content_type,
        text=text,
        bytes_=body,
        from_cache=False,
    )


def is_live(
    url: str,
    *,
    store: Store | None = None,
    transport: httpx.BaseTransport | None = None,
) -> bool:
    """Return True if a URL is reachable (2xx/3xx) via polite.fetch."""
    try:
        res = fetch(url, store=store, transport=transport)
        return 200 <= res.status < 400
    except ResponseTooLarge:
        return True
    except (FetchError, httpx.HTTPError):
        return False
