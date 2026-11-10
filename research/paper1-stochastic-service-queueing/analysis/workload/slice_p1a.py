"""Stratified Paper A slice of P1A, coverage (H1) and MIX1 weights.

Inside the sealed P1A partition, every partition unit (near-duplicate cluster / user unit) goes to
one split (TRAIN / SELECTION / FINAL / WARMUP) by the hybrid balanced assignment of amendment B2
(docs/decisions/2026-11-10-paper1-partition-balance-amendment.md, §3 B1 and §5a), so a user or a
cluster never spans splits. Unit sizes count ALL P1A prompt units of the unit (every label and
length), so split membership is a property of the partition unit alone.

A cell is (family, target L, split). Eligible prompts are P1A prompts labelled F1..F5 whose
``l_tokens`` falls in an L-bin. Within a cell all eligible prompts are kept, ordered by
``sha256(f"{seed}\\x00{unit_id}")``; a run that needs k prompts takes the first k, so smaller draws
nest in larger ones. (family, L) is EMPTY iff TRAIN, SELECTION or FINAL has fewer than
``MIN_PROMPTS`` prompts; EMPTY cells are declared, never padded, and have no entry in ``cells``.
MIX2 is not implemented here (frozen later by its own decision record).
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from analysis.workload.labelling.labeller import FAMILIES
from analysis.workload.partition import _canonical, assign_partition, balanced_assign
from analysis.workload.records import PromptRecord
from paper1.nvidia_raw_evidence import write_once

L_BINS: Final = {
    32: (24, 42),
    64: (48, 85),
    128: (96, 170),
    256: (192, 341),
    1024: (768, 1365),
    2048: (1536, 2730),
    4096: (3072, 5461),
}
MIN_PROMPTS: Final = 64
SPLIT_SHARES: Final = (("TRAIN", 0.30), ("SELECTION", 0.30), ("FINAL", 0.30), ("WARMUP", 0.10))
MIX_MARKS: Final = ((64, 32), (256, 128), (1024, 256), (4096, 512))
SPLIT_SEED: Final = "paper1-p1a-v1"
SLICE_SEED: Final = "paper1-p1a-slice-v1"
SLICE_SCHEMA: Final = "p1a-slice-v1"
COVERAGE_SCHEMA: Final = "p1a-coverage-v1"
SLICE_MANIFEST_NAME: Final = "slice-manifest.json"
COVERAGE_REPORT_NAME: Final = "coverage-report.json"
SLICE_FAMILIES: Final = tuple(f for f in FAMILIES if f != "OTHER")
SPLITS: Final = tuple(name for name, _ in SPLIT_SHARES)
H1_SPLITS: Final = ("TRAIN", "SELECTION", "FINAL")
H1_MIN_FAMILIES: Final = 3
_MANIFEST_KEYS: Final = frozenset(
    {
        "schema_version",
        "seed",
        "split_seed",
        "split_shares",
        "l_bins",
        "min_prompts",
        "mix_marks",
        "split_of_unit",
        "cells",
    }
)


@dataclass(frozen=True)
class SliceResult:
    seed: str
    split_of_unit: dict[str, str]
    cells: dict[tuple[str, int, str], list[str]]
    counts: dict[tuple[str, int], dict[str, int]]
    empty: list[tuple[str, int]]
    h1: dict[str, Any]
    excluded: dict[str, int]
    p1a_prompts: int
    eligible_prompts: int


def l_bin(l_tokens: int) -> int | None:
    """Target L whose inclusive bin contains ``l_tokens``; ``None`` outside every bin."""
    for target, (lo, hi) in L_BINS.items():
        if lo <= l_tokens <= hi:
            return target
    return None


def assign_split(partition_unit_id: str, seed: str = SPLIT_SEED) -> str:
    """Hash path of the split assignment (the rule ``balanced_assign`` uses for small units)."""
    return assign_partition(partition_unit_id, seed, SPLIT_SHARES)


def _order_key(seed: str, unit_id: str) -> str:
    return hashlib.sha256(f"{seed}\x00{unit_id}".encode()).hexdigest()


def draw_slice(
    records: Iterable[PromptRecord],
    labels: Mapping[str, str],
    unit_map: Mapping[str, str],
    p1a_ids: frozenset[str],
    seed: str = SLICE_SEED,
) -> SliceResult:
    """Draw the stratified slice from the P1A records (membership decided by ``p1a_ids`` only).

    A P1A record missing from ``labels`` or ``unit_map``, with an unknown family label, a
    duplicate P1A unit id, or a ``p1a_ids`` id with no record raises ``ValueError``. OTHER, ``l_tokens is None`` and out-of-bin prompts
    are excluded from cells and counted in ``excluded`` (counted independently: an OTHER prompt
    with no ``l_tokens`` is counted under both keys).
    """
    p1a: list[PromptRecord] = []
    seen: set[str] = set()
    for rec in records:
        if rec.unit_id not in p1a_ids:
            continue
        if rec.unit_id in seen:
            raise ValueError(f"duplicate P1A unit id {rec.unit_id!r}")
        seen.add(rec.unit_id)
        if rec.unit_id not in labels:
            raise ValueError(f"P1A unit {rec.unit_id!r} has no family label")
        if labels[rec.unit_id] not in FAMILIES:
            raise ValueError(f"P1A unit {rec.unit_id!r} has unknown family {labels[rec.unit_id]!r}")
        if rec.unit_id not in unit_map:
            raise ValueError(f"P1A unit {rec.unit_id!r} has no partition unit")
        p1a.append(rec)
    missing = sorted(p1a_ids - seen)
    if missing:
        raise ValueError(f"{len(missing)} P1A ids have no pool record, e.g. {missing[:5]}")

    unit_sizes: dict[str, int] = {}
    for rec in p1a:
        pu = unit_map[rec.unit_id]
        unit_sizes[pu] = unit_sizes.get(pu, 0) + 1
    split_of_unit = balanced_assign(unit_sizes, shares=SPLIT_SHARES, seed=SPLIT_SEED)

    excluded = {"other": 0, "l_tokens_none": 0, "out_of_bin": 0}
    members: dict[tuple[str, int, str], list[str]] = {
        (fam, target, split): [] for fam in SLICE_FAMILIES for target in L_BINS for split in SPLITS
    }
    eligible = 0
    for rec in p1a:
        family = labels[rec.unit_id]
        target = None if rec.l_tokens is None else l_bin(rec.l_tokens)
        if family == "OTHER":
            excluded["other"] += 1
        if rec.l_tokens is None:
            excluded["l_tokens_none"] += 1
        elif target is None:
            excluded["out_of_bin"] += 1
        if family == "OTHER" or target is None:
            continue
        eligible += 1
        members[(family, target, split_of_unit[unit_map[rec.unit_id]])].append(rec.unit_id)

    counts: dict[tuple[str, int], dict[str, int]] = {}
    empty: list[tuple[str, int]] = []
    cells: dict[tuple[str, int, str], list[str]] = {}
    for fam in SLICE_FAMILIES:
        for target in L_BINS:
            counts[(fam, target)] = {split: len(members[(fam, target, split)]) for split in SPLITS}
            if any(counts[(fam, target)][split] < MIN_PROMPTS for split in H1_SPLITS):
                empty.append((fam, target))
                continue
            for split in SPLITS:
                ids = members[(fam, target, split)]
                cells[(fam, target, split)] = sorted(ids, key=lambda u: _order_key(seed, u))

    empty_set = set(empty)
    families_per_mark = {
        str(target): [f for f in SLICE_FAMILIES if (f, target) not in empty_set] for target, _ in MIX_MARKS
    }
    failing = [target for target, _ in MIX_MARKS if len(families_per_mark[str(target)]) < H1_MIN_FAMILIES]
    h1 = {
        "supported": not failing,
        "families_per_mark": families_per_mark,
        "failing_marks": failing,
        "empty_cells": [[f, target] for f, target in empty],
        "empty_count": len(empty),
    }
    return SliceResult(
        seed=seed,
        split_of_unit=split_of_unit,
        cells=cells,
        counts=counts,
        empty=empty,
        h1=h1,
        excluded=excluded,
        p1a_prompts=len(p1a),
        eligible_prompts=eligible,
    )


def prompts_for(slice_result: SliceResult, family: str, l_target: int, split: str) -> list[str]:
    """Ordered prompt ids of one cell (a copy); EMPTY or unknown cells raise ``KeyError``.

    Callers take a prefix; there is deliberately no cap argument (shared-prompt constraint).
    """
    return list(slice_result.cells[(family, l_target, split)])


def mix1_weights(
    family_shares: Mapping[str, float], empty: Iterable[tuple[str, int]]
) -> dict[tuple[int, int], dict[str, float]]:
    """Per MIX mark: ``family_shares`` restricted to non-EMPTY families at L, renormalised.

    OTHER (and any non-F1..F5 key) is dropped. A mark with no non-EMPTY family, a non-EMPTY family
    missing from ``family_shares``, a negative share or a zero total raises ``ValueError``.
    """
    empty_set = {(f, int(target)) for f, target in empty}
    out: dict[tuple[int, int], dict[str, float]] = {}
    for mark in MIX_MARKS:
        target = mark[0]
        fams = [f for f in SLICE_FAMILIES if (f, target) not in empty_set]
        if not fams:
            raise ValueError(f"MIX mark {mark} has no non-EMPTY family")
        missing = [f for f in fams if f not in family_shares]
        if missing:
            raise ValueError(f"family_shares lacks non-EMPTY families {missing} at mark {mark}")
        raw = {f: float(family_shares[f]) for f in fams}
        if any(v < 0 for v in raw.values()):
            raise ValueError(f"negative family share at mark {mark}: {raw}")
        total = sum(raw.values())
        if total <= 0:
            raise ValueError(f"family shares sum to {total} at mark {mark}")
        out[mark] = {f: v / total for f, v in raw.items()}
    return out


def write_slice(
    slice_result: SliceResult, out_dir: Path, *, extra: Mapping[str, Any] | None = None
) -> dict[str, str]:
    """Write ``slice-manifest.json`` and ``coverage-report.json`` once; return filename -> SHA-256.

    ``extra`` keys are merged into the manifest; a collision with a built-in key raises
    ``ValueError``, and an existing target raises ``FileExistsError``, both before anything is
    written.
    """
    out_dir = Path(out_dir)
    extra_items = dict(extra) if extra else {}
    clash = sorted(_MANIFEST_KEYS & extra_items.keys())
    if clash:
        raise ValueError(f"extra keys collide with slice-manifest keys: {clash}")
    names = (SLICE_MANIFEST_NAME, COVERAGE_REPORT_NAME)
    for name in names:
        if os.path.lexists(out_dir / name):
            raise FileExistsError(f"refusing to overwrite existing file: {out_dir / name}")

    r = slice_result
    manifest: dict[str, Any] = {
        "schema_version": SLICE_SCHEMA,
        "seed": r.seed,
        "split_seed": SPLIT_SEED,
        "split_shares": dict(SPLIT_SHARES),
        "l_bins": {str(t): list(b) for t, b in L_BINS.items()},
        "min_prompts": MIN_PROMPTS,
        "mix_marks": [list(m) for m in MIX_MARKS],
        "split_of_unit": dict(sorted(r.split_of_unit.items())),
        "cells": {f"{f}|{t}|{s}": list(ids) for (f, t, s), ids in r.cells.items()},
    }
    manifest.update(extra_items)
    report: dict[str, Any] = {
        "schema_version": COVERAGE_SCHEMA,
        "seed": r.seed,
        "min_prompts": MIN_PROMPTS,
        "counts": {f"{f}|{t}": dict(c) for (f, t), c in r.counts.items()},
        "empty": [[f, t] for f, t in r.empty],
        "h1": r.h1,
        "excluded": dict(r.excluded),
        "p1a_prompts": r.p1a_prompts,
        "eligible_prompts": r.eligible_prompts,
        # F1..F5 families with at least one eligible P1A prompt (any L-bin, any split).
        "distinct_families": sum(
            any(sum(r.counts[(f, t)].values()) for t in L_BINS) for f in SLICE_FAMILIES
        ),
    }
    shas: dict[str, str] = {}
    for name, body in zip(names, (manifest, report), strict=True):
        shas[name] = write_once(out_dir / name, _canonical(body))
    return shas
