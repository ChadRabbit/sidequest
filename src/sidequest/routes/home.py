"""UX v3 home summary and unified target jobs routes."""

from __future__ import annotations

from datetime import date, timedelta
from urllib.parse import urlparse

from fastapi import APIRouter, Query, Request

from .. import service
from ..db import Store
from ..models import (
    Application,
    Attempt,
    Block,
    HomeSummary,
    Job,
    Module,
    Plan,
    Posting,
    Profile,
    ProofStatus,
    Proposal,
    ProviderConfig,
    Sprint,
    SkillState,
    TargetJob,
    UpNext,
    Weakness,
    WeekStrip,
)
from ..outcomes import positioning
from ..views.decoder import decode

router = APIRouter(prefix="/api")

_PROVEN_STATUSES: frozenset[ProofStatus] = frozenset({"self_check", "defended", "artifact_backed"})
_ACTIONABLE_STATUSES: frozenset[str] = frozenset({"in_progress", "todo"})
_LOCAL_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "localhost"})

_PROVIDER_LABELS: dict[str, str] = {
    "claude_cli": "Claude Code",
    "gemini_cli": "Gemini CLI",
    "codex_cli": "Codex CLI",
    "agy": "Antigravity",
    "anthropic": "Anthropic API",
}


def format_provider_label(raw_provider: object) -> str:
    """Format a stored ProviderConfig (or dict) into a human-friendly label."""
    if not raw_provider:
        return ""
    try:
        cfg = (
            raw_provider
            if isinstance(raw_provider, ProviderConfig)
            else ProviderConfig.model_validate(raw_provider)
        )
    except Exception:
        return ""

    if cfg.name == "openai_compat":
        host = (urlparse(cfg.base_url.strip()).hostname or "").lower()
        base_label = "Ollama" if host in _LOCAL_HOSTS else "OpenAI-compatible API"
    else:
        base_label = _PROVIDER_LABELS.get(cfg.name, cfg.name)

    model = cfg.model.strip()
    if model:
        return f"{base_label} · {model}"
    return base_label


def _select_week_sprint(sprints: list[Sprint], today_d: date) -> tuple[int, Sprint] | None:
    """Return (1-based sprint_index, Sprint) for today: containing today, else next, else last."""
    if not sprints:
        return None
    ordered = sorted(sprints, key=lambda s: (s.start, s.index))
    for idx, sprint in enumerate(ordered, start=1):
        if sprint.start <= today_d <= sprint.end:
            return idx, sprint
    for idx, sprint in enumerate(ordered, start=1):
        if sprint.start > today_d:
            return idx, sprint
    return len(ordered), ordered[-1]


def _compute_up_next(
    plan: Plan | None,
    modules: list[Module],
    blocks: list[Block],
    weaknesses: list[Weakness],
    today_d: date,
) -> list[UpNext]:
    """Return the next 2 unpassed, undeferred blocks in plan order after the first Today pick."""
    if plan is None or not blocks:
        return []

    planner_today = service._import("sidequest.planner.today")
    picked: list[Block] = list(
        planner_today.today(
            plan,
            modules,
            blocks,
            minutes=45,
            low_energy=False,
            weaknesses=weaknesses,
            today=today_d,
        )
    )
    if not picked:
        return []

    first = picked[0]
    mod_by_id: dict[str, Module] = {m.id: m for m in modules}
    blocks_by_mod: dict[str, list[Block]] = {}
    for b in blocks:
        blocks_by_mod.setdefault(b.module_id, []).append(b)
    for mod_blocks in blocks_by_mod.values():
        mod_blocks.sort(key=lambda blk: (blk.seq, blk.id))

    def _to_up_next(blk: Block) -> UpNext:
        mod = mod_by_id.get(blk.module_id)
        return UpNext(
            block_id=blk.id,
            title=blk.title,
            module_title=mod.title if mod is not None else blk.module_id,
            minutes=blk.minutes,
        )

    out: list[UpNext] = []
    seen_block_ids: set[str] = {first.id}

    def _append_block(blk: Block) -> bool:
        if blk.id in seen_block_ids or blk.status not in _ACTIONABLE_STATUSES:
            return False
        seen_block_ids.add(blk.id)
        out.append(_to_up_next(blk))
        return len(out) >= 2

    # 1. Remaining blocks from today's picked slice (when 45m picked 2 blocks).
    for blk in picked[1:]:
        if _append_block(blk):
            return out

    # 2. Remaining actionable blocks of the focus block's module after the focus block.
    focus_mod_blocks = blocks_by_mod.get(first.module_id, [])
    focus_pos = next((i for i, b in enumerate(focus_mod_blocks) if b.id == first.id), None)
    if focus_pos is not None:
        ordered_focus_rest = focus_mod_blocks[focus_pos + 1 :] + focus_mod_blocks[:focus_pos]
    else:
        ordered_focus_rest = focus_mod_blocks
    for blk in ordered_focus_rest:
        if _append_block(blk):
            return out

    # 3. Remaining modules in Today / sprint / plan order.
    open_weak_skills = {w.skill_id for w in weaknesses if w.open}
    unfinished_all = {
        mid
        for mid, blks in blocks_by_mod.items()
        if any(b.status in _ACTIONABLE_STATUSES for b in blks)
    }
    order_pos: dict[str, int] = {mid: idx for idx, mid in enumerate(plan.module_order)}

    def _sprint_mod_rank(mid: str) -> tuple[int, int, int, int, int, int, str]:
        m = mod_by_id.get(mid)
        blks = blocks_by_mod.get(mid, [])
        has_in_progress = any(b.status == "in_progress" for b in blks)
        if m is None:
            return (0 if has_in_progress else 1, 0, 0, 0, 1, order_pos.get(mid, 999_999), mid)
        unmet = 1 if any(d in unfinished_all and d != mid for d in m.depends_on) else 0
        weak_rank = 0 if any(s in open_weak_skills for s in m.skills) else 1
        return (
            0 if has_in_progress else 1,
            unmet,
            0 if m.must else 1,
            int(m.reaches),
            weak_rank,
            order_pos.get(mid, 999_999),
            mid,
        )

    cur_sprint = planner_today._select_current_sprint(plan, blocks_by_mod, today_d)
    ordered_mod_ids: list[str] = []
    if cur_sprint is not None:
        cur_mids = sorted(dict.fromkeys(cur_sprint.module_ids), key=_sprint_mod_rank)
        ordered_mod_ids.extend(cur_mids)

    for s in sorted(plan.sprints, key=lambda sp: (sp.start, sp.index)):
        for mid in s.module_ids:
            if mid not in ordered_mod_ids:
                ordered_mod_ids.append(mid)
    for mid in plan.module_order:
        if mid not in ordered_mod_ids:
            ordered_mod_ids.append(mid)
    for m in modules:
        if m.id not in ordered_mod_ids:
            ordered_mod_ids.append(m.id)

    for mid in ordered_mod_ids:
        if mid == first.module_id:
            continue
        for blk in blocks_by_mod.get(mid, []):
            if _append_block(blk):
                return out

    return out


def _compute_streak_days(attempts: list[Attempt], today_d: date) -> int:
    attempt_dates = {att.created_at.date() for att in attempts}
    streak = 0
    cursor = today_d
    if cursor not in attempt_dates:
        cursor -= timedelta(days=1)  # a streak is still alive until the day is over
    while cursor in attempt_dates:
        streak += 1
        cursor -= timedelta(days=1)
    return streak


def build_home_summary(store: Store, *, today_date: date | None = None) -> HomeSummary:
    """Assemble the HomeSummary view model from stored state."""
    today_d = today_date or date.today()
    profile = service.store_get(store, "profile", "me", Profile)
    raw_provider = service.store_kv_get(store, "provider")
    plan_ver = service.store_kv_get(store, "plan_version")
    plan = service.store_get(store, "plan", str(plan_ver), Plan) if plan_ver is not None else None

    modules = service.store_all(store, "module", Module)
    blocks = service.store_all(store, "block", Block)
    postings = service.store_all(store, "posting", Posting)
    states = service.store_all(store, "skill_state", SkillState)
    proposals = service.store_all(store, "proposal", Proposal)
    attempts = service.store_all(store, "attempt", Attempt)
    weaknesses = service.store_all(store, "weakness", Weakness)

    mod_by_id = {m.id: m for m in modules}
    block_by_id = {b.id: b for b in blocks}
    state_by_id = {s.skill_id: s for s in states}

    week: WeekStrip | None = None
    preparing = 0
    if plan is not None and plan.sprints:
        picked_sprint = _select_week_sprint(plan.sprints, today_d)
        if picked_sprint is not None:
            sprint_index, sprint = picked_sprint
            sprint_blocks = [block_by_id[bid] for bid in sprint.block_ids if bid in block_by_id]
            blocks_total = len(sprint_blocks)
            blocks_done = sum(1 for b in sprint_blocks if b.status == "passed")
            minutes_done = sum(float(b.minutes) for b in sprint_blocks if b.status == "passed")
            minutes_planned = sum(float(b.minutes) for b in sprint_blocks)
            week = WeekStrip(
                sprint_index=sprint_index,
                sprint_count=len(plan.sprints),
                start=sprint.start,
                end=sprint.end,
                blocks_done=blocks_done,
                blocks_total=blocks_total,
                minutes_done=minutes_done,
                minutes_planned=minutes_planned,
                next_boundary=sprint.end + timedelta(days=1),
            )
            preparing = sum(
                1
                for mid in dict.fromkeys(sprint.module_ids)
                if (mod := mod_by_id.get(mid)) is not None and mod.status in ("outline", "generating")
            )

    must_skill_ids: set[str] = {
        req.skill_id
        for posting in postings
        for req in posting.requirements
        if req.kind == "must" and req.skill_id
    }
    must_total = len(must_skill_ids)
    must_proven = sum(
        1
        for sid in must_skill_ids
        if (st := state_by_id.get(sid)) is not None and st.status in _PROVEN_STATUSES
    )

    open_updates = sum(1 for p in proposals if p.status == "open")
    queued_updates = sum(
        1 for p in proposals if p.status == "accepted" and p.available_from > today_d
    )

    up_next = _compute_up_next(plan, modules, blocks, weaknesses, today_d)
    streak_days = _compute_streak_days(attempts, today_d)

    return HomeSummary(
        goal=profile.role if profile is not None else "",
        provider_label=format_provider_label(raw_provider),
        week=week,
        must_proven=must_proven,
        must_total=must_total,
        open_updates=open_updates,
        queued_updates=queued_updates,
        preparing=preparing,
        up_next=up_next,
        streak_days=streak_days,
    )


def build_target_jobs(store: Store) -> list[TargetJob]:
    """Assemble TargetJob views for all saved postings in insertion order."""
    postings = service.store_all(store, "posting", Posting)
    if not postings:
        return []

    decoded_by_id = {d.posting_id: d for d in decode(store)}
    apps_by_posting: dict[str, Application] = {}
    for app in service.store_all(store, "application", Application):
        apps_by_posting[app.posting_id] = app

    jobs_by_posting: dict[str, list[Job]] = {}
    for job in service.store_all(store, "job", Job):
        if job.kind != "add_posting":
            continue
        pid = str((job.payload or {}).get("posting_id") or "").strip()
        if pid:
            jobs_by_posting.setdefault(pid, []).append(job)

    targets: list[TargetJob] = []
    for idx, posting in enumerate(postings, start=1):
        posting_jobs = jobs_by_posting.get(posting.id, [])
        latest_job = posting_jobs[-1] if posting_jobs else None
        if latest_job is not None and latest_job.status in ("queued", "running"):
            status = "decoding"
        elif latest_job is not None and latest_job.status == "failed":
            status = "failed"
        else:
            status = "ready"

        title = posting.title.strip() or f"Target job {idx}"
        added_at = posting_jobs[0].created_at if posting_jobs else None
        targets.append(
            TargetJob(
                posting_id=posting.id,
                title=title,
                company=posting.company,
                url=posting.url,
                status=status,
                decoded=decoded_by_id.get(posting.id),
                application=apps_by_posting.get(posting.id),
                has_kit=positioning.get_positioning(store, posting.id) is not None,
                added_at=added_at,
            )
        )

    return targets


@router.get("/home", response_model=HomeSummary)
def get_home(
    request: Request,
    today: date | None = Query(default=None),
) -> HomeSummary:
    store: Store = request.app.state.store
    return build_home_summary(store, today_date=today)


@router.get("/targets", response_model=list[TargetJob])
def get_targets(request: Request) -> list[TargetJob]:
    store: Store = request.app.state.store
    return build_target_jobs(store)
