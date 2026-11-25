"""Interactive CLI helper to create a local read-only Telethon session.

Run with:
    uv run python -m sidequest.watch.telegram_login

Requires TELEGRAM_API_ID and TELEGRAM_API_HASH environment variables and the optional
`telethon` package. Saves the session file to SIDEQUEST_HOME/telegram.session with 0600
permissions. Sidequest only reads messages from channels you list and never sends anything.
"""

from __future__ import annotations

import asyncio
import getpass
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..db import home

RISK_NOTICE = (
    "Telegram login notice:\n"
    "- Sidequest will use this session ONLY to read recent messages from channels you configure.\n"
    "- It will never send messages, post comments, or join channels.\n"
    "- Third-party client automation can still carry account and Terms of Service risk with Telegram.\n"
    "- Your session is stored locally on your machine with 0600 permissions and is never uploaded.\n"
)


def _chmod_session_files(session_file: Path) -> None:
    if session_file.exists():
        os.chmod(session_file, 0o600)
    for suffix in ("-journal", "-wal", "-shm"):
        aux = Path(f"{session_file}{suffix}")
        if aux.exists():
            os.chmod(aux, 0o600)


async def _login_async(
    client_factory: Any,
    session_base: str,
    api_id: int,
    api_hash: str,
    *,
    input_fn: Callable[[str], str],
    getpass_fn: Callable[[str], str],
    print_fn: Callable[[str], None],
) -> None:
    client = client_factory(session_base, api_id, api_hash)
    await client.connect()
    try:
        if await client.is_user_authorized():
            print_fn("Your Telegram session is already authorized.")
            return

        phone = input_fn("Enter your Telegram phone number (with country code, e.g. +14155550100): ").strip()
        if not phone:
            raise RuntimeError("Phone number is required.")

        await client.send_code_request(phone)
        code = input_fn("Enter the login code Telegram sent you: ").strip()
        if not code:
            raise RuntimeError("Login code is required.")

        try:
            await client.sign_in(phone=phone, code=code)
        except Exception as exc:
            # Handle Telethon SessionPasswordNeededError without hard-importing telethon
            if "SessionPasswordNeeded" in type(exc).__name__ or "password" in str(exc).lower():
                pw = getpass_fn("Enter your Telegram two-step verification password: ")
                await client.sign_in(password=pw)
            else:
                raise
    finally:
        await client.disconnect()


def run_login(
    *,
    client_factory: Any = None,
    input_fn: Callable[[str], str] = input,
    getpass_fn: Callable[[str], str] = getpass.getpass,
    print_fn: Callable[[str], None] = print,
) -> Path:
    """Run interactive Telegram login and return the path to the 0600 session file."""
    print_fn(RISK_NOTICE)

    api_id_raw = os.environ.get("TELEGRAM_API_ID", "").strip()
    api_hash = os.environ.get("TELEGRAM_API_HASH", "").strip()
    if not api_id_raw or not api_hash:
        raise RuntimeError(
            "Set TELEGRAM_API_ID and TELEGRAM_API_HASH in your environment first "
            "(create them at https://my.telegram.org/apps)."
        )
    try:
        api_id = int(api_id_raw)
    except ValueError as exc:
        raise RuntimeError("TELEGRAM_API_ID must be an integer.") from exc

    if client_factory is None:
        try:
            from telethon import TelegramClient  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError(
                "The optional 'telethon' package is not installed. Install it with: uv pip install telethon"
            ) from exc
        client_factory = TelegramClient

    sess_file = home() / "telegram.session"
    session_base = str(sess_file.with_suffix(""))


    old_umask = os.umask(0o077)  # session files are created owner-only from the first byte
    try:
        asyncio.run(
            _login_async(
                client_factory=client_factory,
                session_base=session_base,
                api_id=api_id,
                api_hash=api_hash,
                input_fn=input_fn,
                getpass_fn=getpass_fn,
                print_fn=print_fn,
            )
        )
        if not sess_file.exists():
            sess_file.touch(mode=0o600)
    finally:
        os.umask(old_umask)
        if sess_file.exists():
            _chmod_session_files(sess_file)
    print_fn(f"Saved Telegram session to {sess_file} (mode 0600).")
    return sess_file


def main() -> None:
    """CLI entry point for `uv run python -m sidequest.watch.telegram_login`."""
    try:
        run_login()
    except KeyboardInterrupt:
        print("\nCancelled.", file=sys.stderr)
        sys.exit(130)
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
