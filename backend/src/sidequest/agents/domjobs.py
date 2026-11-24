"""Generic career-page DOM job extractor.

Extracts job listings from company career pages using the `agent-browser` CLI
accessibility snapshot and an LLM, with per-site self-healing recipes, robots.txt
compliance, pagination, and strict challenge stopping.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import random
import re
import subprocess
import time
import urllib.parse
from typing import Any

from pydantic import BaseModel, Field

from ..config import Settings
from ..db import DB, now
from ..llm import LLM, LLMError, for_agent
from . import crawl

SCHEMA = """
CREATE TABLE IF NOT EXISTS domjobs_recipes (
    host TEXT PRIMARY KEY,
    company TEXT,
    recipe_json TEXT NOT NULL,
    last_count INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS domjobs_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    host TEXT NOT NULL,
    url TEXT NOT NULL,
    status TEXT NOT NULL,
    items_count INTEGER NOT NULL DEFAULT 0,
    pages INTEGER NOT NULL DEFAULT 0,
    used_recipe INTEGER NOT NULL DEFAULT 0,
    healed INTEGER NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT '',
    at TEXT NOT NULL
);
"""

FORBIDDEN_HOSTS = {"linkedin.com", "naukri.com", "indeed.com"}

CHALLENGE_MARKERS = [
    "cf-chl",
    "just a moment",
    "captcha",
    "verify you are human",
    "px-captcha",
    "datadome",
    "are you a human",
]

SYSTEM_PROMPT = """You are a job extractor extracting career listings from an accessibility snapshot of a company's career page.
Extract job listings (title, ref, link, location) and pagination next reference if available.
Derive a recipe (role_names, link_prefix, title_pattern, next_label) to extract similar jobs from this site.
If there are no jobs or you do not know, return an empty list of items rather than inventing anything.
Never make up URLs or links; only use links and refs present in the snapshot.
"""


class JobItem(BaseModel):
    title: str
    ref: str
    link: str | None = None
    location: str = ""


class Recipe(BaseModel):
    role_names: list[str] = Field(default_factory=lambda: ["link"])
    link_prefix: str = ""
    title_pattern: str = ""
    next_label: str = ""


class SnapshotPage(BaseModel):
    items: list[JobItem] = Field(default_factory=list)
    next_ref: str | None = None
    recipe: Recipe | None = None


def ensure_schema(db: DB) -> None:
    crawl.ensure_schema(db)
    with db.conn() as c:
        c.executescript(SCHEMA)


def derive_company(host: str) -> str:
    host = (host or "").strip().lower()
    if not host:
        return "unknown"
    parts = host.split(".")
    cc_slds = {"co.uk", "com.au", "co.nz", "co.jp", "com.br", "co.in", "com.sg", "org.uk", "gov.uk"}
    if len(parts) >= 3 and f"{parts[-2]}.{parts[-1]}" in cc_slds:
        return parts[-3]
    if len(parts) >= 2:
        return parts[-2]
    return parts[0]


def run_browser(args: list[str], timeout: int = 30) -> str:
    res = subprocess.run(
        ["agent-browser", *args],
        capture_output=True,
        text=True,
        check=True,
        timeout=timeout,
    )
    return res.stdout


def is_challenge_text(text: str) -> bool:
    if not text:
        return False
    lowered = text.lower()
    return any(marker in lowered for marker in CHALLENGE_MARKERS)


class SnapshotNode:
    def __init__(
        self,
        role: str,
        label: str,
        ref: str,
        link: str | None = None,
        location: str = "",
    ):
        self.role = role
        self.label = label
        self.ref = ref
        self.link = link
        self.location = location


def parse_snapshot_nodes(snap: str) -> list[SnapshotNode]:
    nodes: list[SnapshotNode] = []
    if not snap:
        return nodes

    for raw_line in snap.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        # Extract ref
        m_ref = re.search(r'\[ref=["\']?([^\]"\'\s]+)["\']?\]', line)
        ref = m_ref.group(1) if m_ref else ""
        if not ref:
            m_ref2 = re.search(r'\[([a-zA-Z0-9_\-]+)\]', line)
            if m_ref2:
                ref = m_ref2.group(1)

        # Extract link / url / href
        m_link = re.search(r'(?:url|href)=["\']?([^"\'\s\]>]+)["\']?', line)
        link = m_link.group(1) if m_link else None

        # Extract location
        m_loc = re.search(r'location=["\']?([^"\'\]>]+)["\']?', line)
        location = m_loc.group(1).strip() if m_loc else ""

        # Extract role and label
        role, label = "", ""
        m_ql = re.search(r'\b([a-zA-Z0-9_-]+)\s+["\']([^"\']*)["\']', line)
        if m_ql:
            role = m_ql.group(1).strip()
            label = m_ql.group(2).strip()
        else:
            clean = re.sub(r'\[.*?\]', '', line)
            clean = re.sub(r'(?:url|href|location)=["\']?\S+["\']?', '', clean)
            clean = clean.strip(" -*\t")
            parts = clean.split(None, 1)
            if len(parts) == 2:
                role, label = parts[0].strip(), parts[1].strip()
            elif len(parts) == 1:
                role, label = parts[0].strip(), parts[0].strip()

        if role or label or ref:
            nodes.append(SnapshotNode(role=role, label=label, ref=ref, link=link, location=location))

    return nodes


def is_next_label(label: str, next_label: str) -> bool:
    if not label:
        return False
    if next_label:
        try:
            return bool(re.search(next_label, label, re.IGNORECASE))
        except re.error:
            return next_label.lower() in label.lower()
    return bool(re.search(r"^(next|next page|load more|more jobs|show more)\b", label, re.IGNORECASE))


def apply_recipe(snap: str, recipe: Recipe) -> SnapshotPage:
    nodes = parse_snapshot_nodes(snap)
    items: list[JobItem] = []
    next_ref: str | None = None

    for node in nodes:
        if is_next_label(node.label, recipe.next_label):
            if node.ref:
                next_ref = node.ref
                break

    allowed_roles = [r.lower() for r in recipe.role_names] if recipe.role_names else ["link"]

    for node in nodes:
        if node.role.lower() not in allowed_roles:
            continue
        if recipe.link_prefix:
            if not node.link or not node.link.startswith(recipe.link_prefix):
                continue
        if recipe.title_pattern:
            if not re.search(recipe.title_pattern, node.label, re.IGNORECASE):
                continue
        if is_next_label(node.label, recipe.next_label):
            continue
        clean_label = node.label.strip()
        if not clean_label:
            continue

        items.append(
            JobItem(
                title=clean_label,
                ref=node.ref,
                link=node.link,
                location=node.location,
            )
        )

    return SnapshotPage(items=items, next_ref=next_ref, recipe=recipe)


def infer_recipe_from_items(items: list[JobItem], next_label: str = "") -> Recipe:
    links = [it.link for it in items if it.link]
    common_prefix = os.path.commonprefix(links) if links else ""
    return Recipe(
        role_names=["link"],
        link_prefix=common_prefix,
        title_pattern="",
        next_label=next_label,
    )


def store_postings(db: DB, host: str, company: str, base_url: str, items: list[JobItem]) -> int:
    seen: set[tuple[str, str]] = set()
    inserted_count = 0
    now_ts = now()
    for item in items:
        title = item.title.strip()
        if not title:
            continue
        if item.link:
            resolved_url = urllib.parse.urljoin(base_url, item.link)
        else:
            resolved_url = f"{base_url}#{item.ref}"
        key = (title, resolved_url)
        if key in seen:
            continue
        seen.add(key)

        post_id = f"dom:{hashlib.sha1(f'{host}:{item.title}:{resolved_url}'.encode()).hexdigest()[:16]}"
        db.run(
            """
            INSERT INTO postings(id, board, company, title, url, location, text, skills, fetched_at)
            VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                company=excluded.company,
                title=excluded.title,
                url=excluded.url,
                location=excluded.location,
                text=excluded.text,
                fetched_at=excluded.fetched_at
            """,
            post_id,
            "dom",
            company,
            title,
            resolved_url,
            item.location or "",
            title,
            None,
            now_ts,
        )
        inserted_count += 1
    return inserted_count


def _process_career_site(
    db: DB,
    entry: str | dict[str, Any],
    max_pages: int,
    llm: LLM,
) -> dict[str, Any]:
    if isinstance(entry, dict):
        url = str(entry.get("url", "")).strip()
        company = entry.get("company")
    else:
        url = str(entry).strip()
        company = None

    u = urllib.parse.urlparse(url)
    scheme = (u.scheme or "").lower()
    host = (u.hostname or "").lower()

    if not company:
        company = derive_company(host)

    # 1. Host filtering
    is_forbidden = (
        scheme not in ("http", "https")
        or not host
        or any(host == h or host.endswith("." + h) for h in FORBIDDEN_HOSTS)
    )
    if is_forbidden:
        db.run(
            """
            INSERT INTO domjobs_runs (host, url, status, items_count, pages, used_recipe, healed, note, at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            host or "unknown",
            url,
            "refused",
            0,
            0,
            0,
            0,
            "forbidden_host",
            now(),
        )
        return {"status": "refused", "items_count": 0, "healed": False, "challenge": False}

    # 2. robots.txt
    if not crawl.allowed(db, url):
        db.run(
            """
            INSERT INTO domjobs_runs (host, url, status, items_count, pages, used_recipe, healed, note, at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            host,
            url,
            "robots_disallowed",
            0,
            0,
            0,
            0,
            "",
            now(),
        )
        return {"status": "robots_disallowed", "items_count": 0, "healed": False, "challenge": False}

    # 3. Check existing recipe
    row = db.one("SELECT * FROM domjobs_recipes WHERE host=?", host)
    existing_recipe: Recipe | None = None
    last_count = 0
    if row and row.get("recipe_json"):
        try:
            existing_recipe = Recipe.model_validate_json(row["recipe_json"])
            last_count = int(row.get("last_count", 0))
        except Exception:
            existing_recipe = None
            last_count = 0

    # 4. Start browser session
    try:
        sid = run_browser(["session", "id", "--scope", "worktree", "--prefix", "sq"]).strip()
    except subprocess.CalledProcessError as e:
        err_text = (e.stderr or "") + " " + (e.stdout or "")
        if is_challenge_text(err_text):
            db.run(
                """
                INSERT INTO domjobs_runs (host, url, status, items_count, pages, used_recipe, healed, note, at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                host,
                url,
                "challenge",
                0,
                0,
                1 if existing_recipe else 0,
                0,
                "challenge",
                now(),
            )
            return {"status": "challenge", "items_count": 0, "healed": False, "challenge": True}
        raise

    captured_snaps: list[str] = []
    clicked_refs: set[str] = set()

    try:
        try:
            run_browser(["--session", sid, "open", url])
        except subprocess.CalledProcessError as e:
            err_text = (e.stderr or "") + " " + (e.stdout or "")
            if is_challenge_text(err_text):
                db.run(
                    """
                    INSERT INTO domjobs_runs (host, url, status, items_count, pages, used_recipe, healed, note, at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    host,
                    url,
                    "challenge",
                    0,
                    0,
                    1 if existing_recipe else 0,
                    0,
                    "challenge",
                    now(),
                )
                return {"status": "challenge", "items_count": 0, "healed": False, "challenge": True}
            raise

        if existing_recipe is not None:
            # Recipe-based extraction
            items_collected: list[JobItem] = []
            cur_page = 1
            while cur_page <= max_pages:
                run_browser(["--session", sid, "wait"])
                snap = run_browser(["--session", sid, "snapshot", "-i"])
                if is_challenge_text(snap):
                    db.run(
                        """
                        INSERT INTO domjobs_runs (host, url, status, items_count, pages, used_recipe, healed, note, at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        host,
                        url,
                        "challenge",
                        0,
                        len(captured_snaps),
                        1,
                        0,
                        "challenge",
                        now(),
                    )
                    return {"status": "challenge", "items_count": 0, "healed": False, "challenge": True}

                captured_snaps.append(snap)
                page_data = apply_recipe(snap, existing_recipe)
                items_collected.extend(page_data.items)
                next_ref = page_data.next_ref

                if next_ref and next_ref not in clicked_refs and cur_page < max_pages:
                    clicked_refs.add(next_ref)
                    time.sleep(random.uniform(1.0, 2.0))
                    run_browser(["--session", sid, "click", next_ref])
                    cur_page += 1
                else:
                    break

            threshold = max(1, math.ceil(0.5 * last_count)) if last_count > 0 else 1
            if len(items_collected) >= threshold:
                # Succeeded with recipe
                inserted = store_postings(db, host, company, url, items_collected)
                db.run(
                    "UPDATE domjobs_recipes SET last_count=?, updated_at=? WHERE host=?",
                    len(items_collected),
                    now(),
                    host,
                )
                db.run(
                    """
                    INSERT INTO domjobs_runs (host, url, status, items_count, pages, used_recipe, healed, note, at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    host,
                    url,
                    "ok",
                    inserted,
                    len(captured_snaps),
                    1,
                    0,
                    "recipe",
                    now(),
                )
                return {"status": "ok", "items_count": inserted, "healed": False, "challenge": False}

            # Self-healing triggered
            healed_items: list[JobItem] = []
            learned_recipe: Recipe | None = None
            for idx, snap_text in enumerate(captured_snaps):
                llm_page = llm.structured(
                    SYSTEM_PROMPT,
                    f"Career page snapshot (page {idx + 1}):\n\n{snap_text}",
                    SnapshotPage,
                )
                healed_items.extend(llm_page.items)
                if llm_page.recipe:
                    learned_recipe = llm_page.recipe

                # If page 1 had no next_ref with the old recipe, check if LLM found one
                if (
                    idx == 0
                    and len(captured_snaps) == 1
                    and max_pages > 1
                    and llm_page.next_ref
                    and llm_page.next_ref not in clicked_refs
                ):
                    nxt = llm_page.next_ref
                    p_num = 1
                    while nxt and nxt not in clicked_refs and p_num < max_pages:
                        clicked_refs.add(nxt)
                        time.sleep(random.uniform(1.0, 2.0))
                        run_browser(["--session", sid, "click", nxt])
                        p_num += 1
                        run_browser(["--session", sid, "wait"])
                        nxt_snap = run_browser(["--session", sid, "snapshot", "-i"])
                        if is_challenge_text(nxt_snap):
                            break
                        captured_snaps.append(nxt_snap)
                        nxt_page = llm.structured(
                            SYSTEM_PROMPT,
                            f"Career page snapshot (page {p_num}):\n\n{nxt_snap}",
                            SnapshotPage,
                        )
                        healed_items.extend(nxt_page.items)
                        if nxt_page.recipe:
                            learned_recipe = nxt_page.recipe
                        nxt = nxt_page.next_ref

            if learned_recipe is None:
                learned_recipe = infer_recipe_from_items(healed_items)
            else:
                if not learned_recipe.link_prefix:
                    cp = os.path.commonprefix([it.link for it in healed_items if it.link])
                    if cp:
                        learned_recipe.link_prefix = cp
                if not learned_recipe.role_names:
                    learned_recipe.role_names = ["link"]

            db.run(
                "UPDATE domjobs_recipes SET recipe_json=?, last_count=?, updated_at=? WHERE host=?",
                learned_recipe.model_dump_json(),
                len(healed_items),
                now(),
                host,
            )
            inserted = store_postings(db, host, company, url, healed_items)
            db.run(
                """
                INSERT INTO domjobs_runs (host, url, status, items_count, pages, used_recipe, healed, note, at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                host,
                url,
                "ok",
                inserted,
                len(captured_snaps),
                1,
                1,
                "healed",
                now(),
            )
            return {"status": "ok", "items_count": inserted, "healed": True, "challenge": False}

        # First run: no recipe existed
        items_collected = []
        learned_recipe = None
        cur_page = 1
        while cur_page <= max_pages:
            run_browser(["--session", sid, "wait"])
            snap = run_browser(["--session", sid, "snapshot", "-i"])
            if is_challenge_text(snap):
                db.run(
                    """
                    INSERT INTO domjobs_runs (host, url, status, items_count, pages, used_recipe, healed, note, at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    host,
                    url,
                    "challenge",
                    0,
                    len(captured_snaps),
                    0,
                    0,
                    "challenge",
                    now(),
                )
                return {"status": "challenge", "items_count": 0, "healed": False, "challenge": True}

            captured_snaps.append(snap)
            llm_page = llm.structured(
                SYSTEM_PROMPT,
                f"Career page snapshot (page {cur_page}):\n\n{snap}",
                SnapshotPage,
            )
            items_collected.extend(llm_page.items)
            if llm_page.recipe:
                learned_recipe = llm_page.recipe

            next_ref = llm_page.next_ref
            if next_ref and next_ref not in clicked_refs and cur_page < max_pages:
                clicked_refs.add(next_ref)
                time.sleep(random.uniform(1.0, 2.0))
                run_browser(["--session", sid, "click", next_ref])
                cur_page += 1
            else:
                break

        if learned_recipe is None:
            learned_recipe = infer_recipe_from_items(items_collected)
        else:
            if not learned_recipe.link_prefix:
                cp = os.path.commonprefix([it.link for it in items_collected if it.link])
                if cp:
                    learned_recipe.link_prefix = cp
            if not learned_recipe.role_names:
                learned_recipe.role_names = ["link"]

        db.run(
            """
            INSERT INTO domjobs_recipes (host, company, recipe_json, last_count, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(host) DO UPDATE SET
                company=excluded.company,
                recipe_json=excluded.recipe_json,
                last_count=excluded.last_count,
                updated_at=excluded.updated_at
            """,
            host,
            company,
            learned_recipe.model_dump_json(),
            len(items_collected),
            now(),
        )
        inserted = store_postings(db, host, company, url, items_collected)
        db.run(
            """
            INSERT INTO domjobs_runs (host, url, status, items_count, pages, used_recipe, healed, note, at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            host,
            url,
            "ok",
            inserted,
            len(captured_snaps),
            0,
            0,
            "learned",
            now(),
        )
        return {"status": "ok", "items_count": inserted, "healed": False, "challenge": False}

    finally:
        try:
            run_browser(["--session", sid, "close"])
        except Exception:
            pass


def run(db: DB, settings: Settings | dict, llm: LLM | None = None) -> str:
    ensure_schema(db)

    career_pages = (
        settings.get("career_pages", [])
        if isinstance(settings, dict)
        else (settings["career_pages"] or [])
    )

    max_pages_val = (
        settings.get("domjobs_max_pages")
        if isinstance(settings, dict)
        else settings["domjobs_max_pages"]
    )
    if max_pages_val is not None:
        try:
            max_pages = max(1, int(max_pages_val))
        except (ValueError, TypeError):
            max_pages = 3
    else:
        max_pages = 3

    ollama_model = (
        settings.get("ollama_model")
        if isinstance(settings, dict)
        else settings["ollama_model"]
    )

    if llm is None:
        llm = for_agent(settings, "domjobs")
        if hasattr(llm, "model") and ollama_model:
            llm.model = ollama_model

    total_postings = 0
    healed_count = 0
    challenge_count = 0

    for entry in career_pages:
        res = _process_career_site(db, entry, max_pages, llm)
        if res.get("challenge"):
            challenge_count += 1
        if res.get("healed"):
            healed_count += 1
        total_postings += res.get("items_count", 0)

    return f"domjobs: {total_postings} postings from {len(career_pages)} sites ({healed_count} healed, {challenge_count} challenges)"
