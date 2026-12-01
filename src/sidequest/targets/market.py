"""Market check: read more public postings for the person's target role.

Two or three pasted postings are a small sample. This finds more postings for the same role on public pages, reads
them, and lets the planner count a skill only when it appears in more than one posting overall. Postings from big
job boards that forbid automated reading (LinkedIn, Naukri, Indeed and similar) are never opened.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import re
import time
from urllib.parse import urlparse

from ..fetch import extract, polite
from ..models import Posting, Profile
from ..providers.base import LLM, IsolationError, QuotaError

MARKET_MAX = 6
MAX_FETCH = 14
BUDGET_S = 150.0
MIN_WORDS = 120
MAX_WORDS = 4500

_BOARD_HOSTS = (
    "linkedin.com", "naukri.com", "indeed.com", "glassdoor.com", "ziprecruiter.com", "monster.com",
    "simplyhired.com", "facebook.com", "x.com", "twitter.com", "reddit.com", "quora.com", "youtube.com",
)
_MARKERS = re.compile(
    r"responsibilit|requirements|qualifications|you will|you'll|what you.ll|years of experience|nice to have|preferred|"
    r"we.re looking|about the role|about the job|what we.re looking",
    re.I,
)


def queries(profile: Profile) -> list[str]:
    role = profile.role.strip()
    region = profile.region.strip()
    where = f" {region}" if region and region.lower() != "remote" else ""
    out = [f'"{role}" job opening responsibilities requirements apply{where}']
    out += [f'"{role}" site:{site}' for site in ("boards.greenhouse.io", "jobs.lever.co", "jobs.ashbyhq.com", "apply.workable.com")]
    out.append(f'{role} careers "what you will do" "requirements" "apply"{where}')
    return out


_ARTICLE_TITLE = re.compile(
    r"\bwhat is\b|\bwhat does\b|\bhow to\b|\bguide\b|\bsalary\b|interview questions|career path|\btop \d+\b|"
    r"\bskills\b.*\bhire\b|\bvs\.?\b|\bexplained\b|\bblog\b|\btips\b",
    re.I,
)
_APPLY_SIGNS = re.compile(r"apply|equal opportunity|we offer|benefits|compensation|salary range|about us|about the team", re.I)


def _role_tokens(role: str) -> list[str]:
    return [w[:6] for w in re.findall(r"[a-z]+", role.lower()) if len(w) >= 4]


def keep_url(url: str, exclude: set[str]) -> bool:
    parsed = urlparse((url or "").strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False
    host = parsed.hostname.lower().removeprefix("www.")
    if polite.is_forbidden_host(host) or any(host == b or host.endswith("." + b) for b in _BOARD_HOSTS):
        return False
    return url.strip() not in exclude


def looks_like_posting(title: str, text: str, role: str) -> bool:
    words = len(text.split())
    if not (MIN_WORDS <= words <= MAX_WORDS):
        return False
    if len(_MARKERS.findall(text)) < 2 or not _APPLY_SIGNS.search(text):
        return False
    if _ARTICLE_TITLE.search(title or ""):
        return False
    tokens = _role_tokens(role)
    hay = f"{title} {text[:600]}".lower()
    return not tokens or any(t in hay for t in tokens)


def find_postings(
    llm: LLM, profile: Profile, exclude_urls: set[str], *, limit: int = MARKET_MAX, budget_s: float = BUDGET_S
) -> list[Posting]:
    """Search, filter cheaply, read, and keep pages that really are postings for this role. Never raises except quota."""
    search = getattr(llm, "search", None)
    if not callable(search) or not profile.role.strip():
        return []
    deadline = time.monotonic() + budget_s
    urls: list[str] = []
    seen: set[str] = set()
    pool = ThreadPoolExecutor(max_workers=4)
    try:
        futs = [pool.submit(search, q, max_results=8) for q in queries(profile)]
        try:
            for fut in as_completed(futs, timeout=max(1.0, deadline - time.monotonic())):
                try:
                    hits = fut.result()
                except (QuotaError, IsolationError):
                    raise
                except Exception:
                    continue
                for h in hits:
                    u = h.url.strip()
                    if u not in seen and keep_url(u, exclude_urls):
                        seen.add(u)
                        urls.append(u)
        except TimeoutError:
            pass
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    # Openings from companies you scraped with career-site-scraper (optional) are read first and tagged by company.
    company_of: dict[str, str] = {}
    try:
        from . import company_scraper

        scraped = company_scraper.candidates(profile, exclude_urls)
    except Exception:
        scraped = []
    for d in scraped:
        company_of[d["apply url"]] = d.get("company", "")
    urls = [d["apply url"] for d in scraped] + [u for u in urls if u not in company_of]

    postings: list[Posting] = []
    titles: set[str] = set()
    pool = ThreadPoolExecutor(max_workers=6)
    try:
        futs2 = {pool.submit(extract.read, u): u for u in urls[:MAX_FETCH + len(scraped)]}
        try:
            for fut in as_completed(futs2, timeout=max(1.0, deadline - time.monotonic())):
                try:
                    res = fut.result()
                except (QuotaError, IsolationError):
                    raise
                except Exception:
                    continue
                if not (res.live and res.readable):
                    continue
                text = "\n\n".join(sec.text for sec in res.sections if sec.text).strip()
                if not looks_like_posting(res.title, text, profile.role):
                    continue
                key = re.sub(r"\W+", " ", f"{res.title} {res.publisher}".lower()).strip()
                if key in titles:
                    continue
                titles.add(key)
                postings.append(
                    Posting(id=f"mkt_{len(postings) + 1}", source="market", url=res.url, title=res.title,
                            company=company_of.get(futs2[fut], ""), text=text)
                )
                if len(postings) >= limit:
                    break
        except TimeoutError:
            pass
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return postings
