"""Retrieval drill selector: open weakness drill_prompt first, else block passed >= 14 days ago; 7-day cooldown."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from .. import service
from ..db import Store
from ..models import Attempt, Block, Module, Weakness

RETRIEVAL_LOG_KEY = "retrieval_log"
COOLDOWN_DAYS = 7
SPACED_REVIEW_DAYS = 14


def _to_date(value: date | datetime | None, fallback: date) -> date:
    if value is None:
        return fallback
    if isinstance(value, datetime):
        return value.date()
    return value


def _parse_iso_date(raw: Any) -> date | None:
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    if isinstance(raw, str) and raw.strip():
        text = raw.strip()
        try:
            return date.fromisoformat(text[:10])
        except ValueError:
            return None
    return None


def _load_log(store: Store) -> dict[str, date]:
    raw = service.store_kv_get(store, RETRIEVAL_LOG_KEY)
    out: dict[str, date] = {}
    if isinstance(raw, dict):
        for k, v in raw.items():
            parsed = _parse_iso_date(v)
            if isinstance(k, str) and parsed is not None:
                out[k] = parsed
    elif isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict):
                bid = item.get("block_id") or item.get("id")
                dt = _parse_iso_date(item.get("date") or item.get("shown_on"))
                if isinstance(bid, str) and dt is not None:
                    if bid not in out or dt > out[bid]:
                        out[bid] = dt
            elif isinstance(item, (list, tuple)) and len(item) == 2:
                bid, raw_dt = item
                dt = _parse_iso_date(raw_dt)
                if isinstance(bid, str) and dt is not None:
                    if bid not in out or dt > out[bid]:
                        out[bid] = dt
    return out


def _save_log(store: Store, log: dict[str, date]) -> None:
    serialised = {bid: dt.isoformat() for bid, dt in log.items()}
    store.kv_set(RETRIEVAL_LOG_KEY, serialised)


def _is_on_cooldown(block_id: str, log: dict[str, date], today_d: date) -> bool:
    last_shown = log.get(block_id)
    if last_shown is None:
        return False
    delta_days = (today_d - last_shown).days
    return 0 <= delta_days < COOLDOWN_DAYS


def _block_updated_dates(store: Store) -> dict[str, date]:
    dates: dict[str, date] = {}
    lock = getattr(store, "_lock", None)
    if lock is not None:
        with lock:
            rows = store.conn.execute("SELECT id, updated_at FROM block").fetchall()
    else:
        rows = store.conn.execute("SELECT id, updated_at FROM block").fetchall()
    for row in rows:
        dt = _parse_iso_date(row["updated_at"])
        if dt is not None:
            dates[str(row["id"])] = dt
    return dates


def retrieval_card(store: Store, today: date | None = None) -> dict[str, Any] | None:
    """Return at most one retrieval drill card, recording the chosen block in kv `retrieval_log`."""
    today_d = _to_date(today, date.today())

    weaknesses = service.store_all(store, "weakness", Weakness)
    blocks = service.store_all(store, "block", Block)
    modules = service.store_all(store, "module", Module)
    attempts = service.store_all(store, "attempt", Attempt)

    if not blocks:
        return None

    blocks_by_id = {b.id: b for b in blocks}
    modules_by_id = {m.id: m for m in modules}
    log = _load_log(store)

    # 1. Open weakness's block drill_prompt
    for w in weaknesses:
        if not w.open:
            continue
        blk = blocks_by_id.get(w.block_id)
        if blk is None:
            continue
        if _is_on_cooldown(blk.id, log, today_d):
            continue
        drill_text = blk.drill_prompt.strip() or blk.prompt.strip()
        if not drill_text:
            continue

        mod = modules_by_id.get(blk.module_id)
        log[blk.id] = today_d
        _save_log(store, log)
        return {
            "block_id": blk.id,
            "module_id": blk.module_id,
            "module_title": mod.title if mod is not None else "",
            "title": blk.title,
            "prompt": drill_text,
            "drill_prompt": drill_text,
            "source": "weakness",
            "weakness_id": w.id,
            "weakness_text": w.text,
            "skill_id": w.skill_id or (mod.skills[0] if mod and mod.skills else ""),
            "url": blk.url,
        }

    # 2. A block passed >= 14 days ago (its prompt)
    pass_date_by_block: dict[str, date] = {}
    for att in attempts:
        if not att.passed:
            continue
        att_date = att.created_at.date()
        prev = pass_date_by_block.get(att.block_id)
        if prev is None or att_date > prev:
            pass_date_by_block[att.block_id] = att_date

    # Propagate module testout attempt date to sibling passed blocks in the same module
    blocks_by_module: dict[str, list[Block]] = {}
    for blk in blocks:
        blocks_by_module.setdefault(blk.module_id, []).append(blk)
    for mod_blocks in blocks_by_module.values():
        mod_dates = [pass_date_by_block[b.id] for b in mod_blocks if b.id in pass_date_by_block]
        if mod_dates and all(b.status == "passed" for b in mod_blocks):
            mod_date = max(mod_dates)
            for b in mod_blocks:
                if b.id not in pass_date_by_block:
                    pass_date_by_block[b.id] = mod_date

    # Fallback to block row updated_at if block.status == "passed" and no Attempt exists
    row_dates = _block_updated_dates(store)
    for blk in blocks:
        if blk.status == "passed" and blk.id not in pass_date_by_block:
            dt = row_dates.get(blk.id)
            if dt is not None:
                pass_date_by_block[blk.id] = dt

    eligible_passed: list[tuple[date, int, str, Block]] = []
    for bid, passed_on in pass_date_by_block.items():
        blk = blocks_by_id.get(bid)
        if blk is None:
            continue
        if (today_d - passed_on).days < SPACED_REVIEW_DAYS:
            continue
        if _is_on_cooldown(blk.id, log, today_d):
            continue
        prompt_text = blk.prompt.strip()
        if not prompt_text:
            continue
        eligible_passed.append((passed_on, blk.seq, blk.id, blk))

    if not eligible_passed:
        return None

    eligible_passed.sort(key=lambda item: (item[0], item[1], item[2]))
    chosen_date, _seq, _bid, chosen_blk = eligible_passed[0]
    mod = modules_by_id.get(chosen_blk.module_id)

    log[chosen_blk.id] = today_d
    _save_log(store, log)
    return {
        "block_id": chosen_blk.id,
        "module_id": chosen_blk.module_id,
        "module_title": mod.title if mod is not None else "",
        "title": chosen_blk.title,
        "prompt": chosen_blk.prompt.strip(),
        "drill_prompt": chosen_blk.prompt.strip(),
        "source": "spaced",
        "passed_on": chosen_date.isoformat(),
        "weakness_id": None,
        "weakness_text": "",
        "skill_id": mod.skills[0] if mod and mod.skills else "",
        "url": chosen_blk.url,
    }
