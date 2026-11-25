"""Suggest official and community watch sources from the user's current plan."""

from __future__ import annotations

import re
from typing import Literal
from urllib.parse import urlparse

from pydantic import BaseModel, Field

from ..db import Store
from ..fetch import polite
from ..models import Module, Posting, Profile, Resource, Skill, WatchSource
from ..providers.base import LLM, data_block
from .sources._common import short_id

_GITHUB_RESERVED_OWNERS = frozenset(
    {
        "topics",
        "search",
        "explore",
        "orgs",
        "settings",
        "marketplace",
        "sponsors",
        "features",
        "pricing",
        "about",
        "login",
        "join",
        "notifications",
        "issues",
        "pulls",
    }
)

_PYPI_PKG_RE = re.compile(r"^/(?:project|pypi)/([^/?#]+)")
_NPM_WEB_PKG_RE = re.compile(r"^/package/(@[^/?#]+/[^/?#]+|[^/?#]+)")
_YT_CHANNEL_RE = re.compile(r"^UC[A-Za-z0-9_-]{10,}$")


class _ProposedCommunitySource(BaseModel):
    kind: Literal["reddit", "telegram_public", "hn", "rss", "youtube"]
    target: str = Field(
        description=(
            "Subreddit name (no r/), public Telegram channel slug (no @), "
            "short Hacker News search query, full https:// RSS/Atom feed URL, "
            "or YouTube channel ID (UC...)"
        )
    )
    label: str = Field("", description="Short human-readable label")


class _CommunityProposalBatch(BaseModel):
    sources: list[_ProposedCommunitySource] = Field(default_factory=list)


def _source_id(kind: str, target: str) -> str:
    return short_id("wsrc", f"{kind}:{target.strip().lower()}")


def _extract_github_repo(url: str) -> str:
    u = urlparse(url)
    if (u.hostname or "").lower() not in ("github.com", "www.github.com"):
        return ""
    parts = [p for p in (u.path or "").split("/") if p]
    if len(parts) < 2:
        return ""
    owner, repo = parts[0], parts[1].removesuffix(".git")
    if owner.lower() in _GITHUB_RESERVED_OWNERS or not repo:
        return ""
    return f"{owner}/{repo}"


def _extract_registry_target(url: str) -> tuple[str, str]:
    """Return (target, label) like ('pypi:fastapi', 'PyPI: fastapi') if URL is a PyPI/npm package page."""
    u = urlparse(url)
    host = (u.hostname or "").lower()
    path = u.path or ""
    if host in ("pypi.org", "www.pypi.org"):
        m = _PYPI_PKG_RE.match(path)
        if m:
            pkg = m.group(1)
            return f"pypi:{pkg}", f"PyPI: {pkg}"
    if host in ("npmjs.com", "www.npmjs.com"):
        m = _NPM_WEB_PKG_RE.match(path)
        if m:
            pkg = m.group(1)
            return f"npm:{pkg}", f"npm: {pkg}"
    if host == "registry.npmjs.org":
        pkg = path.strip("/")
        if pkg:
            return f"npm:{pkg}", f"npm: {pkg}"
    return "", ""


def _deterministic_official_sources(
    modules: list[Module],
    resources_by_id: dict[str, Resource],
    postings: list[Posting],
) -> list[WatchSource]:
    out: list[WatchSource] = []
    seen_ids: set[str] = set()

    def add(src: WatchSource) -> None:
        if src.id not in seen_ids:
            seen_ids.add(src.id)
            out.append(src)

    for mod in modules:
        res = resources_by_id.get(mod.resource_id)
        if res is None or not res.url:
            continue
        url = res.url.strip()
        if not url.startswith(("http://", "https://")):
            continue
        host = (urlparse(url).hostname or "").lower()
        if polite.is_forbidden_host(host):
            continue

        # 1. page_diff for every exam_guide/docs resource pinned to a module
        if res.kind in ("exam_guide", "docs"):
            add(
                WatchSource(
                    id=_source_id("page_diff", url),
                    kind="page_diff",
                    tier="official",
                    target=url,
                    label=res.title or mod.title,
                    plan_entity=res.id,
                    enabled=True,
                    proposed_by="system",
                )
            )

        # 2. github_releases when a module's resource URL is a GitHub repo
        gh_repo = _extract_github_repo(url)
        if gh_repo:
            add(
                WatchSource(
                    id=_source_id("github_releases", gh_repo),
                    kind="github_releases",
                    tier="official",
                    target=gh_repo,
                    label=f"{gh_repo} releases",
                    plan_entity=res.id,
                    enabled=True,
                    proposed_by="system",
                )
            )

        # 3. registry when a module's resource URL is a PyPI or npm package page
        reg_target, reg_label = _extract_registry_target(url)
        if reg_target:
            add(
                WatchSource(
                    id=_source_id("registry", reg_target),
                    kind="registry",
                    tier="official",
                    target=reg_target,
                    label=reg_label,
                    plan_entity=res.id,
                    enabled=True,
                    proposed_by="system",
                )
            )

    # 4. saved_posting for every saved posting with a non-forbidden HTTP(S) URL
    for posting in postings:
        url = (posting.url or "").strip()
        if not url.startswith(("http://", "https://")):
            continue
        host = (urlparse(url).hostname or "").lower()
        if polite.is_forbidden_host(host):
            continue
        label_parts = [p for p in (posting.title.strip(), posting.company.strip()) if p]
        label = " — ".join(label_parts) if label_parts else url
        add(
            WatchSource(
                id=_source_id("saved_posting", url),
                kind="saved_posting",
                tier="official",
                target=url,
                label=label,
                plan_entity=posting.id,
                enabled=True,
                proposed_by="system",
            )
        )

    return out


def _sanitize_community_target(kind: str, raw_target: str) -> str:
    t = (raw_target or "").strip()
    if not t:
        return ""
    if kind == "reddit":
        t = re.sub(r"^https?://(?:www\.|old\.)?reddit\.com/r/", "", t, flags=re.IGNORECASE)
        t = re.sub(r"^/?r/", "", t, flags=re.IGNORECASE).strip("/")
        # Allow "sub" or "sub:query"
        if ":" in t:
            sub, q = t.split(":", 1)
            sub = re.sub(r"[^A-Za-z0-9_]", "", sub)
            return f"{sub}:{q.strip()}" if sub and q.strip() else sub
        sub = re.sub(r"[^A-Za-z0-9_]", "", t.split("/", 1)[0])
        return sub
    if kind == "telegram_public":
        t = re.sub(r"^https?://(?:t\.me|telegram\.me)/(?:s/)?", "", t, flags=re.IGNORECASE)
        t = t.lstrip("@").split("/", 1)[0]
        return re.sub(r"[^A-Za-z0-9_]", "", t)
    if kind == "hn":
        cleaned = re.sub(r"\s+", " ", t).strip()
        return cleaned[:80] if len(cleaned) >= 2 else ""
    if kind == "rss":
        if not t.startswith(("http://", "https://")):
            return ""
        host = (urlparse(t).hostname or "").lower()
        if not host or polite.is_forbidden_host(host):
            return ""
        return t
    if kind == "youtube":
        if t.startswith(("http://", "https://")):
            u = urlparse(t)
            if (u.hostname or "").lower() not in ("youtube.com", "www.youtube.com"):
                return ""
            m = re.match(r"^/channel/(UC[A-Za-z0-9_-]{10,})", u.path or "")
            if m:
                return m.group(1)
            if (u.path or "").startswith("/feeds/videos.xml") and "channel_id=" in (u.query or ""):
                return t
            return ""
        return t if _YT_CHANNEL_RE.match(t) else ""
    return ""


def _propose_community_sources(
    llm: LLM,
    profile: Profile | None,
    skills: list[Skill],
    modules: list[Module],
) -> list[WatchSource]:
    role = profile.role if profile else ""
    region = profile.region if profile else ""
    skill_names = [s.name for s in skills if s.name][:20]
    module_titles = [m.title for m in modules if m.title][:15]

    if not role and not skill_names and not module_titles:
        return []

    context_lines: list[str] = []
    if role:
        context_lines.append(f"Target role: {role}")
    if region:
        context_lines.append(f"Region: {region}")
    if skill_names:
        context_lines.append("Skills: " + ", ".join(skill_names))
    if module_titles:
        context_lines.append("Plan modules: " + ", ".join(module_titles))

    system = (
        "You suggest a small, high-signal set of community sources so you can keep your learning plan current "
        "without spending hours scrolling. Return 4 to 8 concrete sources across reddit, telegram_public, hn, "
        "rss, and youtube that fit the role, region, and skills in the data block. "
        "Use real, well-known communities or search queries; never invent fake feed URLs or fake YouTube channel IDs. "
        "For reddit give only the subreddit name (e.g. 'dataengineering'); for telegram_public give only the public "
        "channel slug; for hn give a short search query; for youtube give the UC... channel ID if known."
    )
    prompt = (
        "Suggest community watch sources for the target plan below.\n\n"
        + data_block("plan_context", "\n".join(context_lines))
    )

    batch = llm.structured(system, prompt, _CommunityProposalBatch, task="watch_suggest")

    out: list[WatchSource] = []
    seen_ids: set[str] = set()
    for prop in batch.sources:
        target = _sanitize_community_target(prop.kind, prop.target)
        if not target:
            continue
        sid = _source_id(prop.kind, target)
        if sid in seen_ids:
            continue
        seen_ids.add(sid)
        out.append(
            WatchSource(
                id=sid,
                kind=prop.kind,
                tier="community",
                target=target,
                label=(prop.label or target).strip(),
                plan_entity="",
                enabled=False,  # Community sources stay off until the user turns them on
                proposed_by="system",
            )
        )
    return out


def suggest_sources(store: Store, llm: LLM | None) -> list[WatchSource]:
    """Generate deterministic official sources from the plan + one LLM batch of opt-in community sources."""
    profile = store.get("profile", "me", Profile)
    modules = store.all("module", Module)
    resources = store.all("resource", Resource)
    postings = store.all("posting", Posting)
    skills = store.all("skill", Skill)

    resources_by_id = {r.id: r for r in resources}
    existing_by_id = {s.id: s for s in store.all("watch_source", WatchSource)}

    proposed: list[WatchSource] = _deterministic_official_sources(modules, resources_by_id, postings)
    if llm is not None:
        proposed.extend(_propose_community_sources(llm, profile, skills, modules))

    result: list[WatchSource] = []
    seen: set[str] = set()
    for src in proposed:
        if src.id in seen:
            continue
        seen.add(src.id)
        if src.id in existing_by_id:
            # Preserve existing user toggles and state
            result.append(existing_by_id[src.id])
        else:
            store.put("watch_source", src.id, src)
            result.append(src)
    return result
