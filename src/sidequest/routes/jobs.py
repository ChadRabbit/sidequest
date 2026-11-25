"""Wave 3 jobs and outcomes routes: applications CRUD, advisories, postings, and positioning kits."""

from __future__ import annotations

import inspect
import uuid
from datetime import date
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from .. import service
from ..db import Store
from ..jobs import JobQueue, register_handler
from ..models import Advisory, Application, Job, PositioningKit, Posting, Resource
from ..outcomes import advisory, applications, positioning

router = APIRouter(prefix="/api")

# Ensure the 'positioning' background job handler is registered at import time of this routes module.
register_handler("positioning", positioning.handle_positioning_job)


class ApplicationCreateRequest(BaseModel):
    id: str | None = None
    posting_id: str
    status: applications.ApplicationStatus = "saved"
    applied_on: date | None = None
    updated_on: date | None = None
    notes: str = ""
    topics: list[str] = Field(default_factory=list)


class ApplicationPatchRequest(BaseModel):
    posting_id: str | None = None
    status: applications.ApplicationStatus | None = None
    applied_on: date | None = None
    updated_on: date | None = None
    notes: str | None = None
    topics: list[str] | None = None


class PostingCreateRequest(BaseModel):
    id: str | None = None
    text: str | None = None
    url: str | None = None
    title: str = ""
    company: str = ""


def _read_posting_url(url: str, store: Store) -> Resource:
    """Fetch readable text for a posting URL via `sidequest.fetch.extract.read`."""
    fetch_extract = service._import("sidequest.fetch.extract")
    sig = inspect.signature(fetch_extract.read)
    if "store" in sig.parameters:
        return fetch_extract.read(url, store=store)
    return fetch_extract.read(url)


def _next_posting_id(store: Store, requested_id: str | None = None) -> str:
    if requested_id and requested_id.strip():
        return requested_id.strip()
    existing = {p.id for p in service.store_all(store, "posting", Posting)}
    idx = len(existing) + 1
    while f"post_{idx}" in existing:
        idx += 1
    candidate = f"post_{idx}"
    return candidate if candidate not in existing else f"post_{uuid.uuid4().hex[:8]}"


@router.get("/applications", response_model=list[Application])
def get_applications(request: Request) -> list[Application]:
    store: Store = request.app.state.store
    return applications.list_applications(store)


@router.post("/applications", response_model=Application)
def post_application(body: ApplicationCreateRequest, request: Request) -> Application:
    store: Store = request.app.state.store
    if not body.posting_id.strip():
        raise HTTPException(status_code=400, detail="posting_id cannot be empty")
    return applications.create_application(
        store,
        body.posting_id,
        id=body.id,
        status=body.status,
        applied_on=body.applied_on,
        updated_on=body.updated_on,
        notes=body.notes,
        topics=body.topics,
    )


@router.patch("/applications/{application_id}", response_model=Application)
def patch_application(
    application_id: str,
    body: ApplicationPatchRequest,
    request: Request,
) -> Application:
    store: Store = request.app.state.store
    changes: dict[str, Any] = body.model_dump(exclude_unset=True)
    try:
        return applications.update_application(store, application_id, changes)
    except applications.ApplicationNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/advisories", response_model=list[Advisory])
def get_advisories(
    request: Request,
    today: date | None = Query(default=None),
) -> list[Advisory]:
    store: Store = request.app.state.store
    return advisory.evaluate(store, today=today)


@router.post("/advisories/{advisory_id}/dismiss", response_model=Advisory)
def post_dismiss_advisory(advisory_id: str, request: Request) -> Advisory:
    store: Store = request.app.state.store
    try:
        return advisory.dismiss(store, advisory_id)
    except advisory.AdvisoryNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/postings", response_model=list[Posting])
def get_postings(request: Request) -> list[Posting]:
    store: Store = request.app.state.store
    return service.store_all(store, "posting", Posting)


@router.post("/postings", response_model=Posting)
def post_posting(body: PostingCreateRequest, request: Request) -> Posting:
    store: Store = request.app.state.store
    text = (body.text or "").strip()
    url = (body.url or "").strip()
    title = (body.title or "").strip()
    company = (body.company or "").strip()

    if not text and not url:
        raise HTTPException(status_code=400, detail="Provide posting text or a URL.")

    if url and not text:
        res = _read_posting_url(url, store)
        if not res.readable:
            raise HTTPException(
                status_code=400,
                detail=f"Could not extract readable text from URL '{url}'; paste the posting text instead.",
            )
        section_text = "\n\n".join(
            sec.text.strip() for sec in res.sections if sec.text and sec.text.strip()
        ).strip()
        text = section_text or str(getattr(res, "text", "") or "").strip() or res.title.strip()
        title = title or res.title.strip()
        company = company or res.publisher.strip()

    if not text:
        raise HTTPException(status_code=400, detail="Posting text is empty.")

    posting_id = _next_posting_id(store, body.id)
    posting = Posting(
        id=posting_id,
        source="pasted",
        url=url,
        title=title or f"Posting {posting_id}",
        company=company,
        text=text,
        requirements=[],
    )
    store.put("posting", posting.id, posting)
    return posting


@router.post("/postings/{posting_id}/positioning", response_model=Job)
def post_posting_positioning(posting_id: str, request: Request) -> Job:
    store: Store = request.app.state.store
    jobs: JobQueue = request.app.state.jobs

    posting = service.store_get(store, "posting", posting_id, Posting)
    if posting is None:
        raise HTTPException(status_code=404, detail=f"Posting '{posting_id}' not found")

    return jobs.submit("positioning", {"posting_id": posting_id})


@router.get("/postings/{posting_id}/positioning", response_model=PositioningKit | None)
def get_posting_positioning(posting_id: str, request: Request) -> PositioningKit | None:
    store: Store = request.app.state.store
    return positioning.get_positioning(store, posting_id)
