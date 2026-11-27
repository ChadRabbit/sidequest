"""Optional fallback reader for public pages our own fetcher cannot read (script-built or blocked pages).

Uses the `agent-reach` CLI when it is installed (`agent-reach read <url>` returns the page as clean text).
Only public http(s) URLs are sent. Disable with SIDEQUEST_NO_REACH=1. Never used for postings or personal text.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import uuid
from urllib.parse import urlparse

MIN_WORDS = 250
_LINK_RE = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_BLOCK_RE = re.compile(r"(sign in to continue|log in to continue|enable javascript|verify you are human|access denied)", re.I)


def available() -> bool:
    return not os.environ.get("SIDEQUEST_NO_REACH") and shutil.which("agent-reach") is not None


def _public_http(url: str) -> bool:
    u = urlparse(url)
    host = (u.hostname or "").lower()
    if u.scheme not in ("http", "https") or not host or host in ("localhost",) or host.endswith(".local"):
        return False
    return not re.match(r"^(127\.|10\.|192\.168\.|169\.254\.|172\.(1[6-9]|2\d|3[01])\.)", host)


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
    if len(text.split()) < MIN_WORDS or _BLOCK_RE.search(text[:2000]):
        return None
    return str(item.get("title") or "").strip(), text


def _browser_available() -> bool:
    return not os.environ.get("SIDEQUEST_NO_REACH") and shutil.which("agent-browser") is not None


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
        text = clean_markdown(_run("get", "text", "body"))
    except (OSError, subprocess.SubprocessError):
        text = ""
    finally:
        try:
            _run("close")
        except (OSError, subprocess.SubprocessError):
            pass
    if len(text.split()) < MIN_WORDS or _BLOCK_RE.search(text[:2000]):
        return None
    return "", text


def read_any(url: str) -> tuple[str, str] | None:
    """Clean-text reader first, then a rendered browser page."""
    return read(url) or read_rendered(url)
