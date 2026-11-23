# Preparation strategy engine

Question it answers: *given my goal, deadline, free hours and what I can already prove, what is the fastest path to being hireable, and am I on track?*

Rule (same as the Verifier): **code decides, the LLM explains.** Choosing and ordering what to study is an optimisation in plain Python, so it can be tested. The LLM writes the explanations, quizzes and summaries.

## 1. Inputs
| Input | From |
|---|---|
| Goal: role, deadline, hours/week, budget | onboarding (`kv.goal`; add `budget_inr` and `prefers`: video/reading/hands-on) |
| What they can prove, per skill | `skills` (evidence levels) |
| What the market wants, weighted | `gaps` (demand × distance), `postings.skills` (certifications per posting) |
| What practitioners say | `community_facts` (course and cert sentiment, interview notes) |
| Real free time | goal.hours_per_week (calendar later) |

## 2. Resource catalog (`prep_resources`)
One row per thing you can learn from: `course | certification | exam | book | docs | video | practice | project | mock_interview`.
Fields: title, provider, url (verified live, re-checked weekly), skills covered (canonical skill names, with a 0-1 weight each), level (intro/intermediate/advanced), hours, cost and currency, format, prerequisites (other resource ids), quality signals (community positive/negative counts, mentions), last_checked.
Filled from:
- a **seed file** `backend/src/sidequest/data/catalog_seed.yaml` (hand-checked official resources: AWS/GCP/Azure/Databricks/Kubernetes exam guides with domain weights, Anthropic/OpenAI docs and courses, DeepLearning.AI short courses, fast.ai, MIT OCW, system-design primers),
- **community mentions** (a resource named in Reddit/Telegram becomes a candidate, kept only if its URL checks live),
- the **LLM** only as a fallback for gaps with no catalog coverage. Its suggestions go in as `unverified` until the URL check passes.

## 3. Strategy optimiser (plain code, testable)
1. Coverage need per gap skill = `priority × (target_level − current_level)`, where the target is `working` for most skills and `strong` for the top 3.
2. Resource value = Σ over skills of `need(skill) × weight(resource, skill)` × quality(resource), divided by its hours. Quality = 1 + 0.15 × (positive − negative), clamped to 0.5–1.5. Certifications get a bonus only in proportion to how many postings name them, so certs aren't pushed when the market doesn't ask for them.
3. Greedy knapsack on value with the hours budget = `hours_per_week × weeks_to_deadline × 0.8` (20% slack) and the money budget, respecting prerequisites (a topological order over the prerequisite graph).
4. Lay the picks out into **milestones** (every 2-4 weeks, each ends with a project or exam that the Verifier can check) and **weekly sprints** that fill hours_per_week. Projects from the Planner slot in as milestone capstones.
5. Output `prep_plan` (version, created_at, milestones json, weekly json, rationale_md by LLM). Re-planning creates a new version, so the history of plans is kept.

## 4. Tracking (what counts as progress)
`prep_progress` events per resource: `started | hours | quiz | finished | certificate | dropped`.
- **Manual:** tick done, log hours.
- **Automatic:**
  - Quiz scores: the LLM writes 5 questions from the resource's topics or the read-first article; a short-answer rubric grades them; ≥ 70% passes.
  - Certificates: a Credly or provider URL, kept if it checks live.
  - Course repos: commits detected by the Evidence agent.
  - Mock-interview scores: later, voice.
- A skill level in `skills` rises only from **evidence**: a passed quiz takes it to exposure, a verified project to working, a passed cert or exam to working for the covered skills. Self-ticks alone never move the skill graph.
- **Spaced repetition:** each passed quiz question becomes a review card scheduled with a simple FSRS-style interval (1, 3, 7, 16, 35 days; reset on a miss). Due cards show on "Now".

## 5. Readiness and adaptation
- **Readiness for the target role** = Σ over market-demanded skills of `demand × level_score/3`, normalised to 0-100, plus mock-interview performance once it exists. The trend gives a projected date to reach 80.
- **Weekly review (Sunday):** planned vs actual hours give velocity. If velocity is under 70%, cut the lowest-value items and push the deadline estimate; if a quiz failed, add a remediation resource; if new market data moved the gaps, re-plan.
- The daily note always says: this week's 1-3 items, any due review cards, and readiness with its trend.

## 6. How we know it works (evals)
- Plan feasibility: hours fit the budget, prerequisites respected, no dead links (deterministic).
- Coverage: the share of top-gap need covered by the plan.
- Recommendation quality: the dismiss rate per resource and per source (the feedback loop).
- Outcome: readiness gained per 10 hours spent, which compares plans over time.

## 7. Build order
1. `prep` backend module: catalog + seed file + optimiser + plan versions + readiness.
2. `quiz` backend module: quizzes, grading, review cards, progress events.
3. UI: on Now, "this week" + due cards; in Tracker, the roadmap (milestones) + a readiness gauge + the progress log.
