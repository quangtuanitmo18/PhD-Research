"""Record types for the real-prompt workload pool."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class PromptRecord:
    unit_id: str
    source: Literal["wildchat"]
    user_key: str
    text: str
    language: str
    redacted: bool
    model: str
    timestamp: str
    l_tokens: int | None
