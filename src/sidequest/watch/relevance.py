"""Deterministic relevance prefilter for collected watch items."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from urllib.parse import urlparse

from .. import service
from ..db import Store
from ..models import Gap, Module, Posting, Resource, Skill, SkillState, WatchItem, WatchSource

MAX_PREFILTER_ITEMS = 25

_GENERIC_TITLE_WORDS = frozenset(
    {
        "docs",
        "documentation",
        "guide",
        "manual",
        "handbook",
        "course",
        "tutorial",
        "overview",
        "introduction",
        "intro",
        "official",
        "reference",
        "exam",
        "certification",
        "study",
        "syllabus",
    }
)

_PYPI_PKG_RE = re.compile(r"^/(?:project|pypi)/([^/?#]+)")
_NPM_PKG_RE = re.compile(r"^/package/(@[^/?#]+/[^/?#]+|[^/?#]+)")


@dataclass(frozen=True)
class PlanEntity:
    """Normalized plan entity used for relevance matching, classification, and impact checks."""

    kind: str  # "module" | "resource" | "tool" | "cert" | "skill"
    id: str
    name: str
    terms: tuple[str, ...] = ()
    urls: tuple[str, ...] = ()
    must: bool = True


@dataclass
class PlanContext:
    """Snapshot of plan entities, sources, and matchers extracted from Store."""

    entities: list[PlanEntity] = field(default_factory=list)
    sources_by_id: dict[str, WatchSource] = field(default_factory=dict)
    modules_by_id: dict[str, Module] = field(default_factory=dict)
    resources_by_id: dict[str, Resource] = field(default_factory=dict)
    postings_by_id: dict[str, Posting] = field(default_factory=dict)
    entity_ids: set[str] = field(default_factory=set)
    pinned_urls: set[str] = field(default_factory=set)
    must_skill_ids: set[str] = field(default_factory=set)
    nice_only_skill_ids: set[str] = field(default_factory=set)


def _norm_ws(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def _canonicalise(url: str) -> str:
    if not url:
        return ""
    collect_mod = service._import("sidequest.watch.collect")
    return str(collect_mod.canonicalise_url(url))


def _strip_generic_title_words(title: str) -> str:
    words = [w for w in re.findall(r"[A-Za-z0-9.+_-]+", title or "") if w.lower() not in _GENERIC_TITLE_WORDS]
    return " ".join(words).strip()


def _extract_url_terms(url: str) -> list[str]:
    out: list[str] = []
    if not url or not url.startswith(("http://", "https://")):
        return out
    u = urlparse(url)
    host = (u.hostname or "").lower()
    path = u.path or ""
    if host in ("github.com", "www.github.com"):
        parts = [p for p in path.split("/") if p]
        if len(parts) >= 2:
            repo = parts[1].removesuffix(".git")
            out.append(f"{parts[0]}/{repo}")
            if len(repo) >= 3:
                out.append(repo)
    elif host in ("pypi.org", "www.pypi.org"):
        m = _PYPI_PKG_RE.match(path)
        if m and len(m.group(1)) >= 2:
            out.append(m.group(1))
    elif host in ("npmjs.com", "www.npmjs.com"):
        m = _NPM_PKG_RE.match(path)
        if m and len(m.group(1)) >= 2:
            out.append(m.group(1))
    elif host == "registry.npmjs.org":
        pkg = path.strip("/")
        if len(pkg) >= 2:
            out.append(pkg)
    return out


def _dedupe_terms(terms: list[str]) -> tuple[str, ...]:
    seen: set[str] = set()
    out: list[str] = []
    for raw in terms:
        clean = _norm_ws(raw)
        if not clean:
            continue
        key = clean.lower()
        if key not in seen:
            seen.add(key)
            out.append(clean)
    return tuple(out)


def term_matches(term: str, haystack: str, haystack_lower: str) -> bool:
    """Match `term` against text with alphanumeric boundaries to avoid substring false positives."""
    clean = _norm_ws(term)
    if not clean:
        return False
    if len(clean) == 1:
        return bool(re.search(rf"(?<![A-Za-z0-9]){re.escape(clean)}(?![A-Za-z0-9])", haystack))
    return bool(re.search(rf"(?<![a-z0-9]){re.escape(clean.lower())}(?![a-z0-9])", haystack_lower))


def find_term_span(term: str, text: str) -> tuple[int, int] | None:
    """Return `(start, end)` of the first boundary-safe match of `term` in `text`, or None."""
    clean = _norm_ws(term)
    if not clean or not text:
        return None
    if len(clean) == 1:
        m = re.search(rf"(?<![A-Za-z0-9]){re.escape(clean)}(?![A-Za-z0-9])", text)
    else:
        m = re.search(rf"(?<![a-z0-9]){re.escape(clean.lower())}(?![a-z0-9])", text.lower())
    return m.span() if m else None


def build_plan_context(store: Store) -> PlanContext:
    """Collect all plan entities, match terms, pinned URLs, and source metadata from `store`."""
    skills = service.store_all(store, "skill", Skill)
    skill_states = service.store_all(store, "skill_state", SkillState)
    gaps = service.store_all(store, "gap", Gap)
    postings = service.store_all(store, "posting", Posting)
    modules = service.store_all(store, "module", Module)
    resources = service.store_all(store, "resource", Resource)
    sources = service.store_all(store, "watch_source", WatchSource)

    ctx = PlanContext(
        sources_by_id={s.id: s for s in sources},
        modules_by_id={m.id: m for m in modules},
        resources_by_id={r.id: r for r in resources},
        postings_by_id={p.id: p for p in postings},
    )

    skills_by_id = {s.id: s for s in skills}
    must_skills: set[str] = set()
    all_req_skills: set[str] = set()
    tool_reqs: dict[str, tuple[str, bool]] = {}
    cert_reqs: dict[str, tuple[str, bool]] = {}

    for p in postings:
        if p.url:
            canon = _canonicalise(p.url)
            if canon:
                ctx.pinned_urls.add(canon)
        for req in p.requirements:
            if not req.skill_id:
                continue
            all_req_skills.add(req.skill_id)
            is_must = req.kind == "must"
            if is_must:
                must_skills.add(req.skill_id)
            if req.category == "tool":
                prev = tool_reqs.get(req.skill_id)
                tool_reqs[req.skill_id] = (req.name or req.skill_id, is_must or (prev[1] if prev else False))
            elif req.category in ("certification", "license"):
                prev = cert_reqs.get(req.skill_id)
                cert_reqs[req.skill_id] = (req.name or req.skill_id, is_must or (prev[1] if prev else False))

    for g in gaps:
        all_req_skills.add(g.skill_id)
        if g.must:
            must_skills.add(g.skill_id)
        if g.category in ("certification", "license") and g.skill_id not in cert_reqs:
            cert_reqs[g.skill_id] = (g.name or g.skill_id, g.must)
        elif g.category == "tool" and g.skill_id not in tool_reqs:
            tool_reqs[g.skill_id] = (g.name or g.skill_id, g.must)

    for m in modules:
        if m.must:
            for sid in m.skills:
                if sid not in all_req_skills:
                    must_skills.add(sid)

    ctx.must_skill_ids = must_skills
    ctx.nice_only_skill_ids = all_req_skills - must_skills

    # 1. Modules
    for mod in modules:
        terms = [mod.title]
        stripped = _strip_generic_title_words(mod.title)
        if len(stripped) >= 3:
            terms.append(stripped)
        ctx.entities.append(
            PlanEntity(
                kind="module",
                id=mod.id,
                name=mod.title,
                terms=_dedupe_terms(terms),
                must=mod.must,
            )
        )
        ctx.entity_ids.add(mod.id)

    # 2. Resources
    mod_must_by_res: dict[str, bool] = {}
    for mod in modules:
        mod_must_by_res[mod.resource_id] = mod_must_by_res.get(mod.resource_id, False) or mod.must

    for res in resources:
        urls: list[str] = []
        if res.url:
            urls.append(res.url)
            canon = _canonicalise(res.url)
            if canon:
                urls.append(canon)
                ctx.pinned_urls.add(canon)
        terms = [res.title, *_extract_url_terms(res.url)]
        stripped = _strip_generic_title_words(res.title)
        if len(stripped) >= 3:
            terms.append(stripped)
        res_must = mod_must_by_res.get(res.id, any(sid in must_skills for sid in res.skills))
        ctx.entities.append(
            PlanEntity(
                kind="resource",
                id=res.id,
                name=res.title or res.url,
                terms=_dedupe_terms(terms),
                urls=tuple(dict.fromkeys(u for u in urls if u)),
                must=res_must,
            )
        )
        ctx.entity_ids.add(res.id)

    # 3. Certifications & Licenses
    for sid, (name, is_must) in cert_reqs.items():
        sk = skills_by_id.get(sid)
        terms = [name, sid]
        if "-" in sid:
            terms.append(sid.replace("-", " "))
        if sk:
            terms.extend([sk.name, *sk.aliases])
        ctx.entities.append(
            PlanEntity(
                kind="cert",
                id=sid,
                name=name,
                terms=_dedupe_terms(terms),
                must=is_must,
            )
        )
        ctx.entity_ids.add(sid)

    # 4. Tools
    for sid, (name, is_must) in tool_reqs.items():
        if sid in cert_reqs:
            continue
        sk = skills_by_id.get(sid)
        terms = [name, sid]
        if "-" in sid:
            terms.append(sid.replace("-", " "))
        if sk:
            terms.extend([sk.name, *sk.aliases])
        ctx.entities.append(
            PlanEntity(
                kind="tool",
                id=sid,
                name=name,
                terms=_dedupe_terms(terms),
                must=is_must,
            )
        )
        ctx.entity_ids.add(sid)

    # 5. Skills (remaining skills from Skill, SkillState, Gap)
    handled_skill_ids = set(cert_reqs) | set(tool_reqs)
    seen_skills: set[str] = set()
    for sk in skills:
        if sk.id in handled_skill_ids or sk.id in seen_skills:
            continue
        seen_skills.add(sk.id)
        terms = [sk.name, sk.id, *sk.aliases]
        if "-" in sk.id:
            terms.append(sk.id.replace("-", " "))
        ctx.entities.append(
            PlanEntity(
                kind="skill",
                id=sk.id,
                name=sk.name or sk.id,
                terms=_dedupe_terms(terms),
                must=(sk.id in must_skills) or (sk.id not in ctx.nice_only_skill_ids),
            )
        )
        ctx.entity_ids.add(sk.id)

    for sid, name in [
        *((st.skill_id, st.name) for st in skill_states),
        *((g.skill_id, g.name) for g in gaps),
    ]:
        if not sid or sid in handled_skill_ids or sid in seen_skills:
            continue
        seen_skills.add(sid)
        terms = [name, sid]
        if "-" in sid:
            terms.append(sid.replace("-", " "))
        ctx.entities.append(
            PlanEntity(
                kind="skill",
                id=sid,
                name=name or sid,
                terms=_dedupe_terms(terms),
                must=(sid in must_skills) or (sid not in ctx.nice_only_skill_ids),
            )
        )
        ctx.entity_ids.add(sid)

    return ctx


def is_official_item(item: WatchItem, sources_by_id: dict[str, WatchSource]) -> bool:
    """Return True if the item came from an official-tier source or official platform."""
    src = sources_by_id.get(item.source_id)
    if src is not None:
        return src.tier == "official"
    return item.platform == "official"


def is_source_pinned_to_plan(source: WatchSource | None, ctx: PlanContext) -> bool:
    """Return True only if `source` is official-tier AND pinned to a plan entity/URL."""
    if source is None or source.tier != "official":
        return False
    if source.plan_entity and (
        source.plan_entity in ctx.entity_ids or source.plan_entity in ctx.postings_by_id
    ):
        return True
    if source.target:
        canon = _canonicalise(source.target)
        if canon and canon in ctx.pinned_urls:
            return True
    return False


def _recency_ts(item: WatchItem) -> float:
    dt = item.published_at or item.fetched_at
    if dt is None:
        return 0.0
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.timestamp()


def item_matches_plan(item: WatchItem, ctx: PlanContext) -> bool:
    """Return True when `item` matches a pinned source or any plan skill/tool/cert/module/resource."""
    src = ctx.sources_by_id.get(item.source_id)
    if src is not None and src.plan_entity and (
        src.plan_entity in ctx.entity_ids or src.plan_entity in ctx.postings_by_id
    ):
        return True

    item_urls = {
        u
        for u in (
            item.url,
            item.canonical_url,
            _canonicalise(item.url),
            _canonicalise(item.canonical_url),
        )
        if u
    }
    if item_urls & ctx.pinned_urls:
        return True

    haystack = "\n".join(p for p in (item.title, item.text, item.url, item.canonical_url) if p)
    haystack_lower = haystack.lower()

    for ent in ctx.entities:
        if any(u in item_urls or u.lower() in haystack_lower for u in ent.urls):
            return True
        for term in ent.terms:
            if term_matches(term, haystack, haystack_lower):
                return True

    return False


def prefilter(
    store: Store,
    items: list[WatchItem],
    *,
    limit: int = MAX_PREFILTER_ITEMS,
) -> list[WatchItem]:
    """Deterministically keep up to `limit` relevant items ranked by (official first, score, recency)."""
    if limit <= 0 or not items:
        return []

    ctx = build_plan_context(store)
    matched = [it for it in items if item_matches_plan(it, ctx)]

    matched.sort(
        key=lambda it: (
            1 if is_official_item(it, ctx.sources_by_id) else 0,
            int(it.score or 0),
            _recency_ts(it),
            it.id,
        ),
        reverse=True,
    )
    return matched[:limit]
