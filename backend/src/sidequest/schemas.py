"""Typed contracts between agents. Every LLM stage returns one of these, validated."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Level = Literal["none", "exposure", "working", "strong"]
LEVEL_SCORE = {"none": 0, "exposure": 1, "working": 2, "strong": 3}


# ---------- onboarding ----------
class Profile(BaseModel):
    name: str
    headline: str = Field(description="One-line summary of who they are professionally")
    years_experience: float
    current_role: str
    skills: list[str] = Field(description="Skills stated on the resume, normalised (e.g. 'Python', 'RAG', 'Kubernetes')")
    projects: list[str] = Field(description="Notable projects, one line each")


class AssessmentQuestions(BaseModel):
    questions: list[str] = Field(description="5 to 8 short questions that test real depth, not trivia")


class Goal(BaseModel):
    target_role: str
    hours_per_week: float
    deadline: str | None = None
    notes: str = ""


# ---------- evidence ----------
class SkillClaim(BaseModel):
    skill: str = Field(description="Normalised skill name")
    level: Level
    evidence: str = Field(description="Concrete proof from the input, e.g. 'wrote retry + backoff in pod runner'")
    source_ref: str = Field(description="Repo path or session id the proof came from")


class SkillClaims(BaseModel):
    claims: list[SkillClaim]


# ---------- market ----------
class PostingSkills(BaseModel):
    must_have: list[str]
    nice_to_have: list[str]
    certifications: list[str] = Field(
        default_factory=list,
        description="Certifications or exams the posting names (e.g. 'AWS Solutions Architect Associate'); empty if none")
    seniority: str = Field(default="", description="intern / junior / mid / senior / staff+ as stated or implied")
    remote_ok: bool = Field(default=False, description="True if remote or hybrid-remote is allowed")
    comp_low: float | None = Field(default=None, description="Lowest base pay stated in the posting, as a number; null if none")
    comp_high: float | None = Field(default=None, description="Highest base pay stated; null if none")
    currency: str = Field(default="", description="ISO code of the stated pay, e.g. USD, INR, GBP; empty if none")
    comp_period: str = Field(default="", description="year or hour or month, as stated; empty if none")


# ---------- assessor ----------
class Gap(BaseModel):
    skill: str
    demand: float = Field(description="Share of postings that ask for it, 0..1")
    have: Level
    priority: float = Field(description="Higher = work on this sooner")
    why: str


class Gaps(BaseModel):
    gaps: list[Gap]


# ---------- planner ----------
class DoneCheck(BaseModel):
    kind: Literal["commits_since_start", "file_exists", "command_passes", "url_live", "self_report"]
    target: str = Field(description="Path, shell command, URL or question, depending on kind")
    description: str


class TaskBrief(BaseModel):
    title: str
    kind: Literal["project", "course"]
    gap_skill: str
    why_now: str = Field(description="Which gap and which postings this answers, 2 sentences max")
    hours: float
    brief_md: str = Field(description="The brief in markdown: goal, steps, stretch goal")
    repo_name: str = Field(description="Suggested kebab-case folder name for the work")
    done_checks: list[DoneCheck] = Field(description="2 to 4 checks a machine can run to confirm it shipped")


# ---------- advisor ----------
class DailyNote(BaseModel):
    headline: str
    body_md: str
