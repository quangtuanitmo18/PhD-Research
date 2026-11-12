"""First-user-turn extraction from WildChat rows. Assistant text is never stored."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from analysis.workload.records import PromptRecord
from analysis.workload.text_norm import normalize_text


def _to_utc(value: Any) -> datetime:
    if not isinstance(value, datetime):
        text = str(value).strip()
        if text[-1:] in ("Z", "z"):
            text = text[:-1] + "+00:00"
        value = datetime.fromisoformat(text)  # ValueError when unparseable
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _iso_utc(value: Any) -> str:
    return _to_utc(value).isoformat()


def extract_first_turn(row: Mapping[str, Any]) -> PromptRecord | None:
    """Return the first user turn as a PromptRecord, or None if filtered out."""
    if row.get("toxic"):
        return None
    if not row.get("hashed_ip"):
        return None
    first = next(
        (t for t in row.get("conversation") or [] if t.get("role") == "user"), None
    )
    if first is None:
        return None
    text = first.get("content") or ""
    if not normalize_text(text):
        return None
    if first.get("language") != "English":
        return None
    return PromptRecord(
        unit_id="wc:" + str(first["turn_identifier"]),
        source="wildchat",
        user_key=str(row["hashed_ip"]),
        text=text,
        language=str(first["language"]),
        redacted=bool(first.get("redacted", False)),
        model=str(row["model"]),
        timestamp=_iso_utc(row["timestamp"]),
        l_tokens=None,
    )


def _sort_key(rec: PromptRecord) -> tuple[datetime, str]:
    return (_to_utc(rec.timestamp), rec.unit_id)


def dedupe_exact(records: Iterable[PromptRecord]) -> tuple[list[PromptRecord], int]:
    """Keep the earliest record by (timestamp, unit_id) per normalized text."""
    best: dict[str, PromptRecord] = {}
    total = 0
    for rec in records:
        total += 1
        key = normalize_text(rec.text)
        cur = best.get(key)
        if cur is None or _sort_key(rec) < _sort_key(cur):
            best[key] = rec
    kept = [
        replace(r, timestamp=_iso_utc(r.timestamp))
        for r in sorted(best.values(), key=_sort_key)
    ]
    return kept, total - len(kept)
