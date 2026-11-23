"""Onboarding, Assessor, Planner, Verifier and Advisor.

The Verifier is plain code on purpose: whether a task shipped is decided by git, the filesystem,
an allow-listed test command and an HTTP check. The LLM never grades its own assignment.
"""

from __future__ import annotations

import inspect
import json
import re
import shlex
import subprocess
from datetime import datetime
from pathlib import Path

import httpx

from ..config import Settings
from ..db import DB, now
from ..llm import LLM
from ..net import UnsafeURL, safe_get
from ..schemas import AssessmentQuestions, DailyNote, Gaps, Goal, Profile, SkillClaims, TaskBrief
from sidequest.agents import taxonomy

# ---------------------------------------------------------------- onboarding

def onboard_resume(db: DB, llm: LLM, resume_text: str) -> dict:
    profile = llm.structured(
        "You read a resume and return a structured profile. Do not invent anything not on the page.",
        resume_text[:30000], Profile, effort="low",
    )
    qs = llm.structured(
        "You are a senior engineer assessing a candidate's real depth before giving them a learning plan. "
        "Ask 5-8 short questions that separate real experience from resume keywords: ask what they built, "
        "what broke, which trade-off they made. One question per claimed strength, plus one about free time.",
        f"Profile:\n{profile.model_dump_json(indent=1)}", AssessmentQuestions, effort="medium",
    )
    db.set_json("profile", profile.model_dump())
    db.run("DELETE FROM qa")
    for q in qs.questions:
        db.run("INSERT INTO qa(question,created_at) VALUES(?,?)", q, now())
    return {"profile": profile.model_dump(), "questions": db.all("SELECT id,question FROM qa ORDER BY id")}


def save_answers(db: DB, answers: dict[int, str]) -> None:
    for qid, ans in answers.items():
        db.run("UPDATE qa SET answer=? WHERE id=?", ans, int(qid))


def set_goal(db: DB, llm: LLM, goal_text: str) -> dict:
    goal = llm.structured(
        "Extract the career goal. hours_per_week = free hours they can spend; if not stated assume 6.",
        goal_text, Goal, effort="low",
    )
    db.set_json("goal", goal.model_dump())
    return goal.model_dump()


def assess_from_onboarding(db: DB, llm: LLM) -> int:
    """Seed the skill graph from resume + answers. Capped at 'working': only real evidence earns 'strong'."""
    profile = db.get_json("profile", {})
    qa = db.all("SELECT question,answer FROM qa WHERE answer IS NOT NULL")
    claims = llm.structured(
        "Rate the person's skills from their resume and their answers to depth questions. Vague answers "
        "mean exposure; concrete answers about building and debugging mean working. Never rate above working "
        "from self-report. source_ref must be 'onboarding'.",
        json.dumps({"profile": profile, "qa": qa}, indent=1), SkillClaims, effort="medium",
    ).claims
    n = 0
    for c in claims:
        level = "working" if c.level == "strong" else c.level
        if level == "none" or db.one("SELECT 1 FROM skills WHERE lower(skill)=lower(?)", c.skill):
            continue
        db.run("INSERT INTO skills(skill,level,evidence,source_ref,updated_at) VALUES(?,?,?,?,?)",
               c.skill, level, c.evidence, "onboarding", now())
        n += 1
    return n

# ---------------------------------------------------------------- assessor

LEVEL_RANK = {"none": 0, "exposure": 1, "working": 2, "strong": 3}


def _call_canonical(db: DB, s: str) -> str:
    fn = getattr(taxonomy, "canonical", None)
    if not fn:
        return s
    try:
        sig = inspect.signature(fn)
        params = [p for p in sig.parameters.values() if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)]
        if len(params) == 1:
            return fn(s)
    except Exception:
        pass
    try:
        return fn(db, s)
    except TypeError:
        return fn(s)


def _canon(db: DB, raw: str, cache: dict[str, str], fallback_norm=lambda s: s.strip()) -> str:
    if not raw or not isinstance(raw, str):
        return ""
    s = raw.strip()
    if not s:
        return ""
    if s in cache:
        return cache[s]
    if s.lower() in cache:
        return cache[s.lower()]
    try:
        res = _call_canonical(db, s)
        if not res:
            res = fallback_norm(s) if callable(fallback_norm) else s
    except Exception:
        res = fallback_norm(s) if callable(fallback_norm) else s
    cache[s] = res
    cache[s.lower()] = res
    return res


def assess_gaps(db: DB, llm: LLM, market_demand: list[tuple[str, float]], n_postings: int) -> list[dict]:
    cache: dict[str, str] = {}
    goal = db.get_json("goal", {}) or {}

    raw_skills = db.all("SELECT skill,level,evidence FROM skills")
    if not raw_skills:
        profile = db.get_json("profile", {}) or {}
        for s in profile.get("skills", []) or []:
            if isinstance(s, str) and s.strip():
                raw_skills.append({"skill": s.strip(), "level": "exposure", "evidence": "profile"})

    canon_user_skills: dict[str, dict] = {}
    for r in raw_skills:
        s_name = r.get("skill", "")
        if not s_name:
            continue
        c_name = _canon(db, s_name, cache)
        if not c_name:
            continue
        lvl = (r.get("level") or "none").lower()
        ev = r.get("evidence") or ""
        k = c_name.lower()

        if k not in canon_user_skills:
            canon_user_skills[k] = {"skill": c_name, "level": lvl, "evidence": ev}
        else:
            if canon_user_skills[k]["skill"].islower() and not c_name.islower():
                canon_user_skills[k]["skill"] = c_name
            cur_lvl = canon_user_skills[k]["level"]
            if LEVEL_RANK.get(lvl, 0) > LEVEL_RANK.get(cur_lvl, 0):
                canon_user_skills[k]["level"] = lvl
                if ev:
                    canon_user_skills[k]["evidence"] = ev
            elif ev and not canon_user_skills[k]["evidence"]:
                canon_user_skills[k]["evidence"] = ev

    canon_demand: dict[str, dict] = {}
    for s, d in market_demand:
        c_s = _canon(db, s, cache)
        if c_s:
            k = c_s.lower()
            if k not in canon_demand:
                canon_demand[k] = {"skill": c_s, "share": d}
            else:
                if canon_demand[k]["skill"].islower() and not c_s.islower():
                    canon_demand[k]["skill"] = c_s
                canon_demand[k]["share"] = min(1.0, round(canon_demand[k]["share"] + d, 3))

    formatted_demand = [{"skill": v["skill"], "share_of_postings": v["share"]} for v in canon_demand.values()]
    skills_context = list(canon_user_skills.values())

    prompt = json.dumps({
        "target_role": goal.get("target_role"),
        "postings_analysed": n_postings,
        "market_demand": formatted_demand,
        "my_skills": skills_context,
    }, indent=1)

    gaps = llm.structured(
        "Compare a person's evidenced skills with what job postings for their target role demand. Match skills "
        "by meaning, not spelling ('LLM evaluation' = 'LLM evals'). Return the 8 most important gaps: high demand "
        "and low or no evidence. priority = demand x (how far below 'strong' they are), adjusted for how much "
        "the gap blocks getting hired. `have` is their current level. `why` cites the demand share and speaks to the "
        "user directly as 'you' (never 'he', 'she' or 'they').",
        prompt, Gaps, effort="high",
    ).gaps

    deduped_gaps: dict[str, dict] = {}
    for g in gaps:
        c_skill = _canon(db, g.skill, cache)
        if not c_skill:
            continue

        k = c_skill.lower()
        user_info = canon_user_skills.get(k)
        user_lvl = user_info["level"] if user_info else None
        g_lvl = (g.have or "none").lower()

        if user_lvl is not None and LEVEL_RANK.get(user_lvl, 0) >= LEVEL_RANK.get(g_lvl, 0):
            resolved_have = user_lvl
        else:
            resolved_have = g_lvl

        gap_data = {
            "skill": c_skill,
            "demand": g.demand,
            "have": resolved_have,
            "priority": g.priority,
            "why": g.why,
        }

        if k not in deduped_gaps:
            deduped_gaps[k] = gap_data
        else:
            prev = deduped_gaps[k]
            if gap_data["priority"] > prev["priority"]:
                if LEVEL_RANK.get(prev["have"], 0) > LEVEL_RANK.get(gap_data["have"], 0):
                    gap_data["have"] = prev["have"]
                deduped_gaps[k] = gap_data
            else:
                if LEVEL_RANK.get(gap_data["have"], 0) > LEVEL_RANK.get(prev["have"], 0):
                    prev["have"] = gap_data["have"]

    db.run("DELETE FROM gaps")
    for g in deduped_gaps.values():
        db.run(
            "INSERT INTO gaps(skill,demand,have,priority,why,updated_at) VALUES(?,?,?,?,?,?)",
            g["skill"], g["demand"], g["have"], g["priority"], g["why"], now(),
        )
    return list(deduped_gaps.values())

# ---------------------------------------------------------------- planner

PLANNER_SYSTEM = """You design one self-contained piece of work that closes a skill gap for a busy engineer.
Rules:
- It must fit the hours given. Smaller and shipped beats ambitious and abandoned.
- kind=project: they build something real and runnable. kind=course: a guided mini-course that still ends in a small artefact.
- done_checks must be checkable by a machine, using these kinds:
  commits_since_start (target = repo folder name), file_exists (target = path inside the repo),
  command_passes (target = a test or build command such as 'uv run pytest' or 'npm run build'),
  url_live (target = 'deployed' if they should deploy it), self_report (target = a yes/no question; use at most once).
- Never repeat a past task. Prefer work that would make a good public portfolio piece.
- Write why_now and brief_md to the user directly as "you" (never "he", "she" or "they")."""


def plan_task(db: DB, llm: LLM, settings: Settings) -> dict | None:
    gaps = db.all("SELECT * FROM gaps ORDER BY priority DESC")
    if not gaps:
        return None
    goal = db.get_json("goal", {})
    past = db.all("SELECT title,gap_skill,status FROM tasks ORDER BY id DESC LIMIT 10")
    brief = llm.structured(
        PLANNER_SYSTEM,
        json.dumps({"goal": goal, "top_gaps": gaps[:3], "skills": db.all("SELECT skill,level FROM skills"),
                    "past_tasks": past}, indent=1),
        TaskBrief, effort="high",
    )
    root = Path(settings["repo_roots"][0]).expanduser()
    brief.repo_name = safe_repo_name(brief.repo_name)
    task_id = db.run(
        "INSERT INTO tasks(title,kind,gap_skill,why_now,hours,brief_md,repo_name,repo_path,done_checks,status,created_at)"
        " VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        brief.title, brief.kind, brief.gap_skill, brief.why_now, brief.hours, brief.brief_md, brief.repo_name,
        str(root / brief.repo_name), json.dumps([c.model_dump() for c in brief.done_checks]), "todo", now(),
    )
    db.task_event(task_id, "created", brief.title)
    return db.active_task()

# ---------------------------------------------------------------- verifier

# Exact argv only: the planner is an LLM, so its command strings are never run as given.
ALLOWED_COMMANDS = {
    ("uv", "run", "pytest"), ("pytest",), ("python", "-m", "pytest"), ("npm", "test"), ("npm", "run", "build"),
    ("npm", "run", "test"), ("pnpm", "test"), ("pnpm", "build"), ("go", "test", "./..."), ("cargo", "test"),
    ("make", "test"),
}
REPO_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")


def safe_repo_name(name: str) -> str:
    slug = re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-")[:64]
    return slug if REPO_NAME.match(slug or "") else "sidequest-task"


def within_roots(path: Path, settings: Settings) -> bool:
    p = path.expanduser().resolve()
    return any(p.is_relative_to(Path(r).expanduser().resolve()) for r in settings["repo_roots"])


def _commit_times(repo: Path) -> list[int]:
    out = subprocess.run(["git", "-C", str(repo), "log", "--format=%ct", "-n", "500"],
                         capture_output=True, text=True, timeout=30).stdout.split()
    return [int(x) for x in out if x.isdigit()]


def url_is_live(url: str) -> tuple[bool, str]:
    try:
        r, final = safe_get(url)
    except UnsafeURL as e:
        return False, str(e)
    except httpx.HTTPError as e:
        return False, f"{url} unreachable: {e}"
    ok = r.status_code < 400
    return ok, f"{final} {'is live' if ok else f'returned {r.status_code}'}"


def _check(task: dict, check: dict, db: DB) -> tuple[bool, str]:
    repo = Path(task["repo_path"] or "").expanduser().resolve()
    kind, target = check["kind"], check["target"]
    if kind == "commits_since_start":
        if not (repo / ".git").exists():
            return False, f"no git repo at {repo}"
        since = task["started_at"] or task["created_at"]
        since_ts = datetime.fromisoformat(since).timestamp()
        n = sum(1 for t in _commit_times(repo) if t >= since_ts)
        return n > 0, f"{n} commits since {since}"
    if kind == "file_exists":
        p = (repo / target).resolve()
        if not p.is_relative_to(repo):
            return False, f"{target} points outside the repo"
        return p.exists(), f"{target} {'found' if p.exists() else 'missing'}"
    if kind == "command_passes":
        argv = tuple(shlex.split(target))
        if argv not in ALLOWED_COMMANDS:
            return False, f"command not on allow-list: {target}"
        if not repo.exists():
            return False, f"no folder at {repo}"
        try:
            r = subprocess.run(list(argv), cwd=repo, capture_output=True, text=True, timeout=600)
        except (OSError, subprocess.TimeoutExpired) as e:
            return False, f"{target} could not run: {e}"
        return r.returncode == 0, f"{target} exited {r.returncode}"
    if kind == "url_live":
        url = task.get("url") or (target if target.startswith("http") else None)
        if not url:
            return False, "no deploy URL submitted yet"
        return url_is_live(url)
    if kind == "self_report":
        ok = bool(db.one("SELECT 1 FROM task_events WHERE task_id=? AND kind='self_report_yes'", task["id"]))
        return ok, "confirmed by you" if ok else f"waiting for your answer: {target}"
    return False, f"unknown check {kind}"


def verify_task(db: DB, task: dict) -> dict:
    results = []
    for check in task["done_checks"]:
        ok, detail = _check(task, check, db)
        results.append({**check, "passed": ok, "detail": detail})
    passed = all(r["passed"] for r in results)
    db.run("UPDATE tasks SET done_checks=? WHERE id=?", json.dumps(results), task["id"])
    if passed:
        db.run("UPDATE tasks SET status='verified', verified_at=? WHERE id=?", now(), task["id"])
        db.run("INSERT INTO skills(skill,level,evidence,source_ref,updated_at) VALUES(?,?,?,?,?) "
               "ON CONFLICT(skill) DO UPDATE SET level='working', evidence=excluded.evidence, "
               "source_ref=excluded.source_ref, updated_at=excluded.updated_at WHERE skills.level IN ('none','exposure')",
               task["gap_skill"], "working", f"verified task: {task['title']}", f"task:{task['id']}", now())
    db.task_event(task["id"], "verified" if passed else "verify_failed",
                  "; ".join(r["detail"] for r in results))
    return {"passed": passed, "checks": results}

# ---------------------------------------------------------------- advisor

def _context(db: DB) -> str:
    return json.dumps({
        "profile": db.get_json("profile"), "goal": db.get_json("goal"),
        "active_task": db.active_task(),
        "gaps": db.all("SELECT skill,demand,have,why FROM gaps ORDER BY priority DESC"),
        "skills": db.all("SELECT skill,level FROM skills"),
        "recent_tasks": db.all("SELECT title,status,verified_at FROM tasks ORDER BY id DESC LIMIT 5"),
    }, indent=1, default=str)


ADVISOR_SYSTEM = ("You are Sidequest's advisor: a direct, warm senior engineer helping someone with a full-time job "
                  "pivot to their target role in limited free time. Be brief and specific. Ground every suggestion "
                  "in their gaps and evidence. If they want to change the current task, say exactly what changes.")


def daily_note(db: DB, llm: LLM) -> dict:
    note = llm.structured(ADVISOR_SYSTEM + " Write today's note: one headline and 2-4 short lines on what to do next.",
                          _context(db), DailyNote, effort="low")
    db.set_json("daily_note", {**note.model_dump(), "at": now()})
    return note.model_dump()


def chat(db: DB, llm: LLM, message: str) -> str:
    db.run("INSERT INTO chat(role,content,at) VALUES('user',?,?)", message, now())
    history = db.all("SELECT role,content FROM chat ORDER BY id DESC LIMIT 20")[::-1]
    reply = llm.chat(ADVISOR_SYSTEM + "\n\nWhat you know about them:\n" + _context(db),
                     [{"role": h["role"], "content": h["content"]} for h in history], effort="medium")
    db.run("INSERT INTO chat(role,content,at) VALUES('assistant',?,?)", reply, now())
    return reply
