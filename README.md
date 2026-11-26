# Sidequest

Tell it your background and the jobs you want. Sidequest builds a plan that fits your hours, gives you one block of
study a day with the exact link, and counts a skill as proven only after you pass an applied question graded against a
rubric you can read. It works for any role. It runs on your own computer and your own AI account.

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
git clone <this repo> && cd sidequest
uv run sidequest
```

Your browser opens on a private local address. First run asks you to pick the AI, then paste your background and one to
five job postings (paste the text; LinkedIn, Naukri and Indeed block fetching). Everything is stored in `~/.sidequest`
and prompts go only to the AI you chose.

## How it stays honest

- Code decides, the AI explains: ordering, scheduling, feasibility and proof labels are plain code. The AI extracts requirements and grades answers against a visible rubric.
- Every resource link is fetched and checked before it reaches your plan; when no good free resource exists the module says so and lets you add your own.
- Pasted postings, web pages and community posts are treated as untrusted text. Providers run with no tools in an empty folder with a scrubbed environment, and a startup check refuses a provider that can read your files.
- Reddit and Telegram are optional and read-only. Their text is processed by plain code and never given to an AI. Community signals inform you; only official sources can change your plan.

## Develop

```bash
uv run pytest                 # backend tests
cd ui && npm ci && npm test   # UI tests
cd ui && npm run build        # rebuilds src/sidequest/static
```

Design notes live in [docs/ARCHITECTURE_V2.md](docs/ARCHITECTURE_V2.md). The earlier version is kept, frozen, under `v1/`.
