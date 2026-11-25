"""Field watch pipeline runner and background job handler (`kind='watch'`)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any, TypeVar

from pydantic import BaseModel

from .. import service
from ..db import Store, now
from ..jobs import register_handler
from ..models import Plan, Profile, Proposal, SearchHit, Signal, WatchSource, WeeklyBrief
from ..providers.base import LLM
from . import brief, classify, corroborate, impact, relevance

CADENCE_DAYS = 7
MIN_PLAN_AGE_DAYS = 6
MAX_ITEMS = 25
MAX_LLM_CALLS = 3

T = TypeVar("T", bound=BaseModel)
ProgressCallback = Callable[[str, float], None]
SubmitJobFn = Callable[[str, dict[str, Any] | None], Any]


def _noop_progress(_step: str, _pct: float) -> None:
    return None


class _BudgetedLLM(LLM):
    """LLM proxy enforcing the per-run watch call budget (`max 3 LLM calls`)."""

    def __init__(self, inner: LLM, *, max_calls: int = MAX_LLM_CALLS) -> None:
        super().__init__(inner.provider, inner.store, prompt_version=inner.prompt_version)
        self._inner = inner
        self._max_calls = max_calls
        self.calls = 0

    def _consume(self) -> None:
        if self.calls >= self._max_calls:
            raise RuntimeError(f"Watch LLM call budget exceeded ({self._max_calls} calls max)")
        self.calls += 1

    def structured(self, system: str, prompt: str, schema: type[T], *, task: str) -> T:
        self._consume()
        return self._inner.structured(system, prompt, schema, task=task)

    def text(self, system: str, prompt: str, *, task: str) -> str:
        self._consume()
        return self._inner.text(system, prompt, task=task)

    def search(self, query: str, *, max_results: int = 8) -> list[SearchHit]:
        self._consume()
        return self._inner.search(query, max_results=max_results)


def _parse_dt(raw: object) -> datetime | None:
    if isinstance(raw, datetime):
        return raw.replace(tzinfo=UTC) if raw.tzinfo is None else raw.astimezone(UTC)
    if isinstance(raw, str) and raw.strip():
        s = raw.strip()
        if s.endswith(("Z", "z")):
            s = s[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(s)
            return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
        except ValueError:
            return None
    return None


def _plan_origin_dt(store: Store) -> datetime | None:
    """Return the creation timestamp of Plan v1 (or earliest plan), else Profile.created_at."""
    plan_v1 = service.store_get(store, "plan", "1", Plan)
    if plan_v1 is not None:
        dt = _parse_dt(plan_v1.created_at)
        if dt is not None:
            return dt

    plans = service.store_all(store, "plan", Plan)
    if plans:
        earliest = min(plans, key=lambda p: p.version)
        dt = _parse_dt(earliest.created_at)
        if dt is not None:
            return dt

    profile = service.store_get(store, "profile", "me", Profile)
    if profile is not None and profile.created_at is not None:
        return _parse_dt(profile.created_at)

    return None


def _plan_too_new(store: Store, current_dt: datetime) -> bool:
    """Return True when the plan/profile is younger than `MIN_PLAN_AGE_DAYS` days."""
    origin_dt = _plan_origin_dt(store)
    if origin_dt is None:
        return False
    return (current_dt - origin_dt).total_seconds() < MIN_PLAN_AGE_DAYS * 86400


def _within_cadence(store: Store, current_dt: datetime) -> bool:
    last_raw = service.store_kv_get(store, "watch_last_run")
    last_dt = _parse_dt(last_raw)
    if last_dt is None:
        return False
    return (current_dt - last_dt).total_seconds() < CADENCE_DAYS * 86400


def run_watch(
    store: Store,
    llm: LLM | None,
    progress_or_payload: ProgressCallback | dict[str, Any] | None = None,
    submit_or_progress: SubmitJobFn | ProgressCallback | None = None,
    submit: SubmitJobFn | None = None,
    *,
    force: bool = False,
    payload: dict[str, Any] | None = None,
    today_date: date | None = None,
) -> dict[str, Any]:
    """Execute the weekly field watch pipeline: collect -> relevance -> classify -> corroborate -> impact -> brief.

    Accepts both `(store, llm, progress, submit, ...)` and `(store, llm, payload, progress, submit)`.
    """
    if isinstance(progress_or_payload, dict):
        eff_payload = progress_or_payload
        cb: ProgressCallback = submit_or_progress if callable(submit_or_progress) else _noop_progress  # type: ignore[assignment]
        eff_submit = submit
    else:
        eff_payload = payload or {}
        cb = progress_or_payload if callable(progress_or_payload) else _noop_progress
        eff_submit = submit_or_progress if callable(submit_or_progress) else submit

    is_forced = bool(force or eff_payload.get("force", False))
    current_dt = now()
    today_d = today_date or current_dt.date()
    ref_dt = (
        datetime.combine(today_date, current_dt.timetz())
        if today_date is not None and today_date != current_dt.date()
        else current_dt
    )

    if not is_forced and _plan_too_new(store, ref_dt):
        cb("Skipped watch check (plan is less than 6 days old)", 1.0)
        briefs = service.store_all(store, "brief", WeeklyBrief)
        latest_brief = max(briefs, key=lambda b: b.week_start) if briefs else None
        return {
            "skipped": True,
            "reason": "plan_too_new",
            "llm_calls": 0,
            "brief": latest_brief.model_dump(mode="json") if latest_brief else None,
        }

    if not is_forced and _within_cadence(store, ref_dt):
        cb("Skipped watch check (ran within the last 7 days)", 1.0)
        briefs = service.store_all(store, "brief", WeeklyBrief)
        latest_brief = max(briefs, key=lambda b: b.week_start) if briefs else None
        return {
            "skipped": True,
            "reason": "cadence",
            "llm_calls": 0,
            "brief": latest_brief.model_dump(mode="json") if latest_brief else None,
        }

    budgeted_llm = _BudgetedLLM(llm, max_calls=MAX_LLM_CALLS) if llm is not None else None

    cb("Collecting updates from enabled watch sources", 0.15)
    collect_mod = service._import("sidequest.watch.collect")
    sources = service.store_all(store, "watch_source", WatchSource)
    new_items = list(collect_mod.collect(store, sources))

    cb("Filtering relevant items", 0.35)
    relevant_items = relevance.prefilter(store, new_items, limit=MAX_ITEMS) if new_items else []

    cb("Classifying relevant updates", 0.55)
    classified = (
        classify.classify_items(store, budgeted_llm, relevant_items)
        if relevant_items
        else []
    )

    cb("Corroborating independent sources", 0.7)
    updated_signals = corroborate.corroborate(store, classified) if classified else []

    cb("Evaluating plan impact", 0.85)
    all_signals = service.store_all(store, "signal", Signal)
    proposals = impact.evaluate_impact(store, all_signals, today_date=today_d) if all_signals else []

    cb("Preparing weekly brief", 0.95)
    all_proposals = service.store_all(store, "proposal", Proposal)
    llm_calls = budgeted_llm.calls if budgeted_llm is not None else 0
    weekly_brief = brief.build_brief(
        store,
        all_proposals,
        all_signals,
        today_date=today_d,
        llm_calls=llm_calls,
    )

    store.kv_set("watch_last_run", current_dt.isoformat())
    cb("Weekly brief ready", 1.0)
    return {
        "skipped": False,
        "collected": len(new_items),
        "relevant": len(relevant_items),
        "classified": len(classified),
        "signals": len(updated_signals),
        "proposals": len(proposals),
        "llm_calls": llm_calls,
        "brief": weekly_brief.model_dump(mode="json"),
    }


def _handle_watch(
    store: Store,
    llm: LLM,
    payload: dict[str, Any],
    progress: ProgressCallback,
    submit: SubmitJobFn,
) -> dict[str, Any]:
    return run_watch(
        store,
        llm,
        progress,
        submit,
        force=bool((payload or {}).get("force", False)),
    )


register_handler("watch", _handle_watch)
