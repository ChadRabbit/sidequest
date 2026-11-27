"""Pure deterministic gap calculation from postings and current skill states."""

from __future__ import annotations

from ..models import Gap, Level, Posting, SkillState

_CREDENTIAL_CATEGORIES = frozenset({"certification", "license"})


def gaps(postings: list[Posting], states: list[SkillState]) -> list[Gap]:
    """Compute skill gaps ordered with must-haves first, then posting count descending."""
    if not postings:
        return []

    total_postings = len(postings)
    state_by_id = {st.skill_id: st for st in states}

    posting_ids_by_skill: dict[str, set[str]] = {}
    must_posting_ids_by_skill: dict[str, set[str]] = {}
    categories_by_skill: dict[str, list[str]] = {}
    fallback_name_by_skill: dict[str, str] = {}

    for idx, posting in enumerate(postings):
        pid = posting.id or f"posting-{idx}"
        for req in posting.requirements:
            sid = req.skill_id
            if not sid:
                continue
            posting_ids_by_skill.setdefault(sid, set()).add(pid)
            if req.kind == "must":
                must_posting_ids_by_skill.setdefault(sid, set()).add(pid)
            categories_by_skill.setdefault(sid, []).append(req.category)
            if sid not in fallback_name_by_skill:
                fallback_name_by_skill[sid] = req.name

    out: list[Gap] = []
    for sid, asking_pids in posting_ids_by_skill.items():
        posting_count = len(asking_pids)
        must_count = len(must_posting_ids_by_skill.get(sid, set()))
        # Core (must-have): required in more than one posting, or in at least half of them, or the only posting,
        # or a credential. A skill exactly one of several postings lists as required is planned after the core.
        is_must = must_count > 0 and (
            must_count >= 2
            or must_count * 2 >= total_postings
            or any(c in _CREDENTIAL_CATEGORIES for c in categories_by_skill[sid])
        )

        cats = categories_by_skill[sid]
        if "license" in cats:
            category = "license"
        elif "certification" in cats:
            category = "certification"
        else:
            category = cats[0]

        if category in _CREDENTIAL_CATEGORIES or (must_count * 2 >= total_postings):
            target = Level.CONFIDENT
        else:
            target = Level.FAMILIAR

        state = state_by_id.get(sid)
        current = state.level if state is not None else Level.NEW
        if current >= target:
            continue

        name = state.name if state is not None else fallback_name_by_skill[sid]
        out.append(
            Gap(
                skill_id=sid,
                name=name,
                current=current,
                target=target,
                must=is_must,
                category=category,
                posting_count=posting_count,
                total_postings=total_postings,
            )
        )

    out.sort(key=lambda g: (-int(g.must), -g.posting_count, g.skill_id))
    return out


def covered(postings: list[Posting], states: list[SkillState]) -> list[dict[str, str]]:
    """Skills the target postings ask for that the person already meets (so a plan can say 'already covered')."""
    gap_ids = {g.skill_id for g in gaps(postings, states)}
    state_by_id = {st.skill_id: st for st in states}
    seen: set[str] = set()
    out: list[dict[str, str]] = []
    for posting in postings:
        for req in posting.requirements:
            sid = req.skill_id
            if not sid or sid in gap_ids or sid in seen:
                continue
            seen.add(sid)
            st = state_by_id.get(sid)
            if st is None or st.level == Level.NEW:
                continue
            out.append({"skill_id": sid, "name": st.name, "level": st.level.name, "status": st.status})
    out.sort(key=lambda d: d["name"].lower())
    return out
