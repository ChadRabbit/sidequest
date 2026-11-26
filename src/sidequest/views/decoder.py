"""Pure posting decoder over stored postings, skill states, and plan modules (no LLM calls)."""

from __future__ import annotations

from collections.abc import Sequence
import re

from .. import service
from ..db import Store
from ..models import (
    DecodedPosting,
    DecodedRequirement,
    Gap,
    Level,
    Module,
    Plan,
    Posting,
    ProofStatus,
    Requirement,
    SkillState,
)

_PROVEN_STATUSES: frozenset[ProofStatus] = frozenset({"self_check", "defended", "artifact_backed"})
_DEFENDED_STATUSES: frozenset[ProofStatus] = frozenset({"defended", "artifact_backed"})
_GATE_CATEGORIES: frozenset[str] = frozenset({"license"})

_YEARS_EXP_RE = re.compile(
    r"\b(?:"
    r"\d+\s*(?:\+|-\s*\d+|\s+to\s+\d+)?\s*(?:years?|yrs?)\b"
    r"|(?:years?|yrs?)\s+of\s+(?:[\w-]+\s+){0,3}experience\b"
    r"|(?:years?|yrs?)['\u2019]?\s+experience\b"
    r")",
    re.IGNORECASE,
)


def _norm_text(text: str) -> str:
    cleaned = (
        text.replace("\u2018", "'")
        .replace("\u2019", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
        .replace("\u2013", "-")
        .replace("\u2014", "-")
    )
    return " ".join(cleaned.split()).lower()


def _is_quote_verified(quote: str, posting_text: str) -> bool:
    norm_quote = _norm_text(quote)
    if not norm_quote:
        return False
    norm_posting = _norm_text(posting_text)
    return norm_quote in norm_posting


def _is_gate_requirement(req: Requirement) -> bool:
    if req.category in _GATE_CATEGORIES:
        return True
    # Only an explicit number of years makes experience a hard requirement; "experience building X" is learnable.
    combined = f"{req.name} {req.quote}".strip()
    return bool(_YEARS_EXP_RE.search(combined))


def _target_for_requirement(
    req: Requirement,
    *,
    gaps_by_skill: dict[str, Gap],
    covering_modules: Sequence[Module],
) -> Level:
    gap = gaps_by_skill.get(req.skill_id)
    if gap is not None:
        return gap.target
    if covering_modules:
        return max((m.reaches for m in covering_modules), default=Level.FAMILIAR)
    if req.category in ("certification", "license"):
        return Level.CONFIDENT
    return Level.FAMILIAR


def decode(
    store: Store,
    *,
    postings: Sequence[Posting] | None = None,
    states: Sequence[SkillState] | None = None,
    modules: Sequence[Module] | None = None,
) -> list[DecodedPosting]:
    """Decode every stored posting against current skill states and plan modules without any LLM calls."""
    posting_list = list(postings) if postings is not None else service.store_all(store, "posting", Posting)
    state_list = list(states) if states is not None else service.store_all(store, "skill_state", SkillState)
    module_list = list(modules) if modules is not None else service.store_all(store, "module", Module)
    gap_list = service.store_all(store, "gap", Gap)

    plan_ver = service.store_kv_get(store, "plan_version")
    plan = service.store_get(store, "plan", str(plan_ver), Plan) if plan_ver is not None else None
    order_rank: dict[str, int] = (
        {mid: idx for idx, mid in enumerate(plan.module_order)}
        if plan is not None
        else {}
    )
    ordered_modules = sorted(
        module_list,
        key=lambda m: (order_rank.get(m.id, 999_999), m.id),
    )

    state_by_skill: dict[str, SkillState] = {st.skill_id: st for st in state_list}
    state_by_name_lower: dict[str, SkillState] = {st.name.lower(): st for st in state_list if st.name}
    gaps_by_skill: dict[str, Gap] = {g.skill_id: g for g in gap_list}

    modules_by_skill: dict[str, list[Module]] = {}
    for mod in ordered_modules:
        for sid in mod.skills:
            modules_by_skill.setdefault(sid, []).append(mod)

    decoded_postings: list[DecodedPosting] = []
    for posting in posting_list:
        items: list[DecodedRequirement] = []
        for req in posting.requirements:
            st = state_by_skill.get(req.skill_id)
            if st is None and req.name:
                st = state_by_name_lower.get(req.name.lower())

            level = st.level if st is not None else Level.NEW
            proof: ProofStatus = st.status if st is not None else "self_assessed"

            covering = modules_by_skill.get(req.skill_id, [])
            module_ids = [m.id for m in covering]
            target = _target_for_requirement(
                req,
                gaps_by_skill=gaps_by_skill,
                covering_modules=covering,
            )

            quote_verified = _is_quote_verified(req.quote, posting.text)
            is_gate = _is_gate_requirement(req)

            if level >= target and proof in _PROVEN_STATUSES:
                gap_type = "met"
            elif is_gate:
                gap_type = "gate"
            elif level >= target and proof == "self_assessed":
                gap_type = "unproven_claim"
            else:
                gap_type = "studyable"

            if proof in _PROVEN_STATUSES:
                mirror_phrase = req.quote.strip() or req.name.strip()
            else:
                mirror_phrase = ""

            items.append(
                DecodedRequirement(
                    requirement=req,
                    quote_verified=quote_verified,
                    level=level,
                    proof=proof,
                    gap_type=gap_type,
                    module_ids=module_ids,
                    mirror_phrase=mirror_phrase,
                )
            )

        must_items = [it for it in items if it.requirement.kind == "must"]
        must_total = len(must_items)
        must_defended = sum(
            1
            for it in must_items
            if it.proof in _DEFENDED_STATUSES or it.gap_type == "met"
        )
        must_in_plan = sum(1 for it in must_items if it.module_ids)

        open_gates = list(
            dict.fromkeys(
                it.requirement.name
                for it in items
                if it.gap_type == "gate" and it.requirement.name
            )
        )

        must_strong = sum(1 for it in must_items if it.gap_type == "met" and it.proof not in _DEFENDED_STATUSES)
        match_line = f"Must-haves: {must_total} total"
        if must_strong:
            match_line += f" · {must_strong} already covered by your background"
        must_claimed = sum(1 for it in must_items if it.gap_type == "unproven_claim")
        if must_claimed:
            match_line += f" · {must_claimed} claimed on your resume, not proven yet"
        match_line += f" · {must_in_plan} in your plan · {must_defended} proven"
        if open_gates:
            match_line += f"; hard requirements: {', '.join(open_gates)}"

        decoded_postings.append(
            DecodedPosting(
                posting_id=posting.id,
                title=posting.title,
                company=posting.company,
                match_line=match_line,
                must_total=must_total,
                must_defended=must_defended,
                must_in_plan=must_in_plan,
                gates=open_gates,
                items=items,
            )
        )

    return decoded_postings
