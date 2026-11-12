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
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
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
EFFECTIVE_N_TRIGGER: Final = 0.25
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
        "bindings",
    }
)
# The inputs a slice manifest is bound to (sha256 hex of each file); checked by the slice audit.
BINDING_KEYS: Final = ("p1a_sha256", "pool_manifest_sha256", "labels_sha256", "clusters_sha256")
_HEX64: Final = frozenset("0123456789abcdef")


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
    # All P1A prompts per split (every family, OTHER, out-of-bin and l_tokens None included).
    split_totals: dict[str, int]
    # In-bin P1A prompts per (target L, split), every family including OTHER.
    l_bin_split_totals: dict[int, dict[str, int]]
    # Effective n per non-EMPTY cell (delegated decisions §4, report only): distinct partition
    # units and the largest single-unit share, over the whole cell and over its served prefix.
    effective_n: dict[tuple[str, int, str], dict[str, Any]] = field(default_factory=dict)
    # Cells whose whole-cell largest-unit share exceeds EFFECTIVE_N_TRIGGER (Category B before
    # the first real write_slice if non-empty).
    effective_n_flags: list[list[Any]] = field(default_factory=list)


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
    split_totals = dict.fromkeys(SPLITS, 0)
    l_bin_split_totals = {target: dict.fromkeys(SPLITS, 0) for target in L_BINS}
    for rec in p1a:
        family = labels[rec.unit_id]
        target = None if rec.l_tokens is None else l_bin(rec.l_tokens)
        split = split_of_unit[unit_map[rec.unit_id]]
        split_totals[split] += 1
        if target is not None:
            l_bin_split_totals[target][split] += 1
        if family == "OTHER":
            excluded["other"] += 1
        if rec.l_tokens is None:
            excluded["l_tokens_none"] += 1
        elif target is None:
            excluded["out_of_bin"] += 1
        if family == "OTHER" or target is None:
            continue
        eligible += 1
        members[(family, target, split)].append(rec.unit_id)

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

    effective_n: dict[tuple[str, int, str], dict[str, Any]] = {}
    flags: list[list[Any]] = []
    for (fam, target, split), ids in cells.items():
        whole = _effective_n(ids, unit_map)
        prefix = _effective_n(ids[:MIN_PROMPTS], unit_map)
        effective_n[(fam, target, split)] = {
            "prompts": whole["prompts"],
            "distinct_units": whole["distinct_units"],
            "largest_unit_share": whole["largest_unit_share"],
            "prefix_prompts": prefix["prompts"],
            "prefix_distinct_units": prefix["distinct_units"],
            "prefix_largest_unit_share": prefix["largest_unit_share"],
        }
        # The trigger concerns the H1 splits (served cells); WARMUP is reported only.
        if split in H1_SPLITS and whole["largest_unit_share"] > EFFECTIVE_N_TRIGGER:
            flags.append([fam, target, split])

    empty_set = set(empty)
    families_per_mark = {
        str(target): [f for f in SLICE_FAMILIES if (f, target) not in empty_set]
        for target, _ in MIX_MARKS
    }
    failing = [
        target for target, _ in MIX_MARKS if len(families_per_mark[str(target)]) < H1_MIN_FAMILIES
    ]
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
        split_totals=split_totals,
        l_bin_split_totals=l_bin_split_totals,
        effective_n=effective_n,
        effective_n_flags=flags,
    )


def _effective_n(ids: Sequence[str], unit_map: Mapping[str, str]) -> dict[str, Any]:
    units: dict[str, int] = {}
    for u in ids:
        units[unit_map[u]] = units.get(unit_map[u], 0) + 1
    largest = max(units.values()) if units else 0
    return {
        "prompts": len(ids),
        "distinct_units": len(units),
        "largest_unit_share": round(largest / len(ids), 6) if ids else 0.0,
    }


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


def _check_bindings(bindings: Mapping[str, str]) -> dict[str, str]:
    keys = set(bindings)
    if keys != set(BINDING_KEYS):
        raise ValueError(
            f"bindings must have exactly the keys {list(BINDING_KEYS)}; "
            f"missing {sorted(set(BINDING_KEYS) - keys)}, extra {sorted(keys - set(BINDING_KEYS))}"
        )
    for key in BINDING_KEYS:
        value = bindings[key]
        if not (isinstance(value, str) and len(value) == 64 and set(value) <= _HEX64):
            raise ValueError(f"bindings[{key!r}] must be a 64-character lower-case hex SHA-256")
    return {key: bindings[key] for key in BINDING_KEYS}


def slice_manifest_body(slice_result: SliceResult, bindings: Mapping[str, str]) -> dict[str, Any]:
    """The built-in keys of ``slice-manifest.json`` (``bindings`` validated); no ``extra`` keys."""
    r = slice_result
    return {
        "schema_version": SLICE_SCHEMA,
        "seed": r.seed,
        "split_seed": SPLIT_SEED,
        "split_shares": dict(SPLIT_SHARES),
        "l_bins": {str(t): list(b) for t, b in L_BINS.items()},
        "min_prompts": MIN_PROMPTS,
        "mix_marks": [list(m) for m in MIX_MARKS],
        "split_of_unit": dict(sorted(r.split_of_unit.items())),
        "cells": {f"{f}|{t}|{s}": list(ids) for (f, t, s), ids in r.cells.items()},
        "bindings": _check_bindings(bindings),
    }


def coverage_report_body(slice_result: SliceResult) -> dict[str, Any]:
    """The full body of ``coverage-report.json`` (the slice audit re-derives it byte for byte)."""
    r = slice_result
    return {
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
        # B2 reproduction inputs (balance amendment §5b): realized split shares over ALL P1A
        # prompts (6 places; 0.0 for an empty P1A) and in-bin per-L split totals incl. OTHER.
        "realized_split_shares": {
            split: round(r.split_totals[split] / r.p1a_prompts, 6) if r.p1a_prompts else 0.0
            for split in SPLITS
        },
        "l_bin_split_totals": {str(t): dict(r.l_bin_split_totals[t]) for t in L_BINS},
        # Delegated decisions §4: report only; the trigger names cells for a Category B record.
        "effective_n": {f"{f}|{t}|{s}": dict(v) for (f, t, s), v in r.effective_n.items()},
        "effective_n_trigger": {
            "threshold": EFFECTIVE_N_TRIGGER,
            "cells_over": [list(c) for c in r.effective_n_flags],
        },
    }


def write_slice(
    slice_result: SliceResult,
    out_dir: Path,
    *,
    bindings: Mapping[str, str],
    extra: Mapping[str, Any] | None = None,
) -> dict[str, str]:
    """Write ``slice-manifest.json`` and ``coverage-report.json`` once; return filename -> SHA-256.

    ``bindings`` are the SHA-256 hex digests of the inputs the slice was drawn from: exactly
    ``BINDING_KEYS`` (P1A.json, pool-manifest.json, the labels file, clusters.parquet). They are
    written under the manifest's top-level ``bindings`` key and verified by the slice audit.
    Missing, extra or malformed bindings and an ``extra`` key colliding with a built-in key raise
    ``ValueError``; an existing target raises ``FileExistsError``; all before anything is written.
    """
    out_dir = Path(out_dir)
    checked_bindings = _check_bindings(bindings)
    extra_items = dict(extra) if extra else {}
    clash = sorted(_MANIFEST_KEYS & extra_items.keys())
    if clash:
        raise ValueError(f"extra keys collide with slice-manifest keys: {clash}")
    names = (SLICE_MANIFEST_NAME, COVERAGE_REPORT_NAME)
    for name in names:
        if os.path.lexists(out_dir / name):
            raise FileExistsError(f"refusing to overwrite existing file: {out_dir / name}")

    manifest = slice_manifest_body(slice_result, checked_bindings)
    manifest.update(extra_items)
    report = coverage_report_body(slice_result)
    shas: dict[str, str] = {}
    for name, body in zip(names, (manifest, report), strict=True):
        shas[name] = write_once(out_dir / name, _canonical(body))
    return shas
