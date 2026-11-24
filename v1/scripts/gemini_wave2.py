"""Unattended wave-2 driver: Gemini writes each spec, a Gemini pod builds it, tests gate the commit.

Runs on branch gemini/wave2 (main is never touched). Claude reviews and merges after its quota resets.
    nohup uv --directory backend run python ../scripts/gemini_wave2.py > .orchestrator/wave2-driver.log 2>&1 &
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent.parent
POD = Path.home() / "workplace/claude-gemini-orchestrator/scripts/gemini_pod.py"
ENV = {**os.environ, "PATH": f"{Path.home()}/.local/bin:" + os.environ.get("PATH", "")}
STATUS = ROOT / ".orchestrator/wave2-status.json"
sys.path.insert(0, str(ROOT / "backend/src"))

from sidequest import config  # noqa: E402
from sidequest.llm import LLM  # noqa: E402

ITEMS = [
    ("jobsources", "backend", "More FREE job sources, fetched ONLY via sidequest.agents.crawl.fetch (robots, caching, "
     "politeness): Hacker News monthly 'Who is hiring' comments via hn.algolia.com, Remotive, Himalayas, Jobicy, "
     "RemoteOK (cache >=12h, attribution), Arbeitnow, SmartRecruiters/Workable/Recruitee public board APIs for companies "
     "in settings['job_boards'], Adzuna India only if ADZUNA_APP_ID/ADZUNA_APP_KEY env vars exist. Insert into the "
     "existing postings table (id prefix per source, board=<source>, skills NULL so the market agent parses them). "
     "Plus detect_ats(company_name): probe greenhouse/lever/ashby/smartrecruiters/workable/recruitee slugs and return "
     "the board that answers. Files: agents/jobsources.py, routes/jobsources.py, tests/test_jobsources.py."),
    ("salaries", "backend", "Free salary data: (1) Ashby postings with includeCompensation=true parsed into a salaries "
     "table; (2) US DOL H-1B LCA disclosure data: opt-in (settings['h1b_enabled']), download the latest quarterly "
     "xlsx/csv once via crawl-style safe fetching, stream-filter rows whose JOB_TITLE matches the user's target role "
     "keywords, store employer, title, wage from/to, unit (normalise to yearly), city, state, case status certified "
     "only; (3) BLS OEWS public API v2 for SOC 15-1252 national percentiles. Aggregation functions with n always "
     "returned. Files: agents/salaries.py, routes/salaries.py, tests/test_salaries.py."),
    ("detectlab", "backend", "Bot-detection LAB for transparency (NOT evasion): a local page served by FastAPI at "
     "/api/detectlab/page that loads FingerprintJS BotD (MIT, from jsdelivr pinned version) and runs simple open "
     "checks (navigator.webdriver, headless UA hints, plugins length, languages, WebGL vendor), then POSTs results to "
     "/api/detectlab/report. A report card per client label (e.g. 'httpx', 'playwright-headless', 'chrome-headed') "
     "stored in a table, plus a header echo endpoint that records exactly which HTTP headers each Sidequest fetcher "
     "sends. NO code that spoofs or hides fingerprints. Files: agents/detectlab.py, routes/detectlab.py, "
     "tests/test_detectlab.py."),
    ("taxonomy-integration", "backend", "Route skill aggregation through the taxonomy: in agents/market.py demand() "
     "and cert_demand(), map every skill name through sidequest.agents.taxonomy.canonical (with a per-call cache; fall "
     "back to raw names if taxonomy errors). Same for agents/core.py assess_gaps input skills. Keep all existing tests "
     "passing; add tests/test_taxonomy_integration.py. Files: agents/market.py, agents/core.py, "
     "tests/test_taxonomy_integration.py."),
    ("prep-ui", "web", "Web UI for the prep engine and quizzes in web/ (Next.js, existing minimalist design: warm "
     "monochrome, Newsreader serif headings, Geist, Geist Mono meta, 1px borders, pastel tags, max-w-2xl, works at 390px, "
     "safeHref for every external link). Now tab: 'This week' items from GET /api/prep/plan and due review cards from "
     "GET /api/quiz/cards/due (answer inline via POST /api/quiz/cards/{id}/answer). Tracker tab: roadmap of milestones, "
     "readiness gauge with trend from GET /api/prep/readiness, 'Take quiz' flow (POST /api/quiz/make, GET "
     "/api/quiz/{id}, POST /api/quiz/{id}/attempt) and log hours (POST /api/prep/progress). Read backend/src/sidequest/"
     "routes/prep.py and routes/quiz.py for exact shapes. Hide sections on 404. Files: web/src/lib/api.ts, "
     "web/src/components/* (new PrepWeek.tsx, ReviewCards.tsx, Roadmap.tsx, Readiness.tsx, QuizFlow.tsx), "
     "web/src/components/NowView.tsx, web/src/components/TrackerView.tsx."),
]


class PodPlan(BaseModel):
    spec_md: str = Field(description="Complete self-contained pod spec in markdown")
    files: list[str] = Field(description="Repo-relative paths the pod may create or edit")
    verify_cmd: str = Field(description="Shell command run from the repo root that must pass")


def sh(cmd: str, **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, shell=True, cwd=ROOT, env=ENV, capture_output=True, text=True, **kw)


def log(msg: str) -> None:
    print(time.strftime("%Y-%m-%d %H:%M:%S"), msg, flush=True)


def gemini_left() -> int:
    out = sh('agy -p "/usage"', timeout=120).stdout
    m = re.search(r"Gemini Models\s+Five Hour Limit Remaining\s+(\d+)%", out)
    return int(m.group(1)) if m else 100


def save(status: dict) -> None:
    STATUS.write_text(json.dumps(status, indent=1))


def main() -> None:
    if sh("git rev-parse --abbrev-ref HEAD").stdout.strip() != "gemini/wave2":
        sh("git checkout -B gemini/wave2")
    contract = (ROOT / ".orchestrator/backend-contract.md").read_text()
    example = (ROOT / ".orchestrator/specs/crawl.md").read_text()
    writer = LLM("agy", "gemini-4-argon-high", config.load())
    status = json.loads(STATUS.read_text()) if STATUS.exists() else {}
    for name, area, brief in ITEMS:
        if status.get(name, {}).get("result") == "committed":
            continue
        while gemini_left() < 15:
            log("Gemini 5h quota low; waiting 30 min")
            time.sleep(1800)
        log(f"== {name}: writing spec")
        try:
            plan = writer.structured(
                "You write precise, self-contained specs for a coding agent working in an existing repo. Follow the "
                "contract exactly, match the style of the example spec, list every file, include concrete tests "
                "with no network and no LLM calls.",
                f"CONTRACT:\n{contract}\n\nEXAMPLE SPEC:\n{example}\n\nAREA: {area}\nTASK:\n{brief}\n\n"
                "Verify command for backend work: 'cd backend && uv run pytest -q'. For web work: "
                "'cd web && npm run build && npm run lint'.",
                PodPlan,
            )
        except Exception as e:  # noqa: BLE001
            status[name] = {"result": "spec_failed", "error": str(e)[:300]}
            save(status)
            continue
        # Never run model-written commands or touch paths outside the code folders.
        verify = "cd backend && uv run pytest -q" if area == "backend" else "cd web && npm run build && npm run lint"
        files = [f for f in plan.files if re.fullmatch(r"(backend/(src|tests)|web/src)/[\w./-]+", f) and ".." not in f]
        if not files:
            status[name] = {"result": "spec_failed", "error": "no allowed files"}
            save(status)
            continue
        (ROOT / f".orchestrator/specs/w2-{name}.md").write_text(plan.spec_md)
        log(f"== {name}: pod running ({len(files)} files)")
        coder = "gemini-4-argon-high" if name in ("salaries", "detectlab", "prep-ui") else "gemini-3.8-flash-high"
        pod = subprocess.run(
            [sys.executable, str(POD), "--task-id", f"w2-{name}", "--title", f"Sidequest wave 2: {name}",
             "--spec", (contract + "\n\n" + plan.spec_md) if area == "backend" else plan.spec_md,
             "--files", *files, "--verify-cmd", verify, "--workspace", str(ROOT),
             "--profile", "software", "--max-rounds", "2", "--no-ui-check", "--coder-model", coder],
            cwd=ROOT, env=ENV, capture_output=True, text=True,
        )
        approved = '"final_status": "APPROVED"' in pod.stdout
        tests = sh("cd backend && uv run pytest -q", timeout=900)
        build_ok = True
        if area == "web":
            build_ok = sh("cd web && npm run build && npm run lint", timeout=900).returncode == 0
        ok = approved and tests.returncode == 0 and build_ok
        if ok:
            sh("git add -A backend web .orchestrator/specs")
            sh(f'git commit -qm "Wave 2 (Gemini, unreviewed): {name}"')
            status[name] = {"result": "committed"}
        else:
            sh("git checkout -- backend web && git clean -fdq backend/src backend/tests web/src")
            status[name] = {"result": "discarded", "approved": approved, "tests_rc": tests.returncode,
                            "tests_tail": tests.stdout[-400:], "build_ok": build_ok}
        log(f"== {name}: {status[name]['result']}")
        save(status)
    log("wave 2 driver finished")


if __name__ == "__main__":
    main()
