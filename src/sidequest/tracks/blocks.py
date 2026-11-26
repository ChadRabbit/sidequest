"""Generate study Blocks with applied prompts, rubrics, worked examples, and drills."""

from __future__ import annotations

import re

from pydantic import BaseModel, Field

from ..fetch import chunk
from ..models import Block, Criterion, Module, Profile, Resource, Rubric, Section
from ..providers.base import LLM, data_block

MAX_SECTION_WORDS = 2500
UNGROUNDED_SLICE_MINUTES = 30.0
MIN_CRITERIA = 2
MAX_CRITERIA = 4
MAX_CONCEPTS = 6

_RECALL_VERB_RE = re.compile(
    r'^\s*["\'`•\-]*\s*(?:list|define|name|what\s+is|what\s+are)\b',
    re.IGNORECASE,
)


class _BlockDraft(BaseModel):
    seq: int = Field(description="1-based section index matching the input section")
    concepts: list[str] = Field(default_factory=list, description="3 to 6 key concepts from the section")
    prompt: str = Field(description="Applied scenario or decision prompt in 'you' voice")
    criteria: list[str] = Field(default_factory=list, description="2 to 4 observable rubric criteria")
    worked_example: str = Field("", description="Model answer that satisfies every criterion")
    drill_prompt: str = Field("", description="Smaller drill version of the applied prompt")


class _ModuleBlocksDraft(BaseModel):
    blocks: list[_BlockDraft] = Field(default_factory=list)


class _RepairedPrompt(BaseModel):
    seq: int
    prompt: str
    worked_example: str = ""
    drill_prompt: str = ""


class _RepairedBlocks(BaseModel):
    repairs: list[_RepairedPrompt] = Field(default_factory=list)


_STOP = frozenset(
    "the a an and or of to in on for with from that this these those you your are is be as at by it its into "
    "how what when which would will should could can not use using used about each their them they have has "
    "had was were than then also such more most other some any all one two three include includes including "
    "write explain describe scenario decide decision team company role work working need needs given make".split()
)
_TOKEN_RE = re.compile(r"[a-z][a-z0-9_]{2,}")


def _tokens(text: str) -> set[str]:
    return {t for t in _TOKEN_RE.findall((text or "").lower()) if t not in _STOP}


def grounding_ratio(draft: "_BlockDraft", section_text: str) -> float:
    """Share of the draft's distinctive words (prompt + concepts + criteria) that appear in the source section."""
    mine = _tokens(" ".join([draft.prompt, *draft.concepts, *draft.criteria]))
    if not mine:
        return 0.0
    return len(mine & _tokens(section_text)) / len(mine)


_GENERIC_TITLE = frozenset(
    "lesson lessons chapter module unit section part tutorial interactive review simple introduction intro basics "
    "table tables query queries sql learn guide overview getting started note short".split()
)


def _stem(t: str) -> str:
    return t[:-1] if len(t) > 4 and t.endswith("s") else t


def mentions_title(draft: "_BlockDraft", title: str) -> bool:
    """True when the draft uses at least one distinctive word of the section title (e.g. 'join', 'insert')."""
    wanted = {_stem(t) for t in _tokens(title) if t not in _GENERIC_TITLE and len(t) >= 4}
    if not wanted:
        return True
    mine = {_stem(t) for t in _tokens(" ".join([draft.prompt, *draft.concepts, *draft.criteria]))}
    return any(w in m or m in w for w in wanted for m in mine if len(m) >= 4)


MIN_GROUNDING = 0.3
MIN_SECTION_WORDS_FOR_CHECK = 25


def _regenerate_ungrounded(
    llm: LLM, failing: list[tuple[int, Section]], role_context: str
) -> dict[int, "_BlockDraft"]:
    """One focused retry for sections whose draft talks about something other than the section text."""
    parts = [
        f"Section {seq}: {sec.title}\n{data_block(f'section_{seq}', _truncate_words(sec.text, MAX_SECTION_WORDS))}"
        for seq, sec in failing
    ]
    system = (
        "Your earlier questions did not match the source text. Rewrite each block so the concepts, the applied "
        "question and the rubric use ONLY ideas and terms that appear in that section's text. If the section is about "
        "SELECT queries, the question must need a SELECT query, not something the section never teaches. "
        "Keep the same fields: concepts, prompt (applied scenario, 'you' voice, never starting with List/Define/Name/"
        "What is/What are), criteria (2-4 observable), worked_example, drill_prompt. Use the given seq numbers."
    )
    prompt = (
        "Learner and module context:\n"
        f"{data_block('role_context', role_context)}\n\n"
        "Rewrite these blocks:\n\n" + "\n\n".join(parts)
    )
    try:
        resp = llm.structured(system, prompt, _ModuleBlocksDraft, task="blocks_generate")
    except Exception:
        return {}
    wanted = {seq for seq, _ in failing}
    return {d.seq: d for d in resp.blocks if d.seq in wanted}


def starts_with_recall_verb(prompt: str) -> bool:
    """Return True when `prompt` begins with a disallowed recall verb ('List', 'Define', 'Name', 'What is')."""
    return bool(_RECALL_VERB_RE.match(prompt or ""))


def _truncate_words(text: str, max_words: int = MAX_SECTION_WORDS) -> str:
    words = (text or "").split()
    if len(words) <= max_words:
        return (text or "").strip()
    return " ".join(words[:max_words])


def _ungrounded_sections(module: Module, resource: Resource) -> list[Section]:
    """Build 30-minute objective slices from `module.hours` when the source is unreadable."""
    total_minutes = max(UNGROUNDED_SLICE_MINUTES, float(module.hours) * 60.0)
    n_slices = max(1, round(total_minutes / UNGROUNDED_SLICE_MINUTES))
    return [
        Section(
            title=module.title if n_slices == 1 else f"{module.title} (Part {i}/{n_slices})",
            anchor_url=resource.url,
            words=0,
            minutes=UNGROUNDED_SLICE_MINUTES,
            text="",
        )
        for i in range(1, n_slices + 1)
    ]


def _align_drafts(drafts: list[_BlockDraft], count: int) -> dict[int, _BlockDraft]:
    """Map returned drafts onto 1-based section numbers `1..count`."""
    by_seq: dict[int, _BlockDraft] = {}
    leftovers: list[_BlockDraft] = []
    for d in drafts:
        if 1 <= d.seq <= count and d.seq not in by_seq:
            by_seq[d.seq] = d
        else:
            leftovers.append(d)

    for seq in range(1, count + 1):
        if seq not in by_seq and leftovers:
            by_seq[seq] = leftovers.pop(0)
    return by_seq


def _repair_recall_prompts(
    llm: LLM,
    failing: list[tuple[int, Section, _BlockDraft]],
    role_context: str,
) -> dict[int, _RepairedPrompt]:
    """Run at most ONE repair turn to rewrite recall-verb prompts into applied scenarios."""
    items_lines: list[str] = []
    for seq, sec, draft in failing:
        items_lines.append(
            f"Section {seq} ({sec.title}):\n"
            f"Concepts: {', '.join(draft.concepts)}\n"
            f"Criteria: {'; '.join(draft.criteria)}\n"
            f"Rejected prompt: {draft.prompt}"
        )

    system = (
        "Rewrite each rejected prompt into an applied scenario or decision question addressed directly to 'you'.\n"
        "Never start any prompt with 'List', 'Define', 'Name', 'What is', or 'What are'.\n"
        "Put the learner in a realistic workplace decision or diagnosis using plain words."
    )
    prompt = (
        "Context:\n"
        f"{data_block('role_context', role_context)}\n\n"
        "Rewrite only these rejected prompts so they test applied judgment instead of recall:\n"
        f"{data_block('rejected_prompts', chr(10).join(items_lines))}"
    )

    repaired = llm.structured(system, prompt, _RepairedBlocks, task="blocks_repair")
    return {r.seq: r for r in repaired.repairs}


def _normalize_criteria(raw: list[str], section: Section, concepts: list[str]) -> list[str]:
    cleaned = [c.strip() for c in raw if c and c.strip()][:MAX_CRITERIA]
    if len(cleaned) < MIN_CRITERIA:
        concept_hint = concepts[0] if concepts else section.title
        fallbacks = [
            f"Applies {concept_hint} directly to the scenario decision",
            f"Explains a concrete trade-off or failure mode relevant to {section.title}",
        ]
        for fb in fallbacks:
            if len(cleaned) >= MIN_CRITERIA:
                break
            cleaned.append(fb)
    return cleaned


def _normalize_concepts(raw: list[str], section: Section, module: Module) -> list[str]:
    cleaned = [c.strip() for c in raw if c and c.strip()][:MAX_CONCEPTS]
    if not cleaned:
        cleaned = [s.replace("-", " ").replace("_", " ") for s in module.skills[:3]] or [section.title]
    return cleaned


_JUNK_SECTION_RE = re.compile(
    r"\b(download|install(?:er|ation)? (?:guide|options)?|scholarship|affiliat\w*|cookie|privacy policy|"
    r"terms of (?:use|service)|newsletter|subscribe|sign ?up|log ?in|share this|contact us|about us|"
    r"release notes|changelog|sitemap)\b",
    re.IGNORECASE,
)


def _drop_junk_sections(sections: list[Section]) -> list[Section]:
    """Remove site chrome (downloads, FAQs about scholarships, share buttons) and duplicate pages."""
    kept: list[Section] = []
    seen: set[str] = set()
    for sec in sections:
        key = (sec.anchor_url or "").rstrip("/").lower()
        if key and key in seen:
            continue
        if _JUNK_SECTION_RE.search(sec.title or "") and sec.words < 400:
            continue
        if key:
            seen.add(key)
        kept.append(sec)
    return kept or sections


def _fit_to_module(sections: list[Section], module: Module) -> list[Section]:
    """Keep the module to its hour budget: a manual with 60 chapters is not a 20-hour obligation.

    Must-have modules keep everything the resource offers up to 1.5x their budget; nice-to-haves 1.0x.
    """
    if not sections or module.hours <= 0:
        return sections
    budget = module.hours * 60.0 * (1.5 if module.must else 1.0)
    out: list[Section] = []
    used = 0.0
    for sec in sections:
        if out and used >= budget:
            break
        out.append(sec)
        used += max(sec.minutes, 20.0)
    return out


def generate(
    llm: LLM,
    module: Module,
    resource: Resource,
    *,
    profile: Profile | None = None,
) -> list[Block]:
    """Generate all Blocks for `module` in ONE batched structured LLM call (+1 repair turn if needed)."""
    grounded = bool(resource.readable)
    if grounded:
        sections = _fit_to_module(_drop_junk_sections(chunk.split(resource)), module)
        if not sections:
            sections = [
                Section(
                    title=module.title or resource.title,
                    anchor_url=resource.url,
                    words=resource.words,
                    minutes=round(resource.duration_minutes, 1) if resource.duration_minutes > 0 else UNGROUNDED_SLICE_MINUTES,
                    text="",
                )
            ]
        minutes_measured = chunk.is_measured(resource)
    else:
        sections = _ungrounded_sections(module, resource)
        minutes_measured = False

    role_lines = [
        f"Module: {module.title}",
        f"Skills: {', '.join(module.skills)}",
        f"Target level: {module.reaches.name}",
    ]
    if profile is not None:
        role_lines.insert(0, f"Role: {profile.role} ({profile.seniority})")
        if profile.region.strip():
            role_lines.insert(1, f"Region: {profile.region.strip()}")
    role_context = "\n".join(role_lines)

    if grounded:
        system = (
            "You create study blocks grounded strictly in the provided source sections.\n"
            "For EVERY section (1..N), produce:\n"
            "- concepts: 3 to 6 concrete concepts drawn directly from that section's text\n"
            "- prompt: ONE applied scenario or decision question in the user's role context, addressed as 'you'. "
            "Never ask recall trivia and NEVER start with 'List', 'Define', 'Name', 'What is', or 'What are'.\n"
            "- criteria: 2 to 4 observable, specific rubric criteria tied to those concepts. Every criterion must be checkable from the question as written: never require a name, number or detail the question does not state\n"
            "- worked_example: a concise model answer that meets all criteria\n"
            "- drill_prompt: a smaller, focused applied version of the prompt for extra practice\n"
            "Use plain words and address the learner as 'you'."
        )
        section_blocks: list[str] = []
        for seq, sec in enumerate(sections, start=1):
            truncated = _truncate_words(sec.text, MAX_SECTION_WORDS)
            section_blocks.append(
                f"Section {seq}: {sec.title}\n"
                f"{data_block(f'section_{seq}', truncated)}"
            )
        prompt = (
            "Learner and module context:\n"
            f"{data_block('role_context', role_context)}\n\n"
            f"Generate {len(sections)} blocks (seq 1..{len(sections)}), one per section below:\n\n"
            + "\n\n".join(section_blocks)
        )
    else:
        system = (
            "The source page could not be read locally, so you are creating objective-based self-check blocks.\n"
            "For EVERY section (1..N), produce:\n"
            "- concepts: 3 to 6 core concepts for that objective slice\n"
            "- prompt: ONE applied scenario or decision question in the user's role context, addressed as 'you'. "
            "Never ask recall trivia and NEVER start with 'List', 'Define', 'Name', 'What is', or 'What are'.\n"
            "- criteria: 2 to 4 observable, specific rubric criteria tied to those concepts. Every criterion must be checkable from the question as written: never require a name, number or detail the question does not state\n"
            "- worked_example: a concise model answer that meets all criteria\n"
            "- drill_prompt: a smaller, focused applied version of the prompt for extra practice\n"
            "Use plain words and address the learner as 'you'."
        )
        slice_list = "\n".join(
            f"Section {seq}: {sec.title} ({sec.minutes:.0f} min)"
            for seq, sec in enumerate(sections, start=1)
        )
        prompt = (
            "Learner and module context:\n"
            f"{data_block('role_context', role_context)}\n\n"
            f"The resource '{resource.title}' is unreadable, so build {len(sections)} objective-based "
            f"blocks (seq 1..{len(sections)}) covering the slices below:\n"
            f"{data_block('objective_slices', slice_list)}"
        )

    draft_resp = llm.structured(system, prompt, _ModuleBlocksDraft, task="blocks_generate")
    aligned = _align_drafts(draft_resp.blocks, len(sections))

    # Deterministic check: detect any prompt starting with a recall verb and run at most ONE repair turn
    failing: list[tuple[int, Section, _BlockDraft]] = []
    for seq, sec in enumerate(sections, start=1):
        draft = aligned.get(seq)
        if draft is not None and starts_with_recall_verb(draft.prompt):
            failing.append((seq, sec, draft))

    if failing:
        repairs = _repair_recall_prompts(llm, failing, role_context)
        for seq, sec, draft in failing:
            fix = repairs.get(seq)
            if fix is not None and fix.prompt.strip():
                draft.prompt = fix.prompt.strip()
                if fix.worked_example.strip():
                    draft.worked_example = fix.worked_example.strip()
                if fix.drill_prompt.strip():
                    draft.drill_prompt = fix.drill_prompt.strip()
            # Final safety net after the single allowed repair turn
            if starts_with_recall_verb(draft.prompt):
                draft.prompt = (
                    f"In your work on {sec.title}, decide how you would handle this scenario and justify your choice: "
                    f"{draft.prompt}"
                )

    if grounded:
        weak = [
            (seq, sec)
            for seq, sec in enumerate(sections, start=1)
            if len(sec.text.split()) >= MIN_SECTION_WORDS_FOR_CHECK
            and (
                aligned.get(seq) is None
                or grounding_ratio(aligned[seq], sec.text) < MIN_GROUNDING
                or not mentions_title(aligned[seq], sec.title)
            )
        ]
        if weak:
            fixes = _regenerate_ungrounded(llm, weak, role_context)
            by_seq = dict(weak)
            for seq, new in fixes.items():
                old = aligned.get(seq)
                if new.prompt.strip() and (
                    old is None
                    or mentions_title(new, by_seq[seq].title)
                    or grounding_ratio(new, by_seq[seq].text) >= grounding_ratio(old, by_seq[seq].text)
                ):
                    aligned[seq] = new

    if grounded:
        # Last resort for small models: a plain explain-it question built from the section title is always on topic.
        for seq, sec in enumerate(sections, start=1):
            d = aligned.get(seq)
            if len(sec.text.split()) >= MIN_SECTION_WORDS_FOR_CHECK and (d is None or not mentions_title(d, sec.title)):
                topic = re.sub(r"(?i)\b(?:[a-z]+\s+)?(?:lessons?|chapter|unit|part)\s+[\dx]+(?:-\d+)?\s*[:.\-–]?\s*", "", sec.title).strip() or sec.title
                aligned[seq] = _BlockDraft(
                    seq=seq,
                    concepts=[topic],
                    prompt=f"In your own words, explain {topic} and give one concrete example from your work where you would use it.",
                    criteria=[
                        f"Explains what {topic} does or means, accurately",
                        "Gives a concrete example that fits the explanation",
                        "Says when to use it or what to watch out for",
                    ],
                    worked_example="",
                    drill_prompt=f"Give a second, different example of {topic} and say how it differs from the first.",
                )

    blocks: list[Block] = []
    block_kind = "build" if resource.kind == "practice" else "learn"

    for seq, sec in enumerate(sections, start=1):
        draft = aligned.get(seq)
        concepts = _normalize_concepts(draft.concepts if draft else [], sec, module)
        criteria_texts = _normalize_criteria(draft.criteria if draft else [], sec, concepts)
        prompt_text = (
            draft.prompt.strip()
            if draft and draft.prompt.strip()
            else f"You are applying {sec.title} in your role. Walk through the decision you would make and the trade-offs you weigh."
        )
        if starts_with_recall_verb(prompt_text):
            prompt_text = f"In your work on {sec.title}, walk through how you would decide: {prompt_text}"

        block_id = f"{module.id}-b{seq}"
        rubric = Rubric(
            criteria=[
                Criterion(id=f"{block_id}-c{c_idx}", text=c_text, must=True)
                for c_idx, c_text in enumerate(criteria_texts, start=1)
            ]
        )
        minutes = round(sec.minutes, 1) if sec.minutes > 0 else UNGROUNDED_SLICE_MINUTES

        blocks.append(
            Block(
                id=block_id,
                module_id=module.id,
                seq=seq,
                title=sec.title,
                url=sec.anchor_url or resource.url,
                minutes=minutes,
                minutes_measured=minutes_measured,
                concepts=concepts,
                prompt=prompt_text,
                rubric=rubric,
                worked_example=draft.worked_example.strip() if draft else "",
                drill_prompt=draft.drill_prompt.strip() if draft else "",
                grounded=grounded,
                kind=block_kind,
            )
        )

    # Interactive tutorials have few words but take real time: when the reading-time estimate is far below the
    # module's own hour estimate, stretch the blocks (45 min max each) so a week is not 65 minutes of "SQL basics".
    if blocks and grounded:
        total = sum(b.minutes for b in blocks)
        target = min(float(module.hours) * 60.0, len(blocks) * 45.0)
        if total > 0 and total < 0.5 * target:
            factor = target / total
            for b in blocks:
                b.minutes = round(min(45.0, max(20.0, b.minutes * factor)), 1)
                b.minutes_measured = False
    return blocks
