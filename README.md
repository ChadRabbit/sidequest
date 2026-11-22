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
  Planner    top gap + your hours → one project or mini-course with machine-checkable "done" criteria
  Advisor    today's note; also the chat you talk to
        │
        ▼
UI with three views: Now · Chat · Tracker      MCP server: ask from Claude Code / Cursor / Codex
```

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

You can override the provider per agent, e.g. `"agents": {"market": {"provider": "ollama", "model": "qwen2.5:14b"}}`.

Other settings: `repo_roots`, `session_roots`, `evidence_days`, `job_boards`, `max_postings` (defaults in `backend/src/sidequest/config.py`).

## Connect your coding agent (MCP)

```bash
claude mcp add sidequest -- uv --directory ~/workplace/sidequest/backend run sidequest mcp
```

Tools: `get_current_task`, `log_progress`, `submit_for_verification`, `get_skill_gaps`, `ask_advisor`.

## Privacy and safety

- Everything is stored locally in `~/.sidequest/sidequest.db`. The only data sent out is the evidence digests (your commit messages, README openings and the first lines of your agent prompts) and the job posts, which go to whichever model provider you pick. Use `ollama` to keep everything on the machine.
- The Verifier never runs model-written commands as given. A command must exactly match a fixed allow-list (`uv run pytest`, `npm run build`, …) and runs only inside your repo roots. URL checks reach public addresses only.
- The API binds to 127.0.0.1, rejects other Host headers, and accepts writes only from the local UI.

## Tests

```bash
cd backend && uv run pytest
```
