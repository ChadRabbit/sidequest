"""Sidequest v2 data contract. Every module and the UI (via OpenAPI) use these models; change them only here."""

from __future__ import annotations

from datetime import date, datetime
from enum import IntEnum
from typing import Literal

from pydantic import BaseModel, Field


class Level(IntEnum):
    NEW = 0
    FAMILIAR = 1
    CONFIDENT = 2


ProofStatus = Literal["self_assessed", "self_check", "defended", "artifact_backed"]
Seniority = Literal["entry", "mid", "senior"]
WorkKind = Literal["learn", "build", "apply", "interview"]


# ---------- profile and target ----------
class Profile(BaseModel):
    background_text: str = Field(description="Resume or short background as the user gave it")
    clean_text: str = Field("", description="background_text with contact details stripped; the only text sent to models")
    role: str = Field(description="Target role in the user's own words")
    seniority: Seniority = "mid"
    region: str = Field("", description="City/country or 'remote'")
    hours_per_week: float = 6.0
    deadline: date | None = Field(None, description="Defaults to today + 12 weeks when not given")
    weekly_mix: dict[WorkKind, float] = Field(default_factory=lambda: {"learn": 0.6, "build": 0.3, "apply": 0.1, "interview": 0.0})
    created_at: datetime | None = None


class Requirement(BaseModel):
    skill_id: str = Field(description="Canonical slug from the per-plan canonicaliser")
    name: str
    kind: Literal["must", "nice"]
    category: Literal["skill", "tool", "certification", "license", "experience", "soft"] = "skill"
    quote: str = Field("", description="Short verbatim snippet from the posting that states it")


class Posting(BaseModel):
    id: str
    source: Literal["pasted", "market"] = "pasted"
    url: str = ""
    title: str = ""
    company: str = ""
    text: str
    requirements: list[Requirement] = Field(default_factory=list)


class Skill(BaseModel):
    id: str = Field(description="lowercase slug, e.g. 'sql', 'stakeholder-management', 'gst-compliance'")
    name: str
    aliases: list[str] = Field(default_factory=list)


class SkillState(BaseModel):
    skill_id: str
    name: str
    level: Level = Level.NEW
    status: ProofStatus = "self_assessed"
    evidence: list[str] = Field(default_factory=list, description="Human-readable notes: 'resume: 3 yrs SQL', 'block b12 passed'")


class Gap(BaseModel):
    skill_id: str
    name: str
    current: Level
    target: Level
    must: bool
    category: str = "skill"
    posting_count: int = Field(description="Pasted postings that ask for it")
    total_postings: int


# ---------- resources, modules, blocks ----------
class Section(BaseModel):
    title: str
    anchor_url: str = Field(description="Deep link (anchor, page, chapter, timestamp) or the resource URL")
    words: int = 0
    minutes: float = 0
    text: str = Field("", description="Readable text of this section (stored, used for concepts and rubrics)")


class Resource(BaseModel):
    id: str
    title: str
    publisher: str = ""
    url: str = ""
    kind: Literal["docs", "course", "book", "video", "exam_guide", "article", "practice", "pdf", "user_text"] = "docs"
    origin: Literal["pack", "catalog", "search", "index", "user", "posting_cert"] = "search"
    live: bool = False
    readable: bool = False
    words: int = 0
    duration_minutes: float = 0
    duration_measured: bool = False
    sections: list[Section] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list, description="skill_ids it covers")
    region_note: str = ""
    checked_at: datetime | None = None


class Criterion(BaseModel):
    id: str
    text: str = Field(description="One observable thing a passing answer must do, e.g. 'names a trade-off between X and Y'")
    must: bool = True


class Rubric(BaseModel):
    criteria: list[Criterion]
    pass_rule: Literal["all_must"] = "all_must"
    version: int = 1


class Block(BaseModel):
    id: str
    module_id: str
    seq: int
    title: str
    url: str
    minutes: float = Field(description="20-45")
    minutes_measured: bool = False
    concepts: list[str] = Field(default_factory=list)
    prompt: str = Field(description="Applied scenario or decision question, never recall trivia")
    rubric: Rubric
    worked_example: str = Field("", description="Shown after 2 failed attempts")
    drill_prompt: str = Field("", description="Smaller drill shown after the worked example")
    grounded: bool = Field(description="True when concepts/rubric come from readable source text -> passing = Defended; else Self-check")
    kind: WorkKind = "learn"
    status: Literal["todo", "in_progress", "passed", "deferred"] = "todo"
    attempts: int = 0
    escape_stage: Literal[0, 1, 2] = 0


class Module(BaseModel):
    id: str
    title: str
    resource_id: str
    skills: list[str]
    reaches: Level = Level.FAMILIAR
    hours: float
    hours_measured: bool = False
    depends_on: list[str] = Field(default_factory=list, description="module ids")
    must: bool = True
    category: str = Field("skill", description="Gap category it closes: skill/tool/certification/license/...; planner orders skills before certifications")
    posting_count: int = Field(0, description="How many target postings ask for its skills; planner tie-break")
    status: Literal["outline", "generating", "ready", "failed"] = "outline"
    error: str = ""


# ---------- plan ----------
class FeasibilityAction(BaseModel):
    choice: Literal["extend", "add_hours", "narrow"]
    value: str = Field("", description="ISO date for extend, hours/week for add_hours, empty for narrow")
    label: str = Field(description="Plain button text, e.g. 'Move deadline to 1 Apr 2027'")


class Feasibility(BaseModel):
    needed_hours: float = Field(description="Hours for must-have modules")
    available_hours: float = Field(description="hours_per_week x weeks to deadline")
    fits: bool
    options: list[str] = Field(default_factory=list, description="e.g. 'extend deadline to 2027-04-01', 'add 3 h/week', 'drop nice-to-haves'")
    actions: list[FeasibilityAction] = Field(default_factory=list, description="Structured form of options; the UI uses only this")


class Sprint(BaseModel):
    index: int
    start: date
    end: date
    module_ids: list[str]
    block_ids: list[str] = Field(default_factory=list)
    locked: bool = False


class Plan(BaseModel):
    version: int
    created_at: datetime
    reason: str
    module_order: list[str]
    sprints: list[Sprint]
    feasibility: Feasibility
    provisional: bool = Field(False, description="True while only the highest-priority skills are planned; the rest is still being found")


# ---------- proof ----------
class CriterionResult(BaseModel):
    criterion_id: str
    met: bool
    note: str = ""
    text: str = Field("", description="Criterion text, filled when the attempt is stored so the UI never shows ids")


class Attempt(BaseModel):
    id: str
    block_id: str
    answer: str
    results: list[CriterionResult]
    passed: bool
    feedback: str
    model: str = ""
    created_at: datetime
    block_title: str = ""


class Weakness(BaseModel):
    id: str
    skill_id: str
    text: str = Field(description="The missed criterion in plain words")
    block_id: str
    open: bool = True
    created_at: datetime
    skill_name: str = ""
    block_title: str = ""


# ---------- background jobs and UI views ----------
class Job(BaseModel):
    id: str
    kind: Literal[
        "onboard",
        "plan",
        "generate_module",
        "grade",
        "hint",
        "testout",
        "watch",
        "positioning",
        "add_posting",
        "explore",
        "plan_rest",
        "skill_test_step",
        "skill_test_finish",
    ]
    status: Literal["queued", "running", "paused", "done", "failed", "cancelled"] = "queued"
    step: str = ""
    progress: float = 0.0
    error: str = ""
    payload: dict = Field(default_factory=dict)
    result: dict = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime


class ProbeResult(BaseModel):
    name: Literal["claude_cli", "gemini_cli", "openai_compat", "codex_cli", "agy", "anthropic"]
    installed: bool
    version: str = ""
    isolation_ok: bool = False
    detail: str = Field("", description="Technical detail; shown only under 'Technical details'")
    status: Literal["ready", "needs_setup", "not_installed", "blocked"] = "not_installed"
    label: str = Field("", description="Friendly name, e.g. 'Claude Code', 'Ollama (free, local)'")
    hint: str = Field("", description="One plain next step, e.g. 'Not signed in. Run `gemini` once in a terminal, then Re-check.'")


class ProviderConfig(BaseModel):
    name: Literal["claude_cli", "gemini_cli", "openai_compat", "codex_cli", "agy", "anthropic"]
    model: str = ""
    base_url: str = Field("", description="openai_compat only, e.g. http://127.0.0.1:11434/v1 for Ollama")
    api_key_env: str = Field("", description="Name of the env var holding the key; keys are never stored in the DB")


class TodayCard(BaseModel):
    block: Block
    module_title: str
    resource_title: str
    why: str = Field(description="e.g. 'Asked by 3 of your 4 target jobs'")
    done_when: str = Field(description="e.g. 'Answer one scenario question that meets 3 criteria'")
    proof_label: ProofStatus


class SearchHit(BaseModel):
    title: str
    url: str
    snippet: str = ""


# ---------- v2.5: posting decoder, progress ----------
class DecodedRequirement(BaseModel):
    requirement: Requirement
    quote_verified: bool
    level: Level
    proof: ProofStatus
    gap_type: Literal["met", "studyable", "unproven_claim", "gate"]
    module_ids: list[str] = Field(default_factory=list, description="Plan modules that cover it")
    mirror_phrase: str = Field("", description="Exact posting phrase to use, only when proof is self_check or better")


class DecodedPosting(BaseModel):
    posting_id: str
    title: str
    company: str
    match_line: str = Field(description="e.g. 'Must-haves: 3 defended / 4 in your plan / 9 total; still needed: CPC'")
    must_total: int
    must_defended: int
    must_in_plan: int
    gates: list[str] = Field(default_factory=list)
    items: list[DecodedRequirement]


class ProgressPoint(BaseModel):
    week_start: date
    blocks_passed: int
    hours: float
    skills_by_proof: dict[str, int] = Field(description="counts per ProofStatus")
    posting_fit: dict[str, int] = Field(default_factory=dict, description="posting_id -> must-haves defended")


# ---------- v2.5: field watch ----------
SourceKind = Literal["page_diff", "github_releases", "registry", "vendor_rss", "saved_posting", "hn", "reddit", "telegram_public", "telegram_login", "rss", "youtube"]


class WatchSource(BaseModel):
    id: str
    kind: SourceKind
    tier: Literal["official", "community"]
    target: str = Field(description="URL, feed URL, 'owner/repo', 'pypi:pkg', subreddit name, channel name, or HN query")
    label: str = ""
    plan_entity: str = Field("", description="module/resource/skill id this source is pinned to, if any")
    enabled: bool = True
    proposed_by: Literal["system", "user"] = "system"
    last_checked: datetime | None = None
    state: dict = Field(default_factory=dict, description="etag, last item ids, last outline hash, etc.")


class WatchItem(BaseModel):
    id: str = Field(description="sha256 of canonical_url or source+native id")
    source_id: str
    platform: str = Field(description="e.g. 'reddit', 'hn', 'telegram', 'github', 'official'")
    author: str = ""
    url: str
    canonical_url: str = Field("", description="outbound link it points to, normalised; else url")
    title: str = ""
    text: str = Field("", description="Never sent to a model when platform == 'reddit'")
    score: int = 0
    simhash: str = ""
    published_at: datetime | None = None
    fetched_at: datetime


class Signal(BaseModel):
    id: str
    item_ids: list[str]
    target_kind: Literal["module", "resource", "tool", "cert", "skill"]
    target_id: str
    event: Literal["retired", "deprecated", "major_release", "minor_release", "superseded", "endorsement", "warning", "posting_closed", "dead_link", "new_requirement"]
    tier: Literal["official", "community"]
    independent_sources: int
    platforms: list[str] = Field(default_factory=list)
    first_seen: datetime
    last_seen: datetime
    agree: int = 0
    disagree: int = 0
    summary: str = Field("", description="one plain sentence; never copied from Reddit text")
    alternative_resource_id: str = ""


class Proposal(BaseModel):
    id: str
    signal_id: str
    impact: Literal["hard", "replaces", "integrates", "fyi"]
    title: str
    plan_effect: str = Field(description="e.g. '+15 min pushes Module 4 back a day' or 'Swap Module 5 resource'")
    status: Literal["open", "accepted", "declined", "snoozed"] = "open"
    available_from: date = Field(description="sprint boundary when it may be applied; today for hard")
    created_at: datetime


class WeeklyBrief(BaseModel):
    week_start: date
    items: list[Proposal] = Field(default_factory=list, description="0-3")
    radar: list[Signal] = Field(default_factory=list, description="uncorroborated community signals")
    message: str = Field("", description="e.g. 'Nothing changed this week that affects your plan'")
    llm_calls: int = 0


# ---------- Increment 1: jobs and outcomes ----------
class Application(BaseModel):
    id: str
    posting_id: str
    status: Literal["saved", "applied", "screen", "interview", "offer", "rejected", "withdrawn"] = "saved"
    applied_on: date | None = None
    updated_on: date | None = None
    notes: str = ""
    topics: list[str] = Field(default_factory=list, description="what came up in screens/interviews")


class Advisory(BaseModel):
    id: str
    text: str
    action: Literal["swap_blocks_to_positioning", "add_interview_prep", "review_targets", "none"] = "none"
    created_at: datetime
    dismissed: bool = False


class PositioningKit(BaseModel):
    posting_id: str
    resume_bullets: list[str] = Field(description="Only from defended / artifact_backed proof")
    talking_points: list[str]
    words_to_use: list[str]


# ---------- UX v3: home summary and unified target jobs ----------
class UpNext(BaseModel):
    block_id: str
    title: str
    module_title: str
    minutes: float


class WeekStrip(BaseModel):
    sprint_index: int = Field(description="1-based, for display")
    sprint_count: int
    start: date
    end: date
    blocks_done: int
    blocks_total: int
    minutes_done: float
    minutes_planned: float
    next_boundary: date = Field(description="Day queued updates apply (end + 1 day)")


class HomeSummary(BaseModel):
    goal: str = ""
    provider_label: str = Field("", description="e.g. 'Ollama · qwen2.5:14b', 'Claude Code'")
    week: WeekStrip | None = None
    must_proven: int = Field(0, description="Unique must-have skills across target postings at self_check or better")
    must_total: int = 0
    open_updates: int = Field(0, description="Open proposals the user has not decided")
    queued_updates: int = Field(0, description="Accepted proposals waiting for next_boundary")
    preparing: int = Field(0, description="Modules in the current sprint still generating")
    up_next: list[UpNext] = Field(default_factory=list, description="Next 2 unpassed blocks after the Today pick")
    streak_days: int = Field(0, description="Consecutive days with at least one graded attempt")


class TargetJob(BaseModel):
    posting_id: str
    title: str
    company: str = ""
    url: str = ""
    status: Literal["decoding", "ready", "failed"] = "ready"
    decoded: DecodedPosting | None = None
    application: Application | None = None
    has_kit: bool = False
    added_at: datetime | None = None


# ---------- explore: directions for users with no target job yet ----------
class Direction(BaseModel):
    role: str
    seniority: Literal["entry", "mid", "senior"] = "mid"
    why_it_fits: str = Field(description="1-2 sentences tied to the user's background")
    day_to_day: str = Field(description="One sentence")
    typical_skills: list[str] = Field(description="5-8 short skill names", min_length=5, max_length=8)
    sample_posting: str = Field(description="Realistic 'Required: ... Preferred: ...' posting, 80-160 words, no company names")


class ExploreRequest(BaseModel):
    background_text: str
    region: str = ""
    interests: str = ""
