"""Quota and authentication error detection across provider adapters."""

from __future__ import annotations

import re

from .base import QuotaError

_COMMON_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"usage\s+limit", re.IGNORECASE),
    re.compile(r"rate[\s_-]*limit", re.IGNORECASE),
    re.compile(r"too\s+many\s+requests", re.IGNORECASE),
    re.compile(r"\bquota\b", re.IGNORECASE),
    re.compile(r"insufficient_quota", re.IGNORECASE),
    re.compile(r"\b429\b"),
    re.compile(r"resets\s+(?:at|in)\b", re.IGNORECASE),
    re.compile(r"limit\s+(?:reached|exceeded)", re.IGNORECASE),
    re.compile(r"RESOURCE_EXHAUSTED", re.IGNORECASE),
    re.compile(r"overloaded(?:_error)?", re.IGNORECASE),
    re.compile(r"\b529\b"),
)

_ADAPTER_PATTERNS: dict[str, tuple[re.Pattern[str], ...]] = {
    "claude_cli": (
        re.compile(r"claude\s+usage\s+limit", re.IGNORECASE),
        re.compile(r"credit\s+balance\s+is\s+too\s+low", re.IGNORECASE),
        re.compile(r"authentication_error", re.IGNORECASE),
        re.compile(r"not\s+logged\s+in", re.IGNORECASE),
        re.compile(r"please\s+run\s+`?claude\s+login", re.IGNORECASE),
        re.compile(r"invalid\s+api\s+key", re.IGNORECASE),
        re.compile(r"oauth\s+token\s+(?:expired|revoked|invalid)", re.IGNORECASE),
    ),
    "gemini_cli": (
        re.compile(r"RESOURCE_EXHAUSTED", re.IGNORECASE),
        re.compile(r"exceeded\s+your\s+current\s+quota", re.IGNORECASE),
        re.compile(r"daily\s+limit\s+reached", re.IGNORECASE),
        re.compile(r"API_KEY_INVALID", re.IGNORECASE),
        re.compile(r"unauthenticated|login\s+required", re.IGNORECASE),
        re.compile(r"failed\s+to\s+authenticate", re.IGNORECASE),
    ),
    "openai_compat": (
        re.compile(r"insufficient_quota", re.IGNORECASE),
        re.compile(r"billing\s+hard\s+limit", re.IGNORECASE),
        re.compile(r"invalid_api_key", re.IGNORECASE),
        re.compile(r"incorrect\s+api\s+key", re.IGNORECASE),
        re.compile(r"\bHTTP\s+(?:401|403|429)\b", re.IGNORECASE),
        re.compile(r"\bunauthorized\b", re.IGNORECASE),
    ),
}

_RESETS_HINT_RE = re.compile(
    r"((?:resets?|try\s+again)\s+(?:at|in)\s+[^\n.;]+)",
    re.IGNORECASE,
)


def extract_resets_hint(text: str) -> str:
    """Extract a human-readable reset window hint from an error message if present."""
    match = _RESETS_HINT_RE.search(text)
    return match.group(1).strip() if match else ""


def detect_quota_error(adapter: str, *texts: str) -> QuotaError | None:
    """Return a `QuotaError` if any error text matches quota or auth patterns."""
    combined = "\n".join(t for t in texts if t).strip()
    if not combined:
        return None

    patterns = _COMMON_PATTERNS + _ADAPTER_PATTERNS.get(adapter, ())
    for pat in patterns:
        if pat.search(combined):
            hint = extract_resets_hint(combined)
            snippet = combined[:400]
            return QuotaError(f"{adapter} quota/auth limit: {snippet}", resets_hint=hint)
    return None


def raise_if_quota(adapter: str, *texts: str) -> None:
    """Raise `QuotaError` if any of `texts` matches known quota/auth patterns."""
    err = detect_quota_error(adapter, *texts)
    if err is not None:
        raise err
