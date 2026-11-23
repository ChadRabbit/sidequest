"""Evals for Sidequest's AI stages. CLI: `python -m sidequest.evals label|extraction|planner|stability`."""

from __future__ import annotations

import argparse
import json
import sys

USAGE = "label|extraction|planner|stability"


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="sidequest.evals", description="Measure whether Sidequest's AI stages are right.")
    p.add_argument("command", choices=["label", "extraction", "planner", "stability"])
    p.add_argument("--path", default=None, help="labelling JSONL (label/extraction)")
    p.add_argument("-n", type=int, default=None, help="postings to export (label) or evidence rows (stability)")
    p.add_argument("--repeats", type=int, default=2, help="stability: LLM runs to compare")
    return p


def run_command(argv: list[str]) -> dict:
    from . import extraction, planner, stability

    args = _parser().parse_args(argv)
    path = args.path or extraction.DEFAULT_PATH
    if args.command == "extraction":
        return extraction.score(path)
    from ..pipeline import open_db

    db, settings = open_db()
    if args.command == "label":
        n = args.n if args.n is not None else 30
        return extraction.export_for_labelling(db, n=n, path=path)
    if args.command == "planner":
        return planner.score_all(db)
    n_items = args.n if args.n is not None else 8
    return stability.run(db, settings, n_items=n_items, repeats=args.repeats)


def main(argv: list[str] | None = None) -> int:
    result = run_command(sys.argv[1:] if argv is None else argv)
    sys.stdout.write(json.dumps(result, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

__all__ = ["main", "run_command", "USAGE"]
