"""Resume PDF text extraction and deterministic contact stripping."""

from __future__ import annotations

import io
import re

from pypdf import PdfReader

_EMAIL_RE = re.compile(
    r"(?:mailto:)?\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b",
    re.IGNORECASE,
)

_HTTP_URL_RE = re.compile(r"https?://[^\s<>()|]+", re.IGNORECASE)
_WWW_URL_RE = re.compile(r"\bwww\.[^\s<>()|]+", re.IGNORECASE)
_KNOWN_PROFILE_URL_RE = re.compile(
    r"\b(?:linkedin\.com/(?:in|pub)/|github\.com/|gitlab\.com/|bitbucket\.org/|"
    r"x\.com/|twitter\.com/|behance\.net/|dribbble\.com/|medium\.com/@|"
    r"linktr\.ee/|about\.me/|t\.me/|kaggle\.com/)[^\s,;()|]+",
    re.IGNORECASE,
)
_LABELED_URL_RE = re.compile(
    r"(?i)\b(portfolio|website|personal\s+site|blog|site|web|url)\s*:\s*"
    r"(?:[A-Za-z0-9-]+\.)+(?:dev|io|me|com|in|co\.uk|org|net|ai|app|xyz)(?:/[^\s,;()|]*)?"
)

# National IDs (order carefully relative to phone patterns)
_PAN_RE = re.compile(r"(?i)\b(?:PAN\s*[:#-]?\s*)?\b([A-Z]{5}\d{4}[A-Z])\b")
_PAN_STRICT_RE = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
_SSN_RE = re.compile(r"\b\d{3}[-\s]\d{2}[-\s]\d{4}\b")
_LABELED_SSN_RE = re.compile(r"(?i)\bSSN\s*[:#-]?\s*\d{9}\b")
_AADHAAR_RE = re.compile(r"(?<!\+)\b\d{4}[\s-]?\d{4}[\s-]?\d{4}\b(?!\d)")
_UK_NI_RE = re.compile(r"\b[A-Z]{2}\s?\d{2}\s?\d{2}\s?\d{2}\s?[A-D]\b")

# Phone numbers (international, US, UK, India)
_ISO_DATE_RE = re.compile(r"^\d{4}[-/]\d{2}[-/]\d{2}$")
_INTL_PHONE_RE = re.compile(
    r"(?<![\w+])\+\d{1,3}[\s.-]?(?:\(0\)[\s.-]?)?(?:\(\d{1,5}\)|\d{1,5})(?:[\s.-]?\d{2,5}){1,4}\b"
)
_PAREN_PHONE_RE = re.compile(
    r"(?:^|(?<=[\s,;|(/]))\(\d{2,5}\)[\s.-]?\d{3,4}[\s.-]?\d{3,5}\b"
)
_LABELED_PHONE_RE = re.compile(
    r"(?i)\b(phone|ph|mobile|mob|tel|telephone|cell|whatsapp|contact(?:\s+no\.?)?)"
    r"\s*[:#-]?\s*(\+?\d[\d\s().-]{6,18}\d)\b"
)
_US_PHONE_RE = re.compile(r"(?<![\d.-])\b\d{3}[\s.-]\d{3}[\s.-]\d{4}\b(?![\d.-])")
_IN_MOBILE_SPLIT_RE = re.compile(r"(?<!\d)\b0?[6-9]\d{4}[\s.-]\d{5}\b(?!\d)")
_IN_MOBILE_PLAIN_RE = re.compile(r"(?<!\d)\b0?[6-9]\d{9}\b(?!\d)")
_IN_LANDLINE_RE = re.compile(r"(?<!\d)\b0\d{2,4}[\s.-]\d{3,4}[\s.-]?\d{3,4}\b(?!\d)")
_UK_LOCAL_PHONE_RE = re.compile(
    r"(?<!\d)\b0(?:7\d{3}|2\d|1\d{2,3})[\s.-]?\d{3,4}[\s.-]?\d{3,4}\b(?!\d)"
)

# Street-address line detection
_PO_BOX_RE = re.compile(r"\bP\.?\s*O\.?\s*Box\s+\d+\b", re.IGNORECASE)
_ADDR_LABEL_RE = re.compile(
    r"^\s*(?:home|mailing|residential|permanent|current|street)?\s*address\s*:",
    re.IGNORECASE,
)
_UNIT_RE = re.compile(
    r"\b(?:flat|apt|apartment|suite|ste|unit|house\s*no\.?|h\.?\s*no\.?|plot(?:\s*no\.?)?|"
    r"door\s*no\.?|floor|flr|bldg|building|room|rm)\b\.?\s*[#A-Za-z0-9-]+",
    re.IGNORECASE,
)
_HOUSE_NUM_RE = re.compile(
    r"(?:^|[,:\s])(?:#?\d{1,5}[A-Za-z]?(?:[/-]\d{1,4}[A-Za-z]?)?|[A-Z]-\d{1,4}),?(?=\s+[A-Za-z0-9])"
)
_STREET_WORD_RE = re.compile(
    r"(?:\b(?:street|st|road|rd|avenue|ave|boulevard|blvd|lane|ln|drive|dr|court|ct|terrace|"
    r"parkway|pkwy|highway|hwy|crescent|gardens|grove|mews|marg|nagar|vihar|colony|enclave|"
    r"extension|extn|sector|layout|industrial\s+estate)\b\.?"
    r"|\b\d+(?:st|nd|rd|th)\s+(?:main|cross)\b"
    r"|\b(?:main|cross)\s+(?:road|rd|street|st)\b"
    r"|\b(?:Place|Pl|Way|Square|Sq|Circle|Cir|Close)\b(?![a-z-]))",
    re.IGNORECASE,
)
_US_ZIP_RE = re.compile(r"(?:\b[A-Z]{2}\s+|(?:^|,\s*))\d{5}(?:-\d{4})?\b")
_UK_POSTCODE_RE = re.compile(r"\b[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2}\b")
_IN_PIN_RE = re.compile(r"(?:^|[\s,-])[1-9]\d{5}\b")

_DANGLING_LABEL_RE = re.compile(
    r"(?i)\b(?:e-?mail|phone|ph|mobile|mob|tel|telephone|cell|whatsapp|linkedin|github|"
    r"gitlab|portfolio|website|personal\s+site|blog|site|web|url|ssn|pan|aadhaar|aadhar|"
    r"ni\s*number|national\s*id|address)\s*:\s*(?=$|[|•·,;])"
)


def extract_pdf_text(data: bytes) -> str:
    """Extract readable text from raw PDF bytes using pypdf."""
    if not data:
        return ""
    reader = PdfReader(io.BytesIO(data))
    pages: list[str] = []
    for page in reader.pages:
        raw = page.extract_text() or ""
        cleaned_lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in raw.splitlines()]
        page_text = "\n".join(ln for ln in cleaned_lines if ln).strip()
        if page_text:
            pages.append(page_text)
    return "\n\n".join(pages)


def _digit_count(s: str) -> int:
    return sum(ch.isdigit() for ch in s)


def _replace_phone_if_valid(match: re.Match[str], *, min_digits: int = 7, max_digits: int = 15) -> str:
    token = match.group(0)
    if _ISO_DATE_RE.match(token.strip()):
        return token
    digits = _digit_count(token)
    if min_digits <= digits <= max_digits:
        return ""
    return token


def _strip_url(match: re.Match[str]) -> str:
    url = match.group(0)
    trailing = ""
    while url and url[-1] in ".,;)":
        trailing = url[-1] + trailing
        url = url[:-1]
    return trailing


def _is_street_address_line(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return False

    has_addr_label = bool(_ADDR_LABEL_RE.search(stripped))
    if not has_addr_label and (len(stripped) > 160 or len(stripped.split()) > 22):
        return False

    if _PO_BOX_RE.search(stripped):
        return True

    has_unit = bool(_UNIT_RE.search(stripped))
    has_house_num = bool(_HOUSE_NUM_RE.search(stripped))
    has_street_word = bool(_STREET_WORD_RE.search(stripped))
    has_postal = bool(
        _US_ZIP_RE.search(stripped)
        or _UK_POSTCODE_RE.search(stripped)
        or _IN_PIN_RE.search(stripped)
    )

    if has_addr_label and (has_unit or has_house_num or has_street_word or has_postal):
        return True
    if (has_unit or has_house_num) and has_street_word:
        return True
    if has_postal and (has_unit or has_street_word or has_house_num):
        return True
    if has_unit and has_postal:
        return True
    return False


def _cleanup_modified_line(line: str) -> str:
    cleaned = _DANGLING_LABEL_RE.sub("", line)
    cleaned = re.sub(r"[ \t]+", " ", cleaned).strip()
    # Collapse repeated separators left behind by removed inline contacts
    for _ in range(3):
        cleaned = re.sub(r"\s*[|•·]\s*(?:[|•·]\s*)+", " | ", cleaned)
        cleaned = re.sub(r",\s*,+", ",", cleaned)
    cleaned = re.sub(r"^[\s|•·,;\-/]+", "", cleaned)
    cleaned = re.sub(r"[\s|•·,;\-]+$", "", cleaned)
    return cleaned.strip()


def _strip_inline_contacts(line: str) -> tuple[str, bool]:
    original = line
    cur = line

    # 1. URLs and Emails
    cur = _HTTP_URL_RE.sub(_strip_url, cur)
    cur = _WWW_URL_RE.sub(_strip_url, cur)
    cur = _KNOWN_PROFILE_URL_RE.sub(_strip_url, cur)
    cur = _LABELED_URL_RE.sub(lambda m: f"{m.group(1)}:", cur)
    cur = _EMAIL_RE.sub("", cur)

    # 2. International / labeled / parenthesized phones (before Aadhaar so +91 10-digit isn't misclassified)
    cur = _INTL_PHONE_RE.sub(lambda m: _replace_phone_if_valid(m, min_digits=7, max_digits=15), cur)
    cur = _PAREN_PHONE_RE.sub(lambda m: _replace_phone_if_valid(m, min_digits=7, max_digits=15), cur)
    cur = _LABELED_PHONE_RE.sub(
        lambda m: f"{m.group(1)}:" if 7 <= _digit_count(m.group(2)) <= 15 else m.group(0),
        cur,
    )

    # 3. National-ID-like numbers (PAN, SSN, Aadhaar, UK NI)
    cur = _PAN_STRICT_RE.sub("", cur)
    cur = _LABELED_SSN_RE.sub("", cur)
    cur = _SSN_RE.sub("", cur)
    cur = _AADHAAR_RE.sub("", cur)
    cur = _UK_NI_RE.sub("", cur)

    # 4. Unprefixed local phone numbers
    cur = _US_PHONE_RE.sub(lambda m: _replace_phone_if_valid(m, min_digits=10, max_digits=10), cur)
    cur = _IN_MOBILE_SPLIT_RE.sub(lambda m: _replace_phone_if_valid(m, min_digits=10, max_digits=11), cur)
    cur = _IN_MOBILE_PLAIN_RE.sub(lambda m: _replace_phone_if_valid(m, min_digits=10, max_digits=11), cur)
    cur = _IN_LANDLINE_RE.sub(lambda m: _replace_phone_if_valid(m, min_digits=10, max_digits=12), cur)
    cur = _UK_LOCAL_PHONE_RE.sub(lambda m: _replace_phone_if_valid(m, min_digits=10, max_digits=11), cur)

    return cur, (cur != original)


def strip_contacts(text: str) -> str:
    """Remove emails, phone numbers, street-address lines, personal/profile URLs, and national IDs."""
    if not text:
        return ""

    out_lines: list[str] = []
    for raw_line in text.splitlines():
        if not raw_line.strip():
            if out_lines and out_lines[-1] != "":
                out_lines.append("")
            continue

        stripped_line, modified = _strip_inline_contacts(raw_line)
        if _is_street_address_line(stripped_line):
            continue

        if modified:
            cleaned = _cleanup_modified_line(stripped_line)
            if not cleaned or not re.search(r"[A-Za-z0-9]", cleaned):
                continue
            out_lines.append(cleaned)
        else:
            out_lines.append(raw_line)

    while out_lines and out_lines[-1] == "":
        out_lines.pop()
    return "\n".join(out_lines)
