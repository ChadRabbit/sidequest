"""Preparation strategy engine: catalog, optimiser, plan versions, readiness and weekly review.

Design: docs/PREP_ENGINE.md sections 2, 3 and 5. Rule: code decides, the LLM explains.
The optimiser is a pure, deterministic function; the LLM only writes the plan's rationale.
Section 4 (quizzes, review cards) lives in another module; it writes to `prep_progress`
through `log_progress()`.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field

from ..config import Settings
from ..db import DB, now
from ..llm import LLM, for_agent
from .core import url_is_live

SCHEMA = """
CREATE TABLE IF NOT EXISTS prep_resources (
  id INTEGER PRIMARY KEY,
  key TEXT NOT NULL UNIQUE,
  kind TEXT NOT NULL,
  title TEXT NOT NULL,
  provider TEXT NOT NULL DEFAULT '',
  url TEXT NOT NULL DEFAULT '',
  verified INTEGER NOT NULL DEFAULT 0,
  skills TEXT NOT NULL DEFAULT '{}',
  level TEXT NOT NULL DEFAULT 'intro',
  hours REAL NOT NULL DEFAULT 1,
  cost REAL NOT NULL DEFAULT 0,
  currency TEXT NOT NULL DEFAULT 'USD',
  format TEXT NOT NULL DEFAULT 'reading',
  prereqs TEXT NOT NULL DEFAULT '[]',
  aliases TEXT NOT NULL DEFAULT '[]',
  domains TEXT NOT NULL DEFAULT '{}',
  source TEXT NOT NULL DEFAULT 'seed',
  positive INTEGER NOT NULL DEFAULT 0,
  negative INTEGER NOT NULL DEFAULT 0,
  mentions INTEGER NOT NULL DEFAULT 0,
  last_checked TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS prep_plan (
  id INTEGER PRIMARY KEY,
  version INTEGER NOT NULL UNIQUE,
  created_at TEXT NOT NULL,
  reason TEXT NOT NULL DEFAULT '',
  hours_budget REAL NOT NULL DEFAULT 0,
  milestones TEXT NOT NULL DEFAULT '[]',
  weekly TEXT NOT NULL DEFAULT '[]',
  plan TEXT NOT NULL DEFAULT '{}',
  rationale_md TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS prep_progress (
  id INTEGER PRIMARY KEY,
  resource_id INTEGER NOT NULL,
  kind TEXT NOT NULL,
  hours REAL,
  score REAL,
  note TEXT NOT NULL DEFAULT '',
  at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_prep_progress_at ON prep_progress(at);
CREATE INDEX IF NOT EXISTS idx_prep_progress_resource ON prep_progress(resource_id);
"""

ResourceKind = Literal[
    "course", "certification", "exam", "book", "docs", "video", "practice", "project", "mock_interview"
]
RESOURCE_KINDS: tuple[str, ...] = ResourceKind.__args__  # type: ignore[attr-defined]
PROGRESS_KINDS = ("started", "hours", "quiz", "finished", "certificate", "dropped")
DONE_KINDS = ("finished", "certificate")
LEVEL_SCORE = {"none": 0, "exposure": 1, "working": 2, "strong": 3}
CERT_KINDS = ("certification", "exam")
# Kinds whose completion the Verifier can check directly; everything else ends with a quiz.
CHECKABLE = {
    "project": "project",
    "practice": "project",
    "certification": "certificate",
    "exam": "certificate",
    "mock_interview": "mock_interview",
}
# Fixed conversion for the money budget (goal.budget_inr). Approximate, list prices only.
FX_TO_INR = {"INR": 1.0, "USD": 85.0, "EUR": 92.0, "GBP": 107.0}

DEFAULT_WEEKS = 12
DEFAULT_HOURS_PER_WEEK = 8.0
SLACK = 0.8
TOP_STRONG = 3
MILESTONE_MIN_WEEKS = 2.0
MILESTONE_MAX_WEEKS = 4.0
VELOCITY_THRESHOLD = 0.7
VELOCITY_FLOOR = 0.25
QUIZ_PASS = 0.7
PLAN_MAX_AGE_DAYS = 7
LINK_MAX_AGE_DAYS = 7
EPS = 1e-9

SEED_PATH = Path(__file__).resolve().parent.parent / "data" / "catalog_seed.yaml"


def ensure_schema(db: DB) -> None:
    with db.conn() as c:
        c.executescript(SCHEMA)


# ----------------------------------------------------------------------------- helpers


def _norm(s: Any) -> str:
    return " ".join(str(s or "").lower().split())


def _loads(value: Any, default: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return default
    return value if value is not None else default


def _parse_dt(iso: str) -> datetime:
    dt = datetime.fromisoformat(iso)
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _age_days(iso: str) -> float:
    return (datetime.now(UTC) - _parse_dt(iso)).total_seconds() / 86400


def _resource(row: dict) -> dict:
    r = dict(row)
    r["skills"] = _loads(r.get("skills"), {}) or {}
    r["prereqs"] = [int(p) for p in _loads(r.get("prereqs"), []) or []]
    r["aliases"] = _loads(r.get("aliases"), []) or []
    r["domains"] = _loads(r.get("domains"), {}) or {}
    return r


def _hours(r: dict) -> float:
    return max(0.5, float(r.get("hours") or 1))


def _cost_inr(r: dict) -> float:
    rate = FX_TO_INR.get(str(r.get("currency") or "INR").upper(), 1.0)
    return round(float(r.get("cost") or 0) * rate, 2)


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", _norm(s)).strip("-")[:60] or "item"


# ----------------------------------------------------------------------------- catalog


class SeedResource(BaseModel):
    key: str = Field(min_length=1)
    title: str = Field(min_length=1)
    provider: str = ""
    url: str = ""
    kind: ResourceKind
    skills: dict[str, float] = Field(default_factory=dict)
    level: Literal["intro", "intermediate", "advanced"] = "intro"
    hours: float = Field(gt=0)
    cost: float = Field(default=0, ge=0)
    currency: str = "USD"
    format: str = "reading"
    prereqs: list[str] = Field(default_factory=list)
    aliases: list[str] = Field(default_factory=list)
    domains: dict[str, float] = Field(default_factory=dict)


def read_seed(path: Path = SEED_PATH) -> list[SeedResource]:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or []
    return [SeedResource.model_validate(item) for item in data]


def _upsert_resource(db: DB, rec: dict, verified: int, source: str) -> int:
    ts = now()
    db.run(
        "INSERT INTO prep_resources(key,kind,title,provider,url,verified,skills,level,hours,cost,currency,format,"
        "aliases,domains,source,last_checked,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(key) DO UPDATE SET kind=excluded.kind, title=excluded.title, provider=excluded.provider, "
        "url=excluded.url, verified=excluded.verified, skills=excluded.skills, level=excluded.level, "
        "hours=excluded.hours, cost=excluded.cost, currency=excluded.currency, format=excluded.format, "
        "aliases=excluded.aliases, domains=excluded.domains, last_checked=excluded.last_checked, "
        "updated_at=excluded.updated_at",
        rec["key"], rec["kind"], rec["title"], rec.get("provider", ""), rec.get("url", ""), verified,
        json.dumps(rec.get("skills") or {}), rec.get("level", "intro"), float(rec.get("hours") or 1),
        float(rec.get("cost") or 0), rec.get("currency", "USD"), rec.get("format", "reading"),
        json.dumps(rec.get("aliases") or []), json.dumps(rec.get("domains") or {}), source, ts, ts, ts,
    )
    row = db.one("SELECT id FROM prep_resources WHERE key=?", rec["key"])
    return int(row["id"]) if row else 0


def _check(url: str) -> int:
    if not url:
        return 0
    ok, _ = url_is_live(url)
    return int(ok)


def load_seed(db: DB, path: Path = SEED_PATH) -> dict:
    """Insert/update the hand-checked seed catalog; verify each URL; resolve prerequisite keys to ids."""
    ensure_schema(db)
    items = read_seed(path)
    ids: dict[str, int] = {}
    verified = 0
    for item in items:
        ok = _check(item.url)
        verified += ok
        ids[item.key] = _upsert_resource(db, item.model_dump(), ok, "seed")
    for item in items:
        prereq_ids = [ids[k] for k in item.prereqs if k in ids]
        db.run("UPDATE prep_resources SET prereqs=? WHERE id=?", json.dumps(prereq_ids), ids[item.key])
    return {"loaded": len(items), "verified": verified}


def recheck_links(db: DB, max_age_days: int = LINK_MAX_AGE_DAYS) -> int:
    """Re-check URLs not checked for `max_age_days`. Returns the number re-checked."""
    cutoff = (datetime.now(UTC) - timedelta(days=max_age_days)).isoformat(timespec="seconds")
    rows = db.all(
        "SELECT id, url FROM prep_resources WHERE url != '' AND (last_checked IS NULL OR last_checked < ?)", cutoff
    )
    for r in rows:
        db.run("UPDATE prep_resources SET verified=?, last_checked=? WHERE id=?", _check(r["url"]), now(), r["id"])
    return len(rows)


def list_resources(db: DB, skill: str | None = None) -> list[dict]:
    ensure_schema(db)
    rows = [_resource(r) for r in db.all("SELECT * FROM prep_resources ORDER BY verified DESC, title")]
    if skill:
        want = _norm(skill)
        rows = [r for r in rows if want in {_norm(k) for k in r["skills"]}]
    return rows


def _table_exists(db: DB, name: str) -> bool:
    return db.one("SELECT name FROM sqlite_master WHERE type='table' AND name=?", name) is not None


def _match_resource(subject: str, resources: list[dict]) -> int | None:
    for r in resources:
        names = [_norm(r["title"])] + [_norm(a) for a in r["aliases"]]
        if subject in names:
            return int(r["id"])
    for r in resources:
        title = _norm(r["title"])
        aliases = [_norm(a) for a in r["aliases"]]
        if len(subject) >= 6 and subject in title:
            return int(r["id"])
        if any(len(a) >= 3 and re.search(rf"\b{re.escape(a)}\b", subject) for a in aliases):
            return int(r["id"])
    return None


def import_community(db: DB) -> int:
    """Turn course/certification mentions in `community_facts` into quality signals or candidate resources.

    Only short subject names and counts cross over (never free text). A candidate's URL comes from the
    facts only, and is kept only if it checks live. Returns the number of resources touched.
    """
    ensure_schema(db)
    if not _table_exists(db, "community_facts"):
        return 0
    facts = db.all(
        "SELECT kind, subject, sentiment, url FROM community_facts WHERE kind IN ('course','certification')"
    )
    groups: dict[str, dict] = {}
    for f in facts:
        subject = _norm(f["subject"])[:80]
        if len(subject) < 3:
            continue
        g = groups.setdefault(
            subject,
            {"kind": f["kind"], "title": " ".join(str(f["subject"]).split())[:80], "pos": 0, "neg": 0, "n": 0,
             "urls": []},
        )
        g["n"] += 1
        sentiment = _norm(f["sentiment"])
        g["pos"] += sentiment == "positive"
        g["neg"] += sentiment == "negative"
        url = str(f["url"] or "").strip()
        if url.startswith(("http://", "https://")) and url not in g["urls"]:
            g["urls"].append(url)

    resources = list_resources(db)
    gap_skills = [r["skill"] for r in db.all("SELECT skill FROM gaps")]
    catalog_skills = {k for r in resources for k in r["skills"]}
    signals: dict[int, list[int]] = {}
    for subject, g in sorted(groups.items()):
        rid = _match_resource(subject, resources)
        if rid is None:
            rid = _add_candidate(db, subject, g, sorted(set(gap_skills) | catalog_skills))
        acc = signals.setdefault(rid, [0, 0, 0])
        acc[0] += g["pos"]
        acc[1] += g["neg"]
        acc[2] += g["n"]
    for rid, (pos, neg, n) in signals.items():
        db.run("UPDATE prep_resources SET positive=?, negative=?, mentions=?, updated_at=? WHERE id=?",
               pos, neg, n, now(), rid)
    return len(signals)


def _add_candidate(db: DB, subject: str, g: dict, skill_names: Iterable[str]) -> int:
    url, ok = "", 0
    for candidate in g["urls"][:2]:
        if _check(candidate):
            url, ok = candidate, 1
            break
    skills = {s: 0.5 for s in skill_names if len(_norm(s)) >= 3 and re.search(rf"\b{re.escape(_norm(s))}\b", subject)}
    is_cert = g["kind"] == "certification"
    rec = {
        "key": f"community:{_slug(subject)}",
        "kind": g["kind"],
        "title": g["title"],
        "provider": "community mention",
        "url": url,
        "skills": skills,
        "hours": 40.0 if is_cert else 10.0,
        "aliases": [g["title"]] if is_cert else [],
    }
    return _upsert_resource(db, rec, ok, "community")


def cert_demand(db: DB) -> dict[str, float]:
    """Share of parsed postings naming each certification (lowercased name -> 0..1)."""
    rows = db.all("SELECT skills FROM postings WHERE skills IS NOT NULL")
    counts: dict[str, int] = {}
    n = 0
    for r in rows:
        data = _loads(r["skills"], None)
        if not isinstance(data, dict):
            continue
        n += 1
        for c in {_norm(c) for c in data.get("certifications") or [] if _norm(c)}:
            counts[c] = counts.get(c, 0) + 1
    return {c: round(k / n, 4) for c, k in counts.items()} if n else {}


# ----------------------------------------------------------------------------- optimiser (pure)


def weeks_to_deadline(goal: dict, today: date) -> int | None:
    """Whole weeks until goal.deadline, at least 1; None when there is no usable deadline."""
    raw = goal.get("deadline")
    if not raw:
        return None
    deadline = parse_deadline(str(raw))
    if deadline is None:
        return None
    return max(1, math.ceil((deadline - today).days / 7))


_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}


def parse_deadline(raw: str) -> date | None:
    """'2027-06-15', '2027-06' (end of month), 'June 2027' / 'jun 2027' (end of month)."""
    import calendar
    import re

    raw = raw.strip()
    try:
        return date.fromisoformat(raw[:10])
    except ValueError:
        pass
    m = re.fullmatch(r"(\d{4})-(\d{1,2})", raw)
    if m:
        y, mo = int(m.group(1)), int(m.group(2))
    else:
        m = re.search(r"([A-Za-z]{3})[a-z]*\.?\s+(\d{4})", raw)
        if not m or m.group(1).lower() not in _MONTHS:
            return None
        y, mo = int(m.group(2)), _MONTHS[m.group(1).lower()]
    if not 1 <= mo <= 12:
        return None
    return date(y, mo, calendar.monthrange(y, mo)[1])


def skill_needs(gaps: list[dict], skills: list[dict]) -> dict[str, dict]:
    """Coverage need per gap skill = priority x (target level - current level). Keyed by normalised name."""
    levels = {_norm(s["skill"]): LEVEL_SCORE.get(_norm(s.get("level")), 0) for s in skills}

    def prio(g: dict) -> float:
        p = g.get("priority")
        return float(p if p is not None else g.get("demand") or 0)

    ranked = sorted(gaps, key=lambda g: (-prio(g), _norm(g["skill"])))
    top = {_norm(g["skill"]) for g in ranked[:TOP_STRONG]}
    needs: dict[str, dict] = {}
    for g in ranked:
        key = _norm(g["skill"])
        current = levels.get(key, LEVEL_SCORE.get(_norm(g.get("have")), 0))
        target = LEVEL_SCORE["strong"] if key in top else LEVEL_SCORE["working"]
        need = prio(g) * max(0, target - current)
        if need > 0 and key not in needs:
            needs[key] = {"skill": g["skill"], "need": round(need, 4), "target": target, "current": current}
    return needs


def quality(r: dict) -> float:
    q = 1 + 0.15 * (int(r.get("positive") or 0) - int(r.get("negative") or 0))
    return min(1.5, max(0.5, q))


def cert_share(r: dict, demand: dict[str, float]) -> float:
    """Fraction of postings naming this certification. 0 for non-certs or when no posting names it."""
    if r.get("kind") not in CERT_KINDS or not demand:
        return 0.0
    names = {_norm(r.get("title"))} | {_norm(a) for a in r.get("aliases") or []}
    names.discard("")
    best = 0.0
    for cert, share in demand.items():
        if any(cert == n or (len(n) >= 3 and n in cert) or (len(cert) >= 4 and cert in n) for n in names):
            best = max(best, float(share))
    return best


def _value(r: dict, needs: dict[str, dict], remaining: dict[str, float], demand: dict[str, float]) -> tuple[float, float]:
    """(value per hour, cert bonus per hour) against the still-uncovered need."""
    base = sum(
        needs[k]["need"] * remaining[k] * float(w)
        for s, w in (r.get("skills") or {}).items()
        if (k := _norm(s)) in needs
    )
    base *= quality(r)
    bonus = base * cert_share(r, demand)
    hours = _hours(r)
    return (base + bonus) / hours, bonus / hours


def _break_cycles(graph: dict[int, list[int]]) -> tuple[dict[int, list[int]], list[tuple[int, int]]]:
    """Drop back edges found by a deterministic DFS so the prerequisite graph is acyclic."""
    clean: dict[int, list[int]] = {n: [] for n in graph}
    state: dict[int, int] = {}
    dropped: list[tuple[int, int]] = []

    def visit(n: int) -> None:
        state[n] = 1
        for m in sorted(set(graph[n])):
            if state.get(m) == 1:
                dropped.append((n, m))
                continue
            clean[n].append(m)
            if m not in state:
                visit(m)
        state[n] = 2

    for n in sorted(graph):
        if n not in state:
            visit(n)
    return clean, dropped


def _prereq_chain(rid: int, graph: dict[int, list[int]], satisfied: set[int]) -> list[int]:
    """Unmet prerequisites of rid in topological (post-)order, excluding rid itself."""
    out: list[int] = []
    seen: set[int] = set()

    def visit(n: int) -> None:
        for m in graph.get(n, []):
            if m in satisfied or m in seen:
                continue
            seen.add(m)
            visit(m)
            out.append(m)

    visit(rid)
    return out


def _pick(r: dict, value: float, bonus: float, required_by: int | None) -> dict:
    return {
        "resource_id": int(r["id"]),
        "title": r["title"],
        "kind": r["kind"],
        "url": r.get("url") or "",
        "verified": int(r.get("verified") or 0),
        "hours": _hours(r),
        "cost_inr": _cost_inr(r),
        "skills": dict(r.get("skills") or {}),
        "value": round(value, 4),
        "cert_bonus": round(bonus, 4),
        "required_by": required_by,
    }


def _milestones(picks: list[dict], hpw: float, capstones: list[dict]) -> list[dict]:
    groups: list[list[dict]] = []
    cur: list[dict] = []
    cur_h = 0.0
    for p in picks:
        cur.append(p)
        cur_h += p["hours"]
        weeks = cur_h / hpw
        if weeks >= MILESTONE_MAX_WEEKS or (weeks >= MILESTONE_MIN_WEEKS and p["kind"] in CHECKABLE):
            groups.append(cur)
            cur, cur_h = [], 0.0
    if cur:
        if groups and cur_h / hpw < MILESTONE_MIN_WEEKS:
            groups[-1].extend(cur)
        else:
            groups.append(cur)

    out: list[dict] = []
    elapsed = 0.0
    for i, g in enumerate(groups):
        hours = sum(p["hours"] for p in g)
        start = elapsed
        elapsed += hours / hpw
        weights: dict[str, float] = {}
        for p in g:
            for s, w in p["skills"].items():
                weights[s] = weights.get(s, 0.0) + float(w)
        top = [s for s, _ in sorted(weights.items(), key=lambda kv: (-kv[1], kv[0]))[:2]]
        last = g[-1]
        if last["kind"] in CHECKABLE:
            check = {"kind": CHECKABLE[last["kind"]], "resource_id": last["resource_id"],
                     "target": f"Complete and prove: {last['title']}"}
        else:
            check = {"kind": "quiz", "resource_id": last["resource_id"],
                     "target": f"Pass the quiz on {last['title']} (>= {int(QUIZ_PASS * 100)}%)"}
        cap = capstones[i] if i < len(capstones) else None
        out.append({
            "index": i + 1,
            "title": f"Milestone {i + 1}: " + (", ".join(top) if top else "foundations"),
            "start_week": math.floor(start) + 1,
            "end_week": max(math.floor(start) + 1, math.ceil(elapsed - EPS)),
            "hours": round(hours, 2),
            "items": [p["resource_id"] for p in g],
            "check": check,
            "capstone": {"task_id": cap.get("id"), "title": cap.get("title"), "check": "task_verified"} if cap else None,
        })
    return out


def _weekly(picks: list[dict], hpw: float, today: date) -> list[dict]:
    weeks: list[dict] = []
    cur: dict = {"week": 1, "items": [], "hours": 0.0}
    for p in picks:
        left = p["hours"]
        while left > EPS:
            room = hpw - cur["hours"]
            if room <= EPS:
                weeks.append(cur)
                cur = {"week": cur["week"] + 1, "items": [], "hours": 0.0}
                continue
            take = min(room, left)
            cur["items"].append({"resource_id": p["resource_id"], "title": p["title"], "kind": p["kind"],
                                 "url": p["url"], "hours": round(take, 2)})
            cur["hours"] += take
            left -= take
    if cur["items"]:
        weeks.append(cur)
    for w in weeks:
        w["hours"] = round(w["hours"], 2)
        w["start"] = (today + timedelta(weeks=w["week"] - 1)).isoformat()
    return weeks


def _coverage(picks: list[dict], needs: dict[str, dict]) -> float:
    total = sum(n["need"] for n in needs.values())
    if total <= 0:
        return 0.0
    got: dict[str, float] = {}
    for p in picks:
        for s, w in p["skills"].items():
            got[_norm(s)] = got.get(_norm(s), 0.0) + float(w)
    covered = sum(n["need"] * min(1.0, got.get(k, 0.0)) for k, n in needs.items())
    return round(covered / total, 4)


def optimise(
    db: DB | None,
    goal: dict,
    gaps: list[dict],
    skills: list[dict],
    resources: list[dict],
    cert_demand: dict[str, float],
    *,
    today: date | None = None,
    capstones: list[dict] | None = None,
) -> dict:
    """Choose and order resources for the goal. Pure and deterministic: no LLM, no I/O.

    `db` is accepted for interface compatibility and is not used. Resources are dicts with
    id, title, kind, hours, cost, currency, skills {name: weight}, prereqs [ids], positive,
    negative, aliases and an optional `done` flag (already finished: satisfies prerequisites).
    """
    del db
    today = today or date.today()
    notes: list[str] = []
    hpw = float(goal.get("hours_per_week") or 0) or DEFAULT_HOURS_PER_WEEK
    weeks = weeks_to_deadline(goal, today)
    if weeks is None:
        weeks = DEFAULT_WEEKS
        notes.append(f"No deadline set: assumed {DEFAULT_WEEKS} weeks.")
    hours_budget = round(hpw * weeks * SLACK, 2)
    raw_budget = goal.get("budget_inr")
    money_budget = float(raw_budget) if raw_budget not in (None, "") else None

    needs = skill_needs(gaps, skills)
    by_id = {int(r["id"]): r for r in resources}
    done = {rid for rid, r in by_id.items() if r.get("done")}
    if not by_id:
        notes.append("Catalog is empty: nothing to plan yet.")
    if not needs:
        notes.append("No skill gaps with remaining need: nothing to prioritise.")

    raw_graph: dict[int, list[int]] = {}
    for rid, r in sorted(by_id.items()):
        known = [int(p) for p in r.get("prereqs") or [] if int(p) in by_id and int(p) != rid]
        if len(known) < len(r.get("prereqs") or []):
            notes.append(f"Ignored unknown or self prerequisites of '{r['title']}'.")
        raw_graph[rid] = known
    graph, dropped = _break_cycles(raw_graph)
    for a, b in dropped:
        notes.append(f"Prerequisite cycle: dropped the edge '{by_id[a]['title']}' requires '{by_id[b]['title']}'.")

    remaining = {k: 1.0 for k in needs}
    picks: list[dict] = []
    picked: set[int] = set()
    rejected: dict[int, str] = {}
    hours_used = cost_used = 0.0
    while True:
        scored = []
        for rid, r in by_id.items():
            if rid in picked or rid in done or rid in rejected:
                continue
            v, _ = _value(r, needs, remaining, cert_demand)
            if v > EPS:
                scored.append((-round(v, 9), rid))
        scored.sort()
        chosen = False
        for _, rid in scored:
            group = _prereq_chain(rid, graph, picked | done) + [rid]
            h = sum(_hours(by_id[x]) for x in group)
            c = sum(_cost_inr(by_id[x]) for x in group)
            if hours_used + h > hours_budget + EPS:
                rejected[rid] = "over the hours budget"
                continue
            if money_budget is not None and cost_used + c > money_budget + EPS:
                rejected[rid] = "over the money budget"
                continue
            for x in group:
                xv, xb = _value(by_id[x], needs, remaining, cert_demand)
                picks.append(_pick(by_id[x], xv, xb, None if x == rid else rid))
                picked.add(x)
                for s, w in (by_id[x].get("skills") or {}).items():
                    if (k := _norm(s)) in remaining:
                        remaining[k] = max(0.0, remaining[k] - float(w))
            hours_used += h
            cost_used += c
            chosen = True
            break
        if not chosen:
            break

    return {
        "start_date": today.isoformat(),
        "weeks_to_deadline": weeks,
        "hours_per_week": hpw,
        "hours_budget": hours_budget,
        "money_budget_inr": money_budget,
        "hours_planned": round(hours_used, 2),
        "cost_planned_inr": round(cost_used, 2),
        "needs": {n["skill"]: n["need"] for n in needs.values()},
        "coverage": _coverage(picks, needs),
        "picks": picks,
        "order": [p["resource_id"] for p in picks],
        "milestones": _milestones(picks, hpw, capstones or []),
        "weekly": _weekly(picks, hpw, today),
        "skipped": [{"resource_id": rid, "title": by_id[rid]["title"], "reason": why}
                    for rid, why in sorted(rejected.items())],
        "notes": notes,
    }


# ----------------------------------------------------------------------------- plans


class Rationale(BaseModel):
    rationale_md: str = Field(description="120-250 words of markdown explaining the plan, using only the data given")


RATIONALE_SYSTEM = (
    "You explain a study plan that an optimiser has already chosen for a software engineer pivoting to a "
    "Forward Deployed / AI engineer role. Write rationale_md (120-250 words, markdown): why the first milestone "
    "comes first, which gaps the plan closes, what was left out and why (hours or money budget, prerequisites), "
    "and how certifications relate to market demand: cert_share is the fraction of job postings naming that "
    "certification; if it is 0, say the market does not ask for it. Use only the data given. Do not add "
    "resources, links, numbers or claims that are not in the data. If something is missing, say so briefly."
)


def latest_plan(db: DB) -> dict | None:
    ensure_schema(db)
    row = db.one("SELECT * FROM prep_plan ORDER BY version DESC LIMIT 1")
    if not row:
        return None
    plan = _loads(row["plan"], {}) or {}
    plan.update({k: row[k] for k in ("id", "version", "created_at", "reason", "rationale_md")})
    return plan


def plan_history(db: DB) -> list[dict]:
    ensure_schema(db)
    return db.all("SELECT id, version, created_at, reason, hours_budget FROM prep_plan ORDER BY version DESC")


def _gather(db: DB) -> dict:
    ensure_schema(db)
    done = {r["resource_id"] for r in db.all(
        "SELECT DISTINCT resource_id FROM prep_progress WHERE kind IN ('finished','certificate')")}
    rows = db.all("SELECT * FROM prep_resources WHERE verified=1 OR source='seed' ORDER BY id")
    resources = [{**_resource(r), "done": r["id"] in done} for r in rows]
    task = db.active_task()
    return {
        "goal": db.get_json("goal", {}) or {},
        "gaps": db.all("SELECT skill, demand, have, priority FROM gaps"),
        "skills": db.all("SELECT skill, level FROM skills"),
        "resources": resources,
        "cert_demand": cert_demand(db),
        "capstones": [{"id": task["id"], "title": task["title"]}] if task else [],
    }


def _rationale_context(plan: dict, goal: dict, demand: dict[str, float], resources: list[dict]) -> dict:
    by_id = {int(r["id"]): r for r in resources}
    return {
        "goal": {k: goal.get(k) for k in ("target_role", "hours_per_week", "deadline", "budget_inr")},
        "budget": {k: plan[k] for k in ("weeks_to_deadline", "hours_budget", "hours_planned",
                                        "money_budget_inr", "cost_planned_inr", "coverage")},
        "needs": plan["needs"],
        "picks": [
            {"title": p["title"], "kind": p["kind"], "hours": p["hours"], "skills": p["skills"],
             "value_per_hour": p["value"], "required_by": p["required_by"],
             "cert_share": cert_share(by_id[p["resource_id"]], demand) if p["resource_id"] in by_id else 0.0}
            for p in plan["picks"]
        ],
        "milestones": [{"title": m["title"], "weeks": [m["start_week"], m["end_week"]], "check": m["check"]["target"]}
                       for m in plan["milestones"]],
        "skipped": plan["skipped"][:10],
        "notes": plan["notes"],
    }


def _store_plan(db: DB, plan: dict, rationale: str, reason: str) -> dict:
    row = db.one("SELECT COALESCE(MAX(version), 0) AS v FROM prep_plan")
    version = int(row["v"] if row else 0) + 1
    db.run(
        "INSERT INTO prep_plan(version,created_at,reason,hours_budget,milestones,weekly,plan,rationale_md) "
        "VALUES(?,?,?,?,?,?,?,?)",
        version, now(), reason, plan["hours_budget"], json.dumps(plan["milestones"]), json.dumps(plan["weekly"]),
        json.dumps(plan), rationale,
    )
    stored = latest_plan(db)
    assert stored is not None
    return stored


def canonicalise_inputs(db: DB, data: dict) -> dict:
    """Map gap, skill and resource skill names onto the shared skill vocabulary (taxonomy agent), so that
    'LLM evaluation' in a gap meets 'LLM evals' in a course. Falls back to the raw names if taxonomy is absent."""
    try:
        from . import taxonomy
        from ..config import load
        settings = load()
        taxonomy.ensure_schema(db)
        cache: dict[str, str] = {}

        def canon(name: str) -> str:
            if name not in cache:
                cache[name] = taxonomy.canonical(db, name, settings)
            return cache[name]
    except Exception:  # noqa: BLE001 - taxonomy is optional
        return data
    out = dict(data)
    out["gaps"] = [{**g, "skill": canon(g["skill"])} for g in data["gaps"]]
    out["skills"] = [{**s, "skill": canon(s["skill"])} for s in data["skills"]]
    res = []
    for r in data["resources"]:
        merged: dict[str, float] = {}
        for k, w in (r.get("skills") or {}).items():
            c = canon(k)
            merged[c] = max(merged.get(c, 0.0), float(w))
        res.append({**r, "skills": merged})
    out["resources"] = res
    return out


class SuggestedResources(BaseModel):
    resources: list[SeedResource] = Field(default_factory=list)


FILL_SYSTEM = (
    "You suggest learning resources for skills a course catalog doesn't cover. For each skill give at most 2 "
    "well-known, real resources (official docs, a widely used free course, a classic book, a public guide such as "
    "Google's engineering-practices code review guide). Only give a URL you are highly confident exists; otherwise "
    "leave url empty. key = a short kebab-case id. skills maps the given skill name to 0..1 weight. Hours must be "
    "realistic. Return an empty list if you don't know good resources."
)


def open_library_url(title: str) -> str | None:
    """Verify a book exists via Open Library's free search API and return its page URL."""
    import re
    from urllib.parse import quote

    from ..net import UnsafeURL, safe_get

    core_title = re.split(r"[:(]", title)[0].strip()
    try:
        r, _ = safe_get(f"https://openlibrary.org/search.json?title={quote(core_title)}&limit=3&fields=key,title")
        docs = r.json().get("docs", []) if r.status_code == 200 else []
    except (UnsafeURL, ValueError, Exception):  # noqa: BLE001 - verification is best-effort
        return None
    want = _norm(core_title)
    for d in docs:
        if _norm(str(d.get("title", ""))).startswith(want[:25]) and str(d.get("key", "")).startswith("/works/"):
            return f"https://openlibrary.org{d['key']}"
    return None


def fill_uncovered(db: DB, llm: LLM, max_skills: int = 6) -> dict:
    """Design section 2 fallback: ask the LLM for resources only for gap skills no catalog item covers.
    Suggestions are stored, but only those whose URL checks live are marked verified (and get planned)."""
    data = canonicalise_inputs(db, _gather(db))
    covered = {k for r in data["resources"] if r.get("verified") for k in (r.get("skills") or {})}
    missing = [g["skill"] for g in sorted(data["gaps"], key=lambda g: -(g.get("priority") or 0))
               if g["skill"] not in covered][:max_skills]
    if not missing:
        return {"missing": [], "added": 0, "verified": 0}
    out = llm.structured(FILL_SYSTEM, json.dumps({"skills": missing}), SuggestedResources, effort="low")
    added = verified = 0
    for rec in out.resources[: 2 * len(missing)]:
        data_rec = {**rec.model_dump(), "key": f"llm-{_slug(rec.key)}"}
        ok = _check(rec.url)
        if not ok and rec.kind == "book":
            found = open_library_url(rec.title)
            if found:
                data_rec["url"], ok = found, 1
        _upsert_resource(db, data_rec, ok, "llm")
        added += 1
        verified += ok
    return {"missing": missing, "added": added, "verified": verified}


def make_plan(
    db: DB, llm: LLM, *, reason: str = "re-plan", goal: dict | None = None, today: date | None = None
) -> dict:
    """Gather inputs, optimise in code, ask the LLM only for the rationale, store a new plan version."""
    data = canonicalise_inputs(db, _gather(db))
    use_goal = goal if goal is not None else data["goal"]
    plan = optimise(None, use_goal, data["gaps"], data["skills"], data["resources"], data["cert_demand"],
                    today=today, capstones=data["capstones"])
    context = _rationale_context(plan, use_goal, data["cert_demand"], data["resources"])
    out = llm.structured(RATIONALE_SYSTEM, json.dumps(context, default=str), Rationale, effort="low")
    return _store_plan(db, plan, out.rationale_md, reason)


def this_week(plan: dict, today: date | None = None) -> dict | None:
    weekly = plan.get("weekly") or []
    if not weekly:
        return None
    today = today or date.today()
    start = date.fromisoformat(plan.get("start_date") or today.isoformat())
    idx = min(max(0, (today - start).days // 7), len(weekly) - 1)
    return weekly[idx]


# ----------------------------------------------------------------------------- progress


def log_progress(
    db: DB, resource_id: int, kind: str, hours: float | None = None, score: float | None = None, note: str = ""
) -> int:
    """Record a progress event. Raises ValueError for a bad kind/hours, LookupError for an unknown resource."""
    ensure_schema(db)
    if kind not in PROGRESS_KINDS:
        raise ValueError(f"kind must be one of {', '.join(PROGRESS_KINDS)}")
    if hours is not None and hours < 0:
        raise ValueError("hours must be >= 0")
    if kind == "hours" and not hours:
        raise ValueError("an 'hours' event needs hours > 0")
    if not db.one("SELECT id FROM prep_resources WHERE id=?", resource_id):
        raise LookupError(f"resource {resource_id} not found")
    return db.run(
        "INSERT INTO prep_progress(resource_id,kind,hours,score,note,at) VALUES(?,?,?,?,?,?)",
        resource_id, kind, hours, score, (note or "")[:1000], now(),
    )


def hours_logged(db: DB, days: int = 7) -> float:
    cutoff = (datetime.now(UTC) - timedelta(days=days)).isoformat(timespec="seconds")
    row = db.one("SELECT COALESCE(SUM(hours), 0) AS h FROM prep_progress WHERE kind='hours' AND at >= ?", cutoff)
    return float(row["h"] if row else 0)


# ----------------------------------------------------------------------------- readiness


def readiness_score(gaps: list[dict], skills: list[dict]) -> dict:
    """Σ demand x level_score/3 over market-demanded skills, normalised to 0-100."""
    levels = {_norm(s["skill"]): _norm(s.get("level")) for s in skills}
    rows = [g for g in gaps if float(g.get("demand") or 0) > 0]
    total = sum(float(g["demand"]) for g in rows)
    by_skill = []
    got = 0.0
    for g in sorted(rows, key=lambda g: (-float(g["demand"]), _norm(g["skill"]))):
        level = levels.get(_norm(g["skill"])) or (_norm(g.get("have")) if _norm(g.get("have")) in LEVEL_SCORE else "none")
        ls = LEVEL_SCORE.get(level, 0)
        part = float(g["demand"]) * ls / 3
        got += part
        by_skill.append({"skill": g["skill"], "demand": float(g["demand"]), "level": level, "level_score": ls,
                         "contribution": round(100 * part / total, 1) if total else 0.0})
    return {"score": round(100 * got / total, 1) if total else 0.0, "by_skill": by_skill}


def project_date_80(history: list[dict], current: float, today: date) -> str | None:
    """Linear trend over the last 8 weekly snapshots -> the date readiness reaches 80, or None."""
    if current >= 80:
        return today.isoformat()
    pts = [(date.fromisoformat(h["date"]), float(h["score"])) for h in history[-8:]]
    if len(pts) < 2:
        return None
    x0 = pts[0][0]
    xs = [(d - x0).days for d, _ in pts]
    ys = [s for _, s in pts]
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    den = sum((x - mx) ** 2 for x in xs)
    if den == 0:
        return None
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True)) / den
    if slope <= 0:
        return None
    return (today + timedelta(days=math.ceil((80 - current) / slope))).isoformat()


def snapshot_readiness(db: DB, score: float, today: date) -> list[dict]:
    """Keep one score per ISO week in kv 'readiness_history' (latest value for the week wins)."""
    history = [h for h in db.get_json("readiness_history", []) or [] if isinstance(h, dict)]
    iso = today.isocalendar()
    week = f"{iso.year}-W{iso.week:02d}"
    entry = {"week": week, "date": today.isoformat(), "score": score}
    if history and history[-1].get("week") == week:
        history[-1] = entry
    else:
        history.append(entry)
    history = history[-52:]
    db.set_json("readiness_history", history)
    return history


def readiness(db: DB, *, today: date | None = None, snapshot: bool = True) -> dict:
    today = today or date.today()
    r = readiness_score(db.all("SELECT skill, demand, have FROM gaps"), db.all("SELECT skill, level FROM skills"))
    history = snapshot_readiness(db, r["score"], today) if snapshot else (db.get_json("readiness_history", []) or [])
    return {
        "score": r["score"],
        "by_skill": r["by_skill"],
        "trend": [h["score"] for h in history[-8:]],
        "projected_date_80": project_date_80(history, r["score"], today),
    }


# ----------------------------------------------------------------------------- weekly review


def planned_hours_last_week(plan: dict, today: date) -> float:
    """Hours the plan scheduled for the 7 days before `today` (pro-rated for a plan younger than a week)."""
    weekly = plan.get("weekly") or []
    if not weekly:
        return 0.0
    start = date.fromisoformat(plan.get("start_date") or today.isoformat())
    age = (today - start).days
    if age < 7:
        return round(float(weekly[0]["hours"]) * max(1, age) / 7, 2)
    idx = age // 7 - 1
    return float(weekly[idx]["hours"]) if idx < len(weekly) else 0.0


def velocity(actual: float, planned: float) -> float | None:
    return round(actual / planned, 3) if planned > 0 else None


def _failed_quizzes(db: DB) -> list[int]:
    cutoff = (datetime.now(UTC) - timedelta(days=7)).isoformat(timespec="seconds")
    rows = db.all("SELECT resource_id, score FROM prep_progress WHERE kind='quiz' AND at >= ? AND score IS NOT NULL",
                  cutoff)
    # Scores may be 0-1 or 0-100.
    return sorted({r["resource_id"] for r in rows if (r["score"] / 100 if r["score"] > 1 else r["score"]) < QUIZ_PASS})


def _remediation(db: DB, failed: list[int], plan: dict) -> list[dict]:
    in_plan = set(plan.get("order") or [])
    resources = [_resource(r) for r in db.all("SELECT * FROM prep_resources WHERE verified=1 OR source='seed'")]
    by_id = {r["id"]: r for r in resources}
    out = []
    for rid in failed:
        src = by_id.get(rid)
        if not src or not src["skills"]:
            continue
        skill = max(src["skills"].items(), key=lambda kv: (kv[1], kv[0]))[0]
        alts = [r for r in resources if r["id"] != rid and r["id"] not in in_plan
                and _norm(skill) in {_norm(k) for k in r["skills"]}]
        if alts:
            best = max(alts, key=lambda r: (quality(r), -_hours(r), -r["id"]))
            out.append({"failed_resource_id": rid, "skill": skill, "resource_id": best["id"], "title": best["title"]})
    return out


def weekly_review(db: DB, llm: LLM, *, today: date | None = None) -> dict:
    """Planned vs actual hours -> velocity. Under 70% cuts the lowest-value items by re-planning on real capacity."""
    today = today or date.today()
    plan = latest_plan(db)
    if plan is None:
        new = make_plan(db, llm, reason="first plan", today=today)
        return {"velocity": None, "actual_hours": 0.0, "planned_hours": 0.0, "replanned": True,
                "reasons": ["no plan existed"], "removed": [], "added": [], "plan_version": new["version"],
                "estimated_finish_weeks": None, "remediation": []}

    actual = hours_logged(db)
    planned = planned_hours_last_week(plan, today)
    vel = velocity(actual, planned)
    goal = db.get_json("goal", {}) or {}
    hpw = float(goal.get("hours_per_week") or plan.get("hours_per_week") or DEFAULT_HOURS_PER_WEEK)
    reasons: list[str] = []
    new_goal: dict | None = None
    finish_weeks: int | None = None
    if vel is not None and vel < VELOCITY_THRESHOLD:
        effective = round(hpw * max(vel, VELOCITY_FLOOR), 2)
        reasons.append(f"velocity {vel:.0%} is under {VELOCITY_THRESHOLD:.0%}: planning on {effective}h/week")
        new_goal = {**goal, "hours_per_week": effective}
        finish_weeks = math.ceil(float(plan.get("hours_planned") or 0) / effective) if effective else None
    gaps_moved = db.one("SELECT COUNT(*) AS n FROM gaps WHERE updated_at > ?", plan["created_at"])
    if gaps_moved and gaps_moved["n"]:
        reasons.append("market gaps changed since the last plan")
    remediation = _remediation(db, _failed_quizzes(db), plan)
    if remediation:
        reasons.append("a quiz failed: remediation suggested")

    result = {"velocity": vel, "actual_hours": actual, "planned_hours": planned, "replanned": False,
              "reasons": reasons, "removed": [], "added": [], "plan_version": plan["version"],
              "estimated_finish_weeks": finish_weeks, "remediation": remediation}
    if not reasons or (remediation and len(reasons) == 1):
        return result
    new = make_plan(db, llm, reason="; ".join(reasons), goal=new_goal, today=today)
    old_titles = {p["resource_id"]: p["title"] for p in plan.get("picks") or []}
    new_titles = {p["resource_id"]: p["title"] for p in new.get("picks") or []}
    result.update({
        "replanned": True,
        "plan_version": new["version"],
        "removed": [old_titles[i] for i in old_titles if i not in new_titles],
        "added": [new_titles[i] for i in new_titles if i not in old_titles],
    })
    return result


# ----------------------------------------------------------------------------- daily stage


def run(db: DB, settings: Settings) -> str:
    ensure_schema(db)
    if not db.get_json("prep_seed_loaded"):
        seeded = load_seed(db)
        db.set_json("prep_seed_loaded", {"at": now(), **seeded})
    else:
        recheck_links(db)
    signals = import_community(db)
    plan = latest_plan(db)
    if plan is None or _age_days(plan["created_at"]) >= PLAN_MAX_AGE_DAYS:
        reason = "first plan" if plan is None else "weekly re-plan"
        try:
            fill_uncovered(db, for_agent(settings, "prep"))
        except Exception:  # noqa: BLE001 - the plan still works with the seed catalog
            pass
        plan = make_plan(db, for_agent(settings, "prep"), reason=reason)
    r = readiness(db)
    counts = db.one("SELECT COUNT(*) AS n, COALESCE(SUM(verified), 0) AS v FROM prep_resources") or {"n": 0, "v": 0}
    return (
        f"catalog {counts['n']} resources ({counts['v']} live), {signals} community signals; "
        f"plan v{plan['version']}: {len(plan.get('picks') or [])} items, "
        f"{plan.get('hours_planned', 0)}h of {plan.get('hours_budget', 0)}h; readiness {r['score']}"
    )
