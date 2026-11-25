"""Optional read-only Telegram collector using a user-created Telethon session.

Strictly opt-in: runs only when `telethon` is installed, `SIDEQUEST_HOME/telegram.session`
exists (created via `uv run python -m sidequest.watch.telegram_login`), and API env vars
(`TELEGRAM_API_ID`, `TELEGRAM_API_HASH`) are set. Never sends messages. Rate-limited to
at most one run per 6 hours.
"""

from __future__ import annotations

import asyncio
import importlib.util
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from ...db import Store, home, now
from ...models import WatchItem, WatchSource
from ._common import first_external_url, parse_datetime, sha256_id

MIN_INTERVAL_S = 6 * 3600  # At most one run per 6 hours


def session_path() -> Path:
    """Return the path to the Telethon session file inside SIDEQUEST_HOME."""
    return home() / "telegram.session"


def session_exists() -> bool:
    """Return True if the user has created a local Telegram session file."""
    return session_path().is_file()


def is_telethon_installed() -> bool:
    """Return True if the optional `telethon` package is importable."""
    return importlib.util.find_spec("telethon") is not None


def _parse_channels(target: str) -> list[str]:
    channels: list[str] = []
    for raw in re.split(r"[,\n;]+", target or ""):
        s = raw.strip()
        if not s:
            continue
        if s.startswith(("http://", "https://")):
            parts = [p for p in (urlparse(s).path or "").split("/") if p]
            if len(parts) >= 2 and parts[0].lower() == "s":
                s = parts[1]
            elif parts:
                s = parts[0]
            else:
                continue
        s = re.sub(r"^(?:t\.me|telegram\.me)/(?:s/)?", "", s, flags=re.IGNORECASE)
        s = s.lstrip("@").split("/", 1)[0].strip()
        if s and s not in channels:
            channels.append(s)
    return channels


def _within_cooldown(source: WatchSource, current: datetime) -> bool:
    last_raw = source.state.get("last_login_fetch")
    last_dt = parse_datetime(last_raw) if last_raw else source.last_checked
    if last_dt is None:
        return False
    if last_dt.tzinfo is None:
        last_dt = last_dt.replace(tzinfo=UTC)
    return (current - last_dt).total_seconds() < MIN_INTERVAL_S


async def _fetch_channels_async(
    client_factory: Any,
    session_base: str,
    api_id: int,
    api_hash: str,
    channels: list[str],
    source: WatchSource,
    limit: int,
) -> tuple[str, list[WatchItem]]:
    client = client_factory(session_base, api_id, api_hash)
    await client.connect()
    try:
        if not await client.is_user_authorized():
            return "session_unauthorized", []

        fetched = now()
        items: list[WatchItem] = []
        per_channel_limit = max(1, limit)
        for ch in channels:
            try:
                async for msg in client.iter_messages(ch, limit=per_channel_limit):
                    msg_text = str(getattr(msg, "message", None) or getattr(msg, "text", None) or "").strip()
                    if not msg_text:
                        continue
                    msg_id = getattr(msg, "id", "")
                    msg_url = f"https://t.me/{ch}/{msg_id}" if msg_id else f"https://t.me/{ch}"
                    outbound = first_external_url(msg_text, exclude_hosts=("t.me", "telegram.me", "telegram.org"))
                    msg_date = getattr(msg, "date", None)
                    if isinstance(msg_date, datetime):
                        pub = msg_date.replace(tzinfo=UTC) if msg_date.tzinfo is None else msg_date.astimezone(UTC)
                    else:
                        pub = parse_datetime(msg_date)
                    views = int(getattr(msg, "views", 0) or 0)
                    first_line = msg_text.splitlines()[0].strip()
                    title = first_line[:120] if first_line else f"@{ch} post"
                    items.append(
                        WatchItem(
                            id=sha256_id(f"{source.id}:tg_login:{ch}/{msg_id or title}"),
                            source_id=source.id,
                            platform="telegram",
                            author=ch,
                            url=msg_url,
                            canonical_url=outbound or msg_url,
                            title=title,
                            text=msg_text,
                            score=views,
                            published_at=pub,
                            fetched_at=fetched,
                        )
                    )
                    if len(items) >= limit:
                        break
            except Exception:
                continue
            if len(items) >= limit:
                break
        return "ok", items[:limit]
    finally:
        await client.disconnect()


def _run_coro(coro: Any) -> Any:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    # If already inside an event loop, execute in a fresh loop on a worker thread
    import concurrent.futures

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


def collect(
    source: WatchSource,
    store: Store,
    *,
    limit: int = 20,
    client_factory: Any = None,
) -> list[WatchItem]:
    """Read-only fetch of recent messages from joined Telegram channels (max once per 6 h)."""
    if limit <= 0:
        return []

    current = now()
    if _within_cooldown(source, current):
        source.state["status"] = "skipped_cooldown"
        return []

    sess = session_path()
    if not sess.is_file():
        source.state["status"] = "skipped_no_session"
        return []

    if client_factory is None:
        try:
            from telethon import TelegramClient  # type: ignore[import-not-found]
        except ImportError:
            source.state["status"] = "skipped_telethon_not_installed"
            return []
        client_factory = TelegramClient

    api_id_raw = os.environ.get("TELEGRAM_API_ID", "").strip()
    api_hash = os.environ.get("TELEGRAM_API_HASH", "").strip()
    if not api_id_raw or not api_hash:
        source.state["status"] = "skipped_missing_api_credentials"
        return []
    try:
        api_id = int(api_id_raw)
    except ValueError:
        source.state["status"] = "invalid_api_id"
        return []

    channels = _parse_channels(source.target)
    if not channels:
        source.state["status"] = "invalid_target"
        return []

    # Telethon appends '.session' to the session string automatically
    session_base = str(sess.with_suffix(""))
    try:
        status, items = _run_coro(
            _fetch_channels_async(
                client_factory=client_factory,
                session_base=session_base,
                api_id=api_id,
                api_hash=api_hash,
                channels=channels,
                source=source,
                limit=limit,
            )
        )
    except Exception as exc:
        source.state["status"] = "error"
        source.state["last_error"] = str(exc)
        return []

    source.state["status"] = status
    if status == "ok":
        source.state["last_login_fetch"] = current.isoformat()
        source.state.pop("last_error", None)
    return items
