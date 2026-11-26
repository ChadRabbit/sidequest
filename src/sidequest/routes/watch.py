"""Wave 3 field-watch routes: weekly brief, watch run, sources, suggestions, proposals, setup status."""

from __future__ import annotations

import hashlib
from datetime import date, timedelta
from typing import Literal
from urllib.parse import urlparse

from fastapi import APIRouter, Body, HTTPException, Request
from pydantic import BaseModel

from .. import service
from ..db import Store
from ..fetch import polite
from ..jobs import JobQueue
from ..models import Job, Proposal, SourceKind, WatchSource, WeeklyBrief
from ..providers.base import ProviderError
from ..watch import apply as watch_apply
from ..watch import brief as watch_brief
from ..watch import run as _watch_run  # noqa: F401 - registers 'watch' job handler

router = APIRouter(prefix="/api")

_OFFICIAL_SOURCE_KINDS = frozenset({"page_diff", "github_releases", "registry", "vendor_rss", "saved_posting"})
_URL_SOURCE_KINDS = frozenset({"page_diff", "vendor_rss", "saved_posting", "rss"})


class WatchRunRequest(BaseModel):
    force: bool = False


class AddWatchSourceRequest(BaseModel):
    kind: SourceKind
    target: str
    label: str = ""
    tier: Literal["official", "community"] | None = None
    plan_entity: str = ""
    enabled: bool = True


class PatchWatchSourceRequest(BaseModel):
    enabled: bool


class ProposalActionRequest(BaseModel):
    action: Literal["accept", "decline", "snooze"]


def _source_id(kind: str, target: str) -> str:
    digest = hashlib.sha256(f"{kind}:{target.strip().lower()}".encode("utf-8")).hexdigest()[:16]
    return f"wsrc_{digest}"


def _monday_of(d: date) -> date:
    return d - timedelta(days=d.weekday())


@router.get("/watch/brief", response_model=WeeklyBrief)
def get_watch_brief(request: Request) -> WeeklyBrief:
    store: Store = request.app.state.store
    briefs = service.store_all(store, "brief", WeeklyBrief)
    if not briefs:
        return WeeklyBrief(
            week_start=_monday_of(date.today()),
            items=[],
            radar=[],
            message=watch_brief.EMPTY_BRIEF_MESSAGE,
            llm_calls=0,
        )

    latest = max(briefs, key=lambda b: b.week_start)
    # Refresh proposal statuses from store so accept/decline/snooze updates appear immediately
    refreshed_items: list[Proposal] = []
    for p in latest.items:
        current = service.store_get(store, "proposal", p.id, Proposal)
        refreshed_items.append(current if current is not None else p)
    return latest.model_copy(update={"items": refreshed_items})


@router.post("/watch/run", response_model=Job)
def trigger_watch_run(
    request: Request,
    body: WatchRunRequest | None = Body(default=None),
) -> Job:
    jobs: JobQueue = request.app.state.jobs
    force = bool(body.force) if body is not None else False
    return jobs.submit("watch", {"force": force})


@router.get("/watch/sources", response_model=list[WatchSource])
def list_watch_sources(request: Request) -> list[WatchSource]:
    store: Store = request.app.state.store
    return service.store_all(store, "watch_source", WatchSource)


@router.post("/watch/sources", response_model=WatchSource)
def add_watch_source(body: AddWatchSourceRequest, request: Request) -> WatchSource:
    store: Store = request.app.state.store
    clean_target = (body.target or "").strip()
    if not clean_target:
        raise HTTPException(status_code=400, detail="Source target cannot be empty")

    if body.kind in _URL_SOURCE_KINDS:
        if not clean_target.startswith(("http://", "https://")):
            raise HTTPException(status_code=400, detail="Source target must be an http(s) URL")
        host = (urlparse(clean_target).hostname or "").lower()
        if not host or polite.is_forbidden_host(host):
            raise HTTPException(status_code=400, detail="Host is not allowed")

    tier: Literal["official", "community"] = body.tier or (
        "official" if body.kind in _OFFICIAL_SOURCE_KINDS else "community"
    )
    src = WatchSource(
        id=_source_id(body.kind, clean_target),
        kind=body.kind,
        tier=tier,
        target=clean_target,
        label=(body.label or clean_target).strip(),
        plan_entity=body.plan_entity.strip(),
        enabled=body.enabled,
        proposed_by="user",
    )
    store.put("watch_source", src.id, src)
    return src


@router.patch("/watch/sources/{source_id}", response_model=WatchSource)
def patch_watch_source(
    source_id: str,
    body: PatchWatchSourceRequest,
    request: Request,
) -> WatchSource:
    store: Store = request.app.state.store
    src = service.store_get(store, "watch_source", source_id, WatchSource)
    if src is None:
        raise HTTPException(status_code=404, detail=f"WatchSource '{source_id}' not found")
    updated = src.model_copy(update={"enabled": body.enabled})
    store.put("watch_source", updated.id, updated)
    return updated


@router.delete("/watch/sources/{source_id}")
def delete_watch_source(source_id: str, request: Request) -> dict[str, object]:
    store: Store = request.app.state.store
    src = service.store_get(store, "watch_source", source_id, WatchSource)
    if src is None:
        raise HTTPException(status_code=404, detail=f"WatchSource '{source_id}' not found")
    if src.proposed_by != "user":
        raise HTTPException(
            status_code=400,
            detail="System sources cannot be deleted; disable them instead.",
        )
    store.delete("watch_source", source_id)
    return {"ok": True, "id": source_id}


@router.post("/watch/suggest", response_model=list[WatchSource])
def suggest_watch_sources(request: Request) -> list[WatchSource]:
    store: Store = request.app.state.store
    jobs: JobQueue = request.app.state.jobs
    suggest_mod = service._import("sidequest.watch.suggest")

    llm = None
    try:
        llm = jobs.llm_factory(store)
    except (ProviderError, Exception):
        llm = None

    return list(suggest_mod.suggest_sources(store, llm))


@router.post("/proposals/{proposal_id}", response_model=Proposal)
def act_on_proposal(
    proposal_id: str,
    body: ProposalActionRequest,
    request: Request,
) -> Proposal:
    store: Store = request.app.state.store
    jobs: JobQueue = request.app.state.jobs
    try:
        return watch_apply.apply_proposal(
            store,
            proposal_id,
            body.action,
            submit=jobs.submit,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Proposal '{proposal_id}' not found") from exc


@router.get("/watch/setup")
def get_watch_setup() -> dict[str, bool]:
    reddit_mod = service._import("sidequest.watch.sources.reddit")
    tg_login_mod = service._import("sidequest.watch.sources.telegram_login")
    return {
        "reddit_configured": bool(reddit_mod.is_configured() or reddit_mod.reach_available()),
        "telegram_login_available": bool(tg_login_mod.is_telethon_installed()),
        "telegram_session_present": bool(tg_login_mod.session_exists()),
    }
