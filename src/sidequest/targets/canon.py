"""Per-plan skill canonicalisation with deterministic slugify and no-merge guards."""

from __future__ import annotations

import re

from pydantic import BaseModel, Field

from ..models import Skill
from ..providers.base import LLM, data_block


class _CanonicalGroup(BaseModel):
    canonical_name: str
    members: list[str] = Field(default_factory=list)


class _CanonicaliseResponse(BaseModel):
    groups: list[_CanonicalGroup] = Field(default_factory=list)


# Conflict families: two members mentioning different items from the same family must never merge.
_TOOL_CONFLICT_FAMILIES: tuple[tuple[str, ...], ...] = (
    ("java", "javascript", "typescript"),
    ("c", "c++", "c#"),
    ("python", "r"),
    ("react", "angular", "vue", "svelte"),
    ("aws", "azure", "gcp", "google cloud"),
    ("mysql", "postgresql", "sqlite", "oracle", "sql server"),
    ("power bi", "tableau", "looker"),
    ("salesforce", "hubspot"),
    ("docker", "kubernetes"),
    ("rust", "go", "golang"),
    ("selenium", "playwright", "cypress"),
)

_JURISDICTION_CONFLICT_FAMILIES: tuple[tuple[str, ...], ...] = (
    ("gst", "vat", "sales tax"),
    ("us gaap", "ind as", "ifrs", "uk gaap", "gaap"),
    ("hipaa", "gdpr", "dpdp", "ccpa", "pipeda"),
    ("osha", "nebosh", "hse"),
    ("fda", "ema", "cdsco", "mhra"),
    ("sec", "sebi", "fca"),
    ("india", "indian", "us", "usa", "uk", "eu", "canada", "canadian", "australia", "australian"),
)

# Normalize country synonyms inside the jurisdiction family so 'india' and 'indian' don't conflict with each other.
_JURISDICTION_CANON: dict[str, str] = {
    "india": "in",
    "indian": "in",
    "us": "us",
    "usa": "us",
    "uk": "uk",
    "eu": "eu",
    "canada": "ca",
    "canadian": "ca",
    "australia": "au",
    "australian": "au",
    "us gaap": "us gaap",
    "uk gaap": "uk gaap",
    "gaap": "gaap",
}

_LEVEL_NUMBER_RE = re.compile(r"\b(?:level|tier|grade|stage|part)\s*([0-9]+|[ivx]+)\b", re.IGNORECASE)
_BELT_RE = re.compile(r"\b(yellow|green|black|master\s+black|white|orange|blue|brown)\s+belt\b", re.IGNORECASE)
_CRED_TIER_RE = re.compile(
    r"\b(foundation|intermediate|final|associate|professional|specialty|expert|practitioner|advanced)\b",
    re.IGNORECASE,
)
_CRED_VARIANT_RE = re.compile(
    r"\b(shrm-cp|shrm-scp|ccna|ccnp|ccie|ckad|cka|cks|rhit|rhia|phr|sphr|capm|pmp)\b",
    re.IGNORECASE,
)

_SYSTEM_PROMPT = """You canonicalise skill and requirement names into a clean per-plan skill list.
Merge true synonyms and equivalent skills across the job requirements and the user's background phrases (for example, 'inventory turnover optimisation' and 'stock rotation and DIO management').

Strict rules:
- Use short, plain, generic canonical names (e.g. 'SQL', 'Stakeholder management', 'GST return filing').
- NEVER merge different tools or programming languages (e.g. Java vs JavaScript, Python vs R, AWS vs Azure, Salesforce vs HubSpot, PostgreSQL vs MySQL).
- NEVER merge different tax, legal, or regulatory jurisdictions (e.g. GST vs VAT, US GAAP vs Ind AS vs IFRS, HIPAA vs GDPR).
- NEVER merge different levels or tiers of the same credential or certification (e.g. CIPD Level 3 vs CIPD Level 5, Six Sigma Green Belt vs Black Belt, CA Intermediate vs CA Final, AWS Associate vs Professional).
- Every input name must appear in exactly one group's members list."""


def slugify(text: str) -> str:
    """Deterministic lowercase slug: non-alphanumeric runs become '-', collapsed and stripped."""
    slug = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return slug or "skill"


def _token_present(token: str, text_lower: str) -> bool:
    if any(ch in token for ch in "+#"):
        escaped = re.escape(token)
        return bool(re.search(rf"(?<![A-Za-z0-9]){escaped}(?![A-Za-z0-9])", text_lower))
    escaped = re.escape(token).replace(r"\ ", r"\s+")
    return bool(re.search(rf"\b{escaped}\b", text_lower))


def _extract_signature(name: str) -> tuple[dict[int, set[str]], dict[int, set[str]], set[str]]:
    lower = name.lower()

    tools: dict[int, set[str]] = {}
    for idx, family in enumerate(_TOOL_CONFLICT_FAMILIES):
        matched = {tok for tok in family if _token_present(tok, lower)}
        if matched:
            # Prefer more specific tokens (e.g. 'c++' over 'c' if both matched? No, regex prevents 'c' matching 'c++',
            # and for 'javascript' vs 'java', \b prevents 'java' matching 'javascript').
            tools[idx] = matched

    jurisdictions: dict[int, set[str]] = {}
    for idx, family in enumerate(_JURISDICTION_CONFLICT_FAMILIES):
        matched_raw = [tok for tok in family if _token_present(tok, lower)]
        if matched_raw:
            if idx == 1 and ("us gaap" in matched_raw or "uk gaap" in matched_raw) and "gaap" in matched_raw:
                matched_raw = [t for t in matched_raw if t != "gaap"]
            jurisdictions[idx] = {_JURISDICTION_CANON.get(t, t) for t in matched_raw}

    levels: set[str] = set()
    for m in _LEVEL_NUMBER_RE.finditer(lower):
        levels.add(f"num:{m.group(1)}")
    for m in _BELT_RE.finditer(lower):
        levels.add(f"belt:{' '.join(m.group(1).split())}")
    for m in _CRED_TIER_RE.finditer(lower):
        levels.add(f"tier:{m.group(1)}")
    for m in _CRED_VARIANT_RE.finditer(lower):
        levels.add(f"var:{m.group(1)}")

    return tools, jurisdictions, levels


def _signatures_compatible(
    sig_a: tuple[dict[int, set[str]], dict[int, set[str]], set[str]],
    sig_b: tuple[dict[int, set[str]], dict[int, set[str]], set[str]],
) -> bool:
    tools_a, jur_a, lvl_a = sig_a
    tools_b, jur_b, lvl_b = sig_b

    for idx in set(tools_a) & set(tools_b):
        if tools_a[idx] != tools_b[idx]:
            return False

    for idx in set(jur_a) & set(jur_b):
        if jur_a[idx] != jur_b[idx]:
            return False

    if lvl_a and lvl_b and lvl_a != lvl_b:
        return False

    return True


def _merge_signatures(
    sig_a: tuple[dict[int, set[str]], dict[int, set[str]], set[str]],
    sig_b: tuple[dict[int, set[str]], dict[int, set[str]], set[str]],
) -> tuple[dict[int, set[str]], dict[int, set[str]], set[str]]:
    tools = {k: set(v) for k, v in sig_a[0].items()}
    for k, v in sig_b[0].items():
        tools.setdefault(k, set()).update(v)
    jur = {k: set(v) for k, v in sig_a[1].items()}
    for k, v in sig_b[1].items():
        jur.setdefault(k, set()).update(v)
    lvl = set(sig_a[2]) | set(sig_b[2])
    return tools, jur, lvl


def _split_conflicting_members(canonical_name: str, members: list[str]) -> list[tuple[str, list[str]]]:
    """Partition a proposed group into subgroups that satisfy all no-merge guards."""
    subgroups: list[tuple[list[str], tuple[dict[int, set[str]], dict[int, set[str]], set[str]]]] = []
    for member in members:
        sig = _extract_signature(member)
        placed = False
        for idx, (sub_members, sub_sig) in enumerate(subgroups):
            if _signatures_compatible(sub_sig, sig):
                sub_members.append(member)
                subgroups[idx] = (sub_members, _merge_signatures(sub_sig, sig))
                placed = True
                break
        if not placed:
            subgroups.append(([member], sig))

    if len(subgroups) == 1:
        return [(canonical_name, subgroups[0][0])]

    canon_sig = _extract_signature(canonical_name)
    out: list[tuple[str, list[str]]] = []
    used_canon = False
    for sub_members, sub_sig in subgroups:
        if not used_canon and _signatures_compatible(canon_sig, sub_sig) and (
            canon_sig[0] == sub_sig[0] and canon_sig[1] == sub_sig[1] and canon_sig[2] == sub_sig[2]
        ):
            out.append((canonical_name, sub_members))
            used_canon = True
        else:
            rep = min(sub_members, key=lambda s: (len(s), s.lower()))
            out.append((rep, sub_members))
    return out


def canonicalise(
    llm: LLM,
    requirement_names: list[str],
    background_skill_names: list[str],
) -> dict[str, Skill]:
    """Group synonymous requirement and background skill names into canonical `Skill` objects."""
    req_unique = list(dict.fromkeys(s.strip() for s in requirement_names if s and s.strip()))
    bg_unique = list(dict.fromkeys(s.strip() for s in background_skill_names if s and s.strip()))
    all_inputs = list(dict.fromkeys([*req_unique, *bg_unique]))
    if not all_inputs:
        return {}

    req_block = data_block("requirement_names", "\n".join(f"- {n}" for n in req_unique) or "(none)")
    bg_block = data_block("background_skills", "\n".join(f"- {n}" for n in bg_unique) or "(none)")
    prompt = (
        "Group equivalent skills and synonyms across these requirement names and background phrases.\n\n"
        f"Requirement names:\n{req_block}\n\n"
        f"Background skills:\n{bg_block}"
    )

    resp = llm.structured(_SYSTEM_PROMPT, prompt, _CanonicaliseResponse, task="canonicalise_skills")

    # Map lowercased input strings back to exact input strings (preserving all exact originals).
    by_lower: dict[str, list[str]] = {}
    for orig in all_inputs:
        by_lower.setdefault(orig.lower(), []).append(orig)

    assigned: set[str] = set()
    raw_groups: list[tuple[str, list[str]]] = []

    for group in resp.groups:
        matched_members: list[str] = []
        for member in group.members:
            key = member.strip().lower()
            for exact in by_lower.get(key, []):
                if exact not in assigned:
                    assigned.add(exact)
                    matched_members.append(exact)
        if not matched_members:
            continue
        cname = group.canonical_name.strip() or matched_members[0]
        raw_groups.extend(_split_conflicting_members(cname, matched_members))

    # Any input omitted by the LLM becomes its own singleton Skill.
    for orig in all_inputs:
        if orig not in assigned:
            assigned.add(orig)
            raw_groups.append((orig, [orig]))

    # Build final Skill objects with unique slug IDs and complete alias lists.
    result: dict[str, Skill] = {}
    used_slugs: dict[str, tuple[Skill, tuple[dict[int, set[str]], dict[int, set[str]], set[str]]]] = {}

    for cname, members in raw_groups:
        base_slug = slugify(cname)
        group_sig = _extract_signature(cname)
        for m in members:
            group_sig = _merge_signatures(group_sig, _extract_signature(m))

        if base_slug in used_slugs:
            existing_skill, existing_sig = used_slugs[base_slug]
            if _signatures_compatible(existing_sig, group_sig):
                merged_aliases = list(dict.fromkeys([*existing_skill.aliases, *members]))
                existing_skill.aliases = merged_aliases
                used_slugs[base_slug] = (existing_skill, _merge_signatures(existing_sig, group_sig))
                for m in members:
                    result[m] = existing_skill
                continue
            # Disambiguate colliding slug when incompatible
            suffix = 2
            slug = f"{base_slug}-{suffix}"
            while slug in used_slugs:
                suffix += 1
                slug = f"{base_slug}-{suffix}"
        else:
            slug = base_slug

        aliases = list(dict.fromkeys(members))
        skill = Skill(id=slug, name=cname, aliases=aliases)
        used_slugs[slug] = (skill, group_sig)
        for m in members:
            result[m] = skill

    return result
