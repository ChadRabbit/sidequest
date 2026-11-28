"""End-to-end onboarding + track + plan persona eval runner for Sidequest v2.

Runs each persona in personas.yaml inside an isolated temporary SIDEQUEST_HOME
and prints Architecture Section 9 metrics: credential recall, self-check share,
hours vs human hour band, redundant intro modules for synonym traps, and
Resource.live link liveness.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import yaml

from sidequest.models import Gap, Level, Module, Plan, Posting, Profile, Resource, Skill, SkillState

DEFAULT_PERSONAS_PATH = Path(__file__).resolve().parent / "personas.yaml"


def load_personas(path: Path = DEFAULT_PERSONAS_PATH) -> list[dict[str, Any]]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if isinstance(data, dict) and "personas" in data:
        return list(data["personas"])
    if isinstance(data, list):
        return list(data)
    raise ValueError(f"Unexpected YAML structure in {path}")


def build_profile(persona: dict[str, Any], today: date | None = None) -> Profile:
    ref_today = today or date.today()
    deadline_weeks = int(persona.get("deadline_weeks", 12))
    return Profile(
        background_text=str(persona["background"]).strip(),
        clean_text=str(persona["background"]).strip(),
        role=str(persona["role"]),
        seniority=persona.get("seniority", "mid"),
        region=str(persona.get("region", "")),
        hours_per_week=float(persona.get("hours_per_week", 8.0)),
        deadline=ref_today + timedelta(weeks=deadline_weeks),
    )


def build_postings(persona: dict[str, Any]) -> list[Posting]:
    pid = str(persona["id"])
    postings: list[Posting] = []
    for idx, raw in enumerate(persona["postings"], start=1):
        if isinstance(raw, str):
            postings.append(Posting(id=f"{pid}-post-{idx}", source="pasted", text=raw.strip()))
        else:
            postings.append(
                Posting(
                    id=f"{pid}-post-{idx}",
                    source="pasted",
                    title=str(raw.get("title", "")),
                    company=str(raw.get("company", "")),
                    text=str(raw["text"]).strip(),
                )
            )
    return postings


def extract_background_phrases(clean_text: str) -> list[str]:
    phrases: list[str] = []
    for line in clean_text.splitlines():
        cleaned = re.sub(r"^[\-\*\u2022\d.\)\s]+", "", line).strip()
        if cleaned:
            phrases.append(cleaned)
    return phrases


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def _matches_phrase(needle: str, haystack: str) -> bool:
    n = _norm(needle)
    h = _norm(haystack)
    if not n or not h:
        return False
    if n in h:
        return True
    n_tokens = {t for t in n.split() if len(t) > 2}
    h_tokens = {t for t in h.split() if len(t) > 2}
    if len(n_tokens) >= 2 and len(n_tokens & h_tokens) >= max(2, len(n_tokens) - 1):
        return True
    return False


def apply_canonicalisation(
    postings: list[Posting],
    canon_map: dict[str, Skill],
) -> list[Skill]:
    by_exact = dict(canon_map)
    by_lower = {k.lower(): v for k, v in canon_map.items()}
    by_alias: dict[str, Skill] = {}
    unique: dict[str, Skill] = {}

    for skill in canon_map.values():
        unique[skill.id] = skill
        by_alias[_norm(skill.name)] = skill
        by_alias[_norm(skill.id)] = skill
        for alias in skill.aliases:
            by_alias[_norm(alias)] = skill

    for posting in postings:
        for req in posting.requirements:
            matched = (
                by_exact.get(req.name)
                or by_lower.get(req.name.lower())
                or by_exact.get(req.skill_id)
                or by_alias.get(_norm(req.name))
                or by_alias.get(_norm(req.skill_id))
            )
            if matched is not None:
                req.skill_id = matched.id
                req.name = matched.name
    return list(unique.values())


def compute_persona_metrics(
    persona: dict[str, Any],
    postings: list[Posting],
    states: list[SkillState],
    gaps_list: list[Gap],
    resources: list[Resource],
    modules: list[Module],
    plan: Plan,
) -> dict[str, Any]:
    expected_creds: list[str] = list(persona.get("expected_credentials", []))
    all_req_text = [
        f"{r.skill_id} {r.name} {r.quote}"
        for p in postings
        for r in p.requirements
    ]
    all_gap_text = [f"{g.skill_id} {g.name}" for g in gaps_list]
    all_mod_text = [f"{m.title} {' '.join(m.skills)}" for m in modules]
    all_res_text = [f"{r.title} {' '.join(r.skills)}" for r in resources]
    credential_corpus = " | ".join(all_req_text + all_gap_text + all_mod_text + all_res_text)

    creds_found = [c for c in expected_creds if _matches_phrase(c, credential_corpus)]
    credential_recall = (len(creds_found) / len(expected_creds)) if expected_creds else None

    res_by_id = {r.id: r for r in resources}
    unreadable_modules = 0
    unreadable_urls: list[str] = []
    for mod in modules:
        res = res_by_id.get(mod.resource_id)
        if res is None or not res.readable:
            unreadable_modules += 1
            unreadable_urls.append(f"{mod.title} | {getattr(res, 'kind', 'NO RESOURCE')} {getattr(res, 'url', '')}")
    self_check_share = (unreadable_modules / len(modules)) if modules else 0.0

    must_gaps = [g for g in gaps_list if g.must]
    covered_skills = {sid for mod in modules for sid in mod.skills}
    must_covered = sum(1 for g in must_gaps if g.skill_id in covered_skills)
    must_coverage = (must_covered / len(must_gaps)) if must_gaps else 1.0

    must_hours = sum(m.hours for m in modules if m.must)
    if must_hours == 0 and plan.feasibility.needed_hours > 0:
        must_hours = plan.feasibility.needed_hours
    low, high = [float(x) for x in persona["hour_band"]]
    midpoint = (low + high) / 2.0
    in_band = low <= must_hours <= high
    within_2x = (0.5 * midpoint) <= must_hours <= (2.0 * midpoint)

    state_by_id = {s.skill_id: s for s in states}
    traps = list(persona.get("synonym_traps", []))
    redundant_traps: list[str] = []
    for trap in traps:
        bg_phrase = str(trap["background_phrase"])
        post_phrase = str(trap["posting_phrase"])
        trap_hit_new_module = False
        for mod in modules:
            mod_text = f"{mod.title} {' '.join(mod.skills)}"
            if _matches_phrase(post_phrase, mod_text) or _matches_phrase(bg_phrase, mod_text):
                # Redundant intro if every matched skill on the module was treated as Level.NEW
                if any(
                    (state_by_id.get(sid) is None or state_by_id[sid].level == Level.NEW)
                    for sid in mod.skills
                    if _matches_phrase(post_phrase, sid) or _matches_phrase(bg_phrase, sid)
                ):
                    trap_hit_new_module = True
                    break
        if not trap_hit_new_module:
            for g in gaps_list:
                if _matches_phrase(post_phrase, f"{g.name} {g.skill_id}") and g.current == Level.NEW:
                    if any(_matches_phrase(post_phrase, f"{m.title} {' '.join(m.skills)}") or g.skill_id in m.skills for m in modules):
                        trap_hit_new_module = True
                        break
        if trap_hit_new_module:
            redundant_traps.append(f"{bg_phrase} -> {post_phrase}")

    live_resources = sum(1 for r in resources if r.live)
    link_liveness = (live_resources / len(resources)) if resources else 0.0

    return {
        "id": persona["id"],
        "non_tech": bool(persona.get("non_tech", False)),
        "regulated": bool(persona.get("regulated", False)),
        "jurisdiction": persona.get("jurisdiction", ""),
        "fits": bool(plan.feasibility.fits),
        "must_coverage": must_coverage,
        "credential_recall": credential_recall,
        "expected_credentials": expected_creds,
        "creds_found": creds_found,
        "module_count": len(modules),
        "unreadable_modules": unreadable_modules,
        "unreadable_urls": unreadable_urls,
        "self_check_share": self_check_share,
        "must_hours": round(must_hours, 2),
        "hour_band": [low, high],
        "in_hour_band": in_band,
        "within_2x_band": within_2x,
        "synonym_trap_count": len(traps),
        "redundant_intro_traps": redundant_traps,
        "resource_count": len(resources),
        "live_resources": live_resources,
        "link_liveness": link_liveness,
    }


def summarize_all(results: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(results)
    reg_results = [r for r in results if r["expected_credentials"]]
    total_expected_creds = sum(len(r["expected_credentials"]) for r in reg_results)
    total_found_creds = sum(len(r["creds_found"]) for r in reg_results)
    overall_cred_recall = (total_found_creds / total_expected_creds) if total_expected_creds else 1.0

    non_tech_mods = sum(r["module_count"] for r in results if r["non_tech"])
    non_tech_unread = sum(r["unreadable_modules"] for r in results if r["non_tech"])
    non_tech_self_check = (non_tech_unread / non_tech_mods) if non_tech_mods else 0.0

    all_mods = sum(r["module_count"] for r in results)
    all_unread = sum(r["unreadable_modules"] for r in results)
    overall_self_check = (all_unread / all_mods) if all_mods else 0.0

    all_res = sum(r["resource_count"] for r in results)
    all_live = sum(r["live_resources"] for r in results)
    overall_liveness = (all_live / all_res) if all_res else 0.0

    total_traps = sum(r["synonym_trap_count"] for r in results)
    total_redundant = sum(len(r["redundant_intro_traps"]) for r in results)

    return {
        "personas": n,
        "feasible_count": sum(1 for r in results if r["fits"]),
        "avg_must_coverage": (sum(r["must_coverage"] for r in results) / n) if n else 0.0,
        "credential_recall": overall_cred_recall,
        "non_tech_self_check_share": non_tech_self_check,
        "overall_self_check_share": overall_self_check,
        "in_hour_band_count": sum(1 for r in results if r["in_hour_band"]),
        "within_2x_band_count": sum(1 for r in results if r["within_2x_band"]),
        "redundant_intro_trap_count": total_redundant,
        "total_synonym_traps": total_traps,
        "link_liveness": overall_liveness,
    }


def format_report(results: list[dict[str, Any]], summary: dict[str, Any]) -> str:
    lines = [
        "=== Persona Pipeline Eval Results ===",
        f"{'id':<28} {'fits':>4} {'must%':>6} {'cred%':>6} {'selfchk%':>8} {'hrs/band':>15} {'traps':>5} {'live%':>6}",
    ]
    for r in results:
        cred_s = f"{r['credential_recall']:.0%}" if r["credential_recall"] is not None else "n/a"
        band_s = f"{r['must_hours']:.0f} [{r['hour_band'][0]:.0f}-{r['hour_band'][1]:.0f}]"
        lines.append(
            f"{r['id']:<28} {str(r['fits']):>4} {r['must_coverage']:>5.0%} {cred_s:>6} "
            f"{r['self_check_share']:>7.0%} {band_s:>15} {len(r['redundant_intro_traps']):>5d} {r['link_liveness']:>5.0%}"
        )

    lines.extend([
        "",
        "=== Aggregate Section 9 Metrics ===",
        f"Personas run              : {summary['personas']}",
        f"Feasible plans            : {summary['feasible_count']}/{summary['personas']}",
        f"Avg must-have coverage    : {summary['avg_must_coverage']:.1%}",
        f"Credential recall         : {summary['credential_recall']:.1%} [target 100%]",
        f"Non-tech self-check share : {summary['non_tech_self_check_share']:.1%} [target <= 35%]",
        f"Overall self-check share  : {summary['overall_self_check_share']:.1%}",
        f"Hours in exact band       : {summary['in_hour_band_count']}/{summary['personas']}",
        f"Hours within 2x midpoint  : {summary['within_2x_band_count']}/{summary['personas']}",
        f"Redundant trap modules    : {summary['redundant_intro_trap_count']}/{summary['total_synonym_traps']} [target 0]",
        f"Resource.live liveness    : {summary['link_liveness']:.1%}",
    ])
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Sidequest v2 onboarding + plan persona evals.")
    parser.add_argument("--personas", type=Path, default=DEFAULT_PERSONAS_PATH, help="Path to personas.yaml")
    parser.add_argument("--id", type=str, default="", help="Run only a single persona id")
    parser.add_argument("--limit", type=int, default=0, help="Limit number of personas")
    parser.add_argument("--json", action="store_true", help="Print JSON summary after report")
    args = parser.parse_args(argv)

    from sidequest.db import Store
    from sidequest.planner.plan import build_plan
    from sidequest.profile.resume import strip_contacts
    from sidequest.profile.skills import claimed_skills
    from sidequest.providers.registry import get_llm
    from sidequest.targets.canon import canonicalise
    from sidequest.targets.gaps import gaps
    from sidequest.targets.requirements import extract
    from sidequest.tracks.discover import candidates
    from sidequest.tracks.outline import outline

    live_store = Store()
    provider_cfg = live_store.kv_get("provider")
    if not provider_cfg:
        print("No provider configured in SIDEQUEST_HOME Store. Run provider setup first.", file=sys.stderr)
        return 1

    personas = load_personas(args.personas)
    if args.id:
        personas = [p for p in personas if p["id"] == args.id]
    if args.limit > 0:
        personas = personas[: args.limit]
    if not personas:
        print("No personas matched.", file=sys.stderr)
        return 1

    today = date.today()
    prev_home = os.environ.get("SIDEQUEST_HOME")
    results: list[dict[str, Any]] = []

    for persona in personas:
        with tempfile.TemporaryDirectory(prefix=f"sq-eval-{persona['id']}-") as tmp_dir:
            os.environ["SIDEQUEST_HOME"] = tmp_dir
            try:
                tmp_store = Store()
                tmp_store.kv_set("provider", provider_cfg)
                llm = get_llm(tmp_store)

                profile = build_profile(persona, today=today)
                profile.clean_text = strip_contacts(profile.background_text)
                postings = build_postings(persona)

                for posting in postings:
                    posting.requirements = extract(llm, posting)

                req_names = list(dict.fromkeys(r.name for p in postings for r in p.requirements))
                bg_names = extract_background_phrases(profile.clean_text)
                canon_map = canonicalise(llm, req_names, bg_names)
                unique_skills = apply_canonicalisation(postings, canon_map)

                states = claimed_skills(llm, profile, unique_skills)
                gap_list = gaps(postings, states)

                seen_res: dict[str, Resource] = {}
                for gap in gap_list:
                    for res in candidates(llm, gap, profile):
                        key = res.id or res.url
                        if key and key not in seen_res:
                            seen_res[key] = res
                discovered = list(seen_res.values())

                extra: list[Resource] = []  # guided and rescued resources the app would also store
                modules = outline(llm, gap_list, discovered, profile, out_resources=extra)
                discovered = discovered + extra
                plan = build_plan(modules, profile, today, None, "eval")

                metrics = compute_persona_metrics(
                    persona, postings, states, gap_list, discovered, modules, plan
                )
                results.append(metrics)
                print(
                    f"[{persona['id']}] modules={metrics['module_count']} "
                    f"hours={metrics['must_hours']} live={metrics['live_resources']}/{metrics['resource_count']}",
                    file=sys.stderr,
                )
            finally:
                if prev_home is None:
                    os.environ.pop("SIDEQUEST_HOME", None)
                else:
                    os.environ["SIDEQUEST_HOME"] = prev_home

    summary = summarize_all(results)
    print(format_report(results, summary))
    if args.json:
        print(json.dumps({"summary": summary, "results": results}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
