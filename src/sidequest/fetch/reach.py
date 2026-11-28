"""Optional fallback reader for public pages our own fetcher cannot read (script-built or blocked pages).

Uses the `agent-reach` CLI when it is installed (`agent-reach read <url>` returns the page as clean text).
Only URLs that pass the same public-address check as our own fetcher are sent (no private IPs, no LinkedIn, Naukri or Indeed). The rendered-browser fallback is on when agent-browser is installed (SIDEQUEST_REACH_BROWSER=0 turns it off). It never signs in, solves CAPTCHAs or works around paywalls: a login or bot wall means the page is skipped. Disable everything with SIDEQUEST_NO_REACH=1. Never used for postings or personal text.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import uuid
from pathlib import Path
from urllib.parse import urlparse

from .extract import looks_like_soft_404

MIN_WORDS = 250
_LINK_RE = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_BLOCK_RE = re.compile(r"(sign in to continue|log in to continue|enable javascript|verify you are human|access denied)", re.I)


def available() -> bool:
    return not os.environ.get("SIDEQUEST_NO_REACH") and shutil.which("agent-reach") is not None


def _public_http(url: str) -> bool:
    """Same egress policy as our own fetcher: public http(s) only, resolved IPs public, forbidden sites refused."""
    from . import polite

    try:
        polite.vetted_ip(url)
    except Exception:  # UnsafeURL, ForbiddenHost, DNS failure: all mean "do not hand this to an outside tool"
        return False
    return True


def clean_markdown(text: str) -> str:
    """Drop link targets and images, and navigation-like short lines, keeping headings and prose."""
    out: list[str] = []
    for raw in text.splitlines():
        line = _LINK_RE.sub(lambda m: m.group(1), raw).strip()
        if not line:
            out.append("")
            continue
        if line.startswith("#"):
            out.append(line)
            continue
        if len(line.split()) < 5:  # menu items, buttons, breadcrumbs
            continue
        out.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def read(url: str, *, timeout_s: int = 60) -> tuple[str, str] | None:
    """Return (title, cleaned text) for a public page, or None when unavailable or too thin."""
    if not available() or not _public_http(url):
        return None
    try:
        proc = subprocess.run(
            ["agent-reach", "read", url],
            capture_output=True,
            text=True,
            timeout=timeout_s,
            stdin=subprocess.DEVNULL,
        )
        data = json.loads(proc.stdout or "{}")
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    items = data.get("items") or []
    if not data.get("ok") or not items:
        return None
    item = items[0]
    text = clean_markdown(str(item.get("text") or ""))
    if len(text.split()) < MIN_WORDS or _BLOCK_RE.search(text[:2000]) or looks_like_soft_404(str(item.get("title") or "").strip(), text, len(text.split())):
        return None
    return str(item.get("title") or "").strip(), text


def _browser_available() -> bool:
    """Rendering runs page scripts whose own requests we cannot vet, so it only ever opens public addresses. On by default when agent-browser is installed; SIDEQUEST_REACH_BROWSER=0 turns it off."""
    return (
        not os.environ.get("SIDEQUEST_NO_REACH")
        and os.environ.get("SIDEQUEST_REACH_BROWSER") != "0"
        and shutil.which("agent-browser") is not None
    )


TERMS_VERSION = 1
_CHROME_PATHS = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/usr/bin/google-chrome",
    "/usr/bin/google-chrome-stable",
    "/usr/bin/chromium",
)
_profile_lock = threading.Lock()  # one real-Chrome profile cannot be opened twice at once


def _consent_path():
    from ..db import home

    override = os.environ.get("SIDEQUEST_CONSENT_FILE")  # lets evals reuse a consent recorded in the real home
    return Path(override) if override else home() / "browser_consent.json"


def chrome_path() -> str | None:
    return next((p for p in _CHROME_PATHS if os.path.exists(p)), None)


def real_browser_enabled() -> bool:
    """True only when the user accepted the current terms and Chrome plus agent-browser are installed."""
    if os.environ.get("SIDEQUEST_NO_REACH") or shutil.which("agent-browser") is None or chrome_path() is None:
        return False
    try:
        return json.loads(_consent_path().read_text()).get("terms_version") == TERMS_VERSION
    except (OSError, ValueError):
        return False


def set_consent(accepted: bool) -> None:
    path = _consent_path()
    if accepted:
        path.write_text(json.dumps({"terms_version": TERMS_VERSION}))
    else:
        path.unlink(missing_ok=True)


def read_real_chrome(url: str, *, timeout_s: int = 90) -> tuple[str, str] | None:
    """Open the page in the user's own Chrome build with a dedicated Sidequest profile (never their personal one).

    A normal Chrome passes most bot checks that a headless one fails, the same as if the person opened the page.
    No stealth or fingerprint forging, no sign-in, no CAPTCHA solving: a wall means the page is skipped.
    """
    if not real_browser_enabled() or not _public_http(url):
        return None
    from ..db import home

    profile = home() / "browser-profile"
    session = f"sqr-{uuid.uuid4().hex[:8]}"
    base = ["agent-browser", "--session", session, "--executable-path", chrome_path() or "", "--profile", str(profile), "--headed"]

    def _run(*args: str) -> str:
        proc = subprocess.run([*base, *args], capture_output=True, text=True, timeout=timeout_s, stdin=subprocess.DEVNULL)
        return proc.stdout or ""

    text = ""
    with _profile_lock:
        try:
            _run("open", url)
            final = _run("get", "url").strip().splitlines()[-1:] or [""]
            if _public_http(final[0]):
                text = clean_markdown(_run("get", "text", "body"))
        except (OSError, subprocess.SubprocessError):
            text = ""
        finally:
            try:
                _run("close")
            except (OSError, subprocess.SubprocessError):
                pass
    if len(text.split()) < MIN_WORDS or _BLOCK_RE.search(text[:2000]) or looks_like_soft_404("", text, len(text.split())):
        return None
    return "", text


def read_rendered(url: str, *, timeout_s: int = 60) -> tuple[str, str] | None:
    """Render a script-built public page in a throwaway headless browser session and return its visible text."""
    if not _browser_available() or not _public_http(url):
        return None
    session = f"sq-{uuid.uuid4().hex[:8]}"

    def _run(*args: str) -> str:
        proc = subprocess.run(
            ["agent-browser", "--session", session, *args],
            capture_output=True,
            text=True,
            timeout=timeout_s,
            stdin=subprocess.DEVNULL,
        )
        return proc.stdout or ""

    try:
        _run("open", url)
        final = _run("get", "url").strip().splitlines()[-1:] or [""]
        if not _public_http(final[0]):  # a redirect landed on a private or unknown address: read nothing
            return None
        text = clean_markdown(_run("get", "text", "body"))
    except (OSError, subprocess.SubprocessError):
        text = ""
    finally:
        try:
            _run("close")
        except (OSError, subprocess.SubprocessError):
            pass
    if len(text.split()) < MIN_WORDS or _BLOCK_RE.search(text[:2000]) or looks_like_soft_404("", text, len(text.split())):
        return None
    return "", text


def read_any(url: str) -> tuple[str, str] | None:
    """Clean-text reader first, then a rendered browser page."""
    return read(url) or read_rendered(url) or read_real_chrome(url)
