"""Slice packager and Task 9 driver: the six-file slice directory read by ``load_slice_assets``.

``pack_slice`` assembles ``slice-manifest.json``, ``coverage-report.json``, ``fixed-length.json``,
``mix1-weights.json`` (copied byte for byte), ``pool-texts.jsonl`` (written from the pool for
exactly the manifest's cell prompts, all four splits including FINAL: serving only) and
``P1A.json`` (copied from the partitions directory) into a directory that must not exist
beforehand (write-once at directory level), then checks it with
``paper1.nvidia_workload.load_slice_assets``; on any failure the directory it created is removed
and the error re-raised.

The ``run`` command is the Task 9 driver: labels -> ``draw_slice`` -> effective-n trigger check ->
``write_slice`` -> MIX1 weights -> exact-fit candidates -> ``pack_slice``. Generated files are
staged in a temporary sibling directory that is always removed.

Vault rule 5: the vault labels file (``--labels-vault``) is read only for the MIX1 family counts
(D3: shares over the five kept partitions). ``draw_slice``, ``pool-texts.jsonl``, ``P1A.json``,
the bindings and everything printed use the slice-side labels file only; no vault unit id is
printed, logged or written, and errors about vault rows carry counts only. FINAL prompts appear in
printed output only as counts; no prompt id or text is printed.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, Final

from analysis.workload.fixed_length_run import run_fixed_length
from analysis.workload.labelling.labeller import check_partition, is_vault, read_labels
from analysis.workload.mix1_weights import family_shares_from_labels, write_mix1_weights
from analysis.workload.partition import POOL_MANIFEST_NAME, _canonical, load_partition_ids
from analysis.workload.provenance import code_state, sha256_file
from analysis.workload.records import PromptRecord
from analysis.workload.slice_p1a import (
    COVERAGE_REPORT_NAME,
    EFFECTIVE_N_TRIGGER,
    SLICE_FAMILIES,
    SLICE_MANIFEST_NAME,
    SPLITS,
    draw_slice,
    write_slice,
)
from paper1.nvidia_raw_evidence import write_once

FIXED_LENGTH_NAME: Final = "fixed-length.json"
MIX1_WEIGHTS_NAME: Final = "mix1-weights.json"
POOL_TEXTS_NAME: Final = "pool-texts.jsonl"
P1A_NAME: Final = "P1A.json"
SLICE_FILES: Final = (
    SLICE_MANIFEST_NAME,
    COVERAGE_REPORT_NAME,
    FIXED_LENGTH_NAME,
    MIX1_WEIGHTS_NAME,
    POOL_TEXTS_NAME,
    P1A_NAME,
)
# D3: MIX1 family shares over the five kept partitions (slice-side and vault labels united).
MIX1_PARTITIONS: Final = ("P1A", "OPEN", "VAULT-B", "VAULT-P2", "VAULT-P3")
CODE_PATHS: Final = ("analysis/workload", "src/paper1")
_RECORD_FIELDS: Final = (
    "unit_id",
    "source",
    "user_key",
    "text",
    "language",
    "redacted",
    "model",
    "timestamp",
    "l_tokens",
)


def write_pool_texts(
    cell_ids: Iterable[str], pool_path: Path, labels: Mapping[str, str], out_path: Path
) -> str:
    """Write ``pool-texts.jsonl`` once: one canonical ``{"unit_id","text","l_tokens","family"}``
    row per id of ``cell_ids``, sorted by ``unit_id``; return its SHA-256.

    The pool is read with a row filter on exactly these ids. A duplicate id, an id absent from the
    pool or duplicated in it, an empty text, a non-integer ``l_tokens`` or a family outside F1..F5
    raises ``ValueError`` (counts only, never ids) before anything is written.
    """
    import pyarrow.parquet as pq

    ids = list(cell_ids)
    wanted = sorted(set(ids))
    if len(wanted) != len(ids):
        raise ValueError(f"{len(ids) - len(wanted)} duplicate cell id(s) given")
    if not wanted:
        raise ValueError("no cell ids given")
    table = pq.read_table(
        Path(pool_path),
        columns=["unit_id", "text", "l_tokens"],
        filters=[("unit_id", "in", wanted)],
    ).to_pydict()
    rows: dict[str, dict[str, Any]] = {}
    duplicates = 0
    for unit_id, text, l_tokens in zip(
        table["unit_id"], table["text"], table["l_tokens"], strict=True
    ):
        if unit_id in rows:
            duplicates += 1
        rows[unit_id] = {"unit_id": unit_id, "text": text, "l_tokens": l_tokens}
    if duplicates:
        raise ValueError(f"{duplicates} cell id(s) occur more than once in the pool")
    missing = sum(1 for u in wanted if u not in rows)
    if missing:
        raise ValueError(f"{missing} cell id(s) are not in the pool")
    bad_text = sum(1 for r in rows.values() if not isinstance(r["text"], str) or not r["text"])
    if bad_text:
        raise ValueError(f"{bad_text} cell prompt(s) have an empty text")
    bad_len = sum(1 for r in rows.values() if type(r["l_tokens"]) is not int)
    if bad_len:
        raise ValueError(f"{bad_len} cell prompt(s) have no integer l_tokens")
    bad_family = sum(1 for u in wanted if labels.get(u) not in SLICE_FAMILIES)
    if bad_family:
        raise ValueError(f"{bad_family} cell prompt(s) have no F1..F5 family label")
    data = b"".join(_canonical({**rows[u], "family": labels[u]}) for u in wanted)
    return write_once(Path(out_path), data)


def _copy_once(src: Path, dst: Path) -> str:
    return write_once(dst, Path(src).read_bytes())


def pack_slice(
    out_dir: Path,
    *,
    slice_manifest: Path,
    coverage_report: Path,
    fixed_length: Path,
    mix1_weights: Path,
    p1a_manifest_path: Path,
    pool_path: Path,
    labels: Mapping[str, str],
) -> dict[str, str]:
    """Create ``out_dir`` (it must not exist) with the six slice files; return name -> SHA-256.

    The four generated files and ``P1A.json`` are copied byte for byte; ``pool-texts.jsonl`` is
    written for every cell prompt of the manifest. ``load_slice_assets(out_dir)`` must then
    succeed; on any failure after the directory was created it is removed and the error re-raised.
    """
    from paper1.nvidia_workload import load_slice_assets

    out_dir = Path(out_dir).resolve()  # final review N1: load_slice_assets walks with O_NOFOLLOW
    if os.path.lexists(out_dir):
        raise FileExistsError(f"refusing to write into an existing slice directory: {out_dir}")
    manifest = json.loads(Path(slice_manifest).read_bytes())
    cells = manifest.get("cells") if isinstance(manifest, dict) else None
    if not isinstance(cells, dict):
        raise ValueError(f"{SLICE_MANIFEST_NAME}: cells must be an object")  # noqa: TRY004
    cell_ids = [u for ids in cells.values() for u in ids]
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir()
    try:
        shas = {
            SLICE_MANIFEST_NAME: _copy_once(slice_manifest, out_dir / SLICE_MANIFEST_NAME),
            COVERAGE_REPORT_NAME: _copy_once(coverage_report, out_dir / COVERAGE_REPORT_NAME),
            FIXED_LENGTH_NAME: _copy_once(fixed_length, out_dir / FIXED_LENGTH_NAME),
            MIX1_WEIGHTS_NAME: _copy_once(mix1_weights, out_dir / MIX1_WEIGHTS_NAME),
            POOL_TEXTS_NAME: write_pool_texts(
                cell_ids, pool_path, labels, out_dir / POOL_TEXTS_NAME
            ),
            P1A_NAME: _copy_once(p1a_manifest_path, out_dir / P1A_NAME),
        }
        load_slice_assets(out_dir)
    except BaseException:
        shutil.rmtree(out_dir, ignore_errors=True)
        raise
    return {name: shas[name] for name in SLICE_FILES}


# ---------------------------------------------------------------- driver


def _refuse_dirty(repo_root: Path, allow_dirty: bool) -> dict[str, Any]:
    state = code_state(Path(repo_root), paths=CODE_PATHS)
    if state["dirty"] and not allow_dirty:
        raise RuntimeError(
            f"code paths {list(CODE_PATHS)} are dirty ({len(state['dirty'])} path(s)); commit "
            "first or pass --allow-dirty"
        )
    return state


def _split_labels(
    slice_labels: Mapping[str, str],
    vault_labels: Mapping[str, str],
    unit_partition: Mapping[str, str],
) -> dict[str, str]:
    """Union of the two label files after checking each holds only its kind (counts only)."""
    slice_parts = check_partition(slice_labels, unit_partition)
    n = sum(1 for p in slice_parts.values() if is_vault(p))
    if n:
        raise ValueError(f"the slice-side labels file holds {n} vault-partition label(s)")
    vault_parts = check_partition(vault_labels, unit_partition)
    n = sum(1 for p in vault_parts.values() if not is_vault(p))
    if n:
        raise ValueError(f"the vault labels file holds {n} non-vault label(s)")
    return {**slice_labels, **vault_labels}


def _unit_partition(partitions_dir: Path) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for name in MIX1_PARTITIONS:
        for unit_id in load_partition_ids(partitions_dir, name):
            mapping[unit_id] = name
    return mapping


def _p1a_records(
    pool_path: Path, clusters_path: Path, p1a_ids: frozenset[str]
) -> tuple[list[PromptRecord], dict[str, str]]:
    """P1A pool records and their partition units (row filter on P1A ids; no vault row kept)."""
    import pyarrow.parquet as pq

    wanted = sorted(p1a_ids)
    pool = pq.read_table(
        Path(pool_path), columns=list(_RECORD_FIELDS), filters=[("unit_id", "in", wanted)]
    ).to_pydict()
    records = [
        PromptRecord(**dict(zip(_RECORD_FIELDS, values, strict=True)))
        for values in zip(*(pool[name] for name in _RECORD_FIELDS), strict=True)
    ]
    units = pq.read_table(
        Path(clusters_path),
        columns=["unit_id", "partition_unit_id"],
        filters=[("unit_id", "in", wanted)],
    ).to_pydict()
    unit_map: dict[str, str] = {}
    conflicts = 0
    for unit_id, pu in zip(units["unit_id"], units["partition_unit_id"], strict=True):
        if unit_map.setdefault(unit_id, pu) != pu:
            conflicts += 1
    if conflicts:
        raise ValueError(f"clusters: {conflicts} P1A prompt row(s) map to two partition units")
    return records, unit_map


def _trigger_lines(result: Any) -> list[str]:
    lines = []
    for family, target, split in result.effective_n_flags:
        share = result.effective_n[(family, target, split)]["largest_unit_share"]
        lines.append(f"  {family}|{target}|{split} largest_unit_share={share}")
    return lines


def _run(
    args: argparse.Namespace,
    count_tokens: Callable[[str], int] | None,
    fixed_length_options: Mapping[str, Any] | None,
) -> int:
    out_dir = Path(args.out_dir).resolve()
    if os.path.lexists(out_dir):
        raise FileExistsError(f"refusing to write into an existing slice directory: {out_dir}")
    state = _refuse_dirty(Path(args.repo_root), args.allow_dirty)
    if count_tokens is None:
        if args.count_tokens_snapshot is None:
            raise ValueError("--count-tokens-snapshot is required (the Qwen tokenizer snapshot)")
        from analysis.workload.pool_build import qwen_count_tokens

        count_tokens = qwen_count_tokens(Path(args.count_tokens_snapshot))
        count_tokens_id = f"qwen-chat-template:{args.count_tokens_snapshot}"
    else:
        count_tokens_id = "injected"
    trigger_record: dict[str, str] | None = None
    if args.trigger_record is not None:
        record = Path(args.trigger_record)
        if not record.is_file():
            print(f"trigger record {record} is not an existing file", file=sys.stderr)
            return 2
        trigger_record = {"path": str(args.trigger_record), "sha256": sha256_file(record)}

    labels_path, vault_path = Path(args.labels), Path(args.labels_vault)
    partitions_dir, pool_path = Path(args.partitions_dir), Path(args.pool)
    clusters_path = Path(args.clusters)
    slice_labels = read_labels(labels_path)
    vault_labels = read_labels(vault_path)
    unit_partition = _unit_partition(partitions_dir)
    union = _split_labels(slice_labels, vault_labels, unit_partition)
    del vault_labels

    p1a_ids = load_partition_ids(partitions_dir, "P1A")
    records, unit_map = _p1a_records(pool_path, clusters_path, p1a_ids)
    result = draw_slice(records, slice_labels, unit_map, p1a_ids)
    if result.effective_n_flags:
        lines = _trigger_lines(result)
        if trigger_record is None:
            print(
                f"effective-n trigger: {len(lines)} cell(s) have a largest-unit share over "
                f"{EFFECTIVE_N_TRIGGER}; a signed Category B record is required "
                "(--trigger-record):\n" + "\n".join(lines),
                file=sys.stderr,
            )
            return 2
        print(
            f"effective-n trigger: {len(lines)} cell(s) over {EFFECTIVE_N_TRIGGER}, covered by "
            f"{trigger_record['path']}:\n" + "\n".join(lines)
        )

    shares, counts = family_shares_from_labels(union, unit_partition, partitions=MIX1_PARTITIONS)
    del union, unit_partition
    bindings = {
        "p1a_sha256": sha256_file(partitions_dir / P1A_NAME),
        "pool_manifest_sha256": sha256_file(partitions_dir / POOL_MANIFEST_NAME),
        "labels_sha256": sha256_file(labels_path),
        "clusters_sha256": sha256_file(clusters_path),
    }
    extra = {
        "code_state": state,
        "effective_n_trigger_record": trigger_record,
        "mix1_labels_vault_sha256": sha256_file(vault_path),
    }
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{out_dir.name}.staging-", dir=out_dir.parent))
    try:
        slice_shas = write_slice(result, staging, bindings=bindings, extra=extra)
        write_mix1_weights(
            shares,
            counts,
            empty=result.empty,
            partitions=MIX1_PARTITIONS,
            bindings={
                "labels_sha256": bindings["labels_sha256"],
                "slice_manifest_sha256": slice_shas[SLICE_MANIFEST_NAME],
            },
            code_state=state,
            out_path=staging / MIX1_WEIGHTS_NAME,
        )
        run_fixed_length(
            staging / SLICE_MANIFEST_NAME,
            pool_path,
            clusters_path,
            staging / FIXED_LENGTH_NAME,
            count_tokens=count_tokens,
            extra={"code_state": state, "count_tokens_id": count_tokens_id},
            **dict(fixed_length_options or {}),
        )
        shas = pack_slice(
            out_dir,
            slice_manifest=staging / SLICE_MANIFEST_NAME,
            coverage_report=staging / COVERAGE_REPORT_NAME,
            fixed_length=staging / FIXED_LENGTH_NAME,
            mix1_weights=staging / MIX1_WEIGHTS_NAME,
            p1a_manifest_path=partitions_dir / P1A_NAME,
            pool_path=pool_path,
            labels=slice_labels,
        )
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    for name in SLICE_FILES:
        print(f"{shas[name]}  {name}")
    h1 = result.h1
    print(
        f"H1 supported: {h1['supported']}; failing marks: {h1['failing_marks']}; "
        f"EMPTY cells: {h1['empty_count']}"
    )
    per_split = dict.fromkeys(SPLITS, 0)
    for (_family, _target, split), ids in result.cells.items():
        per_split[split] += len(ids)
    print("cell prompts per split: " + ", ".join(f"{s} {n}" for s, n in per_split.items()))
    return 0


def main(
    argv: Sequence[str] | None = None,
    *,
    count_tokens: Callable[[str], int] | None = None,
    fixed_length_options: Mapping[str, Any] | None = None,
) -> int:
    """CLI entry. ``count_tokens`` and ``fixed_length_options`` (``targets`` / ``needed`` /
    ``window`` / ``max_candidates`` for ``run_fixed_length``) are test hooks; a real run passes
    neither and uses ``--count-tokens-snapshot`` and the plan's fixed-length constants."""
    parser = argparse.ArgumentParser(prog="slice_pack", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="draw, weight, fit and pack the slice directory")
    run.add_argument("--labels", required=True, help="slice-side labels file (P1A / OPEN)")
    run.add_argument("--labels-vault", required=True, help="vault labels file (MIX1 counts only)")
    run.add_argument("--pool", required=True)
    run.add_argument("--partitions-dir", required=True)
    run.add_argument("--clusters", required=True)
    run.add_argument("--out-dir", required=True, help="slice directory; must not exist")
    run.add_argument("--repo-root", default=".")
    run.add_argument("--allow-dirty", action="store_true")
    run.add_argument("--count-tokens-snapshot", default=None)
    run.add_argument(
        "--trigger-record",
        default=None,
        help="signed Category B record covering cells over the effective-n trigger",
    )
    args = parser.parse_args(argv)
    return _run(args, count_tokens, fixed_length_options)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
