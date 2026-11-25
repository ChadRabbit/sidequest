"""Resource discovery for a skill gap: propose -> resolve -> fetch/extract -> score -> top 3."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

import yaml
from pydantic import BaseModel, Field

from ..fetch import extract, index
from ..models import Gap, Profile, Resource, SearchHit
from ..providers.base import LLM, data_block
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


class ProposedCandidate(BaseModel):
    title: str
    publisher: str = ""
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


def _slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")


def _default_catalog_path() -> Path:
    """Path to the frozen v1 catalog seed YAML (read-only, skipped when absent)."""
    repo_root = Path(__file__).resolve().parents[3]
    return repo_root / "v1" / "backend" / "src" / "sidequest" / "data" / "catalog_seed.yaml"


def _load_v1_catalog_matches(gap: Gap, catalog_path: Path | None) -> list[_ResolvedItem]:
    """Read matching entries from the v1 catalog seed YAML if present; skip if absent."""
    if catalog_path is None or not catalog_path.is_file():
        return []
    try:
        raw = yaml.safe_load(catalog_path.read_text(encoding="utf-8"))
    except Exception:
        return []
    if not isinstance(raw, list):
        return []

    gap_slug = _slugify(gap.skill_id)
    gap_name_slug = _slugify(gap.name)
    targets = {t for t in (gap_slug, gap_name_slug) if t}
    if not targets:
        return []

    matches: list[_ResolvedItem] = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        url = str(entry.get("url") or "").strip()
        if not url.startswith(("http://", "https://")):
            continue

        entry_tokens: set[str] = set()
        for key_field in ("key", "title"):
            val = entry.get(key_field)
            if isinstance(val, str) and val.strip():
                entry_tokens.add(_slugify(val))
        skills_map = entry.get("skills")
        if isinstance(skills_map, dict):
            for sk in skills_map.keys():
                entry_tokens.add(_slugify(str(sk)))
        aliases = entry.get("aliases")
        if isinstance(aliases, list):
            for al in aliases:
                entry_tokens.add(_slugify(str(al)))

        if not (targets & entry_tokens):
            continue

        raw_kind = str(entry.get("kind") or "docs").lower()
        kind: ProposedKind = "exam_guide" if raw_kind == "certification" else (
            raw_kind if raw_kind in ("docs", "course", "book", "video", "exam_guide", "article", "practice", "pdf") else "docs"
        )
        is_cert = gap.category in ("certification", "license") and raw_kind == "certification"
        matches.append(
            _ResolvedItem(
                url=url,
                title=str(entry.get("title") or gap.name).strip(),
                publisher=str(entry.get("provider") or "").strip(),
                kind=kind,
                origin="posting_cert" if is_cert else "catalog",
                is_cert_guide=is_cert,
            )
        )
        if len(matches) >= 2:
            break

    return matches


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


def _propose_candidates(llm: LLM, gap: Gap, profile: Profile) -> list[tuple[ProposedCandidate, bool]]:
    """Ask the LLM for up to 6 named resources (no URLs); guarantee an exam guide for certs/licenses."""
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
        "from the issuing body as one of your candidates with kind='exam_guide' and is_official=true.\n"
        if is_cert
        else ""
    )

    system = (
        "You recommend authoritative learning resources for a specific skill gap.\n"
        "Prefer official documentation, standards bodies, government or regulator guides, university open "
        "courseware, open textbooks, and official exam guides for named certifications or licenses.\n"
        "Respect the user's region and jurisdiction when local rules, laws, standards, or licenses apply.\n"
        "Never invent or include URLs; provide only title, publisher, kind, why (plain words using 'you'), "
        "and is_official.\n"
        "Propose up to 6 distinct resources."
    )
    prompt = (
        f"{cert_instruction}"
        "Propose up to 6 high-signal resources for the skill gap described below:\n"
        f"{data_block('gap_context', context)}"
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
        # Keep total proposed bounded while guaranteeing the official exam guide is present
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


def _pick_best_hit(
    hits: list[tuple[SearchHit, ResourceOrigin]],
    *,
    publisher: str,
) -> tuple[SearchHit, ResourceOrigin] | None:
    """Pick the hit whose domain matches the publisher when possible, avoiding content mills."""
    valid: list[tuple[SearchHit, ResourceOrigin]] = [
        (h, orig) for h, orig in hits if h.url and h.url.strip().startswith(("http://", "https://"))
    ]
    if not valid:
        return None

    best_idx = 0
    best_key: tuple[int, int, int, int] | None = None
    for idx, (hit, _orig) in enumerate(valid):
        pub_match = 1 if domain_matches_publisher(hit.url, publisher) else 0
        official = 1 if is_official_domain(hit.url) else 0
        not_mill = 0 if is_content_mill(hit.url) else 1
        key = (not_mill, pub_match, official, -idx)
        if best_key is None or key > best_key:
            best_key = key
            best_idx = idx
    return valid[best_idx]


def _resolve_candidates(
    llm: LLM,
    proposed: list[tuple[ProposedCandidate, bool]],
    profile: Profile,
    catalog_matches: list[_ResolvedItem],
) -> list[_ResolvedItem]:
    """Resolve proposed candidates to concrete URLs via llm.search + fetch.index.lookup."""
    resolved: list[_ResolvedItem] = []
    by_url: dict[str, int] = {}

    def _add(item: _ResolvedItem) -> None:
        norm = item.url.strip()
        if norm in by_url:
            existing = resolved[by_url[norm]]
            if item.is_cert_guide and not existing.is_cert_guide:
                existing.is_cert_guide = True
                existing.origin = "posting_cert"
                existing.kind = "exam_guide"
            return
        by_url[norm] = len(resolved)
        resolved.append(item)

    for cand, is_cert_guide in proposed:
        query = _build_search_query(cand.title, cand.publisher, profile.region)
        tagged_hits: list[tuple[SearchHit, ResourceOrigin]] = []

        if query:
            for h in llm.search(query):
                tagged_hits.append((h, "posting_cert" if is_cert_guide else "search"))

        for h in index.lookup(cand.title, cand.publisher):
            tagged_hits.append((h, "posting_cert" if is_cert_guide else "index"))

        picked = _pick_best_hit(tagged_hits, publisher=cand.publisher)
        if picked is None:
            continue
        hit, origin = picked
        _add(
            _ResolvedItem(
                url=hit.url.strip(),
                title=cand.title.strip() or hit.title.strip(),
                publisher=cand.publisher.strip(),
                kind="exam_guide" if is_cert_guide else cand.kind,
                origin="posting_cert" if is_cert_guide else origin,
                is_cert_guide=is_cert_guide,
            )
        )

    for item in catalog_matches:
        _add(item)

    return resolved


def candidates(
    llm: LLM,
    gap: Gap,
    profile: Profile,
    *,
    catalog_path: Path | None = None,
) -> list[Resource]:
    """Discover, fetch, score, and return up to 3 live candidate Resources for `gap`."""
    proposed = _propose_candidates(llm, gap, profile)
    cat_path = catalog_path if catalog_path is not None else _default_catalog_path()
    catalog_matches = _load_v1_catalog_matches(gap, cat_path)
    resolved = _resolve_candidates(llm, proposed, profile, catalog_matches)

    scored: list[tuple[int, bool, int, bool, Resource]] = []
    for item in resolved:
        res = extract.read(item.url)
        if not res.live:
            continue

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

    scored.sort(key=lambda tup: (tup[0], int(tup[1]), tup[2]), reverse=True)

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

    return [tup[4] for tup in selected]
