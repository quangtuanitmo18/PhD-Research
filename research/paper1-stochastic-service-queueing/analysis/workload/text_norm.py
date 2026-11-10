"""Text normalization used for exact-duplicate detection."""

from __future__ import annotations

import re
import unicodedata

_WS = re.compile(r"\s+")


def normalize_text(text: str) -> str:
    """NFKC, casefold, collapse whitespace runs to one space, strip."""
    return _WS.sub(" ", unicodedata.normalize("NFKC", text).casefold()).strip()
