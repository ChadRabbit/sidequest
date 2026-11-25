"""Turn skill gaps + discovered resources into an ordered Module outline with hours and dependencies."""

from __future__ import annotations

import re

from pydantic import BaseModel, Field

from ..models import Gap, Level, Module, Profile, Resource
from ..providers.base import LLM, data_block

WORDS_PER_MINUTE = 200.0
PRACTICE_FACTOR = 1.6
DEFAULT_ESTIMATED_HOURS = 2.0
MIN_ESTIMATED_HOURS = 0.5
MAX_ESTIMATED_HOURS = 200.0
DEFAULT_CERT_HOURS = 20.0
GUIDED_ERROR_HINT = "Add your own resource for this skill"

_HOURS_FLOOR_BY_STEP: dict[tuple[Level, Level], float] = {
    (Level.NEW, Level.FAMILIAR): 6.0,
    (Level.FAMILIAR, Level.CONFIDENT): 8.0,
    (Level.NEW, Level.CONFIDENT): 14.0,
}

_STATED_HOURS_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(?:study|prep|preparation|training|course|recommended|estimated|expected|approx(?:imately)?|complete|duration|total)"
        r"[^.\n]{0,45}?\b(\d+(?:\.\d+)?)\s*(?:hours?|hrs?)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(\d+(?:\.\d+)?)\s*(?:hours?|hrs?)\s+(?:of\s+)?"
        r"(?:study|prep|preparation|training|coursework|learning|practice|video|content)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(\d+(?:\.\d+)?)\s*(?:hours?|hrs?)\s+to\s+complete\b",
        re.IGNORECASE,
    ),
)


class _HoursEstimateItem(BaseModel):
    module_id: str
    hours: float = Field(description="Realistic study and practice hours for this module")


class _HoursEstimateList(BaseModel):
    estimates: list[_HoursEstimateItem] = Field(default_factory=list)


class _DependencyItem(BaseModel):
    module_id: str
    depends_on: list[str] = Field(default_factory=list, description="Prerequisite module_ids from the provided list")


class _DependencyPlan(BaseModel):
    dependencies: list[_DependencyItem] = Field(default_factory=list)


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return slug or "module"


def _is_usable_resource(gap: Gap, res: Resource) -> bool:
    """Return True when `res` can back a gap without falling back to a guided module."""
    if not res.live:
        return False
    if res.readable or res.origin == "user":
        return True
    if gap.category in ("certification", "license") and (res.origin == "posting_cert" or res.kind == "exam_guide"):
        return True
    return False


def _pick_best_resource_for_gap(gap: Gap, resources: list[Resource]) -> Resource | None:
    """Choose the best usable resource covering `gap.skill_id`, preserving candidate ranking on ties."""
    candidates: list[tuple[int, Resource]] = [
        (idx, res)
        for idx, res in enumerate(resources)
        if gap.skill_id in res.skills and _is_usable_resource(gap, res)
    ]
    if not candidates:
        return None

    is_cert = gap.category in ("certification", "license")

    def _rank(pair: tuple[int, Resource]) -> tuple[int, int, int, int, int]:
        idx, res = pair
        user_prio = 1 if res.origin == "user" else 0
        cert_prio = 1 if (is_cert and (res.origin == "posting_cert" or res.kind == "exam_guide")) else 0
        readable_prio = 1 if res.readable else 0
        live_prio = 1 if res.live else 0
        return (user_prio, cert_prio, readable_prio, live_prio, -idx)

    return max(candidates, key=_rank)[1]


def guided_resource(gap: Gap) -> Resource:
    """Build the placeholder Resource for a gap when no live readable resource was found."""
    return Resource(
        id=f"res-guided-{_slugify(gap.skill_id)}",
        title=f"Guided: {gap.name}",
        publisher="",
        url="",
        kind="user_text",
        origin="search",
        live=False,
        readable=False,
        words=0,
        duration_minutes=0.0,
        duration_measured=False,
        sections=[],
        skills=[gap.skill_id],
    )


def guided_resource_for_module(mod: Module, gaps_by_skill: dict[str, Gap] | None = None) -> Resource:
    """Reconstruct a guided Resource for a module whose resource_id is not yet persisted."""
    if gaps_by_skill:
        for sid in mod.skills:
            if sid in gaps_by_skill:
                res = guided_resource(gaps_by_skill[sid])
                return res.model_copy(update={"id": mod.resource_id, "skills": list(mod.skills)})
    return Resource(
        id=mod.resource_id,
        title=mod.title if mod.title.startswith("Guided:") else f"Guided: {mod.title}",
        publisher="",
        url="",
        kind="user_text",
        origin="search",
        live=False,
        readable=False,
        words=0,
        duration_minutes=0.0,
        duration_measured=False,
        sections=[],
        skills=list(mod.skills),
    )


def _hours_floor(covered_gaps: list[Gap]) -> float:
    """Return the minimum realistic hours floor across `covered_gaps` by level step."""
    floor = 0.0
    for g in covered_gaps:
        step_floor = _HOURS_FLOOR_BY_STEP.get((g.current, g.target))
        if step_floor is None:
            step_floor = 6.0 if g.target > g.current else 0.0
        if step_floor > floor:
            floor = step_floor
    return floor


def _stated_cert_hours(resource: Resource) -> float | None:
    """Extract stated study/course hours from an official exam guide or course if present."""
    text_parts = [resource.title]
    for sec in resource.sections:
        if sec.text:
            text_parts.append(sec.text)
    corpus = "\n".join(p for p in text_parts if p)
    for pat in _STATED_HOURS_PATTERNS:
        m = pat.search(corpus)
        if m:
            try:
                val = float(m.group(1))
            except ValueError:
                continue
            if 1.0 <= val <= MAX_ESTIMATED_HOURS:
                return round(val, 2)
    if resource.duration_measured and resource.duration_minutes > 0 and resource.kind in ("course", "video"):
        return round(resource.duration_minutes / 60.0, 2)
    return None


def _measured_hours(resource: Resource) -> tuple[float | None, bool]:
    """Return `(hours, hours_measured)` following strict precedence:
    1. `resource.duration_minutes / 60` when `resource.duration_measured` and `duration_minutes > 0`
    2. `resource.words / 200 * 1.6 / 60` when `resource.readable` and `words > 0`
    3. `(None, False)` -> caller estimates via LLM (`hours_measured = False`)
    """
    if resource.duration_measured and resource.duration_minutes > 0:
        return round(resource.duration_minutes / 60.0, 2), True
    if resource.readable and resource.words > 0:
        return round((resource.words / WORDS_PER_MINUTE) * PRACTICE_FACTOR / 60.0, 2), True
    return None, False


def _estimate_hours(
    llm: LLM,
    unmeasured: list[tuple[str, Resource, list[Gap]]],
    profile: Profile,
) -> dict[str, float]:
    """Ask the LLM in one batched call to estimate study hours for unmeasured modules."""
    lines: list[str] = [
        f"Role: {profile.role} ({profile.seniority})",
        "Modules needing realistic study + practice hour estimates:",
    ]
    for mod_id, res, covered in unmeasured:
        skill_names = ", ".join(g.name for g in covered)
        max_target = max(g.target for g in covered).name
        lines.append(
            f"- {mod_id}: title='{res.title}', kind={res.kind}, publisher='{res.publisher}', "
            f"skills=[{skill_names}], target={max_target}"
        )

    system = (
        "Estimate realistic study and practice hours for each unmeasured learning module.\n"
        "Account for reading/watching plus hands-on practice. Return hours as positive numbers."
    )
    prompt = (
        "Estimate study hours for each module listed below:\n"
        f"{data_block('unmeasured_modules', chr(10).join(lines))}"
    )

    resp = llm.structured(system, prompt, _HoursEstimateList, task="outline_hours")
    estimates: dict[str, float] = {}
    for item in resp.estimates:
        if item.hours > 0:
            clamped = max(MIN_ESTIMATED_HOURS, min(MAX_ESTIMATED_HOURS, float(item.hours)))
            estimates[item.module_id] = round(clamped, 2)
    return estimates


def _infer_dependencies(
    llm: LLM,
    modules: list[Module],
    profile: Profile,
) -> dict[str, list[str]]:
    """Ask the LLM in one call for prerequisite edges between the given module IDs."""
    valid_ids = {m.id for m in modules}
    lines: list[str] = [
        f"Role: {profile.role} ({profile.seniority})",
        "Modules (use ONLY these exact module_id values):",
    ]
    for m in modules:
        lines.append(
            f"- {m.id}: title='{m.title}', skills={m.skills}, reaches={m.reaches.name}, must={m.must}"
        )

    system = (
        "Order the learning modules by prerequisite relationships.\n"
        "For each module, list only direct prerequisite module_ids from the provided module list "
        "that should be completed before it.\n"
        "Never invent module IDs and never list a module as depending on itself."
    )
    prompt = (
        "Identify prerequisite dependencies between these modules:\n"
        f"{data_block('modules', chr(10).join(lines))}"
    )

    resp = llm.structured(system, prompt, _DependencyPlan, task="outline_depends")
    dep_map: dict[str, list[str]] = {m.id: [] for m in modules}
    for item in resp.dependencies:
        if item.module_id not in valid_ids:
            continue
        cleaned: list[str] = []
        seen: set[str] = set()
        for dep_id in item.depends_on:
            if dep_id in valid_ids and dep_id != item.module_id and dep_id not in seen:
                seen.add(dep_id)
                cleaned.append(dep_id)
        dep_map[item.module_id] = cleaned
    return dep_map


def outline(
    llm: LLM,
    gaps: list[Gap],
    resources: list[Resource],
    profile: Profile,
    *,
    out_resources: list[Resource] | None = None,
) -> list[Module]:
    """Build one Module per gap/resource, creating a guided module when no live readable resource exists."""
    if not gaps:
        return []

    grouped: dict[str, tuple[Resource, list[Gap], bool]] = {}
    for gap in gaps:
        chosen = _pick_best_resource_for_gap(gap, resources)
        is_guided = False
        if chosen is None:
            chosen = guided_resource(gap)
            is_guided = True
            if out_resources is not None:
                out_resources.append(chosen)

        if chosen.id not in grouped:
            grouped[chosen.id] = (chosen, [gap], is_guided)
        else:
            existing_res, existing_gaps, existing_guided = grouped[chosen.id]
            existing_gaps.append(gap)
            grouped[chosen.id] = (existing_res, existing_gaps, existing_guided or is_guided)

    used_ids: set[str] = set()
    drafts: list[tuple[str, Resource, list[Gap], float | None, bool, bool]] = []
    unmeasured: list[tuple[str, Resource, list[Gap]]] = []

    for res_id, (res, covered_gaps, is_guided) in grouped.items():
        base_id = f"mod-{_slugify(res_id)}"
        mod_id = base_id
        suffix = 2
        while mod_id in used_ids:
            mod_id = f"{base_id}-{suffix}"
            suffix += 1
        used_ids.add(mod_id)

        is_cert = any(g.category in ("certification", "license") for g in covered_gaps)
        if is_cert:
            stated = _stated_cert_hours(res)
            if stated is not None:
                hrs: float | None = stated
                measured = bool(res.duration_measured or res.readable)
            else:
                hrs = DEFAULT_CERT_HOURS
                measured = False
        else:
            hrs, measured = _measured_hours(res)
            if hrs is None:
                unmeasured.append((mod_id, res, covered_gaps))

        drafts.append((mod_id, res, covered_gaps, hrs, measured, is_guided))

    estimated_map = _estimate_hours(llm, unmeasured, profile) if unmeasured else {}

    modules: list[Module] = []
    for mod_id, res, covered_gaps, hrs, measured, is_guided in drafts:
        is_cert = any(g.category in ("certification", "license") for g in covered_gaps)
        floor = _hours_floor(covered_gaps)

        if is_cert:
            final_hours = float(hrs if hrs is not None else DEFAULT_CERT_HOURS)
            final_measured = measured
        else:
            raw_hours = hrs if hrs is not None else estimated_map.get(mod_id, max(DEFAULT_ESTIMATED_HOURS, floor))
            if floor > 0 and raw_hours < floor:
                final_hours = floor
                final_measured = False
            else:
                final_hours = raw_hours
                final_measured = measured

        skills = list(dict.fromkeys(g.skill_id for g in covered_gaps))
        reaches = max((g.target for g in covered_gaps), default=Level.FAMILIAR)
        must = any(g.must for g in covered_gaps)
        title = res.title.strip() or ", ".join(g.name for g in covered_gaps)
        modules.append(
            Module(
                id=mod_id,
                title=title,
                resource_id=res.id,
                skills=skills,
                reaches=reaches,
                hours=final_hours,
                hours_measured=final_measured,
                depends_on=[],
                must=must,
                status="outline",
                error=GUIDED_ERROR_HINT if is_guided else "",
            )
        )

    if len(modules) >= 2:
        dep_map = _infer_dependencies(llm, modules, profile)
        modules = [m.model_copy(update={"depends_on": dep_map.get(m.id, [])}) for m in modules]

    return modules
