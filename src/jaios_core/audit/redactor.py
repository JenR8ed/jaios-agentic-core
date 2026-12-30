"""Mandatory secret and PII redaction before any persistence or external export."""

from __future__ import annotations

import re
from typing import Any

REDACTED = "[REDACTED]"
REDACTED_PII = "[REDACTED_PII]"

_SAFE_NUMERIC_KEYS: frozenset[str] = frozenset(
    {
        "input_tokens",
        "output_tokens",
        "total_tokens",
        "max_tokens",
        "tokens_or_cost",
    }
)

_SENSITIVE_KEY_RE = re.compile(
    r"(password|passwd|secret|api[_-]?key|private[_-]?key|credential|auth_header|bearer|"
    r"(?:^|[_-])token$|^token$|access_token|refresh_token)",
    re.IGNORECASE,
)

# Vendor prefixes and generic secret shapes per workspace-boundary-policy.md Section 4.
_SECRET_VALUE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # Authorization: Bearer <token>
    (re.compile(r"(?i)(authorization\s*:\s*bearer\s+)[^\s\"',;]+"), rf"\1{REDACTED}"),
    # Standalone Bearer <high-entropy-token>
    (re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9._~+/-]{12,}=*"), rf"\1{REDACTED}"),
    # JWT triples (eyJ... . eyJ... . sig)
    (
        re.compile(r"\beyJ[A-Za-z0-9_-]{4,}\.eyJ[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\b"),
        REDACTED,
    ),
    # Known vendor token prefixes
    (
        re.compile(
            r"\b(?:"
            r"AIza[A-Za-z0-9_-]{8,}"
            r"|pplx-[A-Za-z0-9_-]{8,}"
            r"|EIA-[A-Za-z0-9_-]{8,}"
            r"|sk-[A-Za-z0-9_-]{8,}"
            r"|ghp_[A-Za-z0-9]{8,}"
            r"|gho_[A-Za-z0-9]{8,}"
            r"|github_pat_[A-Za-z0-9_]{8,}"
            r"|ntn_[A-Za-z0-9]{8,}"
            r"|secret_[A-Za-z0-9]{8,}"
            r"|dp\.[a-z]+\.[A-Za-z0-9_-]{8,}"
            r"|xox[baprs]-[A-Za-z0-9-]{8,}"
            r")\b"
        ),
        REDACTED,
    ),
    # URLs with embedded user:pass@host
    (re.compile(r"(https?://)[^/\s:@]+:[^/\s@]+@"), rf"\1{REDACTED}@"),
    # URL query parameters carrying sensitive keys
    (
        re.compile(r"(?i)([?&](?:key|api_key|apikey|token|secret|password)=)[^&\s#]+"),
        rf"\1{REDACTED}",
    ),
)

_PII_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
        REDACTED_PII,
    ),
    (
        re.compile(r"(?<!\d)(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}(?!\d)"),
        REDACTED_PII,
    ),
)


def redact_text(text: str, *, scrub_pii: bool = False) -> str:
    """Scrub secret tokens, auth headers, credentials in URLs, and optional PII."""
    cleaned = text
    for pattern, replacement in _SECRET_VALUE_PATTERNS:
        cleaned = pattern.sub(replacement, cleaned)
    if scrub_pii:
        for pattern, replacement in _PII_PATTERNS:
            cleaned = pattern.sub(replacement, cleaned)
    return cleaned


def is_sensitive_key(key: str) -> bool:
    """Return True if a dictionary key name indicates a secret/credential field."""
    lower = key.lower()
    if lower in _SAFE_NUMERIC_KEYS:
        return False
    return bool(_SENSITIVE_KEY_RE.search(key))


def redact_value(value: Any, *, scrub_pii: bool = False) -> Any:
    """Recursively redact secrets (and optional PII) from arbitrary JSON-like data."""
    if isinstance(value, str):
        return redact_text(value, scrub_pii=scrub_pii)
    if isinstance(value, dict):
        sanitized: dict[str, Any] = {}
        for k, v in value.items():
            key_str = str(k)
            if is_sensitive_key(key_str):
                sanitized[key_str] = REDACTED
            else:
                sanitized[key_str] = redact_value(v, scrub_pii=scrub_pii)
        return sanitized
    if isinstance(value, list):
        return [redact_value(item, scrub_pii=scrub_pii) for item in value]
    if isinstance(value, tuple):
        return [redact_value(item, scrub_pii=scrub_pii) for item in value]
    return value
