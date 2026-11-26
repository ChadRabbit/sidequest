"""Weekly progress view since profile creation: passed blocks, study hours, proof tiers, and posting fit."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from .. import service
from ..db import Store
from ..models import (
    Attempt,
    Block,
    Level,
    Module,
    Posting,
    Profile,
    ProgressPoint,
    ProofStatus,
    SkillState,
)
from .decoder import decode

_ALL_PROOF_STATUSES: tuple[ProofStatus, ...] = (
    "self_assessed",
    "self_check",
    "defended",
    "artifact_backed",
)

_STATUS_RANK: dict[ProofStatus, int] = {
    "self_assessed": 0,
    "self_check": 1,
    "defended": 2,
    "artifact_backed": 3,
}


def _to_date(value: date | datetime | None, fallback: date) -> date:
    if value is None:
        return fallback
    if isinstance(value, datetime):
        return value.date()
    return value


def _higher_status(a: ProofStatus, b: ProofStatus) -> ProofStatus:
    return b if _STATUS_RANK[b] > _STATUS_RANK[a] else a


def _higher_level(a: Level, b: Level) -> Level:
    return Level(max(int(a), int(b)))


def progress(store: Store, today: date | None = None) -> list[ProgressPoint]:
    """Compute weekly ProgressPoint snapshots from profile creation through `today`."""
    today_d = _to_date(today, date.today())

    profile = service.store_get(store, "profile", "me", Profile)
    attempts = service.store_all(store, "attempt", Attempt)
    blocks = service.store_all(store, "block", Block)
    modules = service.store_all(store, "module", Module)
    states = service.store_all(store, "skill_state", SkillState)
    postings = service.store_all(store, "posting", Posting)

    if profile is None and not attempts and not blocks and not states and not postings:
        return []

    passing_attempts = [a for a in attempts if a.passed]

    # Determine start date from profile.created_at, adjusted backward in 7-day steps if earlier attempts exist.
    if profile is not None and profile.created_at is not None:
        start_date = profile.created_at.date()
    elif attempts:
        start_date = min(a.created_at.date() for a in attempts)
    else:
        start_date = today_d

    if start_date > today_d:
        start_date = today_d

    if attempts:
        earliest_attempt = min(a.created_at.date() for a in attempts)
        while start_date > earliest_attempt:
            start_date -= timedelta(days=7)

    # Weeks are Monday-based everywhere in the app.
    start_date -= timedelta(days=start_date.weekday())

    # Map each passed block to the date it was passed.
    first_pass_by_block: dict[str, date] = {}
    for att in sorted(passing_attempts, key=lambda a: a.created_at):
        att_date = att.created_at.date()
        if att.block_id not in first_pass_by_block or att_date < first_pass_by_block[att.block_id]:
            first_pass_by_block[att.block_id] = att_date

    # Propagate module test-out pass date to sibling passed blocks of the same module that lack direct attempts.
    blocks_by_id: dict[str, Block] = {b.id: b for b in blocks}
    blocks_by_module: dict[str, list[Block]] = {}
    for blk in blocks:
        blocks_by_module.setdefault(blk.module_id, []).append(blk)

    for mod_id, mod_blocks in blocks_by_module.items():
        mod_pass_dates = [first_pass_by_block[b.id] for b in mod_blocks if b.id in first_pass_by_block]
        if mod_pass_dates and all(b.status == "passed" for b in mod_blocks):
            mod_date = max(mod_pass_dates)
            for b in mod_blocks:
                if b.id not in first_pass_by_block:
                    first_pass_by_block[b.id] = mod_date

    # Any block marked passed in store without any attempt defaults to today_d.
    for blk in blocks:
        if blk.status == "passed" and blk.id not in first_pass_by_block:
            first_pass_by_block[blk.id] = today_d

    # Determine completion dates for modules whose blocks have dated passing attempts.
    module_completion: dict[str, tuple[date, Module, ProofStatus]] = {}
    for mod in modules:
        mod_blocks = blocks_by_module.get(mod.id, [])
        if not mod_blocks:
            continue
        if all(b.id in first_pass_by_block for b in mod_blocks):
            comp_date = max(first_pass_by_block[b.id] for b in mod_blocks)
            all_grounded = all(b.grounded for b in mod_blocks)
            cand_status: ProofStatus = "defended" if all_grounded else "self_check"
            module_completion[mod.id] = (comp_date, mod, cand_status)

    dated_promoted_skills: set[str] = {
        sid
        for (_cdate, mod, _status) in module_completion.values()
        for sid in mod.skills
    }

    # Build baseline (week 0 pre-attempt) skill states.
    base_states_by_id: dict[str, SkillState] = {}
    for st in states:
        if st.skill_id in dated_promoted_skills and st.status in ("self_check", "defended"):
            base_states_by_id[st.skill_id] = st.model_copy(
                update={"status": "self_assessed"}
            )
        else:
            base_states_by_id[st.skill_id] = st.model_copy(deep=True)

    for (_cdate, mod, _status) in module_completion.values():
        for sid in mod.skills:
            if sid not in base_states_by_id:
                base_states_by_id[sid] = SkillState(
                    skill_id=sid,
                    name=sid,
                    level=Level.NEW,
                    status="self_assessed",
                )

    # Generate week buckets from start_date through today_d.
    week_starts: list[date] = []
    cursor = start_date
    while cursor <= today_d:
        week_starts.append(cursor)
        cursor += timedelta(days=7)
    if not week_starts:
        week_starts.append(today_d)

    points: list[ProgressPoint] = []
    for idx, w_start in enumerate(week_starts):
        is_last_week = idx == len(week_starts) - 1
        w_end = today_d if (is_last_week and today_d >= w_start + timedelta(days=6)) else (w_start + timedelta(days=6))

        # Passed blocks in [w_start, w_start + 7 days) (or >= w_start for the final week if today_d falls in it)
        passed_block_ids_in_week: list[str] = []
        for bid, p_date in first_pass_by_block.items():
            if is_last_week:
                in_bucket = w_start <= p_date <= max(w_end, today_d)
            else:
                in_bucket = w_start <= p_date < (w_start + timedelta(days=7))
            if in_bucket:
                passed_block_ids_in_week.append(bid)

        blocks_passed = len(passed_block_ids_in_week)
        minutes_sum = sum(
            float(blocks_by_id[bid].minutes)
            for bid in passed_block_ids_in_week
            if bid in blocks_by_id
        )
        hours = round(minutes_sum / 60.0, 2)

        # Compute cumulative skill states as of end of this week.
        week_states_map: dict[str, SkillState] = {
            sid: st.model_copy(deep=True) for sid, st in base_states_by_id.items()
        }
        cutoff = max(w_end, today_d) if is_last_week else w_end
        for _mid, (comp_date, mod, cand_status) in module_completion.items():
            if comp_date <= cutoff:
                for sid in mod.skills:
                    cur_st = week_states_map.get(sid)
                    if cur_st is None:
                        week_states_map[sid] = SkillState(
                            skill_id=sid,
                            name=sid,
                            level=mod.reaches,
                            status=cand_status,
                        )
                    else:
                        week_states_map[sid] = cur_st.model_copy(
                            update={
                                "level": _higher_level(cur_st.level, mod.reaches),
                                "status": _higher_status(cur_st.status, cand_status),
                            }
                        )

        # In the final week, also honor any direct status elevations present on stored SkillStates.
        if is_last_week:
            for st in states:
                cur_st = week_states_map.get(st.skill_id)
                if cur_st is None:
                    week_states_map[st.skill_id] = st.model_copy(deep=True)
                else:
                    week_states_map[st.skill_id] = cur_st.model_copy(
                        update={
                            "level": _higher_level(cur_st.level, st.level),
                            "status": _higher_status(cur_st.status, st.status),
                        }
                    )

        week_states = list(week_states_map.values())
        skills_by_proof: dict[str, int] = {status: 0 for status in _ALL_PROOF_STATUSES}
        for st in week_states:
            skills_by_proof[st.status] = skills_by_proof.get(st.status, 0) + 1

        decoded = decode(
            store,
            postings=postings,
            states=week_states,
            modules=modules,
        )
        posting_fit: dict[str, int] = {dp.posting_id: dp.must_defended for dp in decoded}

        points.append(
            ProgressPoint(
                week_start=w_start,
                blocks_passed=blocks_passed,
                hours=hours,
                skills_by_proof=skills_by_proof,
                posting_fit=posting_fit,
            )
        )

    return points
