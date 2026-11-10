"""Label-reliability statistics and the seeded hand-label sample draw.

``cohen_kappa`` and ``per_family_precision_recall`` compare hand (gold) labels with labeller
predictions. ``draw_hand_sample`` draws the hand-label sample from the P1A and OPEN partitions only
(never a vault), stratified by predicted family with a deterministic seeded-hash order; it uses no
RNG state and no wall clock.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Mapping, Sequence
from fractions import Fraction
from typing import Final

from analysis.workload.labelling.labeller import FAMILIES, check_families, check_partition

KAPPA_SEED: Final = "paper1-kappa-v1"
HAND_SAMPLE_N: Final = 300
HAND_SAMPLE_PARTITIONS: Final = ("P1A", "OPEN")


def _check_pair(a: Sequence[str], b: Sequence[str], names: tuple[str, str] = ("a", "b")) -> None:
    """Equal non-zero lengths, and every label a family (no case folding, no stripping)."""
    if len(a) != len(b):
        raise ValueError(f"length mismatch: {len(a)} != {len(b)}")
    if not a:
        raise ValueError("empty input")
    for name, seq in zip(names, (a, b), strict=True):
        for i, label in enumerate(seq):
            if label not in FAMILIES:
                raise ValueError(f"{name}[{i}] = {label!r} is not a family; expected one of {list(FAMILIES)}")


def cohen_kappa(a: Sequence[str], b: Sequence[str]) -> float:
    """Cohen's kappa ``(po - pe) / (1 - pe)`` over the union of categories of both raters.

    Returns 1.0 when ``pe == 1`` (both raters use one and the same category throughout). A label
    outside ``FAMILIES`` raises ``ValueError`` naming the value and its position.
    """
    _check_pair(a, b)
    n = len(a)
    po = Fraction(sum(1 for x, y in zip(a, b, strict=True) if x == y), n)
    count_a, count_b = Counter(a), Counter(b)
    pe = sum(
        (Fraction(count_a[c], n) * Fraction(count_b[c], n) for c in set(count_a) | set(count_b)),
        Fraction(0),
    )
    if pe == 1:
        return 1.0  # pe == 1 implies a single shared category, hence po == 1
    return float((po - pe) / (1 - pe))


def per_family_precision_recall(
    gold: Sequence[str], pred: Sequence[str]
) -> dict[str, dict[str, float]]:
    """For every family: precision, recall and support (gold count); 0.0 on a zero denominator.

    A label outside ``FAMILIES`` raises ``ValueError`` naming the value and its position.
    """
    _check_pair(gold, pred, ("gold", "pred"))
    result: dict[str, dict[str, float]] = {}
    for family in FAMILIES:
        tp = sum(1 for g, p in zip(gold, pred, strict=True) if g == family and p == family)
        n_pred = sum(1 for p in pred if p == family)
        n_gold = sum(1 for g in gold if g == family)
        result[family] = {
            "precision": tp / n_pred if n_pred else 0.0,
            "recall": tp / n_gold if n_gold else 0.0,
            "support": n_gold,
        }
    return result


def _hash_key(seed: str, unit_id: str) -> str:
    return hashlib.sha256(f"{seed}\x00{unit_id}".encode()).hexdigest()


def _allocate(sizes: Mapping[str, int], n: int) -> dict[str, int]:
    """Proportional allocation of ``n`` over strata with at least 1 per non-empty stratum.

    Each present stratum first gets 1; the remaining ``n - k`` are allocated proportionally to the
    residual sizes ``size - 1`` by largest remainder (exact fractions; ties in FAMILIES order).
    Requires ``k <= n < sum(sizes)``.
    """
    present = [f for f in FAMILIES if sizes.get(f, 0) > 0]
    alloc = dict.fromkeys(present, 1)
    remaining = n - len(present)
    residual_total = sum(sizes[f] - 1 for f in present)
    if remaining == 0 or residual_total == 0:
        return alloc
    quotas = {f: Fraction(remaining * (sizes[f] - 1), residual_total) for f in present}
    for f in present:
        alloc[f] += int(quotas[f])  # floor; quotas are non-negative
    leftover = n - sum(alloc.values())
    order = sorted(present, key=lambda f: (-(quotas[f] - int(quotas[f])), FAMILIES.index(f)))
    for f in order[:leftover]:
        alloc[f] += 1
    return alloc


def draw_hand_sample(
    labels: Mapping[str, str],
    unit_partition: Mapping[str, str],
    n: int = HAND_SAMPLE_N,
    seed: str = KAPPA_SEED,
) -> list[str]:
    """Deterministic stratified hand-label sample from P1A and OPEN units only.

    Strata are predicted families (OTHER included). Within a stratum units are ordered by
    ``sha256(f"{seed}\\x00{unit_id}")`` and a prefix is taken. The result is ordered by stratum
    (FAMILIES order) then hash. If there are at most ``n`` candidates, all are returned.
    """
    if n < 1:
        raise ValueError(f"n must be positive, got {n}")
    strata: dict[str, list[str]] = {f: [] for f in FAMILIES}
    partition_of = check_partition(labels, unit_partition)
    check_families(labels, partition_of)
    for unit_id, family in labels.items():
        if partition_of[unit_id] in HAND_SAMPLE_PARTITIONS:
            strata[family].append(unit_id)
    for members in strata.values():
        members.sort(key=lambda u: (_hash_key(seed, u), u))
    sizes = {f: len(members) for f, members in strata.items()}
    total = sum(sizes.values())
    if total <= n:
        return [u for f in FAMILIES for u in strata[f]]
    n_present = sum(1 for size in sizes.values() if size)
    if n < n_present:
        raise ValueError(f"n={n} is smaller than the {n_present} families present")
    alloc = _allocate(sizes, n)
    return [u for f in FAMILIES for u in strata[f][: alloc.get(f, 0)]]
