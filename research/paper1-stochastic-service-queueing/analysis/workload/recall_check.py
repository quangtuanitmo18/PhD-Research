"""Near-duplicate recall check (decision record C-2): exact all-pairs Jaccard on a random sample.

Offline, stdlib + pyarrow only. No LSH here: the pairs are exact, the pipeline is measured against them.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from analysis.workload.near_dup import _shingle_hashes
from analysis.workload.records import PromptRecord

_COLS = ["unit_id", "source", "user_key", "text", "language", "redacted", "model", "timestamp", "l_tokens"]


def draw_sample(pool_path: Path, n: int = 5000, seed: str = "paper1-recall-v1") -> list[PromptRecord]:
    """The n units with smallest sha256(seed + NUL + unit_id), ordered by that hash."""
    ids = pq.read_table(Path(pool_path), columns=["unit_id"]).column("unit_id").to_pylist()
    selected = sorted(ids, key=lambda u: hashlib.sha256(f"{seed}\x00{u}".encode()).digest())[:n]
    table = pq.read_table(Path(pool_path), columns=_COLS, filters=[("unit_id", "in", selected)])
    by_id = {row["unit_id"]: row for row in table.to_pylist()}
    return [PromptRecord(**by_id[u]) for u in selected]


def exact_pairs(records: Sequence[PromptRecord], threshold: float = 0.80) -> set[tuple[str, str]]:
    """All unordered pairs (sorted unit_ids) with exact Jaccard >= threshold on hashed 5-gram sets.

    Exactness-preserving speed-up: Jaccard >= t implies min(|A|,|B|) / max(|A|,|B|) >= t, so with sets
    sorted by size, the inner loop stops once the size ratio falls below t (small epsilon margin).
    """
    if not 0.0 < threshold <= 1.0:
        raise ValueError("threshold must be in (0, 1]")
    items = sorted(((r.unit_id, _shingle_hashes(r.text)) for r in records), key=lambda x: len(x[1]))
    out: set[tuple[str, str]] = set()
    n = len(items)
    for i in range(n):
        uid_a, a = items[i]
        la = len(a)
        for j in range(i + 1, n):
            uid_b, b = items[j]
            lb = len(b)
            if la < threshold * lb - 1e-9:
                break  # sizes only grow: no later set can reach the threshold with a
            inter = len(a & b)
            if inter / (la + lb - inter) >= threshold:
                out.add((uid_a, uid_b) if uid_a < uid_b else (uid_b, uid_a))
    return out


def _log_pmf(k: int, n: int, p: float) -> float:
    return (
        math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)
        + (k * math.log(p) if k else 0.0) + ((n - k) * math.log1p(-p) if n - k else 0.0)
    )


def _tail_ge(k: int, n: int, p: float) -> float:
    """P(X >= k), X ~ Bin(n, p), 0 < p < 1; sums at most ~n/2 terms."""
    if k <= 0:
        return 1.0
    if k <= n - k:
        return 1.0 - _tail_le(k - 1, n, p)
    return _sum_pmf(range(k, n + 1), n, p)


def _tail_le(k: int, n: int, p: float) -> float:
    """P(X <= k); sums at most ~n/2 terms."""
    if k >= n:
        return 1.0
    if k <= n - k:
        return _sum_pmf(range(k + 1), n, p)
    return 1.0 - _sum_pmf(range(k + 1, n + 1), n, p)


def _sum_pmf(indices: range, n: int, p: float) -> float:
    logs = [_log_pmf(i, n, p) for i in indices]
    m = max(logs)
    return math.exp(m) * sum(math.exp(x - m) for x in logs)


def clopper_pearson(k: int, n: int, alpha: float = 0.05) -> tuple[float, float]:
    """Exact (Clopper-Pearson) two-sided 1-alpha interval for a binomial proportion, stdlib only.

    Each tail evaluation sums at most ~n/2 pmf terms (complement trick), 60 bisection steps.
    """
    if n <= 0 or not 0 <= k <= n:
        raise ValueError("need 0 <= k <= n and n > 0")
    half = alpha / 2

    def bisect(f: Any, increasing: bool) -> float:
        lo, hi = 1e-12, 1.0 - 1e-12
        for _ in range(60):
            mid = (lo + hi) / 2
            if (f(mid) < half) == increasing:
                lo = mid
            else:
                hi = mid
        return (lo + hi) / 2

    # lower: smallest p with P(X >= k | p) >= half (P increases with p)
    lower = 0.0 if k == 0 else bisect(lambda p: _tail_ge(k, n, p), True)
    # upper: largest p with P(X <= k | p) >= half (P decreases with p)
    upper = 1.0 if k == n else bisect(lambda p: _tail_le(k, n, p), False)
    return lower, upper


def measure_recall(records: Sequence[PromptRecord], clusters: Mapping[str, str]) -> dict[str, Any]:
    pairs = exact_pairs(records)
    missed = sum(1 for a, b in pairs if clusters[a] != clusters[b])
    true = len(pairs)
    if true == 0:
        return {"true_pairs": 0, "missed_pairs": 0, "recall": None, "ci95": [0.0, 1.0]}
    lo, hi = clopper_pearson(true - missed, true)
    return {
        "true_pairs": true,
        "missed_pairs": missed,
        "recall": (true - missed) / true,
        "ci95": [lo, hi],
    }
