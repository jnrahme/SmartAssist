"""Remove secret-shaped text before it is stored or written to a log.

Lessons and feedback are kept on disk and injected into later prompts. A
correction that pastes a token should still be remembered, without keeping
the token.
"""

from __future__ import annotations

import re
from typing import Any

_PRIVATE_KEY = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----"
)
_SUBSTITUTIONS: tuple[tuple[re.Pattern[str], str], ...] = (
    (_PRIVATE_KEY, "[redacted-private-key]"),
    (re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b"), "[redacted]"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"), "[redacted]"),
    (re.compile(r"\bnpm_[A-Za-z0-9]{20,}\b"), "[redacted]"),
    (re.compile(r"\bsk-(?:proj-|ant-)?[A-Za-z0-9_\-]{20,}\b"), "[redacted]"),
    (re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}"), "[redacted]"),
    (re.compile(r"https://hooks\.slack\.com/services/\S+"), "https://hooks.slack.com/services/[redacted]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[redacted]"),
    (re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}\b"), "[redacted]"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"), "[redacted]"),
    (re.compile(r"(?i)\b(authorization\s*:\s*bearer\s+)[A-Za-z0-9._\-]{8,}"), r"\1[redacted]"),
    (re.compile(r"(?i)(https?://)[^/\s:@]+:[^/\s@]+@"), r"\1[redacted]@"),
    (
        re.compile(
            r"(?i)\b((?:api[_-]?key|apikey|secret|password|passwd|pwd|"
            r"access[_-]?key|auth[_-]?token|private[_-]?key|client[_-]?secret)"
            r"\s*[=:]\s*)([\"']?)([^\s\"']{6,})\2"
        ),
        r"\1\2[redacted]\2",
    ),
    (
        re.compile(
            r"(?i)\b((?:token|bearer)\s*[=:]\s*)([\"']?)([A-Za-z0-9_\-./+=]{16,})\2"
        ),
        r"\1\2[redacted]\2",
    ),
)


def redact_text(value: Any) -> Any:
    """Return ``value`` with secret-shaped substrings replaced.

    Non-strings are returned unchanged so callers can pass optional fields.
    """
    if not isinstance(value, str) or value == "":
        return value
    text = value
    for pattern, replacement in _SUBSTITUTIONS:
        text = pattern.sub(replacement, text)
    return text


def redact_mapping(payload: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
    """Copy ``payload`` with the named string fields redacted."""
    redacted = dict(payload)
    for key in keys:
        if isinstance(redacted.get(key), str):
            redacted[key] = redact_text(redacted[key])
    provenance = redacted.get("provenance")
    if isinstance(provenance, dict):
        redacted["provenance"] = {
            key: redact_text(item) if isinstance(item, str) else item
            for key, item in provenance.items()
        }
    return redacted
