"""Benchmark local Ollama models on Sidequest's real stages against the cloud model's outputs.

    SIDEQUEST_HOME=<db dir> uv run python evals/bench_local.py qwen2.5:14b qwen3.5:latest gemma4:e4b qwen2.5:7b

Measures, per model:
  - extraction: schema-valid rate, Jaccard overlap of extracted skills vs the stored (cloud) extraction, latency
  - planner: share of the deterministic brief-rubric checks passed (sidequest.evals.planner.check_brief), latency
  - skill inference: schema-valid rate and number of claims per evidence batch, latency
The cloud outputs are a reference, not gold labels: high overlap means "behaves like the cloud model".
"""

from __future__ import annotations

import json
import sys
import time

from sidequest.agents import core, evidence, market
from sidequest.evals.extraction import normalise
from sidequest.evals.planner import check_brief
from sidequest.llm import LLM
from sidequest.pipeline import open_db
from sidequest.schemas import PostingSkills, SkillClaims, TaskBrief


def jaccard(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a | b else 1.0


def skills_of(d: dict) -> set:
    return {normalise(s) for s in d.get("must_have", []) + d.get("nice_to_have", [])}


def bench(model: str, db, settings, n_postings: int = 8, n_plans: int = 2) -> dict:
    llm = LLM("ollama", model, settings)
    out: dict = {"model": model}

    rows = db.all("SELECT id,title,company,text,skills FROM postings WHERE skills IS NOT NULL LIMIT ?", n_postings)
    ok, sims, secs = 0, [], []
    for r in rows:
        t = time.time()
        try:
            ps = llm.structured(market.SYSTEM, f"{r['title']} at {r['company']}\n\n{r['text'][:8000]}", PostingSkills)
            ok += 1
            sims.append(jaccard(skills_of(ps.model_dump()), skills_of(json.loads(r["skills"]))))
        except Exception:  # noqa: BLE001 - count failures
            pass
        secs.append(time.time() - t)
    out["extraction"] = {"n": len(rows), "valid": ok, "jaccard_vs_cloud": round(sum(sims) / max(len(sims), 1), 3),
                         "sec_per_posting": round(sum(secs) / max(len(secs), 1), 1)}

    goal = db.get_json("goal", {})
    gaps = db.all("SELECT * FROM gaps ORDER BY priority DESC")
    passed, total, ok, secs = 0, 0, 0, []
    for _ in range(n_plans):
        t = time.time()
        try:
            brief = llm.structured(core.PLANNER_SYSTEM, json.dumps(
                {"goal": goal, "top_gaps": gaps[:3], "skills": db.all("SELECT skill,level FROM skills")}, indent=1), TaskBrief)
            ok += 1
            task = {**brief.model_dump(), "done_checks": [c.model_dump() for c in brief.done_checks]}
            checks = check_brief(task, goal, gaps)
            passed += sum(1 for v in checks.values() if v)
            total += len(checks)
        except Exception:  # noqa: BLE001
            pass
        secs.append(time.time() - t)
    out["planner"] = {"runs": n_plans, "valid": ok, "rubric_pass": round(passed / max(total, 1), 3),
                      "sec_per_plan": round(sum(secs) / max(len(secs), 1), 1)}

    ev = db.all("SELECT summary FROM evidence LIMIT 6")
    t = time.time()
    try:
        claims = llm.structured(evidence.SYSTEM, "Evidence:\n\n" + "\n\n---\n\n".join(e["summary"] for e in ev),
                                SkillClaims).claims
        out["skills"] = {"valid": True, "claims": len(claims), "sec": round(time.time() - t, 1),
                         "with_proof": sum(1 for c in claims if len(c.evidence) > 20)}
    except Exception as e:  # noqa: BLE001
        out["skills"] = {"valid": False, "error": str(e)[:200], "sec": round(time.time() - t, 1)}
    return out


if __name__ == "__main__":
    db, settings = open_db()
    results = [bench(m, db, settings) for m in sys.argv[1:]]
    print(json.dumps(results, indent=1))
