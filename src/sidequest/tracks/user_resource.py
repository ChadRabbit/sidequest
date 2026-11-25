"""Store user-supplied URLs or pasted text as candidate Resources for a skill gap."""

from __future__ import annotations

from ..db import Store
from ..fetch import extract
from ..models import Resource


def add_user_resource(
    store: Store,
    gap_skill_id: str,
    url: str | None = None,
    text: str | None = None,
    title: str | None = None,
) -> Resource:
    """Ingest a user-provided URL or pasted text, tag with `origin='user'`, and persist to `store`."""
    skill_id = (gap_skill_id or "").strip()
    if not skill_id:
        raise ValueError("gap_skill_id is required")

    clean_url = (url or "").strip()
    clean_text = (text or "").strip()
    clean_title = (title or "").strip()

    if not clean_url and not clean_text:
        raise ValueError("Either url or text must be provided")

    if clean_text:
        res = extract.read_text(clean_title or f"{skill_id} notes", clean_text)
        updates: dict[str, object] = {
            "origin": "user",
            "skills": list(dict.fromkeys([*res.skills, skill_id])),
        }
        if clean_url:
            updates["url"] = clean_url
        res = res.model_copy(update=updates)
    else:
        res = extract.read(clean_url)
        updates = {
            "origin": "user",
            "skills": list(dict.fromkeys([*res.skills, skill_id])),
        }
        if clean_title:
            updates["title"] = clean_title
        res = res.model_copy(update=updates)

    store.put("resource", res.id, res)
    return res
