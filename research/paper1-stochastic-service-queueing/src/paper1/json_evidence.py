"""Strict parsing helpers for untrusted JSON evidence."""

from __future__ import annotations

import json
from typing import Any


class DuplicateJsonKeyError(ValueError):
    """Raised when a JSON object repeats a key at any nesting level."""


def strict_json_loads(value: str) -> Any:
    """Parse JSON while rejecting duplicate object keys recursively."""

    return json.loads(value, object_pairs_hook=_reject_duplicate_pairs)


def canonical_json_object(value: str, *, require_nonempty: bool = False) -> str:
    """Validate one JSON object and return its deterministic representation."""

    payload = strict_json_loads(value)
    if type(payload) is not dict or (require_nonempty and not payload):
        raise ValueError("JSON evidence must be an object")
    return json.dumps(payload, sort_keys=True, separators=(",", ":"))


def _reject_duplicate_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    payload: dict[str, Any] = {}
    for key, value in pairs:
        if key in payload:
            raise DuplicateJsonKeyError("duplicate JSON object key")
        payload[key] = value
    return payload
