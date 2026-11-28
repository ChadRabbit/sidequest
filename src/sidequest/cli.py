"""CLI entry point for Sidequest v2 (`sidequest [serve|probe|reset]`)."""

from __future__ import annotations

import argparse
import secrets
import sys
import threading
import webbrowser
from collections.abc import Sequence
from pathlib import Path

import uvicorn

from .api import create_app
from .db import Store, home
from .providers import registry

DEFAULT_PORT = 4321
_COMMANDS = frozenset({"serve", "probe", "reset", "doctor"})


def _db_path() -> Path:
    return home() / "sidequest-v2.db"


def _cmd_serve(port: int, *, open_browser: bool = True) -> int:
    token = secrets.token_urlsafe(32)
    store = Store(_db_path())
    app = create_app(store=store, token=token, port=port)

    auth_url = f"http://127.0.0.1:{port}/auth?token={token}"
    print(f"Sidequest running at {auth_url}", flush=True)
    if open_browser:
        timer = threading.Timer(0.6, webbrowser.open, args=(auth_url,))
        timer.daemon = True
        timer.start()

    def _warm() -> None:
        try:
            from .db import Store
            from .providers import registry

            raw = Store().kv_get("provider")
            saved = registry.ProviderConfig.model_validate(raw) if raw else None
            registry.probe_all_cached(saved)
        except Exception:
            pass

    threading.Thread(target=_warm, daemon=True).start()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="info")
    return 0


def _cmd_probe() -> int:
    results = registry.probe_all()
    for res in results:
        status = "ready" if (res.installed and res.isolation_ok) else ("installed (isolation failed)" if res.installed else "not installed")
        ver = f" {res.version}" if res.version else ""
        detail = f" - {res.detail}" if res.detail else ""
        print(f"{res.name}: {status}{ver}{detail}")
    return 0


def _cmd_reset() -> int:
    db_file = _db_path()
    if not db_file.exists():
        print(f"No Sidequest database found at {db_file}")
        return 0

    answer = input(f"Delete Sidequest database at {db_file}? [y/N]: ").strip().lower()
    if answer not in ("y", "yes"):
        print("Aborted.")
        return 1

    for suffix in ("", "-wal", "-shm"):
        target = Path(f"{db_file}{suffix}")
        if target.exists():
            target.unlink()
    print(f"Deleted {db_file}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sidequest",
        description="Sidequest v2 local upskilling server and tools.",
    )
    sub = parser.add_subparsers(dest="command")

    serve_p = sub.add_parser("serve", help="Start the local Sidequest web server (default).")
    serve_p.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"Port on 127.0.0.1 (default: {DEFAULT_PORT}).")
    serve_p.add_argument("--no-open", action="store_true", help="Do not open the browser automatically.")

    sub.add_parser("probe", help="Probe installed AI providers and run isolation checks.")
    sub.add_parser("reset", help="Delete the local Sidequest v2 database after confirmation.")
    sub.add_parser("doctor", help="Check Python, AI providers and optional tools, then exit.")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args_list = list(sys.argv[1:] if argv is None else argv)
    # Default to `serve` when no subcommand is specified (e.g. `sidequest` or `sidequest --port 5000`).
    if not args_list or (
        args_list[0] not in _COMMANDS
        and args_list[0] not in ("-h", "--help")
    ):
        args_list = ["serve", *args_list]

    parser = build_parser()
    args = parser.parse_args(args_list)

    if args.command == "probe":
        return _cmd_probe()
    if args.command == "reset":
        return _cmd_reset()
    if args.command == "doctor":
        from .doctor import run_doctor

        return run_doctor()
    return _cmd_serve(getattr(args, "port", DEFAULT_PORT), open_browser=not getattr(args, "no_open", False))


if __name__ == "__main__":
    raise SystemExit(main())
