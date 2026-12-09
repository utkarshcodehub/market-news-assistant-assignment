"""Decides whether a raw feed record is acceptable. Pure functions, easy to test.

Contract rule: reject a record that lacks `id`, `headline` or `body` (or has them empty),
or whose `published_at` is not ISO 8601.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Optional, Tuple

# ISO 8601 must start with a full calendar date. This blocks things like "05/11/2026" and
# also the odd forms that Python's parser would otherwise accept (week dates, etc).
_ISO_START = re.compile(r"^\d{4}-\d{2}-\d{2}")


def is_iso8601(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    text = value.strip()
    if not _ISO_START.match(text):
        return False
    if text.endswith(("Z", "z")):  # Python < 3.11 cannot parse a trailing Z
        text = text[:-1] + "+00:00"
    try:
        datetime.fromisoformat(text)
    except ValueError:
        return False
    return True


def _clean_text(value: Any) -> Optional[str]:
    """Return a non-empty string, or None. Whitespace-only counts as empty."""
    if not isinstance(value, str):
        return None
    return value if value.strip() else None


def clean_id(value: Any) -> Optional[str]:
    if isinstance(value, bool):  # bool is an int subclass; never a valid id
        return None
    if isinstance(value, int):
        return str(value)
    text = _clean_text(value)
    return text.strip() if text else None


def clean_version(value: Any) -> int:
    """Missing or unreadable version is treated as 1. The contract does not make it a reject reason."""
    if isinstance(value, bool):
        return 1
    try:
        number = int(value)
    except (TypeError, ValueError):
        return 1
    return number if number >= 1 else 1


def validate_record(raw: Any) -> Tuple[Optional[dict], Optional[str]]:
    """Return (clean_record, None) if valid, else (None, reason).

    The reason is only for logs; the API response lists just the ids.
    """
    if not isinstance(raw, dict):
        return None, "not an object"
    article_id = clean_id(raw.get("id"))
    if article_id is None:
        return None, "missing id"
    if _clean_text(raw.get("headline")) is None:
        return None, "empty headline"
    if _clean_text(raw.get("body")) is None:
        return None, "empty body"
    if not is_iso8601(raw.get("published_at")):
        return None, "published_at is not ISO 8601"
    status = raw.get("status")
    withdrawn = isinstance(status, str) and status.strip().lower() == "withdrawn"
    source = raw.get("source")
    return {
        "id": article_id,
        "version": clean_version(raw.get("version")),
        # Only the status field can withdraw an article. Words in the body never do.
        "status": "withdrawn" if withdrawn else "published",
        "headline": raw["headline"].strip(),
        "body": raw["body"],  # kept exactly as received; quotes must match it later
        "source": source if isinstance(source, str) else "",
        "published_at": raw["published_at"].strip(),
    }, None
