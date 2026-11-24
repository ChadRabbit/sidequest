"""Unattended wave-3 driver (Argon architect + reviewer, Flash coder): Gemini writes each spec, a Gemini pod builds it, tests gate the commit.

Runs on branch gemini/wave3 (main is never touched). Claude reviews and merges after its quota resets.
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
STATUS = ROOT / ".orchestrator/wave3-status.json"
sys.path.insert(0, str(ROOT / "backend/src"))

from sidequest import config  # noqa: E402
from sidequest.llm import LLM  # noqa: E402

ITEMS = [
    # (name, workspace, files, verify, brief)
    ("llm-fallback", "sq", ["backend/src/sidequest/llm/__init__.py", "backend/tests/test_llm_fallback.py"],
     "cd backend && uv run pytest -q",
     "Provider fallback chain so Sidequest keeps working when Claude or Gemini is down or out of quota. "
     "settings['fallback_chain'] (default ['agy:gemini-3.8-flash-medium', 'ollama:qwen2.5:14b']): in LLM.structured and "
     "LLM.chat, if the primary provider raises LLMError for rate limit / quota / connection / empty-response reasons, "
     "retry once on each chain entry in order, logging which provider served. Ollama calls must send \"think\": false "
     "so thinking models (qwen3.5) return JSON. Keep all existing behaviour and public signatures. Tests monkeypatch "
     "the private provider methods; no network."),
    ("doctor", "sq", ["backend/src/sidequest/agents/doctor.py", "backend/src/sidequest/routes/doctor.py",
                      "backend/tests/test_doctor.py"],
     "cd backend && uv run pytest -q",
     "Self-health checks and self-bug tracking (agents/doctor.py with ensure_schema + run, routes prefix /api/doctor). "
     "Checks: each provider reachable (anthropic key present, `agy` and `claude` on PATH, ollama /api/tags lists the "
     "configured models), sqlite integrity_check, last run status of every stage from the runs table, hosts blocked in "
     "crawl host_state, stale data (postings older than 7 days, no daily run in 36h), disk space of ~/.sidequest. "
     "Self-bugs: every failed stage in runs becomes a row in a bugs table (dedupe by stage + first line of the error, "
     "count occurrences, first/last seen, status open/fixed); a stage that succeeds after failing marks its bug fixed. "
     "Optional one-line triage per new bug from the local Ollama model only (never cloud). Routes: GET /health, "
     "GET /bugs, POST /bugs/{id}/close. Tests with temp db and monkeypatched subprocess/httpx."),
    ("domjobs", "sq", ["backend/src/sidequest/agents/domjobs.py", "backend/src/sidequest/routes/domjobs.py",
                       "backend/tests/test_domjobs.py"],
     "cd backend && uv run pytest -q",
     "Generic career-page job extraction with agent-browser + a LOCAL model (research/study project). For each URL in "
     "settings['career_pages'] (company career sites only; refuse linkedin.com, naukri.com, indeed.com hosts): check "
     "robots.txt via sidequest.agents.crawl.allowed, open the page with the `agent-browser` CLI in its own session "
     "(`agent-browser session id --scope worktree --prefix sq` then `--session <name> open <url>`, `wait`, "
     "`snapshot -i`), give the accessibility snapshot to the local Ollama model (settings['ollama_model']) which returns "
     "the job listing items (title, ref, link if present) and the ref of a next-page / load-more control. Follow up to "
     "settings['domjobs_max_pages'] (default 3) pages with a 1-2 s pause. Self-healing: store a per-site recipe (the "
     "listing pattern the model found, e.g. role names and link prefix); next run, apply the recipe first with plain "
     "parsing of the snapshot; if it yields 0 items or under 50% of last run's count, re-learn with the model and log "
     "'healed'. If the page shows a challenge/captcha, stop that site and log it (no bypass). Insert into postings "
     "(board='dom', skills NULL). Close the browser session at the end. Tests mock subprocess calls and the model."),
    ("h1b-stream", "sq", ["backend/src/sidequest/agents/salaries.py", "backend/tests/test_salaries.py"],
     "cd backend && uv run pytest -q",
     "In salaries.py the H-1B LCA import loads the whole DOL file in memory. Change it to stream the download to "
     "~/.sidequest/cache/h1b/<filename> with httpx streaming (same public-address check as sidequest.net: call "
     "sidequest.net.vetted_ip on the URL first and only allow https hosts ending in dol.gov), resume if the file exists "
     "with the same size, then iterate rows from disk (csv via csv module; xlsx via openpyxl read_only). Keep "
     "existing tests passing and add tests for the streaming path with a fake response."),
    ("selfheal-scraper", "css", ["scraper/heal.py", "tests/test_heal.py"],
     ".venv/bin/python -m pytest -q tests/test_heal.py",
     "In the career-site-scraper repo (read README.md and scraper/config.py first): add scraper/heal.py, a self-healing "
     "module. Given a company config and the page HTML/DOM where the saved card selectors now return 0 cards (or under "
     "50% of the last count in state/health.json), ask a local Ollama model (http://127.0.0.1:11434, model from "
     "scraper/settings.py AI_MODEL) for new candidate card + field selectors from a trimmed DOM outline, validate each "
     "candidate by actually querying the DOM (via an injected callable so it's testable without a browser), keep "
     "candidates that return >= 3 cards with non-empty titles, and write them as extra candidates into the config "
     "(never delete the old ones), logging 'healed'. Expose heal_config(cfg, query_fn, dom_outline, last_count). "
     "Do not change other files; tests use fixtures with fake query functions."),
    ("health-ui", "sq", ["web/src/lib/api.ts", "web/src/components/HealthPanel.tsx", "web/src/components/TrackerView.tsx"],
     "cd web && npm run build && npm run lint",
     "Add a quiet 'System health' section at the bottom of the Tracker tab (HealthPanel): GET /api/doctor/health "
     "(providers, stages, blocked hosts, stale data) as compact mono rows with green/red pastel tags, open bugs from "
     "GET /api/doctor/bugs with count and last seen, and crawl stats from GET /api/crawl/stats (requests, cache-hit "
     "rate, challenges per host). Hide on 404. Keep the existing minimal design (warm monochrome, Geist Mono meta, 1px "
     "borders, pastel tags, max-w-2xl, 390px safe)."),
    ("crawler-doc", "sq", ["docs/CRAWLER.md"], "test -s docs/CRAWLER.md",
     "Write docs/CRAWLER.md: a showcase write-up of Sidequest's job-data collection for a portfolio, stating up top that "
     "it is for research and study purposes only and not to be replicated against sites whose terms forbid it. Explain "
     "the layers with real file references: public ATS APIs (agents/market.py), extra feeds (agents/jobsources.py), the "
     "polite crawler (agents/crawl.py: robots, caching, 304s, backoff, challenge stop), DOM extraction with agent-browser "
     "+ local model + self-healing recipes (agents/domjobs.py), the user's own Playwright career-site-scraper "
     "integration, the safe fetcher (net.py: SSRF pinning), and the detection lab (agents/detectlab.py). Include an "
     "ASCII architecture diagram and a 'what we deliberately don't do' section (no fingerprint spoofing, no CAPTCHA "
     "solving, no LinkedIn/Naukri/Indeed)."),
]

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



WORKSPACES = {"sq": ROOT, "css": Path.home() / "workplace/career-site-scraper"}


def main() -> None:
    for key, ws in WORKSPACES.items():
        branch = "gemini/wave3" if key == "sq" else "gemini/self-heal"
        cur = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=ws, capture_output=True, text=True).stdout.strip()
        if cur != branch:
            subprocess.run(["git", "checkout", "-B", branch], cwd=ws, capture_output=True)
    contract = (ROOT / ".orchestrator/backend-contract.md").read_text()
    example = (ROOT / ".orchestrator/specs/crawl.md").read_text()
    architect = LLM("agy", "gemini-4-argon-high", config.load())
    status = json.loads(STATUS.read_text()) if STATUS.exists() else {}
    for name, wskey, files, verify, brief in ITEMS:
        if status.get(name, {}).get("result") == "committed":
            continue
        ws = WORKSPACES[wskey]
        while gemini_left() < 15:
            log("Gemini 5h quota low; waiting 30 min")
            time.sleep(1800)
        log(f"== {name}: Argon writing spec")
        try:
            spec = architect.chat(
                "You are the architect. Write a precise, self-contained markdown spec for a coding agent working in an "
                "existing repo: goals, exact behaviour, edge cases, and concrete tests that use no network and no LLM. "
                "Keep it under 900 words. Output only the spec.",
                [{"role": "user", "content": (f"CONTRACT:\n{contract}\n\n" if wskey == "sq" else "")
                  + f"STYLE EXAMPLE:\n{example}\n\nFILES (the only ones allowed): {files}\nVERIFY: {verify}\n"
                  f"TASK:\n{brief}"}],
            )
        except Exception as e:  # noqa: BLE001
            status[name] = {"result": "spec_failed", "error": str(e)[:300]}
            save(status)
            continue
        (ROOT / f".orchestrator/specs/w3-{name}.md").write_text(spec)
        log(f"== {name}: pod running")
        pod = subprocess.run(
            [sys.executable, str(POD), "--task-id", f"w3-{name}", "--title", f"Sidequest wave 3: {name}",
             "--spec", (contract + "\n\n" + spec) if wskey == "sq" and files[0].startswith("backend") else spec,
             "--files", *files, "--verify-cmd", verify, "--workspace", str(ws), "--profile", "software",
             "--max-rounds", "2", "--no-ui-check", "--coder-model", "gemini-3.8-flash-high",
             "--reviewer-model", "gemini-4-argon-high"],
            cwd=ws, env=ENV, capture_output=True, text=True,
        )
        approved = '"final_status": "APPROVED"' in pod.stdout
        check = subprocess.run(verify, shell=True, cwd=ws, env=ENV, capture_output=True, text=True, timeout=900)
        full = sh("cd backend && uv run pytest -q", timeout=900) if wskey == "sq" else check
        ok = approved and check.returncode == 0 and full.returncode == 0
        if ok:
            subprocess.run(["git", "add", *files], cwd=ws)
            if wskey == "sq":
                subprocess.run(["git", "add", f".orchestrator/specs/w3-{name}.md"], cwd=ws)
            subprocess.run(["git", "commit", "-qm", f"Wave 3 (Gemini, Argon-reviewed, Claude review pending): {name}"], cwd=ws)
            status[name] = {"result": "committed"}
        else:
            subprocess.run(["git", "checkout", "--", *[f for f in files if (ws / f).exists()]], cwd=ws, capture_output=True)
            for f in files:
                p = ws / f
                if p.exists() and subprocess.run(["git", "ls-files", "--error-unmatch", f], cwd=ws,
                                                 capture_output=True).returncode != 0:
                    p.unlink()
            status[name] = {"result": "discarded", "approved": approved, "verify_rc": check.returncode,
                            "tail": (check.stdout + check.stderr)[-400:]}
        log(f"== {name}: {status[name]['result']}")
        save(status)
    log("wave 3 driver finished")


if __name__ == "__main__":
    main()
