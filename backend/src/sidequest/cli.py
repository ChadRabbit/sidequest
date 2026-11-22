"""`sidequest serve | daily | mcp | status`."""

from __future__ import annotations

import argparse
import json


def main() -> None:
    p = argparse.ArgumentParser(prog="sidequest")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve", help="run the API for the web UI")
    s.add_argument("--port", type=int, default=8765)
    d = sub.add_parser("daily", help="run the daily agent flow once")
    d.add_argument("--skip", nargs="*", default=[], help="stages to skip: evidence market")
    sub.add_parser("mcp", help="run the MCP server (stdio)")
    sub.add_parser("status", help="print the active task and top gaps")
    sc = sub.add_parser("scrape-careers", help="run Saransh's career-site-scraper (headless, human pace)")
    sc.add_argument("--companies", nargs="*", default=[])
    args = p.parse_args()

    if args.cmd == "serve":
        import uvicorn
        uvicorn.run("sidequest.api:app", host="127.0.0.1", port=args.port)
    elif args.cmd == "daily":
        from .pipeline import open_db, run_daily
        db, settings = open_db()
        print("\n".join(run_daily(db, settings, set(args.skip))))
    elif args.cmd == "mcp":
        from .mcp_server import main as mcp_main
        mcp_main()
    elif args.cmd == "scrape-careers":
        import subprocess
        from pathlib import Path

        from . import config
        root = Path(config.load()["career_scraper_dir"]).expanduser()
        py = root / ".venv" / "bin" / "python"
        cmd = [str(py if py.exists() else "python3"), "-m", "scraper", "scrape", "--headless", *args.companies]
        raise SystemExit(subprocess.run(cmd, cwd=root).returncode)
    elif args.cmd == "status":
        from .pipeline import open_db
        db, _ = open_db()
        print(json.dumps({"task": db.active_task(),
                          "gaps": db.all("SELECT skill,have,demand FROM gaps ORDER BY priority DESC LIMIT 5")},
                         indent=1, default=str))
