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
    status: Literal["outline", "generating", "ready", "failed"] = "outline"
    error: str = ""


# ---------- plan ----------
class Feasibility(BaseModel):
    needed_hours: float = Field(description="Hours for must-have modules")
    available_hours: float = Field(description="hours_per_week x weeks to deadline")
    fits: bool
    options: list[str] = Field(default_factory=list, description="e.g. 'extend deadline to 2027-04-01', 'add 3 h/week', 'drop nice-to-haves'")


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


# ---------- proof ----------
class CriterionResult(BaseModel):
    criterion_id: str
    met: bool
    note: str = ""


class Attempt(BaseModel):
    id: str
    block_id: str
    answer: str
    results: list[CriterionResult]
    passed: bool
    feedback: str
    model: str = ""
    created_at: datetime


class Weakness(BaseModel):
    id: str
    skill_id: str
    text: str = Field(description="The missed criterion in plain words")
    block_id: str
    open: bool = True
    created_at: datetime


# ---------- background jobs and UI views ----------
class Job(BaseModel):
    id: str
    kind: Literal["onboard", "plan", "generate_module", "grade", "hint"]
    status: Literal["queued", "running", "paused", "done", "failed"] = "queued"
    step: str = ""
    progress: float = 0.0
    error: str = ""
    payload: dict = Field(default_factory=dict)
    result: dict = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime


class ProbeResult(BaseModel):
    name: Literal["claude_cli", "gemini_cli", "openai_compat"]
    installed: bool
    version: str = ""
    isolation_ok: bool = False
    detail: str = ""


class ProviderConfig(BaseModel):
    name: Literal["claude_cli", "gemini_cli", "openai_compat"]
    model: str = ""
    base_url: str = Field("", description="openai_compat only, e.g. http://127.0.0.1:11434/v1 for Ollama")
    api_key_env: str = Field("", description="Name of the env var holding the key; keys are never stored in the DB")


class TodayCard(BaseModel):
    block: Block
    module_title: str
    resource_title: str
    why: str = Field(description="e.g. 'Asked by 3 of your 4 saved postings'")
    done_when: str = Field(description="e.g. 'Answer one scenario question that meets 3 criteria'")
    proof_label: ProofStatus


class SearchHit(BaseModel):
    title: str
    url: str
    snippet: str = ""
