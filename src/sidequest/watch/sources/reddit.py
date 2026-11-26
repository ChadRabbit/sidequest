"""Opt-in Reddit collector using the official OAuth API (`oauth.reddit.com` only).

Reddit text is stored ONLY for local deterministic keyword rules and must never be
sent to any AI model. Credentials are read strictly from environment variables and
are never written to the database or source state.
"""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import time
from urllib.parse import parse_qs, quote_plus, urlparse

from ...db import Store, now
from ...fetch import polite
from ...models import WatchItem, WatchSource
from ._common import first_external_url, parse_datetime, sha256_id

MIN_SCORE = 10
TOKEN_URL = "https://www.reddit.com/api/v1/access_token"
OAUTH_HOST = "oauth.reddit.com"

# In-memory token cache only (never persisted to disk/DB): {(client_id, username): (token, expires_at)}
_token_cache: dict[tuple[str, str], tuple[str, float]] = {}


def clear_token_cache() -> None:
    """Clear cached in-memory OAuth access tokens (useful in tests)."""
    _token_cache.clear()


def is_configured() -> bool:
    """Return True if Reddit OAuth client credentials are present in the environment."""
    return bool(os.environ.get("REDDIT_CLIENT_ID", "").strip() and os.environ.get("REDDIT_CLIENT_SECRET", "").strip())


def reach_available() -> bool:
    """True if the optional `agent-reach` CLI is installed (login-free public Reddit search)."""
    return shutil.which("agent-reach") is not None


def _collect_via_reach(source: WatchSource, sub: str, query: str, limit: int) -> list[WatchItem]:
    """Fallback without credentials: public Reddit search through the optional agent-reach CLI."""
    exe = shutil.which("agent-reach")
    if not exe:
        return []
    q = f"{query} r/{sub}".strip()
    try:
        proc = subprocess.run(
            [exe, "reddit", "search", q],
            capture_output=True, text=True, timeout=90, stdin=subprocess.DEVNULL, check=False,
        )
        payload = json.loads(proc.stdout or "{}")
    except Exception as exc:
        source.state["status"] = "error"
        source.state["detail"] = f"agent-reach failed: {exc}"
        return []
    if not payload.get("ok"):
        source.state["status"] = "error"
        source.state["detail"] = "Reddit search is temporarily unavailable through agent-reach."
        return []
    fetched = now()
    items: list[WatchItem] = []
    for it in payload.get("items") or []:
        url = str(it.get("url") or "").strip()
        u = urlparse(url)
        host = (u.hostname or "").lower()
        if (
            u.scheme != "https"
            or not (host == "reddit.com" or host.endswith(".reddit.com"))
            or not (u.path or "").lower().startswith(f"/r/{sub.lower()}/")
        ):
            continue
        title = re.sub(r"\s*:\s*r/\w+\s*$", "", str(it.get("title") or "")).strip()
        text = str(it.get("text") or "")
        m = re.search(r"([\d,]+)\s+points", text)
        score = int(m.group(1).replace(",", "")) if m else 0
        if score < MIN_SCORE:
            continue
        items.append(
            WatchItem(
                id=sha256_id(f"{source.id}:reddit:{url}"),
                source_id=source.id,
                platform="reddit",
                author=str(it.get("author") or "").replace("u/", ""),
                url=url,
                canonical_url=url,
                title=title,
                text=text,
                score=score,
                published_at=parse_datetime(it.get("published_at")),
                fetched_at=fetched,
            )
        )
        if len(items) >= limit:
            break
    source.state["status"] = "ok"
    source.state.pop("detail", None)
    return items


def _parse_subreddit_and_query(source: WatchSource) -> tuple[str, str]:
    raw = (source.target or "").strip()
    if not raw:
        return "", ""

    # Handle full reddit URLs if passed
    if raw.startswith(("http://", "https://")):
        u = urlparse(raw)
        m = re.search(r"/r/([A-Za-z0-9_]+)", u.path or "")
        sub = m.group(1) if m else ""
        qs = parse_qs(u.query)
        q = (qs.get("q") or [""])[0].strip()
        if not q:
            q = str(source.state.get("query") or source.label or sub).strip()
        return sub, q

    raw = re.sub(r"^/?r/", "", raw, flags=re.IGNORECASE).strip()

    if "?" in raw:
        sub_part, query_part = raw.split("?", 1)
        qs = parse_qs(query_part)
        q = (qs.get("q") or [""])[0].strip()
        sub = re.sub(r"[^A-Za-z0-9_]", "", sub_part)
        return sub, q or str(source.state.get("query") or source.label or sub).strip()

    if ":" in raw:
        sub_part, q_part = raw.split(":", 1)
        sub = re.sub(r"[^A-Za-z0-9_]", "", sub_part)
        return sub, q_part.strip() or sub

    if " " in raw:
        sub_part, q_part = raw.split(" ", 1)
        sub = re.sub(r"[^A-Za-z0-9_]", "", sub_part)
        return sub, q_part.strip() or sub

    sub = re.sub(r"[^A-Za-z0-9_]", "", raw)
    query = str(source.state.get("query") or source.label or sub).strip()
    return sub, query


def _post_token_pinned(
    *,
    client_id: str,
    client_secret: str,
    username: str,
    password: str,
    user_agent: str,
) -> tuple[str, float]:
    """Exchange Reddit script/app-only credentials for an OAuth bearer token via polite transport."""
    ip = polite.vetted_ip(TOKEN_URL)
    u = urlparse(TOKEN_URL)
    assert u.hostname is not None
    host_ip = f"[{ip}]" if ":" in ip else ip
    pinned_url = u._replace(netloc=host_ip, fragment="").geturl()

    basic = base64.b64encode(f"{client_id}:{client_secret}".encode("utf-8")).decode("ascii")
    headers = {
        "Host": u.hostname,
        "Authorization": f"Basic {basic}",
        "User-Agent": user_agent,
        "Accept": "application/json",
    }
    if username and password:
        form_data = {"grant_type": "password", "username": username, "password": password}
    else:
        form_data = {"grant_type": "client_credentials"}

    with polite._make_client(polite.DEFAULT_TIMEOUT_S) as client:
        req = client.build_request(
            "POST",
            pinned_url,
            headers=headers,
            data=form_data,
            extensions={"sni_hostname": u.hostname},
        )
        resp = client.send(req, stream=True)
        try:
            body = polite._read_bounded(resp, polite.MAX_BYTES)
            status = resp.status_code
        finally:
            resp.close()

    if not (200 <= status < 300):
        raise RuntimeError(f"Reddit OAuth token request failed with HTTP {status}")

    payload = json.loads(body.decode("utf-8", errors="replace"))
    token = str(payload.get("access_token") or "").strip()
    if not token:
        raise RuntimeError("Reddit OAuth token response missing access_token")
    expires_in = float(payload.get("expires_in") or 3600.0)
    return token, time.time() + max(60.0, expires_in - 60.0)


def _get_access_token(
    *,
    client_id: str,
    client_secret: str,
    username: str,
    password: str,
    user_agent: str,
) -> str:
    cache_key = (client_id, username)
    cached = _token_cache.get(cache_key)
    if cached and cached[1] > time.time():
        return cached[0]
    token, expires_at = _post_token_pinned(
        client_id=client_id,
        client_secret=client_secret,
        username=username,
        password=password,
        user_agent=user_agent,
    )
    _token_cache[cache_key] = (token, expires_at)
    return token


def _oauth_get(store: Store, url: str, *, token: str, user_agent: str) -> tuple[int, bytes]:
    """Perform a polite, spaced, SSRF-vetted GET strictly against oauth.reddit.com."""
    u = urlparse(url)
    host = (u.hostname or "").lower()
    if u.scheme != "https" or host != OAUTH_HOST:
        raise polite.UnsafeURL(f"Reddit requests must target https://{OAUTH_HOST}, got {url}")

    polite.ensure_schema(store)
    st = polite._host_state(store, host)
    now_ts = time.time()
    if st and st.get("blocked_until") and float(st["blocked_until"]) > now_ts:
        raise polite.Blocked(f"Host {host} is blocked until {st['blocked_until']}")

    if st and st.get("next_allowed_at"):
        wait_s = float(st["next_allowed_at"]) - now_ts
        if wait_s > 0:
            polite.time.sleep(min(wait_s, polite.MAX_SLEEP_S))

    headers = {
        "Authorization": f"Bearer {token}",
        "User-Agent": user_agent,
        "Accept": "application/json",
    }
    status, _final_url, resp_headers, body = polite.safe_get(url, headers=headers)

    next_allowed = time.time() + polite.MIN_SPACING_S
    if status == 429:
        retry_after = polite.parse_retry_after(resp_headers.get("retry-after"))
        if retry_after is not None and retry_after > polite.MAX_SLEEP_S:
            until = time.time() + min(retry_after, 7 * polite.BLOCK_DURATION_S)
            store.raw(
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
            raise polite.Blocked(f"Host {host} requested long Retry-After")

    store.raw(
        """
        INSERT INTO host_state(host, next_allowed_at, fail_streak)
        VALUES(?, ?, 0)
        ON CONFLICT(host) DO UPDATE SET next_allowed_at=excluded.next_allowed_at, fail_streak=0
        """,
        (host, next_allowed),
    )
    return status, body


def collect(source: WatchSource, store: Store, *, limit: int = 20) -> list[WatchItem]:
    """Search a subreddit through oauth.reddit.com (score >= 10). Skips silently without credentials."""
    if limit <= 0:
        return []

    client_id = os.environ.get("REDDIT_CLIENT_ID", "").strip()
    client_secret = os.environ.get("REDDIT_CLIENT_SECRET", "").strip()
    username = os.environ.get("REDDIT_USERNAME", "").strip()
    password = os.environ.get("REDDIT_PASSWORD", "").strip()
    user_agent = os.environ.get("REDDIT_USER_AGENT", "").strip()

    if not client_id or not client_secret:
        sub0, query0 = _parse_subreddit_and_query(source)
        if sub0 and reach_available():
            return _collect_via_reach(source, sub0, query0, limit)
        source.state["status"] = "skipped_missing_credentials"
        source.state["detail"] = (
            "Set REDDIT_CLIENT_ID, REDDIT_CLIENT_SECRET, and REDDIT_USER_AGENT "
            "(plus REDDIT_USERNAME/REDDIT_PASSWORD for script apps) to enable Reddit."
        )
        return []

    if not user_agent:
        user_agent = f"python:sidequest:2.0 (by /u/{username})" if username else polite.UA

    sub, query = _parse_subreddit_and_query(source)
    if not sub:
        source.state["status"] = "invalid_target"
        return []

    try:
        token = _get_access_token(
            client_id=client_id,
            client_secret=client_secret,
            username=username,
            password=password,
            user_agent=user_agent,
        )
    except Exception as exc:
        source.state["status"] = "auth_error"
        source.state["detail"] = str(exc)
        return []

    req_limit = min(max(limit * 2, 25), 100)
    search_url = (
        f"https://{OAUTH_HOST}/r/{sub}/search"
        f"?q={quote_plus(query)}&restrict_sr=1&sort=new&t=month&limit={req_limit}"
    )

    try:
        status, body = _oauth_get(store, search_url, token=token, user_agent=user_agent)
    except Exception as exc:
        source.state["status"] = "error"
        source.state["detail"] = str(exc)
        return []

    if not (200 <= status < 300):
        source.state["status"] = f"http_{status}"
        return []

    try:
        payload = json.loads(body.decode("utf-8", errors="replace"))
    except Exception as exc:
        source.state["status"] = "invalid_json"
        source.state["detail"] = str(exc)
        return []

    children = (payload.get("data") or {}).get("children") if isinstance(payload, dict) else []
    if not isinstance(children, list):
        children = []

    fetched = now()
    items: list[WatchItem] = []
    for child in children:
        post = child.get("data") if isinstance(child, dict) else None
        if not isinstance(post, dict):
            continue
        score = int(post.get("score") or 0)
        if score < MIN_SCORE:
            continue
        post_id = str(post.get("id") or "").strip()
        permalink = str(post.get("permalink") or "").strip()
        reddit_url = f"https://www.reddit.com{permalink}" if permalink.startswith("/") else permalink
        is_self = bool(post.get("is_self", False))
        raw_outbound = str(post.get("url_overridden_by_dest") or post.get("url") or "").strip()
        selftext = str(post.get("selftext") or "").strip()
        title = str(post.get("title") or "").strip()

        outbound_host = (urlparse(raw_outbound).hostname or "").lower()
        if raw_outbound and not is_self and outbound_host and not (
            outbound_host == "reddit.com" or outbound_host.endswith(".reddit.com") or outbound_host == "redd.it"
        ):
            canonical = raw_outbound
        else:
            embedded = first_external_url(selftext, exclude_hosts=("reddit.com", "redd.it"))
            canonical = embedded or reddit_url or raw_outbound

        item_url = reddit_url or canonical
        if not item_url:
            continue

        # Stored ONLY for local deterministic keyword rules (never sent to any model)
        text = f"{title}\n\n{selftext}".strip() if selftext else title
        author = str(post.get("author") or "").strip()
        published_at = parse_datetime(post.get("created_utc"))

        items.append(
            WatchItem(
                id=sha256_id(f"{source.id}:reddit:{post_id or item_url}"),
                source_id=source.id,
                platform="reddit",
                author=author,
                url=item_url,
                canonical_url=canonical or item_url,
                title=title,
                text=text,
                score=score,
                published_at=published_at,
                fetched_at=fetched,
            )
        )
        if len(items) >= limit:
            break

    source.state["status"] = "ok"
    source.state.pop("detail", None)
    return items
