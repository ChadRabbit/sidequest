"""Watch collection orchestrator: URL canonicalisation, 64-bit SimHash, deduplication, persistence."""

from __future__ import annotations

import hashlib
import re
from urllib.parse import parse_qsl, unquote, urlencode, urlparse, urlunparse

from ..db import Store, now
from ..models import WatchItem, WatchSource
from . import sources as watch_sources
from .sources._common import sha256_id

_TRACKING_PARAM_EXACT = frozenset(
    {
        "fbclid",
        "gclid",
        "dclid",
        "yclid",
        "mc_cid",
        "mc_eid",
        "ref_src",
        "ref_url",
        "igshid",
        "mkt_tok",
        "vero_id",
        "hsctatracking",
        "_hsenc",
        "_hsmi",
        "spm",
        "si",
    }
)

# Known URL redirector hosts/paths whose target URL may appear in query parameters (parsed locally, no network)
_REDIRECTOR_HOSTS = frozenset(
    {
        "t.co",
        "l.facebook.com",
        "lm.facebook.com",
        "l.instagram.com",
        "out.reddit.com",
        "t.umblr.com",
        "l.messenger.com",
        "safelinks.protection.outlook.com",
        "click.redditmail.com",
    }
)
_REDIRECTOR_HOST_PATHS = frozenset(
    {
        ("google.com", "/url"),
        ("www.google.com", "/url"),
        ("youtube.com", "/redirect"),
        ("www.youtube.com", "/redirect"),
    }
)
_REDIRECT_PARAM_KEYS = ("url", "u", "q", "target", "dest", "destination", "redirect", "r", "to")

# Sources that emit state-change events for the same persistent URL (dedupe by item.id, not canonical_url)
_STATEFUL_SOURCE_KINDS = frozenset({"page_diff", "registry", "saved_posting"})

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_SIMHASH_DEDUPE_DISTANCE = 3
_SIMHASH_MIN_TOKENS = 5


def _unwrap_redirector(url: str, *, max_depth: int = 3) -> str:
    """Unwrap redirector URLs purely via URL parsing (never makes network requests)."""
    current = url
    for _ in range(max_depth):
        u = urlparse(current)
        host = (u.hostname or "").lower()
        path = (u.path or "").rstrip("/") or "/"
        is_redir = host in _REDIRECTOR_HOSTS or (host, path) in _REDIRECTOR_HOST_PATHS or host.endswith(
            ".safelinks.protection.outlook.com"
        )
        if not is_redir or not u.query:
            break
        qs = dict(parse_qsl(u.query, keep_blank_values=False))
        found = ""
        for key in _REDIRECT_PARAM_KEYS:
            val = qs.get(key)
            if not val:
                continue
            cand = unquote(val).strip()
            if cand.startswith(("http://", "https://")):
                found = cand
                break
        if not found or found == current:
            break
        current = found
    return current


def canonicalise_url(url: str) -> str:
    """Normalize an outbound URL: unwrap query redirectors locally, strip utm_*/tracking params, fragments, and trailing slashes."""
    raw = (url or "").strip()
    if not raw:
        return ""
    unwrapped = _unwrap_redirector(raw)
    u = urlparse(unwrapped)
    scheme = (u.scheme or "").lower()
    if scheme not in ("http", "https") or not u.hostname:
        return unwrapped.split("#", 1)[0].rstrip("/")

    host = u.hostname.lower()
    port = u.port
    default_port = 443 if scheme == "https" else 80
    netloc = f"{host}:{port}" if (port and port != default_port) else host

    # Strip trailing slashes from path (root "/" becomes "")
    path = re.sub(r"/+$", "", u.path or "")

    # Strip tracking parameters and sort remaining query params deterministically
    kept_params: list[tuple[str, str]] = []
    for k, v in parse_qsl(u.query, keep_blank_values=False):
        kl = k.lower()
        if kl.startswith("utm_") or kl in _TRACKING_PARAM_EXACT:
            continue
        kept_params.append((k, v))
    kept_params.sort(key=lambda pair: (pair[0].lower(), pair[0], pair[1]))
    query = urlencode(kept_params, doseq=True)

    return urlunparse((scheme, netloc, path, "", query, ""))


def simhash64(text: str) -> str:
    """Compute a deterministic 64-bit SimHash fingerprint as a 16-char lowercase hex string."""
    tokens = _TOKEN_RE.findall((text or "").lower())
    if not tokens:
        return "0" * 16

    weights = [0] * 64
    for tok in tokens:
        digest = hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest()
        h = int.from_bytes(digest, "big")
        for bit in range(64):
            if h & (1 << bit):
                weights[bit] += 1
            else:
                weights[bit] -= 1

    fingerprint = 0
    for bit in range(64):
        if weights[bit] > 0:
            fingerprint |= 1 << bit
    return f"{fingerprint:016x}"


def simhash_distance(a: str, b: str) -> int:
    """Return Hamming distance between two 64-bit hex SimHash strings."""
    if not a or not b:
        return 64
    try:
        return (int(a, 16) ^ int(b, 16)).bit_count()
    except ValueError:
        return 64


def _token_count(text: str) -> int:
    return len(_TOKEN_RE.findall((text or "").lower()))


def collect(
    store: Store,
    sources: list[WatchSource],
    *,
    limit_per_source: int = 20,
) -> list[WatchItem]:
    """Run all enabled watch sources, canonicalise URLs, compute SimHash, dedupe, store new items, and update source state."""
    existing = store.all("watch_item", WatchItem)
    seen_ids: set[str] = {it.id for it in existing}
    seen_canonical_urls: set[str] = {
        canonicalise_url(it.canonical_url or it.url)
        for it in existing
        if (it.canonical_url or it.url)
    }
    seen_simhashes: list[str] = [
        it.simhash
        for it in existing
        if it.simhash and _token_count(f"{it.title}\n{it.text}") >= _SIMHASH_MIN_TOKENS
    ]

    new_items: list[WatchItem] = []

    for source in sources:
        if not source.enabled:
            continue

        # Work on an isolated copy so state mutations persist cleanly
        src = source.model_copy(deep=True)
        collector = watch_sources.get_collector(src.kind)
        try:
            raw_items = list(collector(src, store, limit=limit_per_source))
        except Exception as exc:
            src.state["status"] = "error"
            src.state["last_error"] = str(exc)
            raw_items = []

        is_stateful = src.kind in _STATEFUL_SOURCE_KINDS

        for raw_item in raw_items[:limit_per_source]:
            canon = canonicalise_url(raw_item.canonical_url or raw_item.url)
            content_for_hash = f"{raw_item.title}\n{raw_item.text}".strip()
            sh = raw_item.simhash or simhash64(content_for_hash)
            item_id = raw_item.id or sha256_id(canon or f"{src.id}:{raw_item.url}:{raw_item.title}")

            item = raw_item.model_copy(
                update={
                    "id": item_id,
                    "canonical_url": canon or raw_item.url,
                    "simhash": sh,
                }
            )

            if item.id in seen_ids:
                continue

            if not is_stateful:
                if canon and canon in seen_canonical_urls:
                    continue
                if _token_count(content_for_hash) >= _SIMHASH_MIN_TOKENS:
                    if any(simhash_distance(sh, prev) <= _SIMHASH_DEDUPE_DISTANCE for prev in seen_simhashes):
                        continue

            store.put("watch_item", item.id, item)
            new_items.append(item)
            seen_ids.add(item.id)
            if not is_stateful:
                if canon:
                    seen_canonical_urls.add(canon)
                if _token_count(content_for_hash) >= _SIMHASH_MIN_TOKENS:
                    seen_simhashes.append(sh)

        src.last_checked = now()
        store.put("watch_source", src.id, src)

    return new_items
