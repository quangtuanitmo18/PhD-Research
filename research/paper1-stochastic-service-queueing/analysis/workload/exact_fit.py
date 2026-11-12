"""FIXED_LENGTH exact-fit prompts: real prompt text cut to an exact token count.

``exact_fit`` cuts real source text at word boundaries so that the injected counter (the full chat
template, so ``count_tokens("")`` is the template overhead) returns exactly ``target``. Words are
the ``\\S+`` matches of the joined text; candidate ``k`` is ``joined[:end_of_word_k]``, so a prompt
is always a prefix of the joined sources: characters are never altered, words never re-joined and
nothing (no filler, no repeated padding) is ever appended. Consecutive sources are joined with
``"\\n\\n"`` only while the accumulated text is too short to reach the target. Source texts that
are only whitespace contribute no words and are skipped (never joined, never in the unit ids).

Search rule, starting from source 0 (then 1, 2, ... while no exact hit was found):

1. accumulate sources until ``count_tokens(accumulated) >= target`` or the sources run out (each
   accumulation step is one candidate: the accumulated text up to its last word);
2. binary search for the smallest ``k`` in ``[1, n_words]`` whose count is ``>= target``;
3. linear scan of ``k`` in ``[k_hat - 16, k_hat + 16]`` intersected with ``[1, n_words]``.

Every candidate is counted with ``count_tokens`` (never estimated; an exact count already obtained
for the same candidate within one start is reused, not re-requested). The first candidate whose
count equals ``target`` wins. Every ``count_tokens`` call, including the overhead probe
``count_tokens("")``, consumes one unit of ``max_candidates``. Pure and deterministic: no RNG, no
wall-clock.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, Literal

from analysis.workload.partition import _canonical
from analysis.workload.slice_p1a import SPLITS
from paper1.nvidia_raw_evidence import write_once

ExactFitStatus = Literal[
    "EXACT_FIT",
    "INFEASIBLE_MIN_OVERHEAD",
    "SEARCH_BUDGET_EXHAUSTED",
    "TOKENIZER_UNAVAILABLE",
]
EXACT_FIT_STATUSES: Final = (
    "EXACT_FIT",
    "INFEASIBLE_MIN_OVERHEAD",
    "SEARCH_BUDGET_EXHAUSTED",
    "TOKENIZER_UNAVAILABLE",
)
FIXED_LENGTH_SCHEMA: Final = "p1a-fixed-length-v1"
FIXED_LENGTH_SCHEMA_V2: Final = "p1a-fixed-length-v2"
RESERVE_FRACTION: Final = 0.10
RESERVE_MIN: Final = 5
DEFAULT_MAX_CANDIDATES: Final = 20_000
SCAN_RADIUS: Final = 16
SOURCE_SEPARATOR: Final = "\n\n"
_WORD: Final = re.compile(r"\S+")
_BUILTIN_KEYS: Final = frozenset({"schema_version", "entries", "source_split", "source_order"})
_BUILTIN_KEYS_V2: Final = frozenset({"schema_version", "targets", "failures"})

FitResult = tuple[ExactFitStatus, str | None, tuple[str, ...] | None]


class _BudgetExhausted(Exception):
    pass


class _Budget:
    """Wraps ``count_tokens``; raises ``_BudgetExhausted`` instead of exceeding ``limit`` calls."""

    def __init__(self, count_tokens: Callable[[str], int], limit: int) -> None:
        self._count = count_tokens
        self._limit = limit
        self.used = 0

    def __call__(self, text: str) -> int:
        if self.used >= self._limit:
            raise _BudgetExhausted
        self.used += 1
        return self._count(text)


def _search_from(
    target: int, sources: Sequence[tuple[str, str]], count: _Budget
) -> tuple[str, tuple[str, ...]] | None:
    """One start: accumulate, binary search, then linear scan. Return (prompt, ids) or None."""
    joined = ""
    ends: list[int] = []  # end offset of word k (1-based k -> ends[k - 1])
    owner: list[int] = []  # index into ``sources`` of word k
    memo: dict[int, int] = {}

    def count_k(k: int) -> int:
        if k not in memo:
            memo[k] = count(joined[: ends[k - 1]])
        return memo[k]

    def result(k: int) -> tuple[str, tuple[str, ...]]:
        used = sorted(set(owner[:k]))
        return joined[: ends[k - 1]], tuple(sources[i][0] for i in used)

    reached = False
    for index, (_, text) in enumerate(sources):
        offset = len(joined) + (len(SOURCE_SEPARATOR) if joined else 0)
        joined = f"{joined}{SOURCE_SEPARATOR}{text}" if joined else text
        for match in _WORD.finditer(text):
            ends.append(offset + match.end())
            owner.append(index)
        value = count_k(len(ends))
        if value == target:
            return result(len(ends))
        if value > target:
            reached = True
            break
    if not reached:
        return None

    n_words = len(ends)
    lo, hi = 1, n_words
    while lo < hi:
        mid = (lo + hi) // 2
        value = count_k(mid)
        if value == target:
            return result(mid)
        if value < target:
            lo = mid + 1
        else:
            hi = mid
    k_hat = lo
    for k in range(max(1, k_hat - SCAN_RADIUS), min(n_words, k_hat + SCAN_RADIUS) + 1):
        if count_k(k) == target:
            return result(k)
    return None


def exact_fit(
    target: int,
    source_texts: Sequence[tuple[str, str]],
    count_tokens: Callable[[str], int] | None,
    max_candidates: int = DEFAULT_MAX_CANDIDATES,
) -> FitResult:
    """Return ``(status, prompt, source_unit_ids)``; prompt and ids are None unless EXACT_FIT.

    ``source_texts`` are ``(unit_id, text)`` pairs in the caller's (cell) order. The ids are those
    of the sources whose words the prompt uses, in order. At most ``max_candidates`` calls are made
    to ``count_tokens``; ``fit_entry`` reports how many were made. ``target`` must be an ``int``
    (not ``bool``) and ``max_candidates`` an ``int >= 1``, else ``ValueError`` (checked first).
    """
    if not isinstance(target, int) or isinstance(target, bool):
        raise ValueError(f"target must be an int, got {type(target).__name__} {target!r}")  # noqa: TRY004 (brief F7: ValueError)
    if not isinstance(max_candidates, int) or isinstance(max_candidates, bool) or max_candidates < 1:
        raise ValueError(f"max_candidates must be an int >= 1, got {max_candidates!r}")
    if count_tokens is None:
        return "TOKENIZER_UNAVAILABLE", None, None
    count = count_tokens if isinstance(count_tokens, _Budget) else _Budget(count_tokens, max_candidates)
    sources = [(unit_id, text) for unit_id, text in source_texts if _WORD.search(text)]
    try:
        if count("") >= target:
            return "INFEASIBLE_MIN_OVERHEAD", None, None
        for start in range(len(sources)):
            hit = _search_from(target, sources[start:], count)
            if hit is not None:
                return "EXACT_FIT", hit[0], hit[1]
    except _BudgetExhausted:
        pass
    return "SEARCH_BUDGET_EXHAUSTED", None, None


@dataclass(frozen=True)
class FixedLengthEntry:
    target: int
    status: ExactFitStatus
    prompt: str | None
    source_unit_ids: tuple[str, ...] | None
    l_tokens: int | None
    candidates_evaluated: int


def fit_entry(
    target: int,
    source_texts: Sequence[tuple[str, str]],
    count_tokens: Callable[[str], int] | None,
    max_candidates: int = DEFAULT_MAX_CANDIDATES,
) -> FixedLengthEntry:
    """Run ``exact_fit`` and record ``l_tokens`` and the number of ``count_tokens`` calls made."""
    budget = None if count_tokens is None else _Budget(count_tokens, max_candidates)
    status, prompt, ids = exact_fit(target, source_texts, budget, max_candidates)
    return FixedLengthEntry(
        target=target,
        status=status,
        prompt=prompt,
        source_unit_ids=ids,
        l_tokens=target if status == "EXACT_FIT" else None,
        candidates_evaluated=0 if budget is None else budget.used,
    )


def write_fixed_length(
    entries: Mapping[int, FixedLengthEntry],
    out_path: Path,
    *,
    source_split: str,
    source_order: str,
    extra: Mapping[str, Any] | None = None,
) -> str:
    """Write ``{"schema_version", "source_split", "source_order", "entries": {str(target): ...},
    **extra}`` once; return sha256.

    ``source_split`` (one of TRAIN / SELECTION / FINAL / WARMUP) is the slice split whose prompts
    were the source texts; ``source_order`` describes the ordering rule of ``source_texts`` (for
    example ``"slice cell order F?|L|TRAIN"``). An invalid split, a blank order or an ``extra`` key
    colliding with a built-in key raises ``ValueError`` before anything is written.
    """
    if source_split not in SPLITS:
        raise ValueError(f"source_split must be one of {list(SPLITS)}, got {source_split!r}")
    if not isinstance(source_order, str) or not source_order.strip():
        raise ValueError("source_order must be a non-empty description of the source ordering rule")
    extra = dict(extra or {})
    collisions = sorted(_BUILTIN_KEYS & extra.keys())
    if collisions:
        raise ValueError(f"extra keys collide with built-in keys: {collisions}")
    payload_entries: dict[str, dict[str, Any]] = {}
    for target, entry in entries.items():
        if entry.target != target:
            raise ValueError(f"entry for target {target} has target {entry.target}")
        payload_entries[str(target)] = {
            "target": entry.target,
            "status": entry.status,
            "prompt": entry.prompt,
            "source_unit_ids": None if entry.source_unit_ids is None else list(entry.source_unit_ids),
            "l_tokens": entry.l_tokens,
            "candidates_evaluated": entry.candidates_evaluated,
        }
    payload = {
        "schema_version": FIXED_LENGTH_SCHEMA,
        "source_split": source_split,
        "source_order": source_order,
        "entries": payload_entries,
        **extra,
    }
    return write_once(Path(out_path), _canonical(payload))


def fixed_length_reserve(needed: int) -> int:
    """Reserve size for ``needed`` exact-fit prompts: ``max(5, ceil(0.10 * needed))``."""
    return max(RESERVE_MIN, math.ceil(RESERVE_FRACTION * needed))


def _entry_dict(entry: FixedLengthEntry) -> dict[str, Any]:
    return {
        "target": entry.target,
        "status": entry.status,
        "prompt": entry.prompt,
        "source_unit_ids": None if entry.source_unit_ids is None else list(entry.source_unit_ids),
        "l_tokens": entry.l_tokens,
        "candidates_evaluated": entry.candidates_evaluated,
    }


def write_fixed_length_v2(
    candidates: Mapping[tuple[int, str], Sequence[FixedLengthEntry]],
    out_path: Path,
    *,
    needed: Mapping[tuple[int, str], int],
    split_of_unit: Mapping[str, str],
    extra: Mapping[str, Any] | None = None,
) -> str:
    """Write the per-(target, split) exact-fit candidate lists once; return the file's sha256.

    Schema ``p1a-fixed-length-v2`` (read literally by the campaign's tokenizer-gate R3 step)::

        {"schema_version": "p1a-fixed-length-v2",
         "targets": {"<L>": {"<split>": {"needed": n, "reserve": r, "source_split": split,
                                         "entries": [<EXACT_FIT entry>, ...]}}},
         "failures": [{"target": L, "split": split, "status": <non-EXACT_FIT>, "unit_ids": [...]}],
         **extra}

    For every ``(L, split)`` in ``needed``: ``r = max(5, ceil(0.10 * n))`` and the EXACT_FIT
    entries of ``candidates[(L, split)]`` must number at least ``n + r``. Entries keep the given
    order (the seeded candidate order; R3 replaces a dropped prompt with the next entry). Entries
    with any other status are not counted and are listed under ``"failures"``. Every source unit id
    of an EXACT_FIT entry must map to ``split`` in ``split_of_unit``. Any violation, an unknown
    split, a key of ``candidates`` absent from ``needed`` (or the reverse), an entry whose target
    differs from ``L`` or an ``extra`` key colliding with a built-in key raises ``ValueError``
    before anything is written. A second write to the same path raises ``FileExistsError``.
    """
    extra = dict(extra or {})
    collisions = sorted(_BUILTIN_KEYS_V2 & extra.keys())
    if collisions:
        raise ValueError(f"extra keys collide with built-in keys: {collisions}")
    unexpected = sorted(set(candidates) - set(needed), key=lambda k: (k[0], str(k[1])))
    if unexpected:
        raise ValueError(f"candidates for (L, split) not in needed: {unexpected}")

    def _order(key: tuple[int, str]) -> tuple[int, int]:
        return key[0], SPLITS.index(key[1])

    for key in needed:
        if not isinstance(key, tuple) or len(key) != 2:
            raise ValueError(f"needed keys must be (L, split) tuples, got {key!r}")
        target, split = key
        if not isinstance(target, int) or isinstance(target, bool) or target < 1:
            raise ValueError(f"L must be an int >= 1, got {target!r}")
        if split not in SPLITS:
            raise ValueError(f"L={target}: split must be one of {list(SPLITS)}, got {split!r}")

    targets: dict[str, dict[str, dict[str, Any]]] = {}
    failures: list[dict[str, Any]] = []
    for key in sorted(needed, key=_order):
        target, split = key
        n = needed[key]
        if not isinstance(n, int) or isinstance(n, bool) or n < 1:
            raise ValueError(f"L={target}, split={split}: needed must be an int >= 1, got {n!r}")
        if key not in candidates:
            raise ValueError(f"L={target}, split={split}: no candidates given for a needed (L, split)")
        reserve = fixed_length_reserve(n)
        kept: list[dict[str, Any]] = []
        for entry in candidates[key]:
            if entry.target != target:
                raise ValueError(f"L={target}, split={split}: entry has target {entry.target}")
            if entry.status != "EXACT_FIT":
                failures.append(
                    {
                        "target": target,
                        "split": split,
                        "status": entry.status,
                        "unit_ids": list(entry.source_unit_ids or ()),
                    }
                )
                continue
            if not entry.source_unit_ids:
                raise ValueError(f"L={target}, split={split}: EXACT_FIT entry has no source unit ids")
            for unit_id in entry.source_unit_ids:
                if split_of_unit.get(unit_id) != split:
                    raise ValueError(
                        f"L={target}, split={split}: source unit {unit_id} belongs to "
                        f"{split_of_unit.get(unit_id)!r}, not {split}"
                    )
            kept.append(_entry_dict(entry))
        if len(kept) < n + reserve:
            raise ValueError(
                f"L={target}, split={split}: not enough EXACT_FIT entries: "
                f"have {len(kept)}, need {n + reserve} (needed {n} + reserve {reserve})"
            )
        targets.setdefault(str(target), {})[split] = {
            "needed": n,
            "reserve": reserve,
            "source_split": split,
            "entries": kept,
        }
    payload = {
        "schema_version": FIXED_LENGTH_SCHEMA_V2,
        "targets": targets,
        "failures": failures,
        **extra,
    }
    return write_once(Path(out_path), _canonical(payload))
