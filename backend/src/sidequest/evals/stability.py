"""Skill-inference stability: ask the evidence agent the same question twice and compare answers.

Costs real LLM calls, so it is opt-in. Never writes to the skills table: it calls llm.structured
directly with the evidence agent's SYSTEM prompt and SkillClaims schema.
"""

from __future__ import annotations

from itertools import combinations
from typing import Any

from ..agents import evidence
from ..config import Settings
from ..db import DB
from ..llm import for_agent
from ..schemas import SkillClaims


def jaccard(a: set, b: set) -> float:
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _claims(llm: Any, chunk: str) -> tuple[set[tuple[str, str]], set[str]]:
    out = llm.structured(evidence.SYSTEM, f"Evidence:\n\n{chunk}", SkillClaims, effort="medium")
    claims = getattr(out, "claims", []) or []
    pairs = {(c.skill.strip().lower(), c.level.strip().lower()) for c in claims if c.level != "none" and c.skill}
    return pairs, {s for s, _ in pairs}


def _mean(xs: list[float]) -> float:
    return round(sum(xs) / len(xs), 4) if xs else 1.0


def run(db: DB, settings: Settings | None = None, n_items: int = 8, repeats: int = 2, llm: Any = None) -> dict:
    rows = db.all("SELECT ref, summary FROM evidence ORDER BY collected_at DESC, id DESC LIMIT ?", n_items)
    if not rows:
        return {"items": 0}
    if llm is None:
        if settings is None:
            raise ValueError("stability.run needs settings or an llm")
        llm = for_agent(settings, "evidence")
    chunk = "\n\n---\n\n".join(r.get("summary") or "" for r in rows)
    num_runs = max(2, repeats)
    runs = [_claims(llm, chunk) for _ in range(num_runs)]
    level_scores = [jaccard(a[0], b[0]) for a, b in combinations(runs, 2)]
    name_scores = [jaccard(a[1], b[1]) for a, b in combinations(runs, 2)]

    all_names = [r[1] for r in runs]
    union_names = set.union(*all_names) if all_names else set()
    inter_names = set.intersection(*all_names) if all_names else set()

    return {
        "items": len(rows),
        "repeats": len(runs),
        "jaccard_skill_level": _mean(level_scores),
        "jaccard_skill_names": _mean(name_scores),
        "claims_per_run": [len(r[0]) for r in runs],
        "unstable_skills": sorted(union_names - inter_names),
    }
