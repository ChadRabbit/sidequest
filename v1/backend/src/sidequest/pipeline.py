"""The Advisor's fixed daily flow. Each stage is logged in `runs`; a failed stage doesn't stop the rest."""

from __future__ import annotations

import traceback
from collections.abc import Callable

import importlib
from types import ModuleType

from . import config
from .agents import core, evidence, market
from .db import DB
from .llm import for_agent

# Feature modules (each: agents/<name>.py with ensure_schema + run, routes/<name>.py with router).
# Loaded if present, so one broken or missing module never takes the core flow down.
FEATURES = ["crawl", "taxonomy", "jobsources", "salaries", "detectlab", "community", "posts", "articles", "learning", "prep", "quiz", "jobs", "news"]


def feature_modules() -> dict[str, ModuleType]:
    mods = {}
    for name in FEATURES:
        try:
            mods[name] = importlib.import_module(f"sidequest.agents.{name}")
        except ImportError:
            continue
    return mods


def open_db(settings: config.Settings | None = None) -> tuple[DB, config.Settings]:
    settings = settings or config.load()
    db = DB(settings.db_path)
    for mod in feature_modules().values():
        if hasattr(mod, "ensure_schema"):
            mod.ensure_schema(db)
    return db, settings


def _stage(db: DB, name: str, fn: Callable[[], str], log: list[str]) -> None:
    run_id = db.start_run(name)
    try:
        detail = fn() or ""
        db.end_run(run_id, "ok", detail)
        log.append(f"[ok]   {name}: {detail}")
    except Exception as e:  # noqa: BLE001 - one stage failing must not kill the run
        db.end_run(run_id, "error", f"{e}\n{traceback.format_exc()[-1500:]}")
        log.append(f"[fail] {name}: {e}")


def run_daily(db: DB, settings: config.Settings, skip: set[str] | None = None) -> list[str]:
    skip = skip or set()
    log: list[str] = []
    goal = db.get_json("goal")
    if not goal:
        return ["no goal yet: finish onboarding first"]

    if "evidence" not in skip:
        def ev():
            items = evidence.collect(db, settings)
            n = evidence.infer_skills(db, for_agent(settings, "evidence"), items) if items else 0
            return f"{len(items)} new/changed evidence items, {n} skill updates"
        _stage(db, "evidence", ev, log)

    if "market" not in skip:
        def mk():
            llm = for_agent(settings, "market")
            kw = market.title_keywords(db, llm, goal["target_role"])
            new, errors = market.collect(db, settings, kw)
            new_cs, errors_cs = market.collect_career_sites(db, settings, kw)
            n = market.extract_skills(db, llm, int(settings["max_postings"]))
            errs = errors + errors_cs
            return (f"titles {kw}; {len(new)} new from job boards, {len(new_cs)} from career-site-scraper, "
                    f"{n} parsed" + (f"; errors: {errs[:5]}" if errs else ""))
        _stage(db, "market", mk, log)

    def gaps():
        demand, n = market.demand(db)
        if not demand:
            return "no parsed postings yet"
        g = core.assess_gaps(db, for_agent(settings, "assessor"), demand, n)
        return f"{len(g)} gaps from {n} postings; top: {g[0]['skill'] if g else '-'}"
    _stage(db, "assessor", gaps, log)

    def verify():
        task = db.active_task()
        if not task or task["status"] != "doing":
            return "no task in progress"
        r = core.verify_task(db, task)
        return f"task {task['id']} {'VERIFIED' if r['passed'] else 'not done yet'}"
    _stage(db, "verifier", verify, log)

    mods = feature_modules()
    if "posts" in mods and "posts" not in skip:
        _stage(db, "posts", lambda: mods["posts"].run(db, settings), log)

    def plan():
        if db.active_task():
            return "task already active"
        t = core.plan_task(db, for_agent(settings, "planner"), settings)
        return f"new task: {t['title']}" if t else "no gaps to plan from"
    _stage(db, "planner", plan, log)

    for name in ("taxonomy", "jobsources", "salaries", "community", "articles", "learning", "prep", "quiz", "jobs", "news", "crawl"):
        if name in mods and name not in skip:
            _stage(db, name, lambda m=mods[name]: m.run(db, settings), log)

    _stage(db, "advisor", lambda: core.daily_note(db, for_agent(settings, "advisor"))["headline"], log)
    return log
