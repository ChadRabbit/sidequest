"""FastAPI application factory, REST endpoints, SSE job stream, and SPA serving."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, FastAPI, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from pydantic import BaseModel, Field

from .targets.gaps import covered as covered_skills
from . import service
from .auth import AuthManager, LocalAuthMiddleware, create_auth_router
from .db import Store
from .jobs import JobConflictError, JobQueue, LLMFactory
from .models import (
    Attempt,
    Block,
    ExploreRequest,
    Gap,
    Job,
    Level,
    Module,
    Plan,
    ProbeResult,
    Posting,
    Profile,
    ProviderConfig,
    Resource,
    Seniority,
    Skill,
    SkillState,
    TodayCard,
    Weakness,
)

_DEFAULT_STATIC_DIR = Path(__file__).resolve().parent / "static"
_TERMINAL_OR_PAUSED = frozenset({"done", "failed", "cancelled", "paused"})
_MISSING_UI_HTML = """<!doctype html>
<html lang="en">
  <head><meta charset="utf-8"><title>Sidequest</title></head>
  <body>
    <h1>Sidequest UI is not built</h1>
    <p>Build the frontend in <code>ui/</code> (<code>npm run build</code>) into <code>src/sidequest/static/</code>, then reload.</p>
  </body>
</html>
"""


class OnboardingPostingIn(BaseModel):
    text: str = ""
    url: str = ""
    title: str = ""
    company: str = ""


class OnboardingRequest(BaseModel):
    background_text: str
    role: str
    seniority: Seniority = "mid"
    region: str = ""
    hours_per_week: float = Field(6.0, gt=0)
    deadline: date | None = None
    postings: list[OnboardingPostingIn] = Field(default_factory=list)  # empty = Explore start: the market check supplies postings


class SkillPatchRequest(BaseModel):
    level: Level


class PlanAdjustRequest(BaseModel):
    choice: Literal["extend", "add_hours", "narrow"]
    value: str | float | int | None = None


class BlockAnswerRequest(BaseModel):
    answer: str


class AddResourceRequest(BaseModel):
    skill_id: str
    url: str | None = None
    text: str | None = None
    title: str | None = None


def _include_extra_routers(app: FastAPI) -> None:
    """Mount every `sidequest.routes.<name>.router` (APIRouter with prefix '/api'). Routes reach shared state via
    `request.app.state.store` and `request.app.state.jobs`."""
    import importlib
    import pkgutil

    from . import routes as routes_pkg

    for mod in sorted(pkgutil.iter_modules(routes_pkg.__path__), key=lambda m: m.name):
        module = importlib.import_module(f"{routes_pkg.__name__}.{mod.name}")
        router = getattr(module, "router", None)
        if router is not None:
            app.include_router(router)


class ProviderRoles(BaseModel):
    """Per-role provider overrides. A null role uses the main provider."""

    research: ProviderConfig | None = None
    assess: ProviderConfig | None = None


def _load_provider_roles(store: Store) -> ProviderRoles:
    raw = store.kv_get("provider_roles") or {}
    if not isinstance(raw, dict):
        raw = {}
    parsed: dict[str, ProviderConfig | None] = {}
    for role in ("research", "assess"):
        try:
            parsed[role] = ProviderConfig.model_validate(raw[role]) if raw.get(role) else None
        except Exception:
            parsed[role] = None
    return ProviderRoles(**parsed)


def create_app(
    store: Store | None = None,
    llm_factory: LLMFactory | None = None,
    *,
    token: str | None = None,
    port: int | None = None,
    run_inline: bool = False,
    static_dir: Path | None = None,
) -> FastAPI:
    """Create the configured FastAPI application for Sidequest v2."""
    db_store = store or Store()
    auth = AuthManager(token=token, port=port)
    job_queue = JobQueue(db_store, llm_factory=llm_factory, run_inline=run_inline)
    resolved_static = (static_dir or _DEFAULT_STATIC_DIR).resolve()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        job_queue.start()
        try:
            yield
        finally:
            job_queue.stop()

    app = FastAPI(
        title="Sidequest v2 API",
        version="2.0.0",
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )
    app.state.store = db_store
    app.state.jobs = job_queue
    app.state.auth = auth
    app.state.auth_token = auth.token

    app.add_middleware(LocalAuthMiddleware, auth=auth)
    app.include_router(create_auth_router(auth))

    api = APIRouter(prefix="/api")

    @api.get("/state")
    def get_state() -> dict[str, Any]:
        raw_provider = service.store_kv_get(db_store, "provider")
        provider = ProviderConfig.model_validate(raw_provider) if raw_provider else None
        profile = service.store_get(db_store, "profile", "me", Profile)
        plan_version = service.store_kv_get(db_store, "plan_version")
        all_jobs = service.store_all(db_store, "job", Job)
        active_job = next(
            (j for j in reversed(all_jobs) if j.status in ("queued", "running", "paused")),
            None,
        )
        return {
            "setup_done": provider is not None,
            "provider": provider.model_dump() if provider else None,
            "has_profile": profile is not None,
            "plan_version": plan_version,
            "active_job": active_job.model_dump(mode="json") if active_job else None,
        }

    @api.get("/providers", response_model=list[ProbeResult])
    def list_providers(refresh: bool = False) -> list[ProbeResult]:
        from .providers import registry

        raw = db_store.kv_get("provider")
        try:
            saved = ProviderConfig.model_validate(raw) if raw else None
        except Exception:
            saved = None
        return registry.probe_all_cached(saved, refresh=refresh)

    @api.post("/providers/select", response_model=ProviderConfig)
    def select_provider(config: ProviderConfig) -> ProviderConfig:
        db_store.kv_set("provider", config.model_dump())
        return config

    @api.get("/providers/roles", response_model=ProviderRoles)
    def get_provider_roles() -> ProviderRoles:
        return _load_provider_roles(db_store)

    @api.put("/providers/roles", response_model=ProviderRoles)
    def put_provider_roles(body: ProviderRoles) -> ProviderRoles:
        from .providers import registry

        # Check every role before storing any, so a rejected PUT changes nothing.
        for role in ("research", "assess"):
            cfg: ProviderConfig | None = getattr(body, role)
            if cfg is None:
                continue
            probed = registry.probe_all_cached(cfg)
            match = next((r for r in probed if r.name == cfg.name), None)
            if match is None:
                raise HTTPException(
                    status_code=400,
                    detail=f"{role}: provider '{cfg.name}' cannot be checked here. Pick another provider.",
                )
            if match.status != "ready":
                raise HTTPException(status_code=400, detail=f"{role}: {match.hint or match.status}")
        db_store.kv_set("provider_roles", body.model_dump())
        return body

    @api.post("/resume")
    async def upload_resume(file: UploadFile = File(...)) -> dict[str, str]:
        data = await file.read()
        if not data:
            raise HTTPException(status_code=400, detail="Uploaded file is empty")
        profile_resume = service._import("sidequest.profile.resume")
        text = profile_resume.extract_pdf_text(data)
        return {"text": text}

    @api.post("/onboarding", response_model=Job)
    def start_onboarding(body: OnboardingRequest) -> Job:
        has_content = any((p.text.strip() or p.url.strip()) for p in body.postings)
        if body.postings and not has_content:
            raise HTTPException(
                status_code=400,
                detail="Provide at least one posting with text or a URL.",
            )
        return job_queue.submit("onboard", body.model_dump(mode="json"))

    @api.post("/explore", response_model=Job)
    def start_explore(body: ExploreRequest) -> Job:
        if not body.background_text.strip():
            raise HTTPException(status_code=400, detail="Add a short background to explore directions.")
        return job_queue.submit("explore", body.model_dump(mode="json"))

    @api.get("/explore")
    def get_explore() -> dict[str, Any]:
        return {"directions": db_store.kv_get("explore_directions") or []}

    @api.get("/skills", response_model=list[SkillState])
    def list_skills() -> list[SkillState]:
        return service.store_all(db_store, "skill_state", SkillState)

    @api.patch("/skills/{skill_id}", response_model=SkillState)
    def update_skill(skill_id: str, body: SkillPatchRequest) -> SkillState:
        state = service.store_get(db_store, "skill_state", skill_id, SkillState)
        if state is None:
            raise HTTPException(status_code=404, detail=f"Skill '{skill_id}' not found")
        updated = state.model_copy(update={"level": Level(body.level)})
        db_store.put("skill_state", skill_id, updated)
        return updated

    @api.post("/plan", response_model=Job)
    def create_plan() -> Job:
        if service.store_get(db_store, "profile", "me", Profile) is None:
            raise HTTPException(status_code=400, detail="Complete onboarding before building a plan.")
        if not service.store_all(db_store, "skill_state", SkillState):
            raise HTTPException(
                status_code=400,
                detail="No skills were found yet, so there is nothing to plan. Finish choosing a direction first.",
            )
        return job_queue.submit("plan", {})

    @api.get("/jobs/{job_id}", response_model=Job)
    def get_job(job_id: str) -> Job:
        job = service.store_get(db_store, "job", job_id, Job)
        if job is None:
            raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found")
        return job

    @api.get("/jobs/{job_id}/events")
    async def job_events(job_id: str) -> StreamingResponse:
        if service.store_get(db_store, "job", job_id, Job) is None:
            raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found")

        async def event_stream() -> AsyncIterator[str]:
            loop = asyncio.get_running_loop()
            wakeup = asyncio.Event()
            job_queue.subscribe(job_id, loop, wakeup)
            last_signature: tuple[Any, ...] | None = None
            try:
                while True:
                    wakeup.clear()
                    current = service.store_get(db_store, "job", job_id, Job)
                    if current is None:
                        break
                    sig = (
                        current.status,
                        current.step,
                        current.progress,
                        current.error,
                        current.updated_at.isoformat(),
                    )
                    if sig != last_signature:
                        last_signature = sig
                        yield f"data: {current.model_dump_json()}\n\n"
                    if current.status in _TERMINAL_OR_PAUSED:
                        break
                    try:
                        await asyncio.wait_for(wakeup.wait(), timeout=15.0)
                    except TimeoutError:
                        yield ": keepalive\n\n"
            finally:
                job_queue.unsubscribe(job_id, loop, wakeup)

        return StreamingResponse(
            event_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    @api.post("/jobs/{job_id}/resume", response_model=Job)
    def resume_job(job_id: str) -> Job:
        try:
            return job_queue.resume(job_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found") from exc

    @api.post("/jobs/{job_id}/cancel", response_model=Job)
    def cancel_job(job_id: str) -> Job:
        try:
            return job_queue.cancel(job_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found") from exc
        except JobConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @api.post("/jobs/{job_id}/retry", response_model=Job)
    def retry_job(job_id: str) -> Job:
        try:
            return job_queue.retry(job_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found") from exc
        except JobConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @api.get("/plan")
    def get_plan() -> dict[str, Any]:
        plan_ver = service.store_kv_get(db_store, "plan_version")
        plan = service.store_get(db_store, "plan", str(plan_ver), Plan) if plan_ver is not None else None
        profile = service.store_get(db_store, "profile", "me", Profile)
        return {
            "plan": plan.model_dump(mode="json") if plan else None,
            "modules": [m.model_dump(mode="json") for m in service.store_all(db_store, "module", Module)],
            "resources": [r.model_dump(mode="json") for r in service.store_all(db_store, "resource", Resource)],
            "gaps": [g.model_dump(mode="json") for g in service.store_all(db_store, "gap", Gap)],
            "blocks": [b.model_dump(mode="json") for b in service.store_all(db_store, "block", Block)],
            "profile": profile.model_dump(mode="json") if profile else None,
            "covered": covered_skills(
                service.target_postings(db_store),
                service.store_all(db_store, "skill_state", SkillState),
            ),
        }

    @api.post("/plan/adjust", response_model=Job)
    def adjust_plan(body: PlanAdjustRequest) -> Job:
        if service.store_get(db_store, "profile", "me", Profile) is None:
            raise HTTPException(status_code=400, detail="Profile not found")
        return job_queue.submit(
            "plan",
            {"adjust": {"choice": body.choice, "value": body.value}},
        )

    @api.post("/plan/rebalance", response_model=Plan)
    def rebalance_plan() -> Plan:
        plan_ver = service.store_kv_get(db_store, "plan_version")
        if plan_ver is None:
            raise HTTPException(status_code=404, detail="No plan found")
        plan = service.store_get(db_store, "plan", str(plan_ver), Plan)
        if plan is None:
            raise HTTPException(status_code=404, detail="No plan found")
        planner_rebalance = service._import("sidequest.planner.rebalance")
        blocks = service.store_all(db_store, "block", Block)
        updated = planner_rebalance.rebalance(plan, date.today(), blocks=blocks)
        db_store.put("plan", str(updated.version), updated)
        return updated

    @api.get("/today", response_model=list[TodayCard])
    def get_today(
        minutes: int = Query(45),
        low_energy: bool = Query(False),
    ) -> list[TodayCard]:
        if minutes not in (20, 45, 90):
            raise HTTPException(status_code=422, detail="minutes must be 20, 45, or 90")
        typed_minutes: Literal[20, 45, 90] = minutes  # type: ignore[assignment]
        return service.assemble_today_cards(db_store, minutes=typed_minutes, low_energy=low_energy)

    @api.post("/blocks/{block_id}/start", response_model=Block)
    def start_block(block_id: str) -> Block:
        block = service.store_get(db_store, "block", block_id, Block)
        if block is None:
            raise HTTPException(status_code=404, detail=f"Block '{block_id}' not found")
        if block.status == "todo":
            block = block.model_copy(update={"status": "in_progress"})
            db_store.put("block", block.id, block)
        return block

    @api.post("/blocks/{block_id}/answer", response_model=Job)
    def answer_block(block_id: str, body: BlockAnswerRequest) -> Job:
        block = service.store_get(db_store, "block", block_id, Block)
        if block is None:
            raise HTTPException(status_code=404, detail=f"Block '{block_id}' not found")
        if not body.answer.strip():
            raise HTTPException(status_code=400, detail="Answer cannot be empty")
        return job_queue.submit("grade", {"block_id": block_id, "answer": body.answer})

    @api.post("/blocks/{block_id}/defer", response_model=Block)
    def defer_block(block_id: str) -> Block:
        block = service.store_get(db_store, "block", block_id, Block)
        if block is None:
            raise HTTPException(status_code=404, detail=f"Block '{block_id}' not found")
        updated = block.model_copy(update={"status": "deferred"})
        db_store.put("block", updated.id, updated)
        return updated

    @api.get("/blocks/{block_id}/help")
    def get_block_help(block_id: str) -> dict[str, str]:
        block = service.store_get(db_store, "block", block_id, Block)
        if block is None:
            raise HTTPException(status_code=404, detail=f"Block '{block_id}' not found")
        out: dict[str, str] = {}
        if block.escape_stage >= 1:
            out["worked_example"] = block.worked_example
        if block.escape_stage >= 2:
            out["drill_prompt"] = block.drill_prompt
        return out

    @api.get("/proof")
    def get_proof() -> dict[str, Any]:
        skills = service.store_all(db_store, "skill_state", SkillState)
        skill_catalog = service.store_all(db_store, "skill", Skill)
        blocks = service.store_all(db_store, "block", Block)
        attempts = service.store_all(db_store, "attempt", Attempt)
        weaknesses = service.store_all(db_store, "weakness", Weakness)

        skill_name_by_id: dict[str, str] = {s.id: s.name for s in skill_catalog if s.name}
        for st in skills:
            if st.name:
                skill_name_by_id[st.skill_id] = st.name

        block_by_id: dict[str, Block] = {b.id: b for b in blocks}

        hydrated_attempts: list[dict[str, Any]] = []
        for att in attempts:
            blk = block_by_id.get(att.block_id)
            crit_text_by_id = {c.id: c.text for c in blk.rubric.criteria} if blk is not None else {}
            hydrated_results = [
                r.model_copy(update={"text": r.text or crit_text_by_id.get(r.criterion_id, "")})
                for r in att.results
            ]
            hydrated = att.model_copy(
                update={
                    "block_title": att.block_title or (blk.title if blk is not None else ""),
                    "results": hydrated_results,
                }
            )
            hydrated_attempts.append(hydrated.model_dump(mode="json"))

        hydrated_weaknesses: list[dict[str, Any]] = []
        for w in weaknesses:
            blk = block_by_id.get(w.block_id)
            hydrated_w = w.model_copy(
                update={
                    "skill_name": w.skill_name or skill_name_by_id.get(w.skill_id, ""),
                    "block_title": w.block_title or (blk.title if blk is not None else ""),
                }
            )
            hydrated_weaknesses.append(hydrated_w.model_dump(mode="json"))

        return {
            "skills": [s.model_dump(mode="json") for s in skills],
            "attempts": hydrated_attempts,
            "weaknesses": hydrated_weaknesses,
        }

    @api.post("/resources", response_model=Resource)
    def add_resource(body: AddResourceRequest) -> Resource:
        if not (body.url and body.url.strip()) and not (body.text and body.text.strip()):
            raise HTTPException(status_code=400, detail="Provide a URL or pasted text.")
        user_res_mod = service._import("sidequest.tracks.user_resource")
        resource = user_res_mod.add_user_resource(
            db_store,
            body.skill_id,
            url=body.url,
            text=body.text,
            title=body.title,
        )
        db_store.put("resource", resource.id, resource)
        return resource

    app.include_router(api)
    _include_extra_routers(app)

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa_fallback(full_path: str):
        if full_path == "api" or full_path.startswith("api/") or full_path == "openapi.json":
            raise HTTPException(status_code=404, detail="Not found")

        index_file = resolved_static / "index.html"
        if not index_file.is_file():
            return HTMLResponse(_MISSING_UI_HTML, status_code=200)

        rel = full_path.lstrip("/")
        if rel:
            candidate = (resolved_static / rel).resolve()
            try:
                candidate.relative_to(resolved_static)
            except ValueError as exc:
                raise HTTPException(status_code=404, detail="Not found") from exc
            if candidate.is_file():
                return FileResponse(candidate)

        return FileResponse(index_file)

    return app
