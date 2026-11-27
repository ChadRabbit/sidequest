# Sidequest v2 architecture (v2.5)

## Promise
"Clone it, run one command, and it uses the AI subscription you already have. Tell it your background and the jobs you want; for any role it builds a plan that fits your hours, gives you one block of work a day with the exact link, and nothing counts as done until you can defend it."

## Who it is for
Anyone upskilling or job hunting, for **any role**: students, career switchers, professionals aiming up, people returning to work. Tech audience first (they can clone a repo), but nothing in the logic may assume the user codes, targets tech, or lives in one country. No hand-made content is required for a role to work.

## Decisions fixed by the owner
- Users clone the public GitHub repo and run it locally on their **own AI subscription** (Claude Code, Antigravity, or Codex CLI; Gemini CLI is deprecated and only kept for old saved configs), or an API key, or local Ollama. Nobody pays for anyone else's calls.
- Public GitHub; Cloudflare Pages hosts the landing page, docs and the public market snapshots.
- v1 stays in the repo under `v1/`, frozen. v2 is a new layout beside it.

## Principles
1. One plan, one block of work at a time.
2. Code decides; the LLM extracts, explains and grades against rubrics shown to the user.
3. Every number shows its source and raw count.
4. Done means defended, with honest labels: Self-assessed -> Self-check -> Defended -> Artifact-backed.
5. The jobs the user pasted and their real outcomes steer the plan more than market averages.
6. Works for any role with zero curated content; curated packs only raise quality.
7. All data stays on the user's machine; prompts go only to the provider the user chose, through their own account.

## System
```
v1/                frozen v1 (backend + web), not imported by v2
src/sidequest/     Python package (FastAPI, SQLite in ~/.sidequest, single local process)
  models.py        Pydantic models = the single contract; OpenAPI -> TS types for the UI
  providers/       claude_cli, agy (Antigravity, no search), codex_cli, anthropic, openai_compat (Ollama/OpenAI/OpenRouter); gemini_cli legacy only; all tool-less for untrusted text
  fetch/           polite fetcher (robots, spacing, cache, SSRF guard, challenge stop) + readable-text and structure extraction
  profile/         resume parsing, skill chips
  targets/         pasted postings + optional local market fetch -> requirements
  tracks/          track generator: discovery -> fetch -> modules -> blocks -> rubrics
  planner/         deterministic: order, sprints, feasibility gate, Today selection   (no LLM, no network)
  proof/           checks, defenses, grading, weakness tags, 2-fail escape
  outcomes/        applications, advisory cards
  mcp.py           MCP server so the user's own agent can read and drive the plan
ui/                Vite + React + TypeScript SPA, built and served by the local server
packs/             optional reviewed tracks (YAML), contributed by PR
pipeline/          later: GitHub Actions weekly market snapshots -> Cloudflare Pages
evals/             personas, grader calibration, track quality
```
Start: `uv run sidequest` from the clone (cross-platform; the UI ships prebuilt in `src/sidequest/static/`, so users never need Node). First run probes installed AI CLIs (version + a tiny JSON smoke test + the isolation canary) and asks which to use.

## 0. Model layer rules (from round 4)
- **Isolation:** every CLI call runs in a fresh empty temp dir with a scrubbed environment (auth variables only), tools disabled, no MCP servers, no hooks, no user/project settings or memory files, prompt over stdin then stdin closed, hard timeout with process-group kill. Each adapter must pass a **canary test** (a prompt that asks it to read a local file and call a tool) before it may receive untrusted text; failing adapters are refused.
- **Pacing:** concurrency 1 per provider, human-paced; every call cached in SQLite by (prompt_version, input_hash); known quota and auth error strings parsed per adapter -> the job pauses, is resumable, and the user can switch provider.
- **Parsing:** strip ANSI, read stdout/stderr separately, JSON inside explicit sentinels, Pydantic validation, one repair turn with only the error.
- **Batching:** one call per module produces all of its blocks, concepts, prompts and rubrics.
- **Latency:** model work runs in a background job queue with step progress streamed to the UI (SSE); no model call on a synchronous request path.
- **ToS:** only official non-interactive flags of the user's installed CLI (no token extraction); setup screen states the provider's automation terms risk; API keys and Ollama are first-class.
- **Slice 0 providers:** `claude_cli`, `gemini_cli` (free with a Google account), `openai_compat` (OpenAI, OpenRouter, Ollama, LM Studio). `codex_cli`, `agy`, `anthropic` follow in Increment 1.
- **Local server auth:** binds 127.0.0.1; a random per-launch token is set as an HttpOnly SameSite=Strict cookie when the launcher opens the browser and is required on every API route, plus trusted-host checks.

## 1. Onboarding (target: under 5 minutes, once)
- Background: paste text, or upload a PDF (server-side extraction, raw text shown for confirmation).
- Target: any role in plain words + seniority + region/remote.
- Paste 1-5 postings you want (text, or URL fetched by the local server; "paste the text" if the page can't be read).
- Hours per week; deadline defaults to 12 weeks.
- LLM extracts requirements (explicit must-haves vs nice-to-haves, including every named certification or license) from postings and claimed skills from the background, then a **per-plan canonicaliser** merges synonyms across both (a static alias table is only a hint), so transferable skills in other wording are not re-taught. Result: editable chips New / Familiar / Confident, all Self-assessed.

## 2. What the target wants
- Pasted postings are primary, even one.
- Optional market context: fetched locally from structured public job sources for the user's role and region (v1 adapters), later the public weekly snapshot. Raw counts and sources only; never triggers a re-plan.

## 3. Tracks for any role (the generator)
1. **Gaps:** requirement minus current level, must-haves first.
2. **Discovery** per gap: reviewed packs if one matches; certifications/licenses named in postings (100% must appear in the track); the built-in catalog (v1 seed); the LLM names resources (title + publisher, never trusted URLs) and a **resolver** finds real URLs via web search (the provider's own search tool, called with only a sanitised skill query and no other tools, canary-tested) and structured public indexes (Wikipedia/Wikibooks, Open Library, OpenStax, MIT OCW); the user can paste a URL, syllabus, table of contents or PDF for any gap. Region/jurisdiction is part of every query, and SEO content-mill domains are down-ranked.
3. **Fetch and read** every candidate locally: live check, readable text, structure (headings, chapters, modules, video chapters/duration). Unreadable (paywall, login, JS shell) is kept only if nothing readable covers the skill, and is marked "unreadable".
4. **Modules:** resource + skills + level reached + hours (from structure, word count, video length or declared course hours; otherwise an estimate flagged as such).
5. **Blocks (just in time):** onboarding builds only the module outline (enough for the feasibility gate) and the blocks of Sprint 1; later modules are generated in the background before they are needed, checkpointed per module in SQLite and resumable. Each module is split along its real structure (heading/chapter tree -> 1,500-2,500 word windows -> 15-20 min video slices), with duration marked measured or estimated, into 20-45 minute blocks, each with a deep link (anchor, chapter, timestamp) where possible, key concepts extracted from that section's own text, an applied prompt, and a rubric built from those concepts. Stored once, so Today is deterministic.
6. Generated tracks can be exported as a pack and contributed; a loaded reviewed pack skips generation.

## 4. Plan (deterministic)
- Modules carry explicit `depends_on` edges from the generator; the planner breaks cycles deterministically and orders topologically, then by level; 1-week sprints by hours per week.
- **Feasibility gate:** if must-have hours exceed the time available, show the trade-off before saving (extend, add hours, narrow target).
- Stability: a started block is finished; the current sprint is locked; re-plan at sprint end, on "Update plan", or on a hard signal (deadline change, "not useful", dead link, repeated interview topic). Changes mid-sprint are proposal cards. Done and in-progress work is never removed.

## 5. Today
- Time picker 20 / 45 / 90 -> 1, 1-2 or 2-4 consecutive blocks of the current module (never more than one module per sitting).
- Weekly mix (Learn / Build / Apply / Interview) set by the user, sensible defaults by profile.
- "Low energy" picks a lighter block; "Rebalance from today" clears backlog. No streaks.
- Each block card: what, why (which postings asked, n), minutes, exact link, "done when", Hint button.

## 6. Proof
- After each block: one applied prompt (a decision or scenario, not recall) graded against its rubric. Sprint end (Increment 1): a defense (scenario + up to 2 follow-ups that probe the user's own answer).
- Labels: rubric grounded in the fetched source text = **Defended**; unreadable source (objective-based rubric) = **Self-check**; linked work the user submits and defends = **Artifact-backed**.
- User answers are delimited and treated as data; grader prompt and calibration tests are frozen and versioned.
- **2-fail escape (Slice 0):** after two fails on one rubric, show a worked example, then a smaller drill; the block can be passed on the next try or deferred.
- Failed criteria become weakness tags that later blocks drill until passed.
- Export: Work & Practice Log (Markdown/HTML) for interview prep and portfolio drafting.

## 7. Jobs and outcomes (Increment 1)
Saved postings, application log, "what came up"; interview topic -> prep block for that company now, long-term weight only when repeated; advisory cards from applications at least 14 days old.

## 8. Safety
- All untrusted text (postings, pages, resumes) goes only to tool-less model calls: CLI providers run in plan/read-only/sandbox mode with tools disabled, in an empty temp directory, prompt over stdin.
- Fetcher: http(s) only, public IPs only (pinned after DNS check), redirect re-check, size and time caps, robots, per-host spacing, stop on challenge; never LinkedIn, Naukri, Indeed.
- Local server binds 127.0.0.1, trusted-host + same-origin checks on writes.
- Contact details stripped from the resume before any model call.

## 9. Evaluation
- 20 personas (tech, non-tech, regulated, non-US) with real pasted postings: feasibility; must-have coverage; 100% recall of named certifications/licenses; Self-check share <= 35% on non-tech personas; authoritative-source share; 0 cross-jurisdiction sources; synonym personas get no redundant intro modules; total hours within 2x of a human estimate and blocks within 15-60 min; link liveness.
- Rubric realism: <= 20% recall-trivia prompts; buzzword-parroting answers fail >= 90%; correct answers in different wording pass >= 85%.
- Grader calibration, frozen and authored separately from the grader: wrong, vague, AI-slop and injected answers rejected >= 90%; correct terse answers pass >= 90%; per provider.
- Planner, Today selection and feasibility are pure functions with unit tests.

## 11. Field watch, posting decoder, check-ins (v2.5, owner's core pain point)
The owner's problem statement: busy people lose track of where they stand; their free time goes into researching what to study and digging through Reddit and Telegram for courses; their schedule goes stale because fields like AI move fast and they can't tell whether an update fits into or replaces their plan; few people know what postings actually ask for. Field watch, the decoder and check-ins answer this. Round 5 (Neon, Hydrogen) shaped the rules below; both reviewers wanted Reddit and Telegram cut for legal and account risk; the owner requires them, so they stay as opt-in connectors with the safeguards listed.

### Field watch (`watch/`, Increment 1)
- **Cadence:** weekly, on app open, plus a "Check now" button; lowest job priority (onboarding, Today and grading always go first); hard budget: at most 25 prefiltered items and 3 batched LLM calls per run, zero calls when nothing changed. OS scheduling later, only if needed.
- **Official sources (may change the plan):** pinned URLs already in the plan (exam guides, docs, regulator/exam-board pages) diffed on their extracted outline only (headings, objectives, syllabus lists, dates/numbers/boilerplate stripped); GitHub release Atom feeds and package registry status (PyPI/npm) for tools in the plan; vendor changelog RSS confirmed by the user; saved postings re-checked (404/410 or "no longer accepting" text; JS shells marked "check manually").
- **Community sources (inform, never mutate the started plan):**
  - Hacker News via the Algolia API (engagement floor: 20 points).
  - **Reddit (opt-in):** official Data API with the user's own free script app, personal use, read-only, within rate limits. Reddit content is processed by plain code only (outbound links, resource names matched against the catalog and the plan, score, "outdated/waste/recommend" keyword windows) and is never sent to any AI model, which keeps clear of Reddit's AI-use terms. Engagement floor: score >= 10.
  - **Telegram (opt-in):** public channels through the public web preview, only when robots allows and the preview is enabled; channels the user joined through an optional read-only login the user performs (session file 0600 in SIDEQUEST_HOME, slow polling, never sends anything). The setup screen states the account and terms risk plainly.
  - User-added RSS/Atom feeds (newsletters, blogs, an RSS bridge), YouTube channel feeds of channels already linked in the plan (title + description only, no transcript scraping).
- **Classification:** the LLM (tool-less, data blocks) binds each relevant item to a plan entity: `(target: module | resource | tool | cert | skill, event: retired | deprecated | major_release | superseded | endorsement | warning, canonical_url, quote)`. Code dedupes by canonical URL and text SimHash; forwards and reposts count once; independence = distinct (platform, author/channel) and distinct URL.
- **Impact rules (code decides):**
  - `hard` (exam retired, API removed, posting closed, resource dead): one pinned official source, or 404/410 plus 3 independent sources -> immediate banner, user confirms.
  - `replaces` (exam/syllabus v2 -> v3, library superseded, a better course for an unstarted module): official diff, or >= 5 independent community sources across >= 2 platforms and >= 2 calendar weeks with >= 3:1 agreement, and the alternative passes discovery checks (live, readable, not a content mill) -> at most 1 proposal per sprint, at the sprint boundary, unstarted modules only.
  - `integrates` (new feature or change worth knowing for a must-have skill): official major/minor release, or >= 5 independent sources over >= 14 days -> at most 1 opt-in 15-minute briefing block per sprint, shown with its cost ("+15 min pushes Module 4 back a day").
  - Community endorsements also re-rank discovery for gaps not yet built. Everything else is `fyi`.
  - Dismissing a topic hides it for 90 days.
- **Weekly brief:** 0-3 items, off the Today screen (a quiet "Weekly brief ready" badge), each tagged `Official` or `Community n=X` with a one-line plan impact; "Nothing changed this week that affects your plan" is a valid, celebrated result. Unverified items live in a separate "Radar" list, never in the brief.

### Posting decoder (Slice 0, read-only, no extra LLM calls)
- Per pasted posting: each requirement with its code-verified quote, must/nice, and a gap type: **Studyable** (skill/tool), **Unproven claim** (you said Familiar/Confident, not yet proven), or **Gate** (years of experience, active license; never pretended to be closed by a block).
- Honest match line: "Must-haves: 3 defended / 4 in your plan / 9 total; missing license: CPC".
- "Words to use": exact verified posting phrases, offered only for skills at Self-check or above.
- Increment 1: resume bullets and interview talking points from Defended/Artifact-backed proof only, inside the Jobs tab.

### Check-ins (tracking and motivation)
- **Test out** (Increment 1, any module, any time): one applied scenario graded against that module's own rubric; passing skips the module and labels its skills by the usual rule (Defended if grounded, else Self-check).
- **"Where do I stand?"** button on the Proof view (never pushed during onboarding): runs Test out for the 3 must-have skills you rate highest.
- **Retrieval:** one quick drill from an open weakness or a module passed 2+ weeks ago may open a normal block; sprint review (Increment 1) adds a 5-10 minute retrieval step.
- **Progress** (Slice 0, inside Proof): skills moving across proof tiers, posting fit over time ("Target A: 2/9 -> 5/9 defended"), blocks passed, hours. No vanity counts.

## Build order
- **Slice 0:** layout + models; providers (claude_cli, gemini_cli, openai_compat) with isolation canary; fetcher + extraction + chunking; onboarding; track generator (outline + Sprint 1 now, rest in background); planner; Today; per-block check + 2-fail escape; Proof view; launcher with prebuilt UI and token auth; persona + grader evals; posting decoder; progress summary.
- **Increment 1:** Field watch (official sources, HN, Reddit and Telegram opt-in connectors, user RSS), Test out, sprint review retrieval, sprint-end defense, codex_cli/agy/anthropic providers, Jobs and outcomes, advisory cards, Work & Practice Log, skip challenge, MCP server, .ics.
- **Increment 2:** public market snapshots (GitHub Actions -> Cloudflare Pages), landing page.
- **Increment 3:** reviewed packs for common roles from generated tracks, community contribution flow.

## Debate log
- Round 1 and 2 (Gemini 4 Neon xhigh, Gemini 4 Hydrogen xhigh): see v2.2 notes in git history; kept: one block a day, provisional vs proven skills, honest labels, pasted postings primary, no CIs or snapshot re-plans, fixed contract between languages, user-set work mix, advisory cards, Vite SPA, no upfront test.
- Round 3: v2.2 blockers were the browser-only design (proxy SSRF, trial caps, CORS, Safari storage, key handling); the owner's decision to run locally on users' own subscriptions removes them. Still applied: block unit inside modules, 2-fail escape in Slice 0, LLM extraction of prose requirements.
- Round 4: both reviewers said start once these are in: just-in-time generation, search-based discovery instead of LLM URLs, prebuilt UI and fewer Slice 0 providers, CLI isolation flags with a canary test, per-launch localhost token, per-plan skill canonicaliser, chunking fallbacks, `depends_on` edges, and the non-tech eval checks. All applied above.
- Round 5 (field watch addition): weekly not daily, budgeted, lowest priority; official sources may change the plan, community only informs (strong thresholds for unstarted modules); 0-3 item brief off Today; decoder with gap types and honest match line in Slice 0; no upfront quiz (Test out + 'Where do I stand?' instead). Reddit and Telegram kept as opt-in by owner decision, with code-only Reddit processing and an explicit risk notice for Telegram login.
- Full transcripts: `.orchestrator/debate/`.

## UX v3 (current)
Hash routes `#/today` (home), `#/plan`, `#/jobs`, `#/settings`, `#/start`; header has an Updates drawer and Settings. The full contract is
in `.orchestrator/v2/ux-v3.md`. Weeks are Monday-anchored everywhere; the current week is fixed and Field watch changes apply only at the next boundary.

## Self-healing (model errors fix themselves where they safely can)
- **Transient provider errors** (timeouts, empty replies) are retried twice with a short pause (`providers/llm.py`). Quota and isolation failures are never retried; they pause the job and ask the user.
- **Bad JSON** gets a repair turn, then one fresh re-ask that quotes the validation error, before the step fails.
- **A failed job step** re-runs once automatically; finished model calls are cached, so only the failed call is asked again.
- **Per-skill failures** (e.g. discovery) fall back to a guided module instead of failing the plan; ungrounded questions are regenerated, then replaced by an explain-it question.
- **Bad sources** are filtered before they become blocks: news/press pages, site top menus read as lessons, download/FAQ/share sections, duplicate links; modules are fitted to their hour budget.
- **Optional integrations degrade quietly:** Reddit uses the official API when keys exist, otherwise public search through `agent-reach` if installed, otherwise it is skipped.

## Choosing the AI per job, and the Explore start
- **Per-job AI:** Settings → AI provider → "Use a different AI for some jobs". Two roles: research (finding/reading resources, requirements, field watch, directions) and assignments and grading. Unset means the main AI. `providers/routing.py`; cache keys include provider and model.
- **Explore start (no target job):** onboarding offers "Not sure yet: show me directions". One research call returns 3-5 adjacent roles with a typical posting each; choosing one feeds that posting into the normal onboarding, so skills, plan, Today and grading are unchanged. Postings are labelled as typical requirements, not live jobs.
- **Learning streak** on Today (calm wording; a missed day is never shamed).

## Plan quality and speed (late v2)
- **Resource-fit gate** (`tracks/outline.py`, task `resource_fit`, research role): one batched call rates each candidate resource 0-3 for its gap at the learner's level; rated 0 is dropped and the module falls back to a guided one. Fails open on error. Certificates are not rated.
- **Already covered**: `GET /api/plan` returns `covered` (skills the postings ask for that the person already meets); the Plan shows them collapsed.
- **Hours**: a module is capped by block time (0.75 h per section) and by the biggest level step it covers (8/12/20 h).
- **Speed**: cloud AIs take 3 calls at once (`providers/llm.py` `CLOUD_CONCURRENCY`), local models stay at 1. Per skill, web searches and candidate page fetches run side by side. Measured on Claude Haiku: one skill went from about 170 s to about 100 s; a 19-module HR plan including all discovery ran in about 18 min (about 40 min before).
- **Known**: certificates still use the exam guide as the study source; every skill any posting lists as required counts as a must-have, so scope can look large (HR persona: 19 modules, 184 h against a 40-80 h human band). Narrow it from the Plan.

## Fast start (first plan)
- With 7 or more skill gaps, the first `plan` job discovers and outlines only the top-priority skills (about two weeks of work, same priority the planner uses), schedules them, writes Sprint 1 blocks, marks the plan `provisional` and submits a `plan_rest` job.
- `plan_rest` (`service.complete_plan`) finds resources for the remaining skills (reusing anything already stored), re-runs the planner with the provisional plan as `previous` (so the current week is preserved) and clears `provisional`. Jobs interrupted by a restart are re-queued at startup and resume from the stored resources.
- Measured on Claude Haiku, HR persona with 25 gaps: week 1 ready about 2 min after Build; complete plan about 12 min in the background (before: 18+ min before anything showed).
- Plan screen: with no deadline it says "about N weeks at your pace" instead of a fit verdict; a note explains that totals grow while the rest is added.
- Must-have rule: required in 2+ postings, or at least half, or the only posting, or a credential; other skills are planned after the core.
