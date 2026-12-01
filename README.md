# Sidequest

**Stay current. Prove what you know.** Sidequest is a local-first learning tool for people who already have a job and
little time: it reads what your field is asking for, builds small weekly trails of 20 to 45 minute lessons with the exact
link, and counts a skill as proven only after you pass an applied question graded against a rubric you can read. An
adaptive 20-question Skill test finds your real gaps, and a weekly Field watch keeps the plan current without noise.
It works for any role. It runs on your own computer and your own AI account.

## What you get

- **Today**: the one screen to open each day. One block: read this (real link, 20 to 45 minutes), then answer one applied question.
- **Plan**: your weeks, the free resources behind them, and every skill with an honest label: *Self-assessed*, *Self-check*, *Defended* or *Artifact-backed*.
- **Jobs**: the postings you target, what they ask for decoded into skill gaps, a resume and interview kit built only from skills you have proven, and an application tracker.
- **Updates**: a weekly Field watch (official exam changes, dead links, new postings, optional community chatter). It can propose at most one swap and one small addition per week. **Your current week never changes**; accepted updates start next Monday.
- **Settings**: pick the AI that does the work, and choose what Field watch looks at.

## Run it

You need [uv](https://docs.astral.sh/uv/) and one AI to power it. Any of these works:

| AI | Setup |
| --- | --- |
| Claude Code | install it and sign in once (`claude`) |
| Antigravity | install it and sign in once (`agy`) |
| Codex CLI | install it and sign in once (`codex`) |
| Ollama (free, local) | `ollama pull qwen2.5:14b` (bigger models write better questions) |
| API key | Anthropic, OpenAI or OpenRouter key, pasted in Settings |

```bash
# 1. get Sidequest (clone this repo), then install it once; this also installs uv if you do not have it
git clone <this repo> && cd sidequest
./install.sh

# 2. check your setup any time (prints ok or "missing - how to fix" for each item)
sidequest doctor

# 3. start it
sidequest
```

Alternative without installing the command: `uv run sidequest` from the checkout (uv must already be installed:
`curl -LsSf https://astral.sh/uv/install.sh | sh`, or on Windows `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`).

If the browser does not open, copy the address the terminal prints (it looks like `http://127.0.0.1:4321/auth?token=...`)
into your browser. Close the terminal window to stop Sidequest; run the command again to come back, your progress is saved.

**What to expect on the first run.** Pick the AI (the app shows which ones it found and which are ready). Then either
paste your background plus one to five job postings, or choose *Not sure yet: show me directions* and Sidequest suggests
three to five roles near your background. Your first weeks appear after a few minutes; the rest of the plan keeps filling
in behind them. You can give research (finding resources) and grading (questions and scoring) different AIs in Settings,
for example a faster model for research and a stronger one for grading.

Your browser opens on a private local address. First run asks you to pick the AI, then paste your background and one to
five job postings (paste the text; LinkedIn, Naukri and Indeed block fetching). Everything is stored in `~/.sidequest`
and prompts go only to the AI you chose.

## How it stays honest

- Code decides, the AI explains: ordering, scheduling, feasibility and proof labels are plain code. The AI extracts requirements and grades answers against a visible rubric.
- Every resource link is fetched and checked before it reaches your plan; when no good free resource exists the module says so and lets you add your own.
- Pasted postings, web pages and community posts are treated as untrusted text. Providers run with no tools in an empty folder with a scrubbed environment, and a startup check refuses a provider that can read your files.
- Reddit and Telegram are optional and read-only. Their text is processed by plain code and never given to an AI. Community signals inform you; only official sources can change your plan.

## Optional: openings from company career pages

If you use [career-site-scraper](https://github.com/ChadRabbit/career-site-scraper) and have companies onboarded, point Sidequest at its folder and the market check reads those companies' current openings first (the web search still runs too):

```bash
SIDEQUEST_CAREER_SCRAPER=~/path/to/career-site-scraper sidequest
```

Refresh the lists any time with `python -m scraper scrape` in that folder. Sidequest only reads the results; it never signs in or scrapes by itself.

## Develop

```bash
uv run pytest                 # backend tests
cd ui && npm ci && npm test   # UI tests
cd ui && npm run build        # rebuilds src/sidequest/static
```

Design notes live in [docs/ARCHITECTURE_V2.md](docs/ARCHITECTURE_V2.md). The earlier version is kept, frozen, under `v1/`.
