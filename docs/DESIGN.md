# Sidequest: design (v0.1)

**One line:** other tools tell you what to learn. Sidequest reads what you actually built, compares it with what employers ask for, assigns one project that fits your free time, and checks that you shipped it.

User #1 is the author (pivoting from SDE to FDE / AI engineer). Everything runs locally on one Mac. Multi-user hosting comes later; nothing in the design blocks it.

## Product surface

The UI shows only three things:

| View | What it shows |
|---|---|
| **Now** | The one active task (project or mini-course): brief, why it was picked (which gap, which job posts), the definition of done, and its status |
| **Chat** | Talk to the Advisor: questions, "too hard", "I only have 2 hours", change the goal |
| **Tracker** | Done (verified), in progress, pending; the skill graph next to it |

Onboarding happens once: upload a resume → the Advisor asks 5–8 assessment questions → the user states a goal (target role, hours per week) → the first plan arrives.

## Fixed flow (no free-form agent chatter)

The Advisor is the orchestrator. It runs agents in a fixed order. Each agent takes typed input and returns typed (Pydantic) output, and every run is logged in `runs`.

```
daily (or `sidequest daily`)
  1. Evidence agent   repos (git log, languages, tests, CI) + Claude Code sessions
                      (~/.claude/projects/*.jsonl) → evidence items → skill claims
  2. Market agent     public job boards (Greenhouse / Lever / Ashby APIs) for the target role
                      → postings → skills demanded, weighted by frequency
  3. Assessor         skill graph (evidence) vs market demand → ranked gaps
  4. Verifier         for every open task: run its checks (commits after start, tests pass,
                      URL live, files exist) → mark verified / still open
  5. Planner          if no active task: top gap + hours available → one task brief
                      (project or mini-course) with machine-checkable "done" criteria
  6. Advisor          writes the daily note shown on "Now"
on demand
  Chat                Advisor answers with the profile, skill graph, gaps and tracker in context
  Onboarding          resume → profile → questions → answers → goal → first daily run
```

Why fixed: each stage can be tested and evaluated alone, and failures are visible in `runs`. "Agents" here means LLM-backed stages with a clear contract, not a group chat.

## Connect any agent (MCP)

`sidequest mcp` starts an MCP server (stdio). Tools:
- `get_current_task`: the active brief and its done criteria
- `log_progress(note)`: append a progress note to the active task
- `submit_for_verification(repo_path?, url?)`: run the Verifier now
- `get_skill_gaps`: the ranked gaps
- `ask_advisor(question)`: one chat turn

Claude Code, Cursor, Codex or any MCP client can then ask "what should I build today?" from inside the editor.

## Models

There is one interface, `LLM.structured(system, prompt, schema)` and `LLM.chat(system, messages)`, with three providers:
- `anthropic` (default): `claude-opus-5-5` through the Anthropic SDK, using JSON-schema structured output and the server-side refusal fallback.
- `ollama`: local models; JSON schema goes through `format`.
- `claude_cli`: shells out to `claude -p` so local development can run on a Claude subscription without an API key.

The model can be changed per agent in config.

## Data

Data is stored in SQLite at `~/.sidequest/sidequest.db`. Every table keeps its raw JSON alongside typed columns, so a parser change can be replayed without re-collecting.

`profile`, `qa`, `goal`, `evidence`, `skills`, `postings`, `gaps`, `tasks`, `task_events`, `chat`, `runs`.

## Evals (the part that makes it engineering)

1. **Skill inference:** a hand-labelled set: for N repos and sessions, "does this show skill X at level Y?". Track precision and recall per skill.
2. **Market extraction:** 30 postings labelled by hand with their required skills. Measure F1.
3. **Verifier:** fixture repos that do and don't meet the done criteria, so the Verifier's verdicts can be checked against known answers.
4. **Planner:** the rubric checks that every brief has testable done criteria, fits the stated hours, and targets the top gap.

## Not in v0.1

Multi-user accounts, hosted deploy, calendar integration (hours per week come from onboarding for now), LinkedIn post drafting, and the news filter.
