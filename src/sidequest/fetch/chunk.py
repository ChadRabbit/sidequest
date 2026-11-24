"""Split a Resource into study-sized Sections (20-45 min text; 15-20 min video)."""

from __future__ import annotations

import math
import re

from ..models import Resource, Section

WORDS_PER_MINUTE = 200.0
PRACTICE_FACTOR = 1.6

WINDOW_MIN_WORDS = 1500
WINDOW_MAX_WORDS = 2500

VIDEO_MIN_MINUTES = 15.0
VIDEO_MAX_MINUTES = 20.0

_TS_PARAM_RE = re.compile(r"[?&]t=(\d+)")


def minutes_for_words(words: int) -> float:
    if words <= 0:
        return 0.0
    return round((words / WORDS_PER_MINUTE) * PRACTICE_FACTOR, 1)


def is_measured(resource: Resource) -> bool:
    """Return True when block durations come from measured text/video duration rather than estimates."""
    return bool(resource.duration_measured or (resource.readable and resource.words > 0))


def _word_count(text: str) -> int:
    return len(re.findall(r"\S+", text or ""))


def _split_long_paragraph(paragraph: str, max_words: int) -> list[str]:
    words = paragraph.split()
    if len(words) <= max_words:
        return [paragraph]
    # Prefer splitting on sentence boundaries when possible
    sentences = re.split(r"(?<=[.!?])\s+", paragraph)
    if len(sentences) > 1:
        pieces: list[str] = []
        buf: list[str] = []
        buf_words = 0
        for sent in sentences:
            sw = len(sent.split())
            if sw > max_words:
                if buf:
                    pieces.append(" ".join(buf))
                    buf, buf_words = [], 0
                for sub in _split_words_fixed(sent.split(), max_words):
                    pieces.append(sub)
                continue
            if buf and buf_words + sw > max_words:
                pieces.append(" ".join(buf))
                buf, buf_words = [sent], sw
            else:
                buf.append(sent)
                buf_words += sw
        if buf:
            pieces.append(" ".join(buf))
        return pieces
    return _split_words_fixed(words, max_words)


def _split_words_fixed(words: list[str], max_words: int) -> list[str]:
    return [" ".join(words[i : i + max_words]) for i in range(0, len(words), max_words)]


def _split_text_into_windows(
    text: str,
    *,
    min_words: int = WINDOW_MIN_WORDS,
    max_words: int = WINDOW_MAX_WORDS,
    hard_cap_words: int | None = None,
) -> list[str]:
    """Split text on paragraph boundaries into [min_words, max_words] windows."""
    raw_paras = [p.strip() for p in re.split(r"\n\s*\n+", text.strip()) if p.strip()]
    if len(raw_paras) <= 1 and "\n" in text:
        raw_paras = [p.strip() for p in text.splitlines() if p.strip()]

    paragraphs: list[str] = []
    for p in raw_paras:
        if _word_count(p) > max_words:
            paragraphs.extend(_split_long_paragraph(p, max_words))
        else:
            paragraphs.append(p)

    if not paragraphs:
        return []

    windows: list[list[str]] = []
    cur: list[str] = []
    cur_words = 0

    for p in paragraphs:
        pw = _word_count(p)
        if cur and cur_words + pw > max_words and cur_words >= min_words:
            windows.append(cur)
            cur = [p]
            cur_words = pw
        elif cur and cur_words + pw > max_words:
            windows.append(cur)
            cur = [p]
            cur_words = pw
        else:
            cur.append(p)
            cur_words += pw

    if cur:
        windows.append(cur)

    # Rebalance or fold a short trailing window so we don't leave a tiny fragment
    if len(windows) >= 2:
        last_w = sum(_word_count(p) for p in windows[-1])
        prev_w = sum(_word_count(p) for p in windows[-2])
        combined_paras = windows[-2] + windows[-1]
        combined_w = prev_w + last_w
        if last_w < min_words:
            if combined_w >= 2 * min_words:
                # Re-split combined_paras near the midpoint so both windows sit in [min_words, max_words]
                target = combined_w / 2.0
                left: list[str] = []
                left_w = 0
                split_idx = 0
                for idx, p in enumerate(combined_paras):
                    pw = _word_count(p)
                    if left and abs((left_w + pw) - target) > abs(left_w - target) and left_w >= min_words:
                        split_idx = idx
                        break
                    left.append(p)
                    left_w += pw
                    split_idx = idx + 1
                right = combined_paras[split_idx:]
                if right and sum(_word_count(p) for p in right) >= min_words:
                    windows[-2] = left
                    windows[-1] = right
            elif hard_cap_words is None or combined_w <= hard_cap_words:
                windows[-2] = combined_paras
                windows.pop()

    return ["\n\n".join(w) for w in windows if w]


def _merge_title(titles: list[str]) -> str:
    clean = [t.strip() for t in titles if t and t.strip()]
    if not clean:
        return "Section"
    if len(clean) == 1:
        return clean[0]
    if len(clean) == 2:
        return f"{clean[0]} & {clean[1]}"
    return f"{clean[0]} - {clean[-1]}"


def _merge_sections_group(group: list[Section], *, is_video: bool = False) -> Section:
    if len(group) == 1:
        s = group[0]
        if is_video:
            return s.model_copy()
        w = s.words if s.words > 0 else _word_count(s.text)
        m = s.minutes if s.minutes > 0 and w == 0 else minutes_for_words(w)
        return Section(title=s.title, anchor_url=s.anchor_url, words=w, minutes=m, text=s.text)

    combined_text = "\n\n".join(s.text for s in group if s.text).strip()
    total_words = sum(s.words if s.words > 0 else _word_count(s.text) for s in group)
    total_minutes = (
        round(sum(s.minutes for s in group), 2)
        if is_video
        else (minutes_for_words(total_words) if total_words > 0 else round(sum(s.minutes for s in group), 1))
    )
    return Section(
        title=_merge_title([s.title for s in group]),
        anchor_url=group[0].anchor_url,
        words=total_words,
        minutes=total_minutes,
        text=combined_text,
    )


def _video_anchor_with_offset(url: str, seconds: int) -> str:
    base = url.split("#", 1)[0]
    if _TS_PARAM_RE.search(base):
        return _TS_PARAM_RE.sub(lambda m: m.group(0)[0] + f"t={seconds}", base, count=1)
    sep = "&" if "?" in base else "?"
    return f"{base}{sep}t={seconds}"


def _extract_start_seconds(url: str) -> int:
    m = _TS_PARAM_RE.search(url or "")
    return int(m.group(1)) if m else 0


def _split_video(resource: Resource, min_minutes: float, max_minutes: float) -> list[Section]:
    slice_min = min(VIDEO_MIN_MINUTES, min_minutes) if min_minutes < VIDEO_MIN_MINUTES else VIDEO_MIN_MINUTES
    slice_max = min(VIDEO_MAX_MINUTES, max_minutes) if max_minutes < VIDEO_MAX_MINUTES else VIDEO_MAX_MINUTES
    if slice_min > slice_max:
        slice_min = slice_max

    if not resource.sections:
        total = resource.duration_minutes if resource.duration_minutes > 0 else slice_max
        n_slices = max(1, math.ceil(total / slice_max))
        per_slice = round(total / n_slices, 2)
        out: list[Section] = []
        for i in range(n_slices):
            start_s = int(round(i * per_slice * 60))
            title = resource.title if n_slices == 1 else f"{resource.title} (part {i + 1}/{n_slices})"
            anchor = _video_anchor_with_offset(resource.url, start_s) if resource.url else ""
            out.append(Section(title=title, anchor_url=anchor, words=0, minutes=per_slice, text=title))
        return out

    # Step 1: split any individual chapter longer than slice_max
    expanded: list[Section] = []
    for sec in resource.sections:
        dur = sec.minutes if sec.minutes > 0 else slice_min
        if dur > slice_max:
            n_parts = max(2, math.ceil(dur / slice_max))
            part_min = round(dur / n_parts, 2)
            base_s = _extract_start_seconds(sec.anchor_url)
            for i in range(n_parts):
                start_s = base_s + int(round(i * part_min * 60))
                anchor = _video_anchor_with_offset(sec.anchor_url or resource.url, start_s)
                expanded.append(
                    Section(
                        title=f"{sec.title} (part {i + 1}/{n_parts})",
                        anchor_url=anchor,
                        words=0,
                        minutes=part_min,
                        text=sec.text or sec.title,
                    )
                )
        else:
            expanded.append(
                Section(
                    title=sec.title,
                    anchor_url=sec.anchor_url or resource.url,
                    words=sec.words,
                    minutes=dur,
                    text=sec.text or sec.title,
                )
            )

    # Step 2: merge small adjacent video chapters into [slice_min, slice_max] slices
    merged: list[list[Section]] = []
    cur: list[Section] = []
    cur_min = 0.0
    for sec in expanded:
        if not cur:
            cur = [sec]
            cur_min = sec.minutes
        elif cur_min < slice_min and cur_min + sec.minutes <= slice_max:
            cur.append(sec)
            cur_min += sec.minutes
        else:
            merged.append(cur)
            cur = [sec]
            cur_min = sec.minutes
    if cur:
        merged.append(cur)

    # Fold a tiny trailing slice if it fits within slice_max
    if len(merged) >= 2:
        last_min = sum(s.minutes for s in merged[-1])
        prev_min = sum(s.minutes for s in merged[-2])
        if last_min < slice_min and prev_min + last_min <= slice_max:
            merged[-2].extend(merged[-1])
            merged.pop()

    return [_merge_sections_group(g, is_video=True) for g in merged]


def split(
    resource: Resource,
    *,
    min_minutes: float = 20.0,
    max_minutes: float = 45.0,
) -> list[Section]:
    """Split/merge resource sections into study-sized blocks.

    - Video resources: 15-20 minute slices with timestamp anchors.
    - Text/PDF/HTML resources: merge small adjacent sections toward [min_minutes, max_minutes],
      and split oversized sections (> max_minutes) on paragraph boundaries into 1,500-2,500 word
      windows. Reading time uses `words / 200 * 1.6`.
    - Unreadable/empty resources: estimated sections sized to [min_minutes, max_minutes].
    """
    if resource.kind == "video":
        return _split_video(resource, min_minutes, max_minutes)

    if not resource.sections:
        if resource.duration_minutes > 0:
            total = resource.duration_minutes
            target = min(max_minutes, max(min_minutes, 30.0))
            n = max(1, math.ceil(total / max_minutes))
            per = round(max(min_minutes, min(max_minutes, total / n)), 1) if n > 1 else round(total, 1)
            return [
                Section(
                    title=resource.title if n == 1 else f"{resource.title} (part {i + 1}/{n})",
                    anchor_url=resource.url,
                    words=0,
                    minutes=per,
                    text="",
                )
                for i in range(n)
            ]
        return [
            Section(
                title=resource.title or "Study resource",
                anchor_url=resource.url,
                words=0,
                minutes=round(min_minutes, 1),
                text="",
            )
        ]

    # Normalize word counts and minutes on incoming sections
    normalized: list[Section] = []
    for sec in resource.sections:
        w = sec.words if sec.words > 0 else _word_count(sec.text)
        m = minutes_for_words(w) if w > 0 else sec.minutes
        normalized.append(
            Section(
                title=sec.title,
                anchor_url=sec.anchor_url or resource.url,
                words=w,
                minutes=m,
                text=sec.text,
            )
        )

    # Step 1: merge small adjacent sections (< min_minutes) without exceeding max_minutes
    grouped: list[list[Section]] = []
    cur: list[Section] = []
    cur_min = 0.0

    for sec in normalized:
        if sec.minutes > max_minutes:
            if cur:
                grouped.append(cur)
                cur, cur_min = [], 0.0
            grouped.append([sec])
            continue

        if not cur:
            cur = [sec]
            cur_min = sec.minutes
        elif cur_min < min_minutes and cur_min + sec.minutes <= max_minutes:
            cur.append(sec)
            cur_min += sec.minutes
        else:
            grouped.append(cur)
            cur = [sec]
            cur_min = sec.minutes

    if cur:
        grouped.append(cur)

    # Fold a small trailing group into the previous group when it still fits within max_minutes
    if len(grouped) >= 2:
        last_min = sum(s.minutes for s in grouped[-1])
        prev_min = sum(s.minutes for s in grouped[-2])
        if last_min < min_minutes and prev_min + last_min <= max_minutes:
            grouped[-2].extend(grouped[-1])
            grouped.pop()

    merged_sections = [_merge_sections_group(g) for g in grouped]

    # Step 2: split any oversized section (> max_minutes) on paragraph boundaries into 1,500-2,500 word windows
    hard_cap_words = int(max_minutes / PRACTICE_FACTOR * WORDS_PER_MINUTE)
    result: list[Section] = []
    for sec in merged_sections:
        if sec.minutes <= max_minutes or not sec.text.strip():
            result.append(sec)
            continue

        windows = _split_text_into_windows(
            sec.text,
            min_words=WINDOW_MIN_WORDS,
            max_words=WINDOW_MAX_WORDS,
            hard_cap_words=hard_cap_words,
        )
        if len(windows) <= 1:
            result.append(sec)
            continue

        n_parts = len(windows)
        for i, chunk_text in enumerate(windows, start=1):
            w = _word_count(chunk_text)
            result.append(
                Section(
                    title=f"{sec.title} (part {i}/{n_parts})",
                    anchor_url=sec.anchor_url,
                    words=w,
                    minutes=minutes_for_words(w),
                    text=chunk_text,
                )
            )

    return result
