"""Optional source: job lists scraped from company career pages by career-site-scraper.

Set SIDEQUEST_CAREER_SCRAPER to the folder of a career-site-scraper checkout (github.com/ChadRabbit/career-site-scraper)
whose companies are already onboarded. Sidequest reads the newest scraped list per company (`runs/*/jobs_raw.xlsx`),
keeps titles that fit the target role, and the market step then reads each opening's page like any other posting.
Nothing here signs in or scrapes by itself: run `python -m scraper scrape` in that folder to refresh the lists."""

from __future__ import annotations

import os
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from ..models import Profile

_NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
_SENIORITY = {"senior", "junior", "staff", "lead", "principal", "associate", "intern", "head"}


def scraper_dir() -> Path | None:
    raw = os.environ.get("SIDEQUEST_CAREER_SCRAPER", "").strip()
    p = Path(raw).expanduser() if raw else None
    return p if p and (p / "runs").is_dir() else None


def _read_xlsx(path: Path) -> list[list[str]]:
    """Minimal stdlib reader for the scraper's simple one-sheet workbooks."""
    with zipfile.ZipFile(path) as z:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in z.namelist():
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", _NS):
                shared.append("".join(t.text or "" for t in si.iter(f"{{{_NS['m']}}}t")))
        sheet = ET.fromstring(z.read("xl/worksheets/sheet1.xml"))
    rows: list[list[str]] = []
    for row in sheet.iter(f"{{{_NS['m']}}}row"):
        vals: dict[int, str] = {}
        for c in row.findall("m:c", _NS):
            col = 0
            for ch in re.match(r"[A-Z]+", c.get("r", "A")).group():
                col = col * 26 + ord(ch) - 64
            v = c.find("m:v", _NS)
            if c.get("t") == "inlineStr":
                text = "".join(t.text or "" for t in c.iter(f"{{{_NS['m']}}}t"))
            elif v is None:
                text = ""
            elif c.get("t") == "s":
                text = shared[int(v.text)]
            else:
                text = v.text or ""
            vals[col - 1] = text
        rows.append([vals.get(i, "") for i in range(max(vals) + 1)] if vals else [])
    return rows


def latest_jobs(root: Path) -> list[dict[str, str]]:
    """Newest scraped rows per company across all runs."""
    jobs: dict[str, list[dict[str, str]]] = {}
    for run in sorted((root / "runs").iterdir(), reverse=True):
        f = run / "jobs_raw.xlsx"
        if not f.is_file():
            continue
        try:
            rows = _read_xlsx(f)
        except Exception:
            continue
        if not rows or not rows[0]:
            continue
        head = [h.strip().lower() for h in rows[0]]
        per_company: dict[str, list[dict[str, str]]] = {}
        for r in rows[1:]:
            d = {head[i]: (r[i] if i < len(r) else "") for i in range(len(head))}
            if d.get("apply url", "").startswith("http"):
                per_company.setdefault(d.get("company", ""), []).append(d)
        for company, items in per_company.items():
            jobs.setdefault(company, items)  # first seen = newest run
    return [d for items in jobs.values() for d in items]


def candidates(profile: Profile, exclude: set[str], limit: int = 8) -> list[dict[str, str]]:
    """Scraped openings whose title fits the role, best matches first, at most 3 per company."""
    root = scraper_dir()
    if root is None or not profile.role.strip():
        return []
    words = [w for w in re.findall(r"[a-z]+", profile.role.lower()) if len(w) >= 4 and w not in _SENIORITY]
    if not words:
        return []
    scored: list[tuple[int, dict[str, str]]] = []
    for d in latest_jobs(root):
        title = d.get("title", "").lower()
        score = sum(1 for w in words if w[:6] in title)
        if score and d["apply url"] not in exclude and not re.search(r"intern|student|apprentice", title):
            scored.append((score, d))
    scored.sort(key=lambda t: -t[0])
    out: list[dict[str, str]] = []
    per: dict[str, int] = {}
    for _, d in scored:
        c = d.get("company", "")
        if per.get(c, 0) >= 3:
            continue
        per[c] = per.get(c, 0) + 1
        out.append(d)
        if len(out) >= limit:
            break
    return out
