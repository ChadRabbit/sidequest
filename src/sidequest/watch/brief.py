"""Weekly brief builder: top 0-3 ranked proposals, Radar for uncorroborated signals."""

from __future__ import annotations

from datetime import date, timedelta

from .. import service
from ..db import Store
from ..models import Proposal, Signal, WeeklyBrief
from .impact import is_dismissed

EMPTY_BRIEF_MESSAGE = "Nothing changed this week that affects your plan"
MAX_BRIEF_ITEMS = 3

_IMPACT_ORDER: dict[str, int] = {
    "hard": 0,
    "replaces": 1,
    "integrates": 2,
    "fyi": 3,
}


def _monday_of(d: date) -> date:
    return d - timedelta(days=d.weekday())


def build_brief(
    store: Store,
    proposals: list[Proposal] | None = None,
    signals: list[Signal] | None = None,
    *,
    today_date: date | None = None,
    llm_calls: int = 0,
) -> WeeklyBrief:
    """Build and store the WeeklyBrief (0-3 open proposals + uncorroborated Radar)."""
    today_d = today_date or date.today()
    week_start = _monday_of(today_d)

    all_proposals = list(proposals) if proposals is not None else service.store_all(store, "proposal", Proposal)
    all_signals = list(signals) if signals is not None else service.store_all(store, "signal", Signal)
    sig_by_id = {s.id: s for s in all_signals}

    # Include all proposals keyed by signal_id so Radar excludes signals that produced any Proposal
    proposal_signal_ids = {p.signal_id for p in all_proposals}

    open_proposals = [p for p in all_proposals if p.status == "open"]

    def _proposal_rank(p: Proposal) -> tuple[int, int, int, float, str]:
        sig = sig_by_id.get(p.signal_id)
        tier_rank = 0 if (sig is not None and sig.tier == "official") else 1
        indep = sig.independent_sources if sig is not None else 0
        created_ts = p.created_at.timestamp() if p.created_at else 0.0
        return (_IMPACT_ORDER.get(p.impact, 9), tier_rank, -indep, -created_ts, p.id)

    ranked_proposals = sorted(open_proposals, key=_proposal_rank)[:MAX_BRIEF_ITEMS]

    radar_signals: list[Signal] = []
    for sig in all_signals:
        if sig.tier != "community":
            continue
        if sig.id in proposal_signal_ids:
            continue
        if is_dismissed(store, sig, today_d):
            continue
        radar_signals.append(sig)

    radar_signals.sort(
        key=lambda s: (
            -s.independent_sources,
            -(s.last_seen.timestamp() if s.last_seen else 0.0),
            s.id,
        )
    )

    if ranked_proposals:
        n = len(ranked_proposals)
        message = f"{n} update{'s' if n != 1 else ''} ready for your review."
    else:
        message = EMPTY_BRIEF_MESSAGE

    brief = WeeklyBrief(
        week_start=week_start,
        items=ranked_proposals,
        radar=radar_signals,
        message=message,
        llm_calls=llm_calls,
    )
    store.put("brief", week_start.isoformat(), brief)
    return brief
