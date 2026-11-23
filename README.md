# Sidequest

Other tools tell you what to learn. Sidequest reads what you actually built, compares it with what employers ask for, gives you **one** project that fits your free time, and checks that you shipped it.

```
resume + a few questions + your goal
        │
        ▼
daily, fixed flow (each stage typed, logged, testable)
  Evidence   your git repos + coding-agent sessions → skills, each with a concrete proof
  Market     public job boards (Greenhouse / Lever / Ashby) for your target role → skills in demand
  Assessor   evidence vs demand → ranked gaps
  Verifier   plain code: commits since start, files exist, allow-listed tests pass, deploy URL is live
  Posts      LinkedIn post draft for every verified task (drafts only, never posted)
  Planner    top gap + your hours → one project or mini-course with machine-checkable "done" criteria
  Articles   a "read first" primer for that task; further-reading links kept only if they're live
  Learning   courses, certifications, exams ranked by impact (cert demand counted from real postings)
  Jobs       fit score + verdict per posting, tailored application kit, tracker (never applies for you)
  News       AI news from a few trusted feeds, filtered to your gaps, one line on why it matters
  Advisor    today's note; also the chat you talk to
        │
        ▼
UI: Now · Jobs · Chat · Tracker      MCP server: ask from Claude Code / Cursor / Codex
```

Job postings come from two sources: public job-board APIs (Greenhouse, Lever, Ashby) and the latest run of
[career-site-scraper](../career-site-scraper), my Playwright scraper that onboards any company's career page by
clicking through it once. `uv run sidequest scrape-careers` runs it headless; the daily flow reads its export.

Design notes and the eval plan are in [docs/DESIGN.md](docs/DESIGN.md).

## Run it

```bash
# backend (Python 3.12, uv)
cd backend
uv sync
uv run sidequest serve          # API on http://127.0.0.1:8765

# web UI
cd web && npm install && npm run dev   # http://localhost:3000
```

Run the agents once without the UI: `uv run sidequest daily` (add `--skip evidence market` to re-plan only).

## Models

Set the provider in `~/.sidequest/config.json` (or the `SIDEQUEST_PROVIDER` env var):

| provider | what it uses | needs |
|---|---|---|
| `anthropic` (default) | `claude-opus-5-5` via the Anthropic SDK, JSON-schema structured output, server-side refusal fallback | `ANTHROPIC_API_KEY` |
| `claude_cli` | your Claude subscription through `claude -p` (no session files written) | Claude Code logged in |
| `ollama` | local models, fully offline | `ollama serve` |
| `agy` | Antigravity CLI models (Gemini, or its Claude/GPT quota), run sandboxed in plan mode | `agy` logged in |

You can override the provider per agent, e.g. `"agents": {"market": {"provider": "ollama", "model": "qwen2.5:14b"}}`.

Other settings: `repo_roots`, `session_roots`, `evidence_days`, `job_boards`, `max_postings` (defaults in `backend/src/sidequest/config.py`).

## Connect your coding agent (MCP)

```bash
claude mcp add sidequest -- uv --directory ~/workplace/sidequest/backend run sidequest mcp
```

Tools: `get_current_task`, `get_reading`, `log_progress`, `submit_for_verification`, `get_skill_gaps`,
`get_job_matches`, `get_learning_plan`, `ask_advisor`.

## Community: Reddit and Telegram (optional)

Sidequest reads what practitioners say (courses worth it, real salaries, interview experiences, recurring
questions, job leads) through the platforms' **official APIs**. Nothing is scraped from logged-in pages.

**Reddit** (free for personal use):
1. Go to https://www.reddit.com/prefs/apps → "create another app" → type **script**, any name, redirect `http://localhost`.
2. Put these in `~/.sidequest/.env` (outside the repo, one `KEY=value` per line):
   `REDDIT_CLIENT_ID`, `REDDIT_CLIENT_SECRET`, `REDDIT_USERNAME`, `REDDIT_PASSWORD`.

**Telegram:**
1. Get `api_id` and `api_hash` at https://my.telegram.org → API development tools; add them to `~/.sidequest/.env` as `TELEGRAM_API_ID`, `TELEGRAM_API_HASH`.
2. Log in once yourself (it asks for your phone number and the code Telegram sends):
   `cd backend && uv run python -m sidequest.agents.community telegram-login`
3. List the channels/groups to read in `~/.sidequest/config.json`: `"community": {"telegram": ["channel_username", ...]}`.

Either source is skipped (with a note in the run log) until it is set up.

## Run it every morning (opt-in)

`./scripts/install-schedule.sh` installs a launchd job that runs the daily flow at 07:00 (it spends model quota
daily). `./scripts/install-schedule.sh remove` takes it out.

## Privacy and safety

- Everything is stored locally in `~/.sidequest/sidequest.db`. The only data sent out is the evidence digests (your commit messages, README openings and the first lines of your agent prompts) and the job posts, which go to whichever model provider you pick. Use `ollama` to keep everything on the machine.
- The Verifier never runs model-written commands as given. A command must exactly match a fixed allow-list (`uv run pytest`, `npm run build`, …) and runs only inside your repo roots. URL checks reach public addresses only.
- The API binds to 127.0.0.1, rejects other Host headers, and accepts writes only from the local UI.

## Tests

```bash
cd backend && uv run pytest
```
