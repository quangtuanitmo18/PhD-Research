"""Seeded exact-fit candidate runner: ``fixed-length.json`` (``p1a-fixed-length-v2``) with reserve.

For every FIXED_LENGTH target L and every slice split, the sources are ALL P1A prompts of that
split (exact fit does not depend on family), ordered by ``sha256(f"{FIXED_SEED}\\x00{unit_id}")``
(``slice_p1a._order_key``). The ordered list is cut into disjoint windows of ``WINDOW`` consecutive
prompts (ruling S1; the last window may be shorter); each window is one ``exact_fit.fit_entry``
call, whose ``source_unit_ids`` are the sources it actually consumed. EXACT_FIT entries are
collected in walk order until ``needed + reserve`` (tokenizer-gate rule R3, reserve
``max(5, ceil(0.10 * needed))``), then the walk stops; other statuses are kept as failures. If any
(L, split) ends short, ``run_fixed_length`` raises before writing anything.

The P1A prompt set is derived from the slice manifest's ``split_of_unit`` (partition unit ->
split) joined with ``clusters.parquet`` (``unit_id`` -> ``partition_unit_id``) and restricted to ids
present in the pool; texts are read for those ids only, so no vault text is ever loaded. Error
messages carry counts, never prompt ids.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Final

from analysis.workload.exact_fit import (
    DEFAULT_MAX_CANDIDATES,
    FixedLengthEntry,
    fit_entry,
    fixed_length_reserve,
    write_fixed_length_v2,
)
from analysis.workload.labelling.hand_sample import load_texts
from analysis.workload.slice_p1a import SLICE_SCHEMA, SPLITS, _order_key

FIXED_SEED: Final = "paper1-p1a-fixed-v1"
NEEDED: Final = {"TRAIN": 64, "SELECTION": 64, "FINAL": 64, "WARMUP": 8}
TARGETS: Final = (32, 64, 128, 256, 1024, 2048, 4096)
WINDOW: Final = 4

_SLICE_SCHEMAS: Final = (SLICE_SCHEMA, "p1a-slice-v2")
Block = tuple[int, str]


def seeded_sources(split_prompts: Mapping[str, Sequence[str]], seed: str) -> dict[str, list[str]]:
    """Per split, the prompt ids ordered by ``sha256(f"{seed}\\x00{unit_id}")`` (ties by id)."""
    return {
        split: sorted(ids, key=lambda u: (_order_key(seed, u), u))
        for split, ids in split_prompts.items()
    }


def build_candidates(
    targets: Sequence[int],
    split_texts: Mapping[str, Sequence[tuple[str, str]]],
    count_tokens: Callable[[str], int] | None,
    *,
    needed: Mapping[str, int] = NEEDED,
    window: int = WINDOW,
    max_candidates: int = DEFAULT_MAX_CANDIDATES,
    duplicates_dropped: dict[Block, int] | None = None,
) -> tuple[dict[Block, list[FixedLengthEntry]], dict[Block, list[FixedLengthEntry]]]:
    """Walk each split's ordered ``(unit_id, text)`` list in disjoint windows per target L.

    Rule R-XF1 (signed 2026-11-16, docs/decisions/2026-11-16-paper1-exact-fit-no-duplicate-rule.md):
    an EXACT_FIT candidate whose prompt text equals the prompt of an entry already kept in the
    same block is dropped; it does not count towards ``needed + reserve`` and the walk goes on.
    ``duplicates_dropped``, when given, receives the number of dropped candidates per block.

    Returns ``(candidates, failures)`` keyed by ``(L, split)`` for every L in ``targets`` and every
    split in ``needed``: EXACT_FIT entries in walk order (at most ``needed + reserve``; fewer only
    when the sources ran out) and the non-EXACT_FIT entries met on the way. A split absent from
    ``split_texts`` has no sources. ``window < 1``, an unknown split or a duplicate unit id within
    a split raises ``ValueError``.
    """
    if not isinstance(window, int) or isinstance(window, bool) or window < 1:
        raise ValueError(f"window must be an int >= 1, got {window!r}")
    for split in [*needed, *split_texts]:
        if split not in SPLITS:
            raise ValueError(f"split must be one of {list(SPLITS)}, got {split!r}")
    for split, pairs in split_texts.items():
        ids = [u for u, _ in pairs]
        if len(ids) != len(set(ids)):
            raise ValueError(f"{split}: duplicate unit ids in the source list")
    candidates: dict[Block, list[FixedLengthEntry]] = {}
    failures: dict[Block, list[FixedLengthEntry]] = {}
    for target in targets:
        for split in sorted(needed, key=SPLITS.index):
            want = needed[split] + fixed_length_reserve(needed[split])
            sources = list(split_texts.get(split, ()))
            kept: list[FixedLengthEntry] = []
            failed: list[FixedLengthEntry] = []
            kept_texts: set[str | None] = set()
            dropped = 0
            for start in range(0, len(sources), window):
                if len(kept) >= want:
                    break
                entry = fit_entry(target, sources[start : start + window], count_tokens, max_candidates)
                if entry.status == "EXACT_FIT" and entry.prompt in kept_texts:
                    dropped += 1  # R-XF1: same text as an earlier entry of this block
                    continue
                if entry.status == "EXACT_FIT":
                    kept_texts.add(entry.prompt)
                (kept if entry.status == "EXACT_FIT" else failed).append(entry)
            if duplicates_dropped is not None:
                duplicates_dropped[(target, split)] = dropped
            candidates[(target, split)] = kept
            failures[(target, split)] = failed
    return candidates, failures


def _p1a_split_map(manifest: Mapping[str, Any], pool_path: Path, clusters_path: Path) -> dict[str, str]:
    """Prompt id -> split for every P1A prompt present in the pool (ids only; no text read)."""
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    split_of_unit = manifest["split_of_unit"]
    table = pq.read_table(Path(clusters_path), columns=["unit_id", "partition_unit_id"])
    mask = pc.is_in(
        table.column("partition_unit_id"), value_set=pa.array(sorted(split_of_unit), type=pa.string())
    )
    rows = table.filter(mask).to_pydict()
    unit_of: dict[str, str] = {}
    conflicts = 0
    for unit_id, pu in zip(rows["unit_id"], rows["partition_unit_id"], strict=True):
        if unit_of.setdefault(unit_id, pu) != pu:
            conflicts += 1
    if conflicts:
        raise ValueError(f"clusters: {conflicts} P1A prompt row(s) map to two partition units")
    if not unit_of:
        return {}
    present = pq.read_table(
        Path(pool_path), columns=["unit_id"], filters=[("unit_id", "in", sorted(unit_of))]
    ).column("unit_id").to_pylist()
    return {u: split_of_unit[unit_of[u]] for u in sorted(set(present))}


def _read_manifest(path: Path) -> dict[str, Any]:
    body = json.loads(Path(path).read_text(encoding="utf-8"))
    # Exact fit reads only split_of_unit and the cell keys' split, which the label-free
    # manifest (p1a-slice-v2, cells keyed "L|split") carries in the same form.
    if not isinstance(body, dict) or body.get("schema_version") not in _SLICE_SCHEMAS:
        raise ValueError(f"slice manifest must have schema_version in {list(_SLICE_SCHEMAS)}")
    split_of_unit = body.get("split_of_unit")
    if not isinstance(split_of_unit, dict) or not all(s in SPLITS for s in split_of_unit.values()):
        raise ValueError("slice manifest split_of_unit must map partition units to slice splits")
    cells = body.get("cells")
    if not isinstance(cells, dict):
        raise ValueError("slice manifest cells must be an object")  # noqa: TRY004 (ValueError contract)
    return body


def run_fixed_length(
    slice_manifest_path: Path,
    pool_path: Path,
    clusters_path: Path,
    out_path: Path,
    *,
    count_tokens: Callable[[str], int] | None,
    extra: Mapping[str, Any] | None = None,
    targets: Sequence[int] = TARGETS,
    needed: Mapping[str, int] = NEEDED,
    window: int = WINDOW,
    max_candidates: int = DEFAULT_MAX_CANDIDATES,
) -> str:
    """Build the seeded candidates of every (L, split) and write ``fixed-length.json`` once.

    Every cell prompt of the manifest must be a P1A prompt of its cell's split, else ``ValueError``
    (count only). Any (L, split) with fewer than ``needed + reserve`` EXACT_FIT entries raises
    ``ValueError`` listing every short block as ``(L, split, have, need)``, before anything is
    written. The file carries ``seed``, ``window``, ``fixed_targets`` and ``needed`` (per split) at
    top level plus ``extra`` (a key colliding with those or with the writer's built-in keys raises
    ``ValueError``). Non-EXACT_FIT entries are listed under ``failures``. Returns the sha256.
    """
    manifest = _read_manifest(Path(slice_manifest_path))
    split_of_prompt = _p1a_split_map(manifest, Path(pool_path), Path(clusters_path))
    stray = 0
    for key, ids in manifest["cells"].items():
        cell_split = str(key).rsplit("|", 1)[-1]
        stray += sum(1 for u in ids if split_of_prompt.get(u) != cell_split)
    if stray:
        raise ValueError(
            f"{stray} cell prompt(s) of the slice manifest are not P1A prompts of their cell's split"
        )
    own_extra: dict[str, Any] = {
        "seed": FIXED_SEED,
        "window": window,
        "fixed_targets": list(targets),
        "needed": {s: needed[s] for s in sorted(needed, key=SPLITS.index)},
        "duplicate_texts_dropped": {},
    }
    extra = dict(extra or {})
    clash = sorted(own_extra.keys() & extra.keys())
    if clash:
        raise ValueError(f"extra keys collide with runner keys: {clash}")

    by_split: dict[str, list[str]] = {s: [] for s in needed}
    for unit_id, split in split_of_prompt.items():
        if split in by_split:
            by_split[split].append(unit_id)
    ordered = seeded_sources(by_split, FIXED_SEED)
    texts = load_texts(Path(pool_path), [u for ids in ordered.values() for u in ids])
    split_texts = {s: [(u, texts[u]) for u in ids] for s, ids in ordered.items()}
    dropped: dict[Block, int] = {}
    candidates, failures = build_candidates(
        targets,
        split_texts,
        count_tokens,
        needed=needed,
        window=window,
        max_candidates=max_candidates,
        duplicates_dropped=dropped,
    )
    own_extra["duplicate_texts_dropped"] = {
        f"{target}|{split}": count for (target, split), count in sorted(dropped.items()) if count
    }
    short = []
    for (target, split), kept in candidates.items():
        need = needed[split] + fixed_length_reserve(needed[split])
        if len(kept) < need:
            short.append((target, split, len(kept), need))
    if short:
        raise ValueError(
            "exact-fit blocks short of needed + reserve (L, split, have, need): "
            + ", ".join(repr(b) for b in short)
        )
    merged = {key: [*candidates[key], *failures[key]] for key in candidates}
    needed_blocks = {key: needed[key[1]] for key in candidates}
    return write_fixed_length_v2(
        merged,
        Path(out_path),
        needed=needed_blocks,
        split_of_unit=split_of_prompt,
        extra={**own_extra, **extra},
    )
