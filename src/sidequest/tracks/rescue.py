"""Second search for skills left with nothing after the first pass and the fit check.

First-pass discovery asks the AI to name resources, which with small models often gives front pages or off-topic
official sites. This pass skips the AI proposal: one deterministic search per orphaned skill, cheap URL filtering,
then reading what survives. Everything it returns still goes through the fit check before it can be used.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import re
import time
from urllib.parse import urlparse

from ..fetch import extract
from ..models import Gap, Profile, Resource
from ..providers.base import LLM
from ..providers.base import IsolationError, QuotaError

RESCUE_MAX_GAPS = 12
RESCUE_BUDGET_S = 150.0
PER_GAP_URLS = 3
PER_GAP_KEEP = 2
MIN_WORDS = 300

_BLOCKED_HOSTS = (
    "udemy.com", "coursera.org", "g2.com", "capterra.com", "pinterest.com", "quora.com",
    "facebook.com", "x.com", "twitter.com", "linkedin.com", "naukri.com", "indeed.com", "youtube.com",
)
_MARKETING_SEGMENTS = frozenset(
    "pricing login signin signup sign-up demo about about-us contact careers plans features enterprise solutions "
    "products product trial store cart download downloads".split()
)

_TOOL_HINTS = ("excel", "sheets", "word", "powerpoint", "tableau", "power bi", "figma", "notion", "jira", "slack",
               "canva", "rise", "storyline", "captivate", "lms", "sql", "python", "sap", "workday", "salesforce",
               "hubspot", "zendesk", "excel", "google", "microsoft", "adobe", "software", "platform", "tool")
_PROCESS_HINTS = ("cycle", "process", "workflow", "administration", "management", "onboarding", "calibration",
                  "planning", "reporting", "analysis", "review")
_REGULATION_HINTS = ("act", "law", "regulation", "compliance", "standard", "gdpr", "hipaa", "iso", "sox", "fca", "aml", "kyc")
_SOFT_HINTS = ("rubric", "competency", "communication", "leadership", "coaching", "feedback", "negotiation", "facilitation")


def _has_hint(name: str, hints: tuple[str, ...]) -> bool:
    n = f" {name.lower()} "
    return any(f" {h} " in n or (len(h) > 4 and h in n) for h in hints)


def build_query(gap: Gap, profile: Profile) -> str:
    skill = gap.name.strip()
    if _has_hint(skill, _REGULATION_HINTS):
        return f'"{skill}" compliance guide OR summary'
    if _has_hint(skill, _SOFT_HINTS):
        return f'"{skill}" framework OR rubric example OR "how to build"'
    if _has_hint(skill, _PROCESS_HINTS):
        return f'"{skill}" playbook OR checklist OR step-by-step'
    if _has_hint(skill, _TOOL_HINTS):
        return f'"{skill}" tutorial OR "how to" OR "getting started"'
    role = profile.role.strip()
    return f'"{skill}" {role} guide OR example OR template'.replace("  ", " ")


def _tokens(name: str) -> list[str]:
    """Distinctive words; short names (SQL, Git, UX) keep their whole word so they are not dropped."""
    words = re.findall(r"[a-z0-9+#]+", name.lower())
    long = [w[:6] for w in words if len(w) >= 4]
    return long or [w for w in words if len(w) >= 2]


def keep_url(url: str, title: str, snippet: str, tokens: list[str]) -> bool:
    parsed = urlparse((url or "").strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False
    host = parsed.hostname.lower().removeprefix("www.")
    if any(host == b or host.endswith("." + b) for b in _BLOCKED_HOSTS):
        return False
    segments = [s for s in parsed.path.lower().split("/") if s]
    if not segments:  # a front page is not a lesson
        return False
    if any(s in _MARKETING_SEGMENTS for s in segments[:2]):
        return False
    hay = f"{title} {url} {snippet}".lower().replace("-", " ").replace("_", " ")
    return not tokens or any(t in hay for t in tokens)


def _boost(url: str) -> int:
    host = (urlparse(url).hostname or "").lower()
    return int(host.startswith(("support.", "docs.", "help.", "learn.")) or host.endswith((".edu", ".gov", ".ac.uk")))


def _order(gaps: list[Gap]) -> list[Gap]:
    return sorted(gaps, key=lambda g: (not g.must, -g.posting_count))[:RESCUE_MAX_GAPS]


def rescue_batch(llm: LLM, orphans: list[Gap], profile: Profile, *, budget_s: float = RESCUE_BUDGET_S) -> list[Resource]:
    """One search per orphaned skill, then read the filtered pages. Never raises except quota or isolation."""
    search = getattr(llm, "search", None)
    if not callable(search) or not orphans:
        return []
    deadline = time.monotonic() + budget_s
    gaps = _order(orphans)
    urls: dict[str, list[str]] = {}
    taken: set[str] = set()

    pool = ThreadPoolExecutor(max_workers=4)
    try:
        futs = {pool.submit(search, build_query(g, profile), max_results=8): g for g in gaps}
        try:
            for fut in as_completed(futs, timeout=max(1.0, deadline - time.monotonic())):
                gap = futs[fut]
                try:
                    hits = fut.result()
                except (QuotaError, IsolationError):
                    raise
                except Exception:
                    continue
                toks = _tokens(gap.name)
                good = [h for h in hits if keep_url(h.url, h.title, h.snippet, toks)]
                good.sort(key=lambda h: -_boost(h.url))
                picked: list[str] = []
                for h in good:
                    u = h.url.strip()
                    if u not in taken:  # one page is not fetched twice for several skills
                        taken.add(u)
                        picked.append(u)
                    if len(picked) >= PER_GAP_URLS:
                        break
                urls[gap.skill_id] = picked
        except TimeoutError:
            pass
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    jobs = [(g, u) for g in gaps for u in urls.get(g.skill_id, [])]
    out: list[Resource] = []
    kept: dict[str, int] = {}
    pool = ThreadPoolExecutor(max_workers=6)
    try:
        futs2 = {pool.submit(extract.read, u): (g, u) for g, u in jobs}
        try:
            for fut in as_completed(futs2, timeout=max(1.0, deadline - time.monotonic())):
                gap, _u = futs2[fut]
                try:
                    res = fut.result()
                except (QuotaError, IsolationError):
                    raise
                except Exception:
                    continue
                if not (res.live and res.readable and res.words >= MIN_WORDS):
                    continue
                if kept.get(gap.skill_id, 0) >= PER_GAP_KEEP:
                    continue
                kept[gap.skill_id] = kept.get(gap.skill_id, 0) + 1
                out.append(res.model_copy(update={"origin": "search", "skills": [gap.skill_id]}))
        except TimeoutError:
            pass
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return out
