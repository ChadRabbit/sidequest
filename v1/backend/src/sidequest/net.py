"""Outbound HTTP to URLs that came from models or third parties (deploy URLs, job pages, reading links).

Only http(s) to public addresses. The host is resolved once, every address must be public, and the
connection goes to that vetted IP (no second lookup, so no DNS rebinding), keeping the Host header and
TLS SNI/certificate checks on the real name. Every redirect hop is re-vetted.
"""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urljoin, urlparse

import httpx

UA = {"User-Agent": "sidequest/0.1 (personal career research)"}


class UnsafeURL(ValueError):
    pass


def vetted_ip(url: str) -> str:
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise UnsafeURL(f"{url} is not a public http(s) address")
    try:
        addrs = [ai[4][0] for ai in socket.getaddrinfo(u.hostname, u.port or (443 if u.scheme == "https" else 80))]
    except socket.gaierror as e:
        raise UnsafeURL(f"{url} does not resolve") from e
    if not addrs or not all(ipaddress.ip_address(a.split("%")[0]).is_global for a in addrs):
        raise UnsafeURL(f"{url} is not a public http(s) address")
    return addrs[0]


def _get_pinned(client: httpx.Client, url: str, ip: str, headers: dict | None = None) -> httpx.Response:
    u = urlparse(url)
    host_ip = f"[{ip}]" if ":" in ip else ip
    port = f":{u.port}" if u.port else ""
    req_headers = {"Host": u.hostname + port, **UA}
    if headers:
        for k, v in headers.items():
            for existing_k in list(req_headers.keys()):
                if existing_k.lower() == k.lower():
                    del req_headers[existing_k]
            req_headers[k] = v
    req = client.build_request("GET", u._replace(netloc=host_ip + port).geturl(),
                               headers=req_headers,
                               extensions={"sni_hostname": u.hostname})
    return client.send(req)


def safe_get(url: str, hops: int = 5, timeout: float = 20, headers: dict | None = None) -> tuple[httpx.Response, str]:
    """GET a public URL safely. Returns (response, final_url). Raises UnsafeURL or httpx.HTTPError."""
    with httpx.Client(timeout=timeout, follow_redirects=False) as client:
        for _ in range(hops):
            r = _get_pinned(client, url, vetted_ip(url), headers=headers)
            if r.is_redirect and r.headers.get("location"):
                url = urljoin(url, r.headers["location"])
                continue
            return r, url
    raise UnsafeURL("too many redirects")
