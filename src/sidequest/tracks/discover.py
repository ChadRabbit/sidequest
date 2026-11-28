"""Resource discovery for a skill gap: propose -> resolve -> fetch/extract -> score -> top 3."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

import yaml
from pydantic import BaseModel, Field

from ..fetch import extract, index
from ..models import Gap, Profile, Resource, SearchHit
from ..providers.base import LLM, IsolationError, ProviderError, QuotaError, data_block
from .mills import is_content_mill

ResourceOrigin = Literal["pack", "catalog", "search", "index", "user", "posting_cert"]
ProposedKind = Literal["docs", "course", "book", "video", "exam_guide", "article", "practice", "pdf"]

MAX_PROPOSED = 6
TOP_K_CANDIDATES = 3

# Authoritative standards bodies, regulators, exam boards, university OCW, and canonical docs hosts.
_OFFICIAL_DOMAINS: frozenset[str] = frozenset(
    {
        # Standards & international bodies
        "iso.org",
        "ietf.org",
        "rfc-editor.org",
        "w3.org",
        "ieee.org",
        "owasp.org",
        "who.int",
        "oecd.org",
        "imf.org",
        "worldbank.org",
        "europa.eu",
        # Open courseware & open textbooks
        "openstax.org",
        "ocw.mit.edu",
        # Regulators, healthcare, finance, accounting, and certification bodies
        "icai.org",
        "rbi.org.in",
        "sebi.gov.in",
        "mca.gov.in",
        "gst.gov.in",
        "incometax.gov.in",
        "nhs.uk",
        "fca.org.uk",
        "hmrc.gov.uk",
        "pmi.org",
        "cfainstitute.org",
        "aicpa-cima.com",
        "aapc.com",
        "ahima.org",
        "isc2.org",
        "comptia.org",
        "isaca.org",
        "cisco.com",
        "aws.training",
        # Canonical vendor & language documentation
        "python.org",
        "postgresql.org",
        "sqlite.org",
        "mozilla.org",
        "kubernetes.io",
        "cncf.io",
        "linuxfoundation.org",
        "rust-lang.org",
        "go.dev",
        "golang.org",
        "nodejs.org",
        "typescriptlang.org",
        "react.dev",
        "aws.amazon.com",
        "cloud.google.com",
        "learn.microsoft.com",
        "docs.microsoft.com",
        "oracle.com",
        "apache.org",
        "gnu.org",
        "kernel.org",
        "docker.com",
        "hashicorp.com",
        "terraform.io",
        "redis.io",
        "git-scm.com",
        "fastapi.tiangolo.com",
        "pydantic.dev",
        "sqlalchemy.org",
        "djangoproject.com",
        "pandas.pydata.org",
        "numpy.org",
        "scikit-learn.org",
        "pytorch.org",
    }
)

_OFFICIAL_HOST_PREFIXES: tuple[str, ...] = (
    "docs.",
    "doc.",
    "developer.",
    "developers.",
    "standards.",
    "spec.",
    "learn.",
)

_GOV_EDU_SECOND_LEVEL_RE = re.compile(r"\.(?:gov|edu|ac|gob|gouv|nic)\.[a-z]{2}$")

_PUBLISHER_STOPWORDS: frozenset[str] = frozenset(
    {
        "the",
        "of",
        "and",
        "for",
        "in",
        "on",
        "to",
        "by",
        "inc",
        "llc",
        "ltd",
        "corp",
        "corporation",
        "company",
        "co",
        "org",
        "com",
        "net",
        "io",
        "official",
        "docs",
        "documentation",
        "guide",
        "handbook",
        "press",
        "publishing",
        "media",
        "group",
        "team",
        "project",
        "foundation",
        "institute",
        "association",
        "organization",
        "global",
        "international",
        "board",
        "council",
        "university",
    }
)

# Region keyword and ccTLD hints for region-match scoring.
_REGION_HINTS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "india": ((".in", ".gov.in", ".nic.in", ".ac.in", ".org.in"), ("india", "indian", "gst", "rbi", "sebi", "icai")),
    "uk": ((".uk", ".gov.uk", ".ac.uk", ".co.uk", ".nhs.uk"), ("uk", "united kingdom", "britain", "british", "hmrc", "nhs", "fca")),
    "united kingdom": ((".uk", ".gov.uk", ".ac.uk", ".co.uk", ".nhs.uk"), ("uk", "united kingdom", "britain", "british", "hmrc", "nhs", "fca")),
    "us": ((".us", ".gov"), ("united states", "usa", "u.s.", "irs", "sec", "fda", "osha", "nist", "hipaa")),
    "usa": ((".us", ".gov"), ("united states", "usa", "u.s.", "irs", "sec", "fda", "osha", "nist", "hipaa")),
    "united states": ((".us", ".gov"), ("united states", "usa", "u.s.", "irs", "sec", "fda", "osha", "nist", "hipaa")),
    "canada": ((".ca", ".gc.ca"), ("canada", "canadian", "cra")),
    "australia": ((".au", ".gov.au", ".edu.au"), ("australia", "australian", "ato", "asic")),
    "germany": ((".de",), ("germany", "german", "deutschland", "bafin")),
    "france": ((".fr", ".gouv.fr"), ("france", "french")),
    "singapore": ((".sg", ".gov.sg"), ("singapore", "mas", "iras")),
    "eu": ((".eu", ".europa.eu"), ("european union", "europa", "gdpr", "esma")),
    "europe": ((".eu", ".europa.eu"), ("european", "europa", "gdpr")),
    "ireland": ((".ie", ".gov.ie"), ("ireland", "irish")),
    "japan": ((".jp", ".go.jp"), ("japan", "japanese")),
    "brazil": ((".br", ".gov.br"), ("brazil", "brasil", "brazilian")),
}

_CERT_KEYWORDS: tuple[str, ...] = (
    "exam guide",
    "exam-guide",
    "handbook",
    "syllabus",
    "blueprint",
    "candidate guide",
    "exam objectives",
    "certification guide",
)

_CERT_BOILERPLATE_WORDS: frozenset[str] = frozenset(
    {
        "certified",
        "qualification",
        "qualifications",
        "accredited",
        "equivalent",
        "practitioner",
        "status",
        "diploma",
        "or",
        "uk",
        "certificate",
        "certification",
        "license",
        "licensed",
        "associate",
        "professional",
        "expert",
        "specialist",
        "practitioner",
        "fundamentals",
        "foundation",
        "exam",
        "guide",
        "official",
        "the",
        "of",
        "and",
        "for",
        "in",
        "on",
        "to",
        "a",
        "an",
        "by",
    }
)


class ProposedCandidate(BaseModel):
    title: str
    publisher: str = ""
    url: str = ""
    publisher_url: str = ""
    kind: ProposedKind = "docs"
    why: str = ""
    is_official: bool = False


class ProposedList(BaseModel):
    candidates: list[ProposedCandidate] = Field(default_factory=list)


@dataclass
class _ResolvedItem:
    url: str
    title: str
    publisher: str
    kind: ProposedKind
    origin: ResourceOrigin
    is_cert_guide: bool = False
    fallback_hits: list[tuple[SearchHit, ResourceOrigin]] = field(default_factory=list)


def _slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")


def _norm_words(text: str) -> list[str]:
    return [w for w in re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).split() if w]


def _is_valid_http_url(url: str) -> bool:
    u = (url or "").strip()
    if not u.startswith(("http://", "https://")):
        return False
    parsed = urlparse(u)
    return bool(parsed.hostname)


_CURATED_CERTS = Path(__file__).resolve().parents[1] / "data" / "certs.yaml"


def _default_catalog_path() -> Path:
    """Path to the frozen v1 catalog seed YAML (read-only, skipped when absent)."""
    repo_root = Path(__file__).resolve().parents[3]
    return repo_root / "v1" / "backend" / "src" / "sidequest" / "data" / "catalog_seed.yaml"


def _load_v1_catalog_matches(
    gap: Gap,
    catalog_path: Path | None,
    *,
    aliases: list[str] | None = None,
) -> list[_ResolvedItem]:
    """Read exact normalized matches from the v1 catalog seed YAML if present; skip if absent."""
    if catalog_path is None or not catalog_path.is_file():
        return []
    try:
        raw = yaml.safe_load(catalog_path.read_text(encoding="utf-8"))
    except Exception:
        return []
    if not isinstance(raw, list):
        return []

    is_cert_gap = gap.category in ("certification", "license")
    targets = {
        _slugify(t)
        for t in (gap.skill_id, gap.name, *(aliases or []))
        if t and _slugify(t)
    }
    if not targets:
        return []

    distinctive_cert_words: list[str] = []
    if is_cert_gap:
        raw_words = _norm_words(gap.name or gap.skill_id)
        distinctive_cert_words = [w for w in raw_words if w not in _CERT_BOILERPLATE_WORDS] or raw_words
        if not distinctive_cert_words:
            return []

    weighted_matches: list[tuple[float, _ResolvedItem]] = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        url = str(entry.get("url") or "").strip()
        if not _is_valid_http_url(url):
            continue

        raw_kind = str(entry.get("kind") or "docs").lower()
        entry_title = str(entry.get("title") or "").strip()

        if is_cert_gap:
            if raw_kind not in ("certification", "exam_guide") and not entry.get("cert"):
                continue
            title_words = set(_norm_words(entry_title)) | set(_norm_words(str(entry.get("aliases") or "")))
            if not all(w in title_words for w in distinctive_cert_words):
                continue
            weight = 1.0
        else:
            if raw_kind == "certification":
                continue
            skills_map = entry.get("skills")
            if not isinstance(skills_map, dict) or not skills_map:
                continue
            matched_weights = [
                float(w) if isinstance(w, (int, float)) else 0.5
                for sk, w in skills_map.items()
                if _slugify(str(sk)) in targets
            ]
            if not matched_weights:
                continue
            weight = max(matched_weights)

        kind: ProposedKind = (
            "exam_guide"
            if raw_kind == "certification"
            else (
                raw_kind  # type: ignore[assignment]
                if raw_kind in ("docs", "course", "book", "video", "exam_guide", "article", "practice", "pdf")
                else "docs"
            )
        )
        is_cert = is_cert_gap and raw_kind in ("certification", "exam_guide")  # a curated course/docs page stays a lesson
        weighted_matches.append(
            (
                weight,
                _ResolvedItem(
                    url=url,
                    title=entry_title or gap.name,
                    publisher=str(entry.get("provider") or "").strip(),
                    kind=kind,
                    origin="posting_cert" if is_cert else "catalog",
                    is_cert_guide=is_cert,
                ),
            )
        )

    weighted_matches.sort(key=lambda pair: pair[0], reverse=True)
    return [item for _w, item in weighted_matches[:TOP_K_CANDIDATES]]


def is_official_domain(url: str) -> bool:
    """Return True for official docs, standards bodies, government, or university domains."""
    if not url or is_content_mill(url):
        return False
    host = (urlparse(url).hostname or "").lower().rstrip(".")
    if not host:
        return False
    bare = host[4:] if host.startswith("www.") else host

    if bare.endswith((".gov", ".edu", ".mil", ".int")):
        return True
    if _GOV_EDU_SECOND_LEVEL_RE.search(bare):
        return True
    if any(bare == d or bare.endswith("." + d) for d in _OFFICIAL_DOMAINS):
        return True
    if any(bare.startswith(prefix) for prefix in _OFFICIAL_HOST_PREFIXES):
        return True
    return False


def domain_matches_publisher(url: str, publisher: str) -> bool:
    """Return True when the URL's host plausibly belongs to `publisher`."""
    if not url or not publisher:
        return False
    host = (urlparse(url).hostname or "").lower().rstrip(".")
    if not host:
        return False
    bare = host[4:] if host.startswith("www.") else host
    host_labels = [lbl for lbl in bare.split(".") if lbl]
    host_joined = "".join(host_labels)

    raw_words = re.findall(r"[a-z0-9]+", publisher.lower())
    if not raw_words:
        return False

    significant = [w for w in raw_words if w not in _PUBLISHER_STOPWORDS]
    if not significant:
        significant = raw_words

    # Direct token match against domain labels (e.g. 'postgresql' in 'www.postgresql.org')
    for word in significant:
        if len(word) >= 3:
            if any(word == lbl or word in lbl for lbl in host_labels):
                return True
        elif len(word) == 2:
            if word in host_labels:
                return True

    # Concatenated significant tokens (e.g. 'Red Hat' -> 'redhat' in 'docs.redhat.com')
    if len(significant) >= 2:
        concat = "".join(significant)
        if len(concat) >= 4 and concat in host_joined:
            return True

    # Acronym of words (e.g. 'Amazon Web Services' -> 'aws' in 'aws.amazon.com')
    if len(raw_words) >= 2:
        acronym = "".join(w[0] for w in raw_words if w)
        if len(acronym) >= 2 and acronym in host_labels:
            return True

    return False


def region_matches(resource: Resource, region: str) -> bool:
    """Return True when the resource URL, title, publisher, or text matches `region`."""
    clean_region = (region or "").strip()
    if not clean_region or clean_region.lower() == "remote":
        return False

    reg_l = clean_region.lower()
    host = (urlparse(resource.url).hostname or "").lower().rstrip(".")
    url_l = (resource.url or "").lower()
    text_sample = " ".join(
        part
        for part in (
            resource.title,
            resource.publisher,
            resource.region_note,
            resource.sections[0].text[:600] if resource.sections else "",
        )
        if part
    ).lower()

    # Check structured region hints (ccTLDs + jurisdiction keywords)
    for key, (tlds, keywords) in _REGION_HINTS.items():
        if key == reg_l or re.search(rf"\b{re.escape(key)}\b", reg_l):
            if any(host.endswith(tld) for tld in tlds):
                return True
            for kw in keywords:
                if re.search(rf"\b{re.escape(kw)}\b", text_sample) or re.search(rf"\b{re.escape(kw)}\b", url_l):
                    return True

    # Fallback: match any meaningful token from the region string (city/country/state)
    region_tokens = [tok for tok in re.findall(r"[a-z0-9]+", reg_l) if len(tok) >= 3 and tok != "remote"]
    for tok in region_tokens:
        if re.search(rf"\b{re.escape(tok)}\b", text_sample) or tok in host or f"/{tok}" in url_l:
            return True

    return False


def score_resource(resource: Resource, *, publisher: str = "", region: str = "") -> int:
    """Score a live resource according to the v2 discovery rubric.

    - readable: +3
    - official / standards / gov / edu domain: +2
    - publisher-domain match: +2
    - region match: +1
    - content-mill domain: -3
    """
    score = 0
    if resource.readable:
        score += 3
    if is_official_domain(resource.url):
        score += 2
    if domain_matches_publisher(resource.url, publisher or resource.publisher):
        score += 2
    if region_matches(resource, region):
        score += 1
    if is_content_mill(resource.url):
        score -= 3
    return score


def _propose_candidates(
    llm: LLM,
    gap: Gap,
    profile: Profile,
    *,
    excluded_urls: list[str] | None = None,
) -> list[tuple[ProposedCandidate, bool]]:
    """Ask the LLM for up to 6 resources with best-guess URLs + publisher homepage; guarantee exam guide for certs."""
    region_str = profile.region.strip() or "any"
    context = (
        f"Target role: {profile.role}\n"
        f"Seniority: {profile.seniority}\n"
        f"Region / jurisdiction: {region_str}\n"
        f"Gap skill: {gap.name} (id: {gap.skill_id})\n"
        f"Gap category: {gap.category}\n"
        f"Current level: {gap.current.name}\n"
        f"Target level: {gap.target.name}"
    )

    is_cert = gap.category in ("certification", "license")
    cert_instruction = (
        "Because this gap is a certification or license, include the official exam guide or candidate handbook "
        "from the issuing body as one of your candidates with kind='exam_guide' and is_official=true. "
        "An exam guide only lists what is tested, it does not teach it, so ALSO include at least 3 free instructional "
        "resources (official learning paths, tutorials, open courseware, free course content) that teach the exam's "
        "topics, with a normal kind such as 'course', 'docs' or 'article' (not 'exam_guide').\n"
        if is_cert
        else ""
    )

    retry_block = ""
    if excluded_urls:
        retry_block = (
            "\nPrevious candidate URLs did not resolve to live readable pages; propose different authoritative "
            "resources (or separate tools if the skill names multiple tools like 'A/B'):\n"
            f"{data_block('failed_urls', chr(10).join(excluded_urls[:12]))}"
        )

    system = (
        "You recommend authoritative learning resources for a specific skill gap.\n"
        "Prefer official documentation, standards bodies, government or regulator guides, university open "
        "courseware, open textbooks, and official exam guides for named certifications or licenses.\n"
        "Respect the user's region and jurisdiction when local rules, laws, standards, or licenses apply.\n"
        "For each candidate, provide title, publisher, your best-guess url for the resource, "
        "publisher_url (the publisher's official homepage), kind, why (plain words using 'you'), and is_official.\n"
        "Every URL will be verified live, so give your best canonical URL and homepage.\n"
        "Propose up to 6 distinct resources."
    )
    prompt = (
        f"{cert_instruction}"
        "Propose up to 6 high-signal resources for the skill gap described below:\n"
        f"{data_block('gap_context', context)}"
        f"{retry_block}"
    )

    result = llm.structured(system, prompt, ProposedList, task="discover_propose")
    raw_candidates = [c for c in result.candidates if c.title.strip()][:MAX_PROPOSED]

    tagged: list[tuple[ProposedCandidate, bool]] = []
    has_cert_guide = False
    for cand in raw_candidates:
        looks_like_guide = cand.kind == "exam_guide" or any(kw in cand.title.lower() for kw in _CERT_KEYWORDS)
        cert_flag = bool(is_cert and looks_like_guide)
        if cert_flag:
            has_cert_guide = True
        tagged.append((cand, cert_flag))

    if is_cert and not has_cert_guide:
        guide = ProposedCandidate(
            title=f"{gap.name} Official Exam Guide",
            publisher=gap.name,
            kind="exam_guide",
            why=f"Official exam guide and syllabus handbook so you cover every required domain for {gap.name}.",
            is_official=True,
        )
        tagged = [(guide, True)] + tagged[: MAX_PROPOSED - 1]

    return tagged


def _build_search_query(title: str, publisher: str, region: str) -> str:
    parts: list[str] = []
    if title.strip():
        parts.append(title.strip())
    if publisher.strip() and publisher.strip().lower() not in title.lower():
        parts.append(publisher.strip())
    clean_region = region.strip()
    if clean_region and clean_region.lower() != "remote":
        joined_so_far = " ".join(parts).lower()
        if clean_region.lower() not in joined_so_far:
            parts.append(clean_region)
    return " ".join(parts).strip()


def _rank_hits(
    hits: list[tuple[SearchHit, ResourceOrigin]],
    *,
    publisher: str,
) -> list[tuple[SearchHit, ResourceOrigin]]:
    """Order valid HTTP(S) hits by non-mill, publisher match, and official domain."""
    valid: list[tuple[SearchHit, ResourceOrigin]] = [
        (h, orig) for h, orig in hits if _is_valid_http_url(h.url)
    ]
    if not valid:
        return []

    scored = []
    for idx, (hit, orig) in enumerate(valid):
        pub_match = 1 if domain_matches_publisher(hit.url, publisher) else 0
        official = 1 if is_official_domain(hit.url) else 0
        not_mill = 0 if is_content_mill(hit.url) else 1
        scored.append(((not_mill, pub_match, official, -idx), hit, orig))
    scored.sort(key=lambda tup: tup[0], reverse=True)
    return [(h, orig) for _k, h, orig in scored]


def _pick_best_hit(
    hits: list[tuple[SearchHit, ResourceOrigin]],
    *,
    publisher: str,
) -> tuple[SearchHit, ResourceOrigin] | None:
    """Pick the hit whose domain matches the publisher when possible, avoiding content mills."""
    ranked = _rank_hits(hits, publisher=publisher)
    return ranked[0] if ranked else None


def _resolve_candidates(
    llm: LLM,
    proposed: list[tuple[ProposedCandidate, bool]],
    profile: Profile,
    catalog_matches: list[_ResolvedItem],
    *,
    unresolved_out: list[str] | None = None,
) -> list[_ResolvedItem]:
    """Resolve proposed candidates via llm.search, index.lookup, and LLM-proposed URLs."""
    resolved: list[_ResolvedItem] = []
    by_url: dict[str, int] = {}

    def _add(item: _ResolvedItem) -> None:
        norm = item.url.strip()
        if not _is_valid_http_url(norm):
            return
        if norm in by_url:
            existing = resolved[by_url[norm]]
            if item.is_cert_guide and not existing.is_cert_guide:
                existing.is_cert_guide = True
                existing.origin = "posting_cert"
                existing.kind = "exam_guide"
            return
        by_url[norm] = len(resolved)
        resolved.append(item)

    def _resolve_one(cand: ProposedCandidate, is_cert_guide: bool, query: str, sfut: Any) -> None:
        tagged_hits: list[tuple[SearchHit, ResourceOrigin]] = []

        if sfut is not None:
            try:
                hits = sfut.result()
            except (QuotaError, IsolationError):
                raise
            except ProviderError:  # one failed search must not lose the other candidates
                hits = []
            for h in hits:
                tagged_hits.append((h, "posting_cert" if is_cert_guide else "search"))

        for h in index.lookup(cand.title, cand.publisher):
            tagged_hits.append((h, "posting_cert" if is_cert_guide else "index"))

        ranked_hits = _rank_hits(tagged_hits, publisher=cand.publisher)
        added_any = False

        if ranked_hits:
            hit, origin = ranked_hits[0]
            _add(
                _ResolvedItem(
                    url=hit.url.strip(),
                    title=cand.title.strip() or hit.title.strip(),
                    publisher=cand.publisher.strip(),
                    kind="exam_guide" if is_cert_guide else cand.kind,
                    origin="posting_cert" if is_cert_guide else origin,
                    is_cert_guide=is_cert_guide,
                    fallback_hits=ranked_hits[1:],
                )
            )
            added_any = True

        if _is_valid_http_url(cand.url):
            _add(
                _ResolvedItem(
                    url=cand.url.strip(),
                    title=cand.title.strip(),
                    publisher=cand.publisher.strip(),
                    kind="exam_guide" if is_cert_guide else cand.kind,
                    origin="posting_cert" if is_cert_guide else "search",
                    is_cert_guide=is_cert_guide,
                )
            )
            added_any = True

        if _is_valid_http_url(cand.publisher_url) and cand.publisher_url.strip() != cand.url.strip():
            _add(
                _ResolvedItem(
                    url=cand.publisher_url.strip(),
                    title=cand.title.strip() or cand.publisher.strip(),
                    publisher=cand.publisher.strip(),
                    kind="exam_guide" if is_cert_guide else cand.kind,
                    origin="posting_cert" if is_cert_guide else "search",
                    is_cert_guide=is_cert_guide,
                )
            )
            added_any = True

        if not added_any and unresolved_out is not None:
            unresolved_out.append(cand.title.strip())


    # Web searches are independent: ask for them side by side (the LLM layer caps real concurrency per provider).
    from concurrent.futures import ThreadPoolExecutor

    queries = [_build_search_query(c.title, c.publisher, profile.region) for c, _ in proposed]
    search_pool = ThreadPoolExecutor(max_workers=3)
    search_futs = [search_pool.submit(llm.search, q) if q else None for q in queries]

    try:
        for (cand, is_cert_guide), query, sfut in zip(proposed, queries, search_futs):
            _resolve_one(cand, is_cert_guide, query, sfut)
    finally:
        search_pool.shutdown(wait=False, cancel_futures=True)

    for item in catalog_matches:
        _add(item)

    return resolved


def _read_candidate(item: _ResolvedItem) -> Resource:
    """Fetch a candidate URL and expand multi-lesson courses/docs/books when >= 3 lesson links exist."""
    res = extract.read(item.url)
    if (
        res.live
        and res.kind in ("docs", "course", "practice", "book")
        and extract.course_link_count(res.url, item.url) >= 3
    ):
        course_res = extract.read_course(item.url)
        if course_res.live and (course_res.readable or len(course_res.sections) > len(res.sections)):
            return course_res
    return res


def _split_skill_terms(name: str) -> list[str]:
    terms: list[str] = []
    clean = (name or "").strip()
    if clean:
        terms.append(clean)
    parts = [p.strip() for p in re.split(r"\s*[/,&]\s*|\s+\band\b\s+", clean, flags=re.IGNORECASE) if p.strip()]
    for p in parts:
        if p and p not in terms:
            terms.append(p)
    return terms


def candidates(
    llm: LLM,
    gap: Gap,
    profile: Profile,
    *,
    catalog_path: Path | None = None,
    log: list[dict[str, Any]] | None = None,
) -> list[Resource]:
    """Discover, fetch, score, and return up to 3 live candidate Resources for `gap`."""
    unresolved_titles: list[str] = []
    proposed = _propose_candidates(llm, gap, profile)
    cat_path = catalog_path if catalog_path is not None else _default_catalog_path()
    catalog_matches = _load_v1_catalog_matches(gap, cat_path)
    if gap.category in ("certification", "license"):
        catalog_matches = (_load_v1_catalog_matches(gap, _CURATED_CERTS) + catalog_matches)[:TOP_K_CANDIDATES + 2]
    resolved = _resolve_candidates(
        llm,
        proposed,
        profile,
        catalog_matches,
        unresolved_out=unresolved_titles,
    )

    scored: list[tuple[int, bool, int, bool, Resource]] = []
    seen_urls: set[str] = set()
    attempted_records: list[dict[str, Any]] = []

    # Fetching pages is network-bound, not model-bound: read this gap's candidates side by side.
    from concurrent.futures import ThreadPoolExecutor

    prefetch_pool = ThreadPoolExecutor(max_workers=6)
    prefetched: dict[str, Any] = {}
    for _item in resolved:
        _u = _item.url.strip()
        if _u and _u not in prefetched:
            prefetched[_u] = prefetch_pool.submit(_read_candidate, _item)

    def _evaluate_item(item: _ResolvedItem) -> bool:
        norm = item.url.strip()
        if not norm or norm in seen_urls:
            return False
        seen_urls.add(norm)

        fut = prefetched.get(norm)
        res = fut.result() if fut is not None else _read_candidate(item)
        if not res.live:
            attempted_records.append(
                {
                    "url": norm,
                    "title": item.title,
                    "origin": item.origin,
                    "status": "rejected",
                    "reason": "unreachable_or_not_live",
                }
            )
            return False

        host = (urlparse(res.url or item.url).hostname or "").lower()
        publisher = res.publisher
        if item.publisher and (not publisher or publisher.lower() == host):
            publisher = item.publisher

        title = res.title
        if not title or title == res.url:
            title = item.title or res.url

        kind = "exam_guide" if item.is_cert_guide else res.kind
        matched_region = region_matches(res, profile.region)
        region_note = profile.region.strip() if matched_region else res.region_note

        enriched = res.model_copy(
            update={
                "title": title,
                "publisher": publisher,
                "kind": kind,
                "origin": item.origin,
                "skills": [gap.skill_id],
                "region_note": region_note,
            }
        )
        pts = score_resource(enriched, publisher=item.publisher or enriched.publisher, region=profile.region)
        scored.append((pts, enriched.readable, enriched.words, item.is_cert_guide, enriched))
        attempted_records.append(
            {
                "url": enriched.url or norm,
                "title": enriched.title,
                "origin": enriched.origin,
                "status": "candidate",
                "reason": "live",
                "score": pts,
                "readable": enriched.readable,
                "words": enriched.words,
            }
        )
        return True

    for item in resolved:
        _evaluate_item(item)

    # For must-have gaps, keep searching until at least one live candidate is found or all options are exhausted
    # Keep digging while nothing usable was found: any live page for a must-have, a READABLE page for a skill
    # several postings ask for (an unreadable source can only ever earn the weaker Self-check label).
    needs_more = (gap.must and not scored) or (
        gap.posting_count >= 2 and not any(tup[1] for tup in scored) and gap.category not in ("certification", "license")
    )
    readable_mode = bool(scored) or not gap.must

    def _is_deep(res: Resource) -> bool:
        """A site's front page is readable but is not a lesson; keep looking until a deeper page turns up."""
        return bool(urlparse(res.url).path.strip("/"))

    def satisfied() -> bool:
        if readable_mode:
            return any(tup[1] and (_is_deep(tup[4]) or tup[3]) for tup in scored)
        return bool(scored)

    if needs_more:
        # 1. Remaining search/index hits that were not top-picked
        for item in resolved:
            for hit, hit_origin in item.fallback_hits:
                fb_item = _ResolvedItem(
                    url=hit.url.strip(),
                    title=item.title or hit.title.strip(),
                    publisher=item.publisher,
                    kind=item.kind,
                    origin="posting_cert" if item.is_cert_guide else hit_origin,
                    is_cert_guide=item.is_cert_guide,
                )
                if _evaluate_item(fb_item):
                    break
            if satisfied():
                break

        # 2. Direct skill / split-term search & structured index queries
        if not satisfied():
            is_cert = gap.category in ("certification", "license")
            for term in _split_skill_terms(gap.name):
                extra_hits: list[tuple[SearchHit, ResourceOrigin]] = []
                q = _build_search_query(f"{term} official documentation", "", profile.region)
                if q:
                    for h in llm.search(q):
                        extra_hits.append((h, "posting_cert" if is_cert else "search"))
                for h in index.lookup(term, ""):
                    extra_hits.append((h, "posting_cert" if is_cert else "index"))
                for h, orig in _rank_hits(extra_hits, publisher=""):
                    fb_item = _ResolvedItem(
                        url=h.url.strip(),
                        title=h.title.strip() or term,
                        publisher="",
                        kind="exam_guide" if is_cert else "docs",
                        origin=orig,
                        is_cert_guide=is_cert,
                    )
                    if _evaluate_item(fb_item):
                        break
                if satisfied():
                    break

        # 3. Second LLM proposal round excluding already-tried dead URLs
        if not satisfied():
            retry_proposed = _propose_candidates(llm, gap, profile, excluded_urls=sorted(seen_urls))
            retry_resolved = _resolve_candidates(
                llm,
                retry_proposed,
                profile,
                [],
                unresolved_out=unresolved_titles,
            )
            for item in retry_resolved:
                _evaluate_item(item)

    prefetch_pool.shutdown(wait=False, cancel_futures=True)
    # Readable pages first: an unreadable home page must not take a slot from a page we can build lessons on.
    # On-topic pages next: an official domain about something else must not outrank a page about the skill itself.
    stems = [w[:6] for w in _norm_words(gap.name) if len(w) >= 5 and w not in _CERT_BOILERPLATE_WORDS]

    def _on_topic(res: Resource) -> int:
        hay = f"{res.title} {res.url}".lower().replace("-", " ").replace("_", " ")
        return int(bool(stems) and any(st in hay for st in stems))

    scored.sort(key=lambda tup: (int(tup[1]), int(_is_deep(tup[4])), _on_topic(tup[4]), tup[0], tup[2]), reverse=True)

    selected = scored[:TOP_K_CANDIDATES]

    # Certifications/licenses always retain their official exam guide when a live one was resolved
    if gap.category in ("certification", "license") and scored:
        has_cert = any(tup[3] or tup[4].kind == "exam_guide" for tup in selected)
        if not has_cert:
            cert_fallback = next((tup for tup in scored[TOP_K_CANDIDATES:] if tup[3] or tup[4].kind == "exam_guide"), None)
            if cert_fallback is not None:
                if len(selected) >= TOP_K_CANDIDATES:
                    selected[-1] = cert_fallback
                else:
                    selected.append(cert_fallback)

    selected_resources = [tup[4] for tup in selected]
    if log is not None:
        selected_urls = {r.url for r in selected_resources}
        for rec in attempted_records:
            if rec["status"] == "candidate":
                if rec["url"] in selected_urls:
                    rec["status"] = "selected"
                    rec["reason"] = "selected"
                else:
                    rec["status"] = "rejected"
                    rec["reason"] = "content_mill_outscored" if is_content_mill(rec["url"]) else "outscored_top3"
            log.append(rec)
        for title in unresolved_titles:
            log.append(
                {
                    "url": "",
                    "title": title,
                    "origin": "search",
                    "status": "rejected",
                    "reason": "no_url_resolved",
                }
            )

    return selected_resources
