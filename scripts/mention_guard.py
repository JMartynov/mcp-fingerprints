"""CI guardrails for commit and pull request provenance checks."""

from __future__ import annotations

import re

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-\[\]]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_SCOPED_TOKEN_RE = re.compile(
    r"(?:pkg:[a-z0-9]+/)?@[A-Za-z0-9._\-]+(?:/|%2[Ff])[A-Za-z0-9._/%+\-]+"
)
_MENTION_RE = re.compile(
    r"(?<![A-Za-z0-9._%+\-/])@([A-Za-z0-9][A-Za-z0-9\-]{0,38})(?![A-Za-z0-9._\-/])"
)
_CROSS_REPO_CLOSE_RE = re.compile(
    r"\b(?:fix|fixes|fixed|close|closes|closed|resolve|resolves|resolved)\b"
    r"\s*:?\s*"
    r"(?:"
    r"https?://github\.com/[A-Za-z0-9._\-]+/[A-Za-z0-9._\-]+/(?:issues|pull)/\d+"
    r"|[A-Za-z0-9._\-]+/[A-Za-z0-9._\-]+#\d+"
    r")",
    re.IGNORECASE,
)


def find_usernames(text: str) -> list[str]:
    """Return sorted, unique GitHub ``@username`` mentions found in ``text``."""
    stripped = _EMAIL_RE.sub(" ", text)
    stripped = _SCOPED_TOKEN_RE.sub(" ", stripped)
    return sorted({f"@{name}" for name in _MENTION_RE.findall(stripped)})


def find_cross_repo_close_refs(text: str) -> list[str]:
    """Return cross-repo auto-closing references found in ``text``."""
    return [match.group(0) for match in _CROSS_REPO_CLOSE_RE.finditer(text)]
