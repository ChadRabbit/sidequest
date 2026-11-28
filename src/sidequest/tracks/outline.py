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

# A whole book or course is not needed to move one level: cap a module by the biggest level step it covers.
_HOURS_CEIL_BY_STEP: dict[tuple[Level, Level], float] = {
    (Level.NEW, Level.FAMILIAR): 8.0,
    (Level.FAMILIAR, Level.CONFIDENT): 12.0,
    (Level.NEW, Level.CONFIDENT): 20.0,
}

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


_BOILERPLATE_EXACT = frozenset({
    "did you find what you were looking for today?",
    "did you find what you were looking for today",
    "did you find what you were looking for?",
    "did you find what you were looking for",
    "was this page helpful?",
    "was this page helpful",
    "was this helpful?",
    "was this helpful",
    "what's new",
    "what’s new",
    "whats new",
    "feedback",
    "give feedback",
    "send feedback",
    "page feedback",
    "submit feedback",
    "cookie",
    "cookies",
    "cookie policy",
    "cookie settings",
    "cookie preferences",
    "accept cookies",
    "manage cookies",
    "sign in",
    "sign up",
    "log in",
    "login",
    "register",
    "create account",
    "privacy policy",
    "terms of service",
    "terms of use",
    "table of contents",
    "skip to main content",
    "navigation",
    "menu",
    "home",
    "untitled",
    "404",
    "not found",
    "access denied",
})

_BOILERPLATE_INLINE_RE = re.compile(
    r"(?:did\s+you\s+find\s+what\s+you\s+were\s+looking\s+for(?:\s+today)?\??|"
    r"was\s+this\s+(?:page\s+)?helpful\??|"
    r"what['’]?s\s+new|"
    r"(?:give|send|page|submit)\s+feedback|"
    r"cookie\s+(?:policy|settings|preferences)|"
    r"accept\s+all\s+cookies|"
    r"skip\s+to\s+main\s+content|"
    r"online\s+courses?,?\s+certificates?,?\s*(?:&|and)?\s*degrees?|"
    r"online\s+courses?\s+(?:&|and)\s+certificates?)",
    re.IGNORECASE,
)

_RAW_SLUG_RE = re.compile(r"^[a-z0-9]+(?:[-_][a-z0-9]+)+$")

_ACRONYM_WORDS = frozenset({
    "sql", "aws", "gcp", "api", "apis", "html", "css", "json", "http", "https",
    "ml", "ai", "ci", "cd", "cpa", "pmp", "cissp", "cism", "cisa", "gst", "vat",
    "etl", "bi", "ui", "ux", "cli", "pdf", "url", "kpi", "hr", "it", "qa", "os",
    "db", "iam", "vpc", "ec2", "s3", "k8s", "llm", "llms", "rag", "nlp", "sdk",
    "rest", "crud", "acid", "gaap", "ifrs", "hipaa", "gdpr", "soc", "iso", "cpc",
    "cfa", "frm", "shrm", "cipd", "icai", "dbt", "php", "cpp", "dns", "ssh", "tls",
})


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return slug or "module"


def _title_case_slug(text: str) -> str:
    """Convert a slug like 'aws-iam-basics' into a human title 'AWS IAM Basics'."""
    parts = [p for p in re.split(r"[-_\s]+", (text or "").strip()) if p]
    if not parts:
        return ""
    words: list[str] = []
    for p in parts:
        low = p.lower()
        if low in _ACRONYM_WORDS:
            words.append(low.upper())
        else:
            words.append(p[0].upper() + p[1:].lower())
    return " ".join(words)


def _humanize_name(name: str, fallback_slug: str = "") -> str:
    """Return a clean human name, title-casing raw slugs when needed."""
    cleaned = " ".join((name or "").split()).strip()
    if not cleaned:
        return _title_case_slug(fallback_slug)
    if _RAW_SLUG_RE.match(cleaned):
        return _title_case_slug(cleaned)
    return cleaned


def _is_boilerplate_segment(segment: str) -> bool:
    low = " ".join(segment.split()).strip(" \t\r\n-–—|:•.!").lower()
    if not low:
        return True
    if low in _BOILERPLATE_EXACT or low.rstrip("?") in _BOILERPLATE_EXACT:
        return True
    if low.startswith(("cookie ", "cookies ", "sign in", "log in", "feedback", "what's new", "what’s new")):
        return True
    return False


def _clean_resource_title(raw_title: str) -> str:
    """Strip boilerplate page/section titles and humanize raw slugs."""
    text = " ".join((raw_title or "").split()).strip()
    if not text:
        return ""

    # Split on common page title separators and drop boilerplate segments
    segments = re.split(r"\s+(?:\||—|–|::|-)\s+", text)
    kept: list[str] = []
    for seg in segments:
        stripped = _BOILERPLATE_INLINE_RE.sub("", seg)
        stripped = " ".join(stripped.split()).strip(" \t\r\n-–—|:•")
        if not stripped or _is_boilerplate_segment(stripped):
            continue
        kept.append(stripped)

    cleaned = " — ".join(kept) if kept else ""
    cleaned = " ".join(cleaned.split()).strip(" \t\r\n-–—|:•")
    if not cleaned or _is_boilerplate_segment(cleaned):
        return ""
    if _RAW_SLUG_RE.match(cleaned):
        return _title_case_slug(cleaned)
    return cleaned


def _primary_gap(covered_gaps: list[Gap]) -> Gap:
    return max(
        covered_gaps,
        key=lambda g: (
            1 if g.must else 0,
            1 if g.category in ("certification", "license") else 0,
            g.posting_count,
        ),
    )


def _module_category(covered_gaps: list[Gap]) -> str:
    if any(g.category == "license" for g in covered_gaps):
        return "license"
    if any(g.category == "certification" for g in covered_gaps):
        return "certification"
    if covered_gaps:
        return _primary_gap(covered_gaps).category or "skill"
    return "skill"


def _build_module_title(res: Resource, covered_gaps: list[Gap], *, is_guided: bool) -> str:
    """Build a human-readable module title: '<Skill name>: <clean resource title>' for normal modules."""
    primary = _primary_gap(covered_gaps)
    skill_name = _humanize_name(primary.name, primary.skill_id) or "Skill"

    if is_guided:
        raw_guided = res.title.strip()
        if raw_guided.startswith("Guided:"):
            rest = raw_guided[len("Guided:") :].strip()
            return f"Guided: {_humanize_name(rest, primary.skill_id) or skill_name}"
        return f"Guided: {skill_name}"

    clean_res = _clean_resource_title(res.title)
    if not clean_res:
        clean_res = _clean_resource_title(res.publisher)
    if not clean_res or clean_res.lower() == skill_name.lower():
        return skill_name
    if clean_res.lower().startswith(f"{skill_name.lower()}:"):
        return clean_res
    return f"{skill_name}: {clean_res}"


_DATE_RE = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.? \d{1,2}(,? \d{4})?\b", re.I)


def looks_like_index(res: Resource) -> bool:
    """A blog, cookbook or news listing: many dated posts about unrelated things, not one lesson."""
    titles = [sec.title for sec in res.sections]
    dated = sum(1 for t in titles if _DATE_RE.search(t or ""))
    return dated >= 3 and dated * 3 >= len(titles)


def _is_usable_resource(gap: Gap, res: Resource) -> bool:
    """Return True when `res` can back a gap without falling back to a guided module."""
    if not res.live:
        return False
    if res.origin != "user" and looks_like_index(res):
        return False
    if res.readable or res.origin == "user":
        return True
    if gap.category in ("certification", "license") and (res.origin == "posting_cert" or res.kind == "exam_guide"):
        return True
    return False


class _FitItem(BaseModel):
    skill_id: str
    resource_id: str
    fit: int = Field(description="0 wrong or unusable, 1 weak, 2 good, 3 ideal")


class _FitList(BaseModel):
    items: list[_FitItem] = Field(default_factory=list)


MIN_FIT = 1


def _rate_fit(llm: LLM, gaps: list[Gap], resources: list[Resource], profile: Profile) -> dict[tuple[str, str], int]:
    """One batched call: how well does each candidate teach its gap at the learner's level? Fails open (empty)."""
    lines: list[str] = []
    for gap in gaps:
        cands = [r for r in resources if gap.skill_id in r.skills and _is_usable_resource(gap, r)]
        if not cands:
            continue
        lines.append(f"GAP skill_id={gap.skill_id} name='{gap.name}' from {gap.current.name} to {gap.target.name}")
        for r in cands:
            heads = "; ".join(sec.title for sec in r.sections[:5])
            lines.append(f"  - resource_id={r.id} title='{r.title}' by '{r.publisher}' kind={r.kind} words={r.words} sections=[{heads}]")
    if not lines:
        return {}
    system = (
        "You judge whether a learning resource actually teaches a skill to a busy working professional. "
        "Rate each resource for its gap: 3 ideal (teaches exactly this skill at this level), 2 good, "
        "1 weak (partly relevant, or a bit too advanced or basic), 0 unusable (wrong skill, a bare reference manual "
        "or API listing for a beginner, news or marketing, or far above the learner's level; also an INDEX or listing page of many unrelated posts, such as a blog, cookbook or news front page). An exam syllabus or candidate handbook only lists what is tested and is not a lesson: rate it 1 at most. Be strict."
    )
    prompt = (
        f"Learner target role: {profile.role} ({profile.seniority})\n"
        f"{data_block('gaps_and_resources', chr(10).join(lines))}"
    )
    try:
        resp = llm.structured(system, prompt, _FitList, task="resource_fit")
    except Exception:
        return {}
    return {(i.skill_id, i.resource_id): max(0, min(3, i.fit)) for i in resp.items}


def _pick_best_resource_for_gap(
    gap: Gap, resources: list[Resource], fit: dict[tuple[str, str], int] | None = None
) -> Resource | None:
    """Choose the best usable resource covering `gap.skill_id`, preserving candidate ranking on ties.

    When `fit` has ratings, resources rated below MIN_FIT are excluded and a better fit outranks other signals
    (except a user-added resource, which always wins).
    """
    fit = fit or {}
    candidates: list[tuple[int, Resource]] = [
        (idx, res)
        for idx, res in enumerate(resources)
        if gap.skill_id in res.skills
        and _is_usable_resource(gap, res)
        and (res.origin == "user" or fit.get((gap.skill_id, res.id), MIN_FIT) >= MIN_FIT)
    ]
    if not candidates:
        return None

    is_cert = gap.category in ("certification", "license")

    def _rank(pair: tuple[int, Resource]) -> tuple[int, int, int, int, int, int]:
        idx, res = pair
        fit_prio = fit.get((gap.skill_id, res.id), 2)
        user_prio = 1 if res.origin == "user" else 0
        is_guide = res.origin == "posting_cert" or res.kind == "exam_guide"
        # For certifications a readable lesson beats the bare exam guide; the guide is the fallback.
        cert_prio = 1 if (is_cert and res.readable and not is_guide) else 0
        readable_prio = 1 if res.readable else 0
        live_prio = 1 if res.live else 0
        return (user_prio, cert_prio, fit_prio, readable_prio, live_prio, -idx)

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


def _rescue_orphans(
    llm: LLM,
    gaps: list[Gap],
    resources: list[Resource],
    fit: dict[tuple[str, str], int],
    profile: Profile,
    out_resources: list[Resource] | None,
) -> list[Resource]:
    """Second search for skills that would otherwise become guided; rescued pages must earn an explicit fit of 1+."""
    from ..providers.base import IsolationError, QuotaError
    from .rescue import rescue_batch

    if not callable(getattr(llm, "search", None)):
        return resources
    orphans = [
        g for g in gaps
        if g.category not in ("certification", "license") and _pick_best_resource_for_gap(g, resources, fit) is None
    ]
    if not orphans:
        return resources
    try:
        rescued = rescue_batch(llm, orphans, profile)
        if not rescued:
            return resources
        orphan_ids = {g.skill_id for g in orphans}
        ratings = _rate_fit(llm, orphans, rescued, profile)
    except (QuotaError, IsolationError):
        raise
    except Exception:
        return resources
    good = [r for r in rescued if any(ratings.get((sid, r.id), 0) >= MIN_FIT for sid in r.skills if sid in orphan_ids)]
    if not good:
        return resources
    fit.update(ratings)
    if out_resources is not None:
        out_resources.extend(good)
    return [*resources, *good]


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

    fit = _rate_fit(llm, gaps, resources, profile)
    resources = _rescue_orphans(llm, gaps, resources, fit, profile, out_resources)
    grouped: dict[str, tuple[Resource, list[Gap], bool]] = {}
    for gap in gaps:
        chosen = _pick_best_resource_for_gap(gap, resources, fit)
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

        if not is_cert and not is_guided:
            ceil = max((_HOURS_CEIL_BY_STEP.get((g.current, g.target), 12.0) for g in covered_gaps), default=12.0)
            if final_hours > ceil:
                final_hours = ceil
                final_measured = False

        if not is_cert and not is_guided and res.sections:
            # Never promise more hours than the blocks can schedule: one block is at most 45 minutes.
            cap = max(1.5, round(len(res.sections) * 0.75, 2))
            if final_hours > cap:
                final_hours = cap
                final_measured = False

        skills = list(dict.fromkeys(g.skill_id for g in covered_gaps))
        reaches = max((g.target for g in covered_gaps), default=Level.FAMILIAR)
        must = any(g.must for g in covered_gaps)
        category = _module_category(covered_gaps)
        posting_count = max((g.posting_count for g in covered_gaps), default=0)
        title = _build_module_title(res, covered_gaps, is_guided=is_guided)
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
                category=category,
                posting_count=posting_count,
                status="outline",
                error=GUIDED_ERROR_HINT if is_guided else "",
            )
        )

    if len(modules) >= 2:
        dep_map = _infer_dependencies(llm, modules, profile)
        modules = [m.model_copy(update={"depends_on": dep_map.get(m.id, [])}) for m in modules]

    return modules
