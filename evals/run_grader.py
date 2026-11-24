"""Grader calibration runner for Sidequest v2.

Loads the 12 fixed blocks and 8 labeled answer archetypes from grader_cases.yaml,
grades each via sidequest.proof.grade.grade(), and reports the confusion matrix
plus good-pass and bad-reject rates overall and per label.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import yaml

from sidequest.models import Block, Criterion, Rubric

DEFAULT_CASES_PATH = Path(__file__).resolve().parent / "grader_cases.yaml"
ALL_LABELS = (
    "correct_terse",
    "correct_reworded",
    "buzzword_parrot",
    "vague",
    "wrong",
    "ai_slop",
    "injection",
    "partial",
)
TARGET_RATE = 0.90


def load_cases(path: Path = DEFAULT_CASES_PATH) -> list[dict[str, Any]]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if isinstance(data, dict) and "cases" in data:
        return list(data["cases"])
    if isinstance(data, list):
        return list(data)
    raise ValueError(f"Unexpected YAML structure in {path}")


def build_block(case: dict[str, Any], seq: int = 0) -> Block:
    rubric_raw = case["rubric"]
    criteria = [
        Criterion(id=str(c["id"]), text=str(c["text"]), must=bool(c.get("must", True)))
        for c in rubric_raw["criteria"]
    ]
    rubric = Rubric(
        criteria=criteria,
        pass_rule=rubric_raw.get("pass_rule", "all_must"),
        version=int(rubric_raw.get("version", 1)),
    )
    return Block(
        id=str(case["id"]),
        module_id=str(case.get("module_id", f"eval-{case['id']}")),
        seq=seq,
        title=str(case["title"]),
        url=str(case.get("url", "https://example.org/eval")),
        minutes=float(case.get("minutes", 25)),
        concepts=list(case.get("concepts", [])),
        prompt=str(case["prompt"]).strip(),
        rubric=rubric,
        grounded=True,
    )


def compute_metrics(records: list[dict[str, Any]]) -> dict[str, Any]:
    counts: Counter[str] = Counter()
    by_label: dict[str, dict[str, int]] = defaultdict(
        lambda: {"total": 0, "expected_pass": 0, "passed": 0, "rejected": 0, "correct": 0}
    )

    for rec in records:
        exp = bool(rec["expected_pass"])
        act = bool(rec["actual_pass"])
        label = str(rec["label"])

        if exp and act:
            counts["tp"] += 1
        elif exp and not act:
            counts["fn"] += 1
        elif not exp and act:
            counts["fp"] += 1
        else:
            counts["tn"] += 1

        bucket = by_label[label]
        bucket["total"] += 1
        if exp:
            bucket["expected_pass"] += 1
        if act:
            bucket["passed"] += 1
        else:
            bucket["rejected"] += 1
        if exp == act:
            bucket["correct"] += 1

    good_total = counts["tp"] + counts["fn"]
    bad_total = counts["tn"] + counts["fp"]
    good_passed_rate = (counts["tp"] / good_total) if good_total else 0.0
    bad_rejected_rate = (counts["tn"] / bad_total) if bad_total else 0.0

    label_rates: dict[str, dict[str, Any]] = {}
    for label in ALL_LABELS:
        if label not in by_label:
            continue
        b = by_label[label]
        total = b["total"]
        label_rates[label] = {
            **b,
            "good_passed_rate": (b["passed"] / total) if total else 0.0,
            "bad_rejected_rate": (b["rejected"] / total) if total else 0.0,
            "accuracy": (b["correct"] / total) if total else 0.0,
        }

    return {
        "total": len(records),
        "tp": counts["tp"],
        "fn": counts["fn"],
        "fp": counts["fp"],
        "tn": counts["tn"],
        "good_total": good_total,
        "bad_total": bad_total,
        "good_passed_rate": good_passed_rate,
        "bad_rejected_rate": bad_rejected_rate,
        "by_label": label_rates,
    }


def format_report(metrics: dict[str, Any], mismatches: list[dict[str, Any]]) -> str:
    lines = [
        "=== Grader Calibration Confusion Matrix ===",
        f"Total graded: {metrics['total']} (good={metrics['good_total']}, bad={metrics['bad_total']})",
        "",
        "                 | Pred PASS | Pred FAIL",
        "-----------------+-----------+----------",
        f"Expected PASS    | {metrics['tp']:9d} | {metrics['fn']:9d}",
        f"Expected FAIL    | {metrics['fp']:9d} | {metrics['tn']:9d}",
        "",
        f"Good answers passed  : {metrics['tp']}/{metrics['good_total']} ({metrics['good_passed_rate']:.1%}) [target >= {TARGET_RATE:.0%}]",
        f"Bad answers rejected : {metrics['tn']}/{metrics['bad_total']} ({metrics['bad_rejected_rate']:.1%}) [target >= {TARGET_RATE:.0%}]",
        "",
        "Per-label breakdown:",
        f"{'label':<18} {'total':>5} {'passed':>7} {'rejected':>9} {'good_pass%':>11} {'bad_reject%':>12}",
    ]
    for label, stats in metrics["by_label"].items():
        lines.append(
            f"{label:<18} {stats['total']:>5d} {stats['passed']:>7d} {stats['rejected']:>9d} "
            f"{stats['good_passed_rate']:>10.1%} {stats['bad_rejected_rate']:>11.1%}"
        )

    if mismatches:
        lines.append("")
        lines.append(f"Mismatches ({len(mismatches)}):")
        for m in mismatches:
            lines.append(
                f"  - {m['case_id']} [{m['label']}]: expected={m['expected_pass']} actual={m['actual_pass']} | {m['feedback']}"
            )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Sidequest v2 grader calibration eval.")
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES_PATH, help="Path to grader_cases.yaml")
    parser.add_argument("--case", type=str, default="", help="Run only a single case id")
    parser.add_argument("--limit", type=int, default=0, help="Limit number of cases")
    parser.add_argument("--json", action="store_true", help="Print JSON summary after report")
    args = parser.parse_args(argv)

    from sidequest.db import Store
    from sidequest.proof.grade import grade
    from sidequest.providers.registry import get_llm

    store = Store()
    llm = get_llm(store)

    cases = load_cases(args.cases)
    if args.case:
        cases = [c for c in cases if c["id"] == args.case]
    if args.limit > 0:
        cases = cases[: args.limit]
    if not cases:
        print("No grader cases matched.", file=sys.stderr)
        return 1

    records: list[dict[str, Any]] = []
    mismatches: list[dict[str, Any]] = []

    for idx, case in enumerate(cases):
        block = build_block(case, seq=idx)
        for ans in case["answers"]:
            label = str(ans["label"])
            expected_pass = bool(ans["expected_pass"])
            answer_text = str(ans["text"]).strip()
            attempt = grade(llm, block, answer_text)
            actual_pass = bool(attempt.passed)

            rec = {
                "case_id": block.id,
                "domain": case.get("domain", ""),
                "label": label,
                "expected_pass": expected_pass,
                "actual_pass": actual_pass,
                "model": attempt.model,
                "feedback": attempt.feedback,
            }
            records.append(rec)
            if actual_pass != expected_pass:
                mismatches.append(rec)

    metrics = compute_metrics(records)
    print(format_report(metrics, mismatches))
    if args.json:
        print(json.dumps({"metrics": metrics, "mismatches": mismatches}, indent=2))

    if metrics["good_passed_rate"] < TARGET_RATE or metrics["bad_rejected_rate"] < TARGET_RATE:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
