"""Background job handler for adding a target posting (`kind='add_posting'`)."""

from __future__ import annotations

import hashlib
import inspect
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

from .. import service
from ..db import Store, now
from ..jobs import register_handler
from ..models import (
    Gap,
    Job,
    Level,
    Module,
    Plan,
    Posting,
    Proposal,
    Resource,
    Signal,
    Skill,
    SkillState,
)
from ..providers.base import LLM
from .positioning import _align_requirements_with_known_skills

ProgressCallback = Callable[[str, float], None]
SubmitJobFn = Callable[[str, dict[str, Any] | None], Job]


def _short_hash(seed: str) -> str:
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:16]


def _next_sprint_boundary(plan: Plan | None, today_d: date) -> date:
    if plan is not None and plan.sprints:
        ordered = sorted(plan.sprints, key=lambda s: (s.start, s.index))
        cur = next((s for s in ordered if s.start <= today_d <= s.end), None)
        if cur is None:
            cur = next((s for s in ordered if s.start > today_d), ordered[-1])
        return cur.end + timedelta(days=1)
    days_until_monday = (7 - today_d.weekday()) % 7
    return today_d + timedelta(days=days_until_monday or 7)


def _read_posting_url(url: str, store: Store) -> Resource:
    fetch_extract = service._import("sidequest.fetch.extract")
    sig = inspect.signature(fetch_extract.read)
    if "store" in sig.parameters:
        return fetch_extract.read(url, store=store)
    return fetch_extract.read(url)


def add_posting_job(
    store: Store,
    llm: LLM,
    payload: dict[str, Any],
    progress: ProgressCallback,
    _submit: SubmitJobFn,
    *,
    today_date: date | None = None,
) -> dict[str, Any]:
    """Fetch URL if needed, extract requirements + metadata, recompute gaps, and propose new skills."""
    posting_id = str((payload or {}).get("posting_id") or "").strip()
    if not posting_id:
        raise ValueError("posting_id is required for add_posting job")

    posting = service.store_get(store, "posting", posting_id, Posting)
    if posting is None:
        raise ValueError(f"Posting '{posting_id}' not found")

    if not posting.text.strip():
        if not posting.url.strip():
            raise ValueError("Posting text is empty.")
        progress("Fetching posting URL", 0.15)
        res = _read_posting_url(posting.url.strip(), store)
        if not res.readable:
            raise ValueError(
                f"Could not extract readable text from URL '{posting.url}'; paste the posting text instead."
            )
        section_text = "\n\n".join(
            sec.text.strip() for sec in res.sections if sec.text and sec.text.strip()
        ).strip()
        text = section_text or str(getattr(res, "text", "") or "").strip() or res.title.strip()
        if not text:
            raise ValueError("Posting text is empty.")
        posting = posting.model_copy(
            update={
                "text": text,
                "title": posting.title.strip() or res.title.strip(),
                "company": posting.company.strip() or res.publisher.strip(),
            }
        )

    progress("Extracting requirements from posting", 0.45)
    targets_req = service._import("sidequest.targets.requirements")
    if hasattr(targets_req, "extract_with_meta"):
        reqs_raw, ext_title, ext_company = targets_req.extract_with_meta(llm, posting)
        extracted = list(reqs_raw)
        title = posting.title.strip() or str(ext_title or "").strip()
        company = posting.company.strip() or str(ext_company or "").strip()
    else:
        extracted = list(targets_req.extract(llm, posting))
        title = posting.title.strip()
        company = posting.company.strip()

    aligned = _align_requirements_with_known_skills(store, extracted)
    posting = posting.model_copy(
        update={
            "title": title,
            "company": company,
            "requirements": aligned,
        }
    )
    store.put("posting", posting.id, posting)

    progress("Checking skill gaps against your plan", 0.75)
    all_postings = service.store_all(store, "posting", Posting)
    all_states = service.store_all(store, "skill_state", SkillState)
    targets_gaps = service._import("sidequest.targets.gaps")
    computed_gaps: list[Gap] = list(targets_gaps.gaps(all_postings, all_states))
    store.clear("gap")
    for g in computed_gaps:
        store.put("gap", g.skill_id, g)

    # Ensure new skills also have Skill / SkillState records for display names in UI and Proof.
    known_skills = {s.id for s in service.store_all(store, "skill", Skill)}
    known_states = {s.skill_id for s in all_states}
    for req in aligned:
        if req.skill_id and req.skill_id not in known_skills:
            store.put("skill", req.skill_id, Skill(id=req.skill_id, name=req.name))
            known_skills.add(req.skill_id)
        if req.skill_id and req.skill_id not in known_states:
            store.put(
                "skill_state",
                req.skill_id,
                SkillState(skill_id=req.skill_id, name=req.name, level=Level.NEW, status="self_assessed"),
            )
            known_states.add(req.skill_id)

    modules = service.store_all(store, "module", Module)
    covered_skills = {sid for mod in modules for sid in mod.skills}
    posting_skill_ids = {req.skill_id for req in aligned if req.skill_id}

    existing_signals = {s.id: s for s in service.store_all(store, "signal", Signal)}
    existing_proposals = service.store_all(store, "proposal", Proposal)
    active_new_req_skills = {
        existing_signals[p.signal_id].target_id
        for p in existing_proposals
        if p.signal_id in existing_signals
        and existing_signals[p.signal_id].event == "new_requirement"
        and p.status in ("open", "accepted")
    }

    today_d = today_date or date.today()
    plan_ver = service.store_kv_get(store, "plan_version")
    plan = service.store_get(store, "plan", str(plan_ver), Plan) if plan_ver is not None else None
    next_boundary = _next_sprint_boundary(plan, today_d)
    posting_label = posting.title.strip() or posting.company.strip() or "New target job"
    ts = now()

    new_skills: list[str] = []
    proposal_ids: list[str] = []

    for gap in computed_gaps:
        if gap.skill_id in covered_skills:
            continue
        if gap.skill_id not in posting_skill_ids:
            continue
        if gap.skill_id in active_new_req_skills:
            continue

        sig_id = f"sig_req_{_short_hash(f'{posting.id}:{gap.skill_id}')}"
        prop_id = f"prop_req_{_short_hash(sig_id)}"
        sig = Signal(
            id=sig_id,
            item_ids=[],
            target_kind="skill",
            target_id=gap.skill_id,
            event="new_requirement",
            tier="official",
            independent_sources=1,
            platforms=["posting"],
            first_seen=ts,
            last_seen=ts,
            agree=1,
            summary=f"{posting_label} asks for {gap.name}",
        )
        prop = Proposal(
            id=prop_id,
            signal_id=sig.id,
            impact="integrates",
            title=f"Add {gap.name} (asked by {posting_label})",
            plan_effect=f"Adds a {gap.name} module from {next_boundary.isoformat()}",
            status="open",
            available_from=next_boundary,
            created_at=ts,
        )
        store.put("signal", sig.id, sig)
        store.put("proposal", prop.id, prop)
        active_new_req_skills.add(gap.skill_id)
        new_skills.append(gap.name)
        proposal_ids.append(prop.id)

    progress("Target job ready", 1.0)
    return {
        "posting_id": posting.id,
        "new_skills": new_skills,
        "proposals": proposal_ids,
    }


register_handler("add_posting", add_posting_job)
