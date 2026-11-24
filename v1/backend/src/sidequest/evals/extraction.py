"""Job-posting skill extraction eval: precision / recall / F1 against human gold labels.

Workflow: `export_for_labelling` writes a JSONL file with the model's extraction and `gold: null`.
A human fills in `gold` ({"must_have": [...], "nice_to_have": [...]}) and `score` compares.
No gold labels ship with the repo; with zero labelled rows the scorer says so instead of guessing.
"""

from __future__ import annotations

import json
import random
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from ..db import DB

DEFAULT_PATH = "evals/data/postings_to_label.jsonl"
TEXT_LIMIT = 4000
SYNONYMS = {
    "llms": "llm",
    "large language models": "llm",
    "python3": "python",
    "k8s": "kubernetes",
    "evals": "llm evals",
    "js": "javascript",
    "ts": "typescript",
}
_PUNCT = re.compile(r"[^\w\s+#]")  # keep + and # so C++ / C# survive
_SPACE = re.compile(r"\s+")


def normalise(skill: str) -> str:
    if not isinstance(skill, str):
        return ""
    s = _SPACE.sub(" ", _PUNCT.sub(" ", skill.lower())).strip()
    return SYNONYMS.get(s, s)


def _skill_set(items: list[str] | set[str] | tuple[str, ...] | None) -> set[str]:
    if not items:
        return set()
    return {n for n in (normalise(s) for s in items if isinstance(s, str)) if n}


def _parse_skills(raw: str | dict | None) -> dict:
    if isinstance(raw, dict):
        return raw
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}


def sample_postings(db: DB, n: int, seed: int = 0) -> list[dict]:
    """Round-robin across boards so one big board can't dominate the sample."""
    rows = db.all("SELECT id, board, company, title, text, skills FROM postings WHERE skills IS NOT NULL ORDER BY id")
    by_board: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        if _parse_skills(r.get("skills")):
            by_board[r["board"]].append(r)
    rng = random.Random(seed)
    queues = []
    for board in sorted(by_board):
        items = by_board[board][:]
        rng.shuffle(items)
        queues.append(items)
    picked: list[dict] = []
    while len(picked) < n and any(queues):
        for q in queues:
            if q and len(picked) < n:
                picked.append(q.pop())
    return picked


def export_for_labelling(db: DB, n: int = 30, path: str | Path = DEFAULT_PATH) -> dict:
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    rows = sample_postings(db, n)
    with out.open("w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps({
                "id": r["id"],
                "company": r["company"],
                "title": r["title"],
                "text": (r.get("text") or "")[:TEXT_LIMIT],
                "model": _parse_skills(r.get("skills")),
                "gold": None,
            }) + "\n")
    return {"exported": len(rows), "path": str(out)}


def _load_labelled(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    rows = []
    try:
        content = path.read_text(encoding="utf-8")
    except OSError:
        return []
    for line in content.splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict) and isinstance(row.get("gold"), dict):
            rows.append(row)
    return rows


def _prf(tp: int, fp: int, fn: int) -> dict:
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * p * r / (p + r) if p + r else 0.0
    return {"precision": round(p, 4), "recall": round(r, 4), "f1": round(f1, 4), "tp": tp, "fp": fp, "fn": fn}


def score(path: str | Path = DEFAULT_PATH, top: int = 10) -> dict:
    rows = _load_labelled(Path(path))
    if not rows:
        return {"labelled": 0}
    counts = {"must_have": [0, 0, 0], "all": [0, 0, 0]}
    false_pos: Counter = Counter()
    false_neg: Counter = Counter()
    for row in rows:
        model = _parse_skills(row.get("model"))
        gold = _parse_skills(row.get("gold"))
        pairs = {
            "must_have": (_skill_set(model.get("must_have")), _skill_set(gold.get("must_have"))),
            "all": (
                _skill_set((model.get("must_have") or []) + (model.get("nice_to_have") or [])),
                _skill_set((gold.get("must_have") or []) + (gold.get("nice_to_have") or [])),
            ),
        }
        for key, (pred, truth) in pairs.items():
            c = counts[key]
            c[0] += len(pred & truth)
            c[1] += len(pred - truth)
            c[2] += len(truth - pred)
        pred_all, truth_all = pairs["all"]
        false_pos.update(pred_all - truth_all)
        false_neg.update(truth_all - pred_all)
    return {
        "labelled": len(rows),
        "must_have": _prf(*counts["must_have"]),
        "all": _prf(*counts["all"]),
        "false_positives": false_pos.most_common(top),
        "false_negatives": false_neg.most_common(top),
    }
