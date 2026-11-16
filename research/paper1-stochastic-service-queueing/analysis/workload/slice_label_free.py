"""Label-free slice of P1A for campaign v4 (signed DR-3 R3.1-R3.4, R3.11 note, R3.12).

A cell is (target L, split): every P1A prompt whose token length falls in an L-bin is eligible,
including prompts labelled OTHER and prompts with no label at all. No label is read. Split
membership is the partition-unit assignment of the labelled slice (``balanced_assign`` with
``SPLIT_SHARES`` and ``SPLIT_SEED``), and the order inside a cell is the same seeded
``_order_key`` rule, so a label-free cell holds the prompts of the labelled cells of that
(L, split) in the same relative order, plus the OTHER and unlabelled ones.

An L-bin is EMPTY iff TRAIN, SELECTION or FINAL has fewer than ``MIN_PROMPTS`` prompts (R3.3);
EMPTY bins are declared, never padded, and have no entry in ``cells``.

The repeat subset of a cell (R3.11, signed note 2026-11-15) is its first
``min(ceil(0.10 * n), 100)`` prompts in the seeded order. It is written into the manifest; the
MIX1 selector serves a cell in that order and cycles, so no serving rule is attached to it.

The labelled slice (``slice_p1a.draw_slice``, schema ``p1a-slice-v1``) is not changed.
"""

from __future__ import annotations

import math
import os
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

from analysis.workload.partition import _canonical, balanced_assign
from analysis.workload.records import PromptRecord
from analysis.workload.slice_p1a import (
    _HEX64,
    COVERAGE_REPORT_NAME,
    EFFECTIVE_N_TRIGGER,
    H1_SPLITS,
    L_BINS,
    MIN_PROMPTS,
    MIX_MARKS,
    SLICE_MANIFEST_NAME,
    SLICE_SEED,
    SPLIT_SEED,
    SPLIT_SHARES,
    SPLITS,
    _effective_n,
    _order_key,
    l_bin,
)
from paper1.nvidia_raw_evidence import write_once

SLICE_SCHEMA_V2: Final = "p1a-slice-v2"
COVERAGE_SCHEMA_V2: Final = "p1a-coverage-v2"
SLICE_MODE: Final = "LABEL_FREE"
LENGTHS_SOURCE: Final = "ENGINE"
# No labels file is bound: the slice does not depend on one.
# The last two bind the engine lengths that decide L-bin membership (DR-3 R3.2; required keys
# of the schema since 2026-11-16): the file written by ``recount-pool`` in the image and its
# manifest. Split membership does not depend on them.
BINDING_KEYS_V2: Final = (
    "p1a_sha256",
    "pool_manifest_sha256",
    "clusters_sha256",
    "engine_lengths_sha256",
    "recount_manifest_sha256",
)
MIN_TRAIN_PROMPTS_PER_MARK: Final = 200  # DR-3 R3.12
REPEAT_SHARE: Final = 0.10  # DR-3 R3.11
REPEAT_CAP: Final = 100  # signed note 2026-11-15
REPEAT_RULE: Final = "FIRST_K_IN_SEEDED_ORDER_K_MIN_CEIL_SHARE_N_CAP"
_MANIFEST_KEYS_V2: Final = frozenset(
    {
        "schema_version",
        "mode",
        "lengths_source",
        "seed",
        "split_seed",
        "split_shares",
        "l_bins",
        "min_prompts",
        "mix_marks",
        "split_of_unit",
        "cells",
        "repeat_subset",
        "repeat_rule",
        "bindings",
    }
)


@dataclass(frozen=True)
class LabelFreeSlice:
    seed: str
    split_of_unit: dict[str, str]
    cells: dict[tuple[int, str], list[str]]
    counts: dict[int, dict[str, int]]
    empty_bins: list[int]
    excluded: dict[str, int]
    p1a_prompts: int
    eligible_prompts: int
    # All P1A prompts per split (out-of-bin and l_tokens None included).
    split_totals: dict[str, int]
    repeat_subset: dict[tuple[int, str], list[str]]
    # Per non-EMPTY cell: distinct partition units and the largest single-unit share (report only).
    effective_n: dict[tuple[int, str], dict[str, Any]] = field(default_factory=dict)
    effective_n_flags: list[list[Any]] = field(default_factory=list)


def repeat_count(n_prompts: int) -> int:
    """Size of the R3.11 repeat subset of a cell with ``n_prompts`` prompts."""
    if n_prompts <= 0:
        return 0
    return min(math.ceil(REPEAT_SHARE * n_prompts), REPEAT_CAP)


def draw_slice_label_free(
    records: Iterable[PromptRecord],
    unit_map: Mapping[str, str],
    p1a_ids: frozenset[str],
    seed: str = SLICE_SEED,
) -> LabelFreeSlice:
    """Draw the label-free slice from the P1A records (membership decided by ``p1a_ids`` only).

    A P1A record missing from ``unit_map``, a duplicate P1A unit id, or a ``p1a_ids`` id with no
    record raises ``ValueError``. Prompts with ``l_tokens is None`` or outside every L-bin are
    excluded from cells and counted in ``excluded``; nothing else is excluded.
    """
    p1a: list[PromptRecord] = []
    seen: set[str] = set()
    for rec in records:
        if rec.unit_id not in p1a_ids:
            continue
        if rec.unit_id in seen:
            raise ValueError(f"duplicate P1A unit id {rec.unit_id!r}")
        seen.add(rec.unit_id)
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

    excluded = {"l_tokens_none": 0, "out_of_bin": 0}
    members: dict[tuple[int, str], list[str]] = {
        (target, split): [] for target in L_BINS for split in SPLITS
    }
    eligible = 0
    split_totals = dict.fromkeys(SPLITS, 0)
    for rec in p1a:
        target = None if rec.l_tokens is None else l_bin(rec.l_tokens)
        split = split_of_unit[unit_map[rec.unit_id]]
        split_totals[split] += 1
        if rec.l_tokens is None:
            excluded["l_tokens_none"] += 1
        elif target is None:
            excluded["out_of_bin"] += 1
        if target is None:
            continue
        eligible += 1
        members[(target, split)].append(rec.unit_id)

    counts: dict[int, dict[str, int]] = {}
    empty_bins: list[int] = []
    cells: dict[tuple[int, str], list[str]] = {}
    for target in L_BINS:
        counts[target] = {split: len(members[(target, split)]) for split in SPLITS}
        if any(counts[target][split] < MIN_PROMPTS for split in H1_SPLITS):
            empty_bins.append(target)
            continue
        for split in SPLITS:
            cells[(target, split)] = sorted(
                members[(target, split)], key=lambda u: _order_key(seed, u)
            )

    repeat_subset = {key: ids[: repeat_count(len(ids))] for key, ids in cells.items()}

    effective_n: dict[tuple[int, str], dict[str, Any]] = {}
    flags: list[list[Any]] = []
    for (target, split), ids in cells.items():
        whole = _effective_n(ids, unit_map)
        prefix = _effective_n(ids[:MIN_PROMPTS], unit_map)
        effective_n[(target, split)] = {
            "prompts": whole["prompts"],
            "distinct_units": whole["distinct_units"],
            "largest_unit_share": whole["largest_unit_share"],
            "prefix_prompts": prefix["prompts"],
            "prefix_distinct_units": prefix["distinct_units"],
            "prefix_largest_unit_share": prefix["largest_unit_share"],
        }
        if split in H1_SPLITS and whole["largest_unit_share"] > EFFECTIVE_N_TRIGGER:
            flags.append([target, split])

    return LabelFreeSlice(
        seed=seed,
        split_of_unit=split_of_unit,
        cells=cells,
        counts=counts,
        empty_bins=empty_bins,
        excluded=excluded,
        p1a_prompts=len(p1a),
        eligible_prompts=eligible,
        split_totals=split_totals,
        repeat_subset=repeat_subset,
        effective_n=effective_n,
        effective_n_flags=flags,
    )


def coverage_gates(slice_result: LabelFreeSlice) -> dict[str, Any]:
    """The two DR-3 gates on the drawn slice, each with the action the record prescribes.

    R3.3: every (L-bin, split) of TRAIN / SELECTION / FINAL needs ``MIN_PROMPTS`` prompts; a bin
    that fails is EMPTY (declared, never padded). The gate is decided on the four MIX1 bins, the
    only ones campaign v4 serves from. R3.12: every MIX1 mark needs at least 200
    distinct prompts in TRAIN; a failure is stated as a limitation, no prompt is added.
    Prompt unit ids are unique in P1A, so the number of prompts of a cell is its number of
    distinct prompts.
    """
    r = slice_result
    mark_targets = [target for target, _cap in MIX_MARKS]
    below_floor = [
        [target, split]
        for target in L_BINS
        for split in H1_SPLITS
        if r.counts[target][split] < MIN_PROMPTS
    ]
    # Campaign v4 serves prompts from the four MIX1 bins only (E1-min uses exact-fit prompts),
    # so the gate is decided on those bins; the other bins are reported.
    floor_failing = [pair for pair in below_floor if pair[0] in mark_targets]
    train_by_mark = {str(target): r.counts[target]["TRAIN"] for target in mark_targets}
    r312_failing = [
        target for target in mark_targets if r.counts[target]["TRAIN"] < MIN_TRAIN_PROMPTS_PER_MARK
    ]
    return {
        "r3_3_cell_floor": {
            "threshold": MIN_PROMPTS,
            "splits": list(H1_SPLITS),
            "mix1_bins": mark_targets,
            "failing": floor_failing,
            "passed": not floor_failing,
            "action": (
                "the L-bin is EMPTY (declared, not padded); MIX1 cannot be served as designed"
                if floor_failing
                else None
            ),
            "below_floor_other_bins": [pair for pair in below_floor if pair[0] not in mark_targets],
        },
        "r3_12_train_prompts_per_mark": {
            "threshold": MIN_TRAIN_PROMPTS_PER_MARK,
            "distinct_train_prompts": train_by_mark,
            "failing": r312_failing,
            "passed": not r312_failing,
            "action": (
                "limitation stated in the paper; no prompts can be added" if r312_failing else None
            ),
        },
    }


def _check_bindings_v2(bindings: Mapping[str, str]) -> dict[str, str]:
    keys = set(bindings)
    if keys != set(BINDING_KEYS_V2):
        raise ValueError(
            f"bindings must have exactly the keys {list(BINDING_KEYS_V2)}; "
            f"missing {sorted(set(BINDING_KEYS_V2) - keys)}, extra {sorted(keys - set(BINDING_KEYS_V2))}"
        )
    for key in BINDING_KEYS_V2:
        value = bindings[key]
        if not (isinstance(value, str) and len(value) == 64 and set(value) <= _HEX64):
            raise ValueError(f"bindings[{key!r}] must be a 64-character lower-case hex SHA-256")
    return {key: bindings[key] for key in BINDING_KEYS_V2}


def cell_key(target: int, split: str) -> str:
    """Serialised key of a label-free cell: ``"<L>|<split>"``."""
    return f"{target}|{split}"


def slice_manifest_body_v2(slice_result: LabelFreeSlice, bindings: Mapping[str, str]) -> dict[str, Any]:
    """The built-in keys of a label-free ``slice-manifest.json`` (``bindings`` validated)."""
    r = slice_result
    return {
        "schema_version": SLICE_SCHEMA_V2,
        "mode": SLICE_MODE,
        # L-bin membership is decided by the lengths counted by the engine's tokenizer in the
        # image (recount-pool), never by host-side lengths (DR-3 R3.2).
        "lengths_source": LENGTHS_SOURCE,
        "seed": r.seed,
        "split_seed": SPLIT_SEED,
        "split_shares": dict(SPLIT_SHARES),
        "l_bins": {str(t): list(b) for t, b in L_BINS.items()},
        "min_prompts": MIN_PROMPTS,
        "mix_marks": [list(m) for m in MIX_MARKS],
        "split_of_unit": dict(sorted(r.split_of_unit.items())),
        "cells": {cell_key(t, s): list(ids) for (t, s), ids in r.cells.items()},
        "repeat_subset": {cell_key(t, s): list(ids) for (t, s), ids in r.repeat_subset.items()},
        "repeat_rule": {"rule": REPEAT_RULE, "share": REPEAT_SHARE, "cap": REPEAT_CAP},
        "bindings": _check_bindings_v2(bindings),
    }


def coverage_report_body_v2(slice_result: LabelFreeSlice) -> dict[str, Any]:
    """The full body of a label-free ``coverage-report.json``."""
    r = slice_result
    return {
        "schema_version": COVERAGE_SCHEMA_V2,
        "mode": SLICE_MODE,
        "seed": r.seed,
        "min_prompts": MIN_PROMPTS,
        # Prompts (= distinct prompts) per (L-bin, split); MIX1 marks are the bins 64, 256, 1024, 4096.
        "counts": {str(t): dict(c) for t, c in r.counts.items()},
        "empty_bins": list(r.empty_bins),
        "gates": coverage_gates(r),
        "excluded": dict(r.excluded),
        "p1a_prompts": r.p1a_prompts,
        "eligible_prompts": r.eligible_prompts,
        "realized_split_shares": {
            split: round(r.split_totals[split] / r.p1a_prompts, 6) if r.p1a_prompts else 0.0
            for split in SPLITS
        },
        "repeat_subset_sizes": {cell_key(t, s): len(ids) for (t, s), ids in r.repeat_subset.items()},
        "effective_n": {cell_key(t, s): dict(v) for (t, s), v in r.effective_n.items()},
        "effective_n_trigger": {
            "threshold": EFFECTIVE_N_TRIGGER,
            "cells_over": [list(c) for c in r.effective_n_flags],
        },
    }


def write_slice_label_free(
    slice_result: LabelFreeSlice,
    out_dir: Path,
    *,
    bindings: Mapping[str, str],
    extra: Mapping[str, Any] | None = None,
) -> dict[str, str]:
    """Write ``slice-manifest.json`` and ``coverage-report.json`` once; return filename -> SHA-256.

    ``bindings`` are exactly ``BINDING_KEYS_V2`` (P1A.json, pool-manifest.json, clusters.parquet,
    the engine-lengths file and the recount manifest).
    Missing, extra or malformed bindings and an ``extra`` key colliding with a built-in key raise
    ``ValueError``; an existing target raises ``FileExistsError``; all before anything is written.
    """
    out_dir = Path(out_dir)
    checked = _check_bindings_v2(bindings)
    extra_items = dict(extra) if extra else {}
    clash = sorted(_MANIFEST_KEYS_V2 & extra_items.keys())
    if clash:
        raise ValueError(f"extra keys collide with slice-manifest keys: {clash}")
    names = (SLICE_MANIFEST_NAME, COVERAGE_REPORT_NAME)
    for name in names:
        if os.path.lexists(out_dir / name):
            raise FileExistsError(f"refusing to overwrite existing file: {out_dir / name}")
    manifest = slice_manifest_body_v2(slice_result, checked)
    manifest.update(extra_items)
    report = coverage_report_body_v2(slice_result)
    shas: dict[str, str] = {}
    for name, body in zip(names, (manifest, report), strict=True):
        shas[name] = write_once(out_dir / name, _canonical(body))
    return shas
