"""Deterministic advisory rules over job applications and interview topics.

Rules:
- Applications aged >= 14 days: >= 15 aged applications and 0 screens -> 'swap_blocks_to_positioning' card.
- Screens/interviews with repeated topics (same topic in 2+ applications) -> 'add_interview_prep' card.
- A topic reported once -> a company prep note on that application only.
- Never performs automatic plan changes.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date

from .. import service
from ..db import Store, now
from ..models import Advisory, Application, Posting

AGED_DAYS_THRESHOLD = 14
AGED_APPLICATIONS_THRESHOLD = 15

_SCREEN_OR_LATER_STATUSES: frozenset[str] = frozenset({"screen", "interview", "offer"})
_PREP_NOTE_PREFIX = "Company prep"
_AUTO_PREP_LINE_RE = re.compile(r"^Company prep(?:\s*\([^)]*\))?:\s*review\s+(.+)$", re.IGNORECASE)


class AdvisoryNotFoundError(KeyError, ValueError):
    """Raised when an Advisory ID does not exist in the store."""


def _norm_topic(topic: str) -> str:
    return " ".join(topic.split()).strip().lower()


def _slug_topic(topic: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", _norm_topic(topic)).strip("-")
    return slug[:48] or "topic"


def _is_aged_application(app: Application, today_d: date) -> bool:
    """Return True when an application was submitted/active at least 14 days ago."""
    if app.status == "withdrawn":
        return False
    ref_date = app.applied_on
    if ref_date is None and app.status != "saved":
        ref_date = app.updated_on
    if ref_date is None:
        return False
    return (today_d - ref_date).days >= AGED_DAYS_THRESHOLD


def _format_prep_note(topic: str, company: str = "") -> str:
    clean_topic = " ".join(topic.split()).strip()
    clean_company = " ".join(company.split()).strip()
    if clean_company:
        return f"{_PREP_NOTE_PREFIX} ({clean_company}): review {clean_topic}"
    return f"{_PREP_NOTE_PREFIX}: review {clean_topic}"


def _update_app_prep_notes(
    app: Application,
    *,
    single_topics_for_app: list[str],
    repeated_topic_norms: set[str],
    company: str = "",
) -> str:
    """Ensure `app.notes` contains company prep notes for its single-occurrence topics and drops auto-notes for
    topics that are now repeated across 2+ applications, preserving all user-written notes."""
    existing_lines = [ln.strip() for ln in (app.notes or "").splitlines() if ln.strip()]
    kept_lines: list[str] = []
    present_topic_norms: set[str] = set()

    for line in existing_lines:
        m = _AUTO_PREP_LINE_RE.match(line)
        if m:
            line_topic_norm = _norm_topic(m.group(1))
            if line_topic_norm in repeated_topic_norms:
                continue
            present_topic_norms.add(line_topic_norm)
        kept_lines.append(line)

    existing_lower = "\n".join(kept_lines).lower()
    for topic in single_topics_for_app:
        t_norm = _norm_topic(topic)
        if t_norm in present_topic_norms:
            continue
        note_line = _format_prep_note(topic, company)
        if note_line.lower() not in existing_lower:
            kept_lines.append(note_line)
            present_topic_norms.add(t_norm)

    return "\n".join(kept_lines)


def _collect_topic_Occurrences(
    apps: Sequence[Application],
) -> tuple[dict[str, str], dict[str, list[str]]]:
    """Map normalized topic -> (first display label, list of distinct application IDs reporting it)."""
    display_by_norm: dict[str, str] = {}
    app_ids_by_norm: dict[str, list[str]] = {}

    for app in apps:
        seen_in_app: set[str] = set()
        for raw_topic in app.topics:
            clean = " ".join(str(raw_topic).split()).strip()
            if not clean:
                continue
            t_norm = _norm_topic(clean)
            if not t_norm or t_norm in seen_in_app:
                continue
            seen_in_app.add(t_norm)
            display_by_norm.setdefault(t_norm, clean)
            app_ids_by_norm.setdefault(t_norm, []).append(app.id)

    return display_by_norm, app_ids_by_norm


def sync_topic_prep_notes(
    store: Store | None,
    apps: list[Application] | None = None,
) -> list[Application]:
    """Attach company prep notes to applications for topics reported only once; never touch the plan."""
    app_list = (
        list(apps)
        if apps is not None
        else (service.store_all(store, "application", Application) if store is not None else [])
    )
    if not app_list:
        return []

    company_by_posting: dict[str, str] = {}
    if store is not None:
        for p in service.store_all(store, "posting", Posting):
            if p.company and p.company.strip():
                company_by_posting[p.id] = p.company.strip()

    display_by_norm, app_ids_by_norm = _collect_topic_Occurrences(app_list)
    repeated_norms = {t_norm for t_norm, ids in app_ids_by_norm.items() if len(ids) >= 2}

    single_by_app_id: dict[str, list[str]] = {}
    for t_norm, ids in app_ids_by_norm.items():
        if len(ids) == 1:
            single_by_app_id.setdefault(ids[0], []).append(display_by_norm[t_norm])

    updated_apps: list[Application] = []
    for idx, app in enumerate(app_list):
        single_topics = single_by_app_id.get(app.id, [])
        new_notes = _update_app_prep_notes(
            app,
            single_topics_for_app=single_topics,
            repeated_topic_norms=repeated_norms,
            company=company_by_posting.get(app.posting_id, ""),
        )
        if new_notes != app.notes:
            app.notes = new_notes
            if store is not None:
                store.put("application", app.id, app)
        app_list[idx] = app
        updated_apps.append(app)

    return updated_apps


def evaluate(
    store_or_apps: Store | Sequence[Application],
    *,
    applications: Sequence[Application] | None = None,
    today: date | None = None,
    include_dismissed: bool = False,
) -> list[Advisory]:
    """Evaluate advisory rules over applications without making any automatic plan changes.

    Accepts either a `Store` or a sequence of `Application` objects as the first argument.
    """
    if isinstance(store_or_apps, Store):
        store: Store | None = store_or_apps
        app_list = (
            list(applications)
            if applications is not None
            else service.store_all(store, "application", Application)
        )
    else:
        store = None
        app_list = list(store_or_apps)

    today_d = today or date.today()
    sync_topic_prep_notes(store, app_list)

    existing_by_id: dict[str, Advisory] = {}
    if store is not None:
        for adv in service.store_all(store, "advisory", Advisory):
            existing_by_id[adv.id] = adv

    active_ids: set[str] = set()
    generated: list[Advisory] = []

    # Rule 1: >= 15 applications aged >= 14 days and 0 screens -> swap_blocks_to_positioning
    aged_apps = [app for app in app_list if _is_aged_application(app, today_d)]
    screens = [app for app in app_list if app.status in _SCREEN_OR_LATER_STATUSES]

    if len(aged_apps) >= AGED_APPLICATIONS_THRESHOLD and len(screens) == 0:
        adv_id = "adv_swap_blocks_to_positioning"
        prev = existing_by_id.get(adv_id)
        adv = Advisory(
            id=adv_id,
            text=(
                f"You have {len(aged_apps)} applications at least 14 days old with 0 screens. "
                "Consider swapping upcoming study blocks to positioning and resume proof."
            ),
            action="swap_blocks_to_positioning",
            created_at=prev.created_at if prev is not None else now(),
            dismissed=prev.dismissed if prev is not None else False,
        )
        active_ids.add(adv_id)
        generated.append(adv)
        if store is not None:
            store.put("advisory", adv.id, adv)

    # Rule 2: repeated topics across 2+ applications -> add_interview_prep
    display_by_norm, app_ids_by_norm = _collect_topic_Occurrences(app_list)
    for t_norm, ids in app_ids_by_norm.items():
        if len(ids) < 2:
            continue
        topic_label = display_by_norm[t_norm]
        adv_id = f"adv_interview_prep_{_slug_topic(topic_label)}"
        prev = existing_by_id.get(adv_id)
        adv = Advisory(
            id=adv_id,
            text=(
                f"'{topic_label}' came up in {len(ids)} of your screens or interviews. "
                f"Consider adding an interview prep block for {topic_label}."
            ),
            action="add_interview_prep",
            created_at=prev.created_at if prev is not None else now(),
            dismissed=prev.dismissed if prev is not None else False,
        )
        active_ids.add(adv_id)
        generated.append(adv)
        if store is not None:
            store.put("advisory", adv.id, adv)

    # Remove stale rule-generated advisories whose conditions no longer hold (keep any custom user/test advisories)
    if store is not None:
        for old_id, old_adv in existing_by_id.items():
            if old_id in active_ids:
                continue
            if old_id == "adv_swap_blocks_to_positioning" or old_id.startswith("adv_interview_prep_"):
                if not old_adv.dismissed:
                    store.delete("advisory", old_id)
            else:
                generated.append(old_adv)

    if include_dismissed:
        return generated
    return [adv for adv in generated if not adv.dismissed]


def dismiss(store: Store, advisory_id: str) -> Advisory:
    """Mark an advisory card as dismissed in the store and return it."""
    existing = service.store_get(store, "advisory", advisory_id, Advisory)
    if existing is None:
        # Run evaluate once in case the advisory was not persisted yet.
        evaluate(store, include_dismissed=True)
        existing = service.store_get(store, "advisory", advisory_id, Advisory)
    if existing is None:
        raise AdvisoryNotFoundError(f"Advisory '{advisory_id}' not found")

    updated = existing.model_copy(update={"dismissed": True})
    store.put("advisory", updated.id, updated)
    return updated


# Convenient aliases
advisories = evaluate
evaluate_advisories = evaluate
compute_advisories = evaluate
list_advisories = evaluate
check_advisories = evaluate
dismiss_advisory = dismiss
