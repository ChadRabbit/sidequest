"""CRUD operations over job Application records."""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import date
from typing import Any, Literal

from .. import service
from ..db import Store
from ..models import Application

ApplicationStatus = Literal["saved", "applied", "screen", "interview", "offer", "rejected", "withdrawn"]

_APPLIED_STATUSES: frozenset[str] = frozenset(
    {"applied", "screen", "interview", "offer", "rejected", "withdrawn"}
)


class ApplicationNotFoundError(KeyError, ValueError):
    """Raised when an Application ID does not exist in the store."""


def _parse_optional_date(value: date | str | None) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        return date.fromisoformat(value.strip()[:10])
    raise ValueError(f"Invalid date value: {value!r}")


def _clean_topics(topics: Iterable[str] | None) -> list[str]:
    if not topics:
        return []
    out: list[str] = []
    seen_lower: set[str] = set()
    for raw in topics:
        cleaned = " ".join(str(raw).split()).strip()
        if not cleaned:
            continue
        key = cleaned.lower()
        if key not in seen_lower:
            seen_lower.add(key)
            out.append(cleaned)
    return out


def list_applications(store: Store) -> list[Application]:
    """Return all stored applications in insertion order."""
    return service.store_all(store, "application", Application)


def get_application(store: Store, application_id: str) -> Application | None:
    """Return a single application by ID, or None if not found."""
    return service.store_get(store, "application", application_id, Application)


def create_application(
    store: Store,
    posting_id: str | Application | dict[str, Any] = "",
    *,
    id: str | None = None,
    status: ApplicationStatus = "saved",
    applied_on: date | str | None = None,
    updated_on: date | str | None = None,
    notes: str = "",
    topics: Iterable[str] | None = None,
    today: date | None = None,
) -> Application:
    """Create and persist an Application record."""
    if isinstance(posting_id, Application):
        app = posting_id
        store.put("application", app.id, app)
        if app.topics:
            from . import advisory

            advisory.sync_topic_prep_notes(store)
            return get_application(store, app.id) or app
        return app

    if isinstance(posting_id, dict):
        data = dict(posting_id)
        return create_application(
            store,
            str(data.get("posting_id") or ""),
            id=data.get("id"),
            status=data.get("status") or "saved",
            applied_on=data.get("applied_on"),
            updated_on=data.get("updated_on"),
            notes=str(data.get("notes") or ""),
            topics=data.get("topics"),
            today=today,
        )

    clean_posting_id = str(posting_id or "").strip()
    if not clean_posting_id:
        raise ValueError("posting_id is required")

    today_d = today or date.today()
    parsed_applied = _parse_optional_date(applied_on)
    if parsed_applied is None and status in _APPLIED_STATUSES:
        parsed_applied = today_d

    parsed_updated = _parse_optional_date(updated_on) or parsed_applied or today_d
    app_id = (id or "").strip() or f"app_{uuid.uuid4().hex[:10]}"

    app = Application(
        id=app_id,
        posting_id=clean_posting_id,
        status=status,
        applied_on=parsed_applied,
        updated_on=parsed_updated,
        notes=notes.strip(),
        topics=_clean_topics(topics),
    )
    store.put("application", app.id, app)

    if app.topics:
        from . import advisory

        advisory.sync_topic_prep_notes(store)
        return get_application(store, app.id) or app

    return app


def update_application(
    store: Store,
    application_id: str,
    patch: dict[str, Any] | None = None,
    *,
    today: date | None = None,
    **kwargs: Any,
) -> Application:
    """Update an existing Application in the store and return the updated record."""
    existing = get_application(store, application_id)
    if existing is None:
        raise ApplicationNotFoundError(f"Application '{application_id}' not found")

    changes: dict[str, Any] = {}
    if patch is not None:
        changes.update(patch)
    changes.update(kwargs)

    today_d = today or date.today()
    updates: dict[str, Any] = {}

    if "posting_id" in changes and changes["posting_id"] is not None:
        updates["posting_id"] = str(changes["posting_id"]).strip()

    if "status" in changes and changes["status"] is not None:
        new_status = changes["status"]
        updates["status"] = new_status
        if (
            new_status in _APPLIED_STATUSES
            and existing.applied_on is None
            and "applied_on" not in changes
        ):
            updates["applied_on"] = today_d

    if "applied_on" in changes:
        updates["applied_on"] = _parse_optional_date(changes["applied_on"])

    if "updated_on" in changes and changes["updated_on"] is not None:
        updates["updated_on"] = _parse_optional_date(changes["updated_on"])
    else:
        updates["updated_on"] = today_d

    if "notes" in changes and changes["notes"] is not None:
        updates["notes"] = str(changes["notes"]).strip()

    if "topics" in changes and changes["topics"] is not None:
        updates["topics"] = _clean_topics(changes["topics"])

    updated = existing.model_copy(update=updates)
    store.put("application", updated.id, updated)

    if "topics" in updates or existing.topics:
        from . import advisory

        advisory.sync_topic_prep_notes(store)
        return get_application(store, updated.id) or updated

    return updated


def delete_application(store: Store, application_id: str) -> bool:
    """Delete an application by ID. Returns True if it existed."""
    existing = get_application(store, application_id)
    if existing is None:
        return False
    store.delete("application", application_id)
    return True


# Convenient module-level aliases
create = create_application
get = get_application
list_all = list_applications
all_applications = list_applications
update = update_application
delete = delete_application
remove_application = delete_application
