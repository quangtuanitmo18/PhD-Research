"""Label-free slice packager (spec v4 S7 step 2): the five-file slice directory read by
``paper1.nvidia_workload.load_slice_assets_v4``.

``run`` draws the label-free slice (``draw_slice_label_free``, signed DR-3 R3.1-R3.4), writes
``slice-manifest.json`` and ``coverage-report.json`` (schema ``p1a-slice-v2``), builds the
exact-fit candidates (``fixed-length.json``), writes ``pool-texts.jsonl`` with the keys
``unit_id, text, l_tokens`` for exactly the manifest's cell prompts (all four splits, FINAL
included: serving only) and copies ``P1A.json``. No labels file is read and none is bound; no
``mix1-weights.json`` is written. The directory must not exist beforehand; on any failure the
directory this command created is removed.

Vault rule: only P1A ids are read from the pool and the clusters (row filters). FINAL prompts
appear in printed output only as counts; no prompt id or text is printed.

Gates (DR-3): if a MIX1 bin is below the R3.3 floor the command writes nothing and returns 2
(MIX1 cannot be served as designed). A failing R3.12 gate (fewer than 200 TRAIN prompts at a
mark) is a stated limitation: the slice is written and the failing marks are printed. Cells
over the effective-n trigger are reported, not gated (label-free cells are report-only).
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any, Final

from analysis.workload import slice_pack as _labelled
from analysis.workload.engine_lengths import compare_lengths, load_engine_lengths
from analysis.workload.fixed_length_run import run_fixed_length
from analysis.workload.partition import POOL_MANIFEST_NAME, _canonical, load_partition_ids
from analysis.workload.provenance import sha256_file
from analysis.workload.slice_label_free import (
    COVERAGE_REPORT_NAME,
    SLICE_MANIFEST_NAME,
    SPLITS,
    coverage_gates,
    draw_slice_label_free,
    write_slice_label_free,
)
from paper1.nvidia_raw_evidence import write_once

FIXED_LENGTH_NAME: Final = _labelled.FIXED_LENGTH_NAME
POOL_TEXTS_NAME: Final = _labelled.POOL_TEXTS_NAME
P1A_NAME: Final = _labelled.P1A_NAME
SLICE_FILES: Final = (
    SLICE_MANIFEST_NAME,
    COVERAGE_REPORT_NAME,
    FIXED_LENGTH_NAME,
    POOL_TEXTS_NAME,
    P1A_NAME,
)


def write_pool_texts_label_free(
    cell_ids: Iterable[str],
    pool_path: Path,
    out_path: Path,
    engine_lengths: Mapping[str, int],
) -> str:
    """Write ``pool-texts.jsonl`` once: one canonical ``{"unit_id","text","l_tokens"}`` row per
    id, sorted by ``unit_id``; return its SHA-256. ``l_tokens`` is the engine length (the pool's
    host-side length is not written). Refusals carry counts only, never ids."""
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
        del l_tokens  # the pool's host-side length; the engine length is the one served
        rows[unit_id] = {"unit_id": unit_id, "text": text, "l_tokens": engine_lengths.get(unit_id)}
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
        raise ValueError(f"{bad_len} cell prompt(s) have no engine length")
    return write_once(Path(out_path), b"".join(_canonical(rows[u]) for u in wanted))


def pack_slice_label_free(
    out_dir: Path,
    *,
    slice_manifest: Path,
    coverage_report: Path,
    fixed_length: Path,
    p1a_manifest_path: Path,
    pool_path: Path,
    engine_lengths: Mapping[str, int],
) -> dict[str, str]:
    """Create ``out_dir`` (it must not exist) with the five files; return name -> SHA-256.

    ``load_slice_assets_v4(out_dir)`` must then succeed; on any failure after the directory was
    created it is removed and the error re-raised.
    """
    from paper1.nvidia_workload import load_slice_assets_v4

    out_dir = Path(out_dir).resolve()
    if os.path.lexists(out_dir):
        raise FileExistsError(f"refusing to write into an existing slice directory: {out_dir}")
    manifest = json.loads(Path(slice_manifest).read_bytes())
    cells = manifest.get("cells") if isinstance(manifest, dict) else None
    if not isinstance(cells, dict):
        raise ValueError(f"{SLICE_MANIFEST_NAME}: cells must be an object")  # noqa: TRY004
    cell_ids = [u for ids in cells.values() for u in ids]
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir()
    copy = _labelled._copy_once
    try:
        shas = {
            SLICE_MANIFEST_NAME: copy(slice_manifest, out_dir / SLICE_MANIFEST_NAME),
            COVERAGE_REPORT_NAME: copy(coverage_report, out_dir / COVERAGE_REPORT_NAME),
            FIXED_LENGTH_NAME: copy(fixed_length, out_dir / FIXED_LENGTH_NAME),
            POOL_TEXTS_NAME: write_pool_texts_label_free(
                cell_ids, pool_path, out_dir / POOL_TEXTS_NAME, engine_lengths
            ),
            P1A_NAME: copy(p1a_manifest_path, out_dir / P1A_NAME),
        }
        load_slice_assets_v4(out_dir)
    except BaseException:
        shutil.rmtree(out_dir, ignore_errors=True)
        raise
    return {name: shas[name] for name in SLICE_FILES}


def _run(
    args: argparse.Namespace,
    count_tokens: Callable[[str], int] | None,
    fixed_length_options: Mapping[str, Any] | None,
) -> int:
    out_dir = Path(args.out_dir).resolve()
    if os.path.lexists(out_dir):
        raise FileExistsError(f"refusing to write into an existing slice directory: {out_dir}")
    state = _labelled._refuse_dirty(Path(args.repo_root), args.allow_dirty)
    if count_tokens is None:
        if args.count_tokens_snapshot is None:
            raise ValueError("--count-tokens-snapshot is required (the Qwen tokenizer snapshot)")
        from analysis.workload.pool_build import qwen_count_tokens

        count_tokens = qwen_count_tokens(Path(args.count_tokens_snapshot))
        count_tokens_id = f"qwen-chat-template:{args.count_tokens_snapshot}"
    else:
        count_tokens_id = "injected"

    partitions_dir, pool_path = Path(args.partitions_dir), Path(args.pool)
    clusters_path = Path(args.clusters)
    p1a_ids = load_partition_ids(partitions_dir, "P1A")
    records, unit_map = _labelled._p1a_records(pool_path, clusters_path, p1a_ids)
    # DR-3 R3.2: L-bin membership follows the length counted by the engine's tokenizer in the
    # image. The split of a prompt depends only on its partition unit and is not affected.
    engine = load_engine_lengths(Path(args.engine_lengths), Path(args.recount_manifest), p1a_ids)
    comparison = compare_lengths({r.unit_id: r.l_tokens for r in records}, engine.lengths)
    records = [replace(r, l_tokens=engine.lengths[r.unit_id]) for r in records]
    result = draw_slice_label_free(records, unit_map, p1a_ids)
    gates = coverage_gates(result)
    floor, train = gates["r3_3_cell_floor"], gates["r3_12_train_prompts_per_mark"]
    if not floor["passed"]:
        print(
            f"R3.3 floor: MIX1 (L bin, split) below {floor['threshold']} prompts: "
            f"{floor['failing']}; the bin is EMPTY and MIX1 cannot be served as designed. "
            "Nothing was written.",
            file=sys.stderr,
        )
        return 2

    bindings = {
        "p1a_sha256": sha256_file(partitions_dir / P1A_NAME),
        "pool_manifest_sha256": sha256_file(partitions_dir / POOL_MANIFEST_NAME),
        "clusters_sha256": sha256_file(clusters_path),
        **engine.bindings(),
    }
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{out_dir.name}.staging-", dir=out_dir.parent))
    try:
        write_slice_label_free(
            result,
            staging,
            bindings=bindings,
            extra={
                "code_state": state,
                "engine_lengths": {
                    "image_id": engine.image_id,
                    "recount_input_sha256": engine.input_sha256,
                    "comparison_with_pool_lengths": comparison,
                },
            },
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
        shas = pack_slice_label_free(
            out_dir,
            slice_manifest=staging / SLICE_MANIFEST_NAME,
            coverage_report=staging / COVERAGE_REPORT_NAME,
            fixed_length=staging / FIXED_LENGTH_NAME,
            p1a_manifest_path=partitions_dir / P1A_NAME,
            pool_path=pool_path,
            engine_lengths=engine.lengths,
        )
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    for name in SLICE_FILES:
        print(f"{shas[name]}  {name}")
    print(f"EMPTY L bins: {result.empty_bins}; excluded: {result.excluded}")
    print(
        f"engine lengths vs pool lengths: {comparison['equal']} equal, {comparison['changed']} "
        f"changed, {comparison['bin_changed']} changed L bin; moves: {comparison['bin_moves']}"
    )
    print(
        f"R3.12 (at least {train['threshold']} TRAIN prompts per MIX1 mark): "
        f"passed={train['passed']}; TRAIN prompts per mark: {train['distinct_train_prompts']}"
        + ("" if train["passed"] else f"; failing marks (stated limitation): {train['failing']}")
    )
    print(f"cells over the effective-n trigger (report only): {len(result.effective_n_flags)}")
    per_split = dict.fromkeys(SPLITS, 0)
    for (_target, split), ids in result.cells.items():
        per_split[split] += len(ids)
    print("cell prompts per split: " + ", ".join(f"{s} {n}" for s, n in per_split.items()))
    return 0


def refit_exact_fit(
    old_slice: Path,
    out_dir: Path,
    *,
    pool_path: Path,
    clusters_path: Path,
    count_tokens: Callable[[str], int],
    count_tokens_id: str,
    code_state: Mapping[str, Any],
    fixed_length_options: Mapping[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    """Rebuild only ``fixed-length.json`` of an existing label-free slice.

    The four other files are copied **byte for byte** into ``out_dir`` (which must not exist);
    the exact-fit candidates are rebuilt from the copied manifest with the current builder;
    ``load_slice_assets_v4(out_dir)`` must succeed. Used when a rule of the exact-fit builder
    changes and nothing else does (the draw, the lengths and the cells are those of the old
    slice). Returns per file: old SHA-256, new SHA-256 and whether they are identical.
    """
    from paper1.nvidia_workload import load_slice_assets_v4

    old_slice, out_dir = Path(old_slice).resolve(), Path(out_dir).resolve()
    if os.path.lexists(out_dir):
        raise FileExistsError(f"refusing to write into an existing slice directory: {out_dir}")
    load_slice_assets_v4(old_slice)
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir()
    try:
        for name in (SLICE_MANIFEST_NAME, COVERAGE_REPORT_NAME, POOL_TEXTS_NAME, P1A_NAME):
            _labelled._copy_once(old_slice / name, out_dir / name)
        run_fixed_length(
            out_dir / SLICE_MANIFEST_NAME,
            pool_path,
            clusters_path,
            out_dir / FIXED_LENGTH_NAME,
            count_tokens=count_tokens,
            extra={"code_state": dict(code_state), "count_tokens_id": count_tokens_id},
            **dict(fixed_length_options or {}),
        )
        load_slice_assets_v4(out_dir)
    except BaseException:
        shutil.rmtree(out_dir, ignore_errors=True)
        raise
    result: dict[str, dict[str, Any]] = {}
    for name in SLICE_FILES:
        old_sha, new_sha = sha256_file(old_slice / name), sha256_file(out_dir / name)
        result[name] = {"old": old_sha, "new": new_sha, "identical": old_sha == new_sha}
    return result


def _refit(
    args: argparse.Namespace,
    count_tokens: Callable[[str], int] | None,
    fixed_length_options: Mapping[str, Any] | None,
) -> int:
    state = _labelled._refuse_dirty(Path(args.repo_root), args.allow_dirty)
    if count_tokens is None:
        if args.count_tokens_snapshot is None:
            raise ValueError("--count-tokens-snapshot is required (the Qwen tokenizer snapshot)")
        from analysis.workload.pool_build import qwen_count_tokens

        count_tokens = qwen_count_tokens(Path(args.count_tokens_snapshot))
        count_tokens_id = f"qwen-chat-template:{args.count_tokens_snapshot}"
    else:
        count_tokens_id = "injected"
    result = refit_exact_fit(
        Path(args.slice_dir),
        Path(args.out_dir),
        pool_path=Path(args.pool),
        clusters_path=Path(args.clusters),
        count_tokens=count_tokens,
        count_tokens_id=count_tokens_id,
        code_state=state,
        fixed_length_options=fixed_length_options,
    )
    for name, row in result.items():
        print(f"{row['new']}  {name}  {'IDENTICAL' if row['identical'] else 'CHANGED'}")
    changed = [name for name, row in result.items() if not row["identical"]]
    if changed != [FIXED_LENGTH_NAME] and changed:
        print(f"unexpected changed files: {changed}", file=sys.stderr)
        return 2
    return 0


def main(
    argv: Sequence[str] | None = None,
    *,
    count_tokens: Callable[[str], int] | None = None,
    fixed_length_options: Mapping[str, Any] | None = None,
) -> int:
    """CLI entry; ``count_tokens`` and ``fixed_length_options`` are test hooks as in
    ``slice_pack``. There is no labels argument."""
    parser = argparse.ArgumentParser(prog="slice_pack_label_free", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="draw, fit and pack the label-free slice directory")
    run.add_argument("--pool", required=True)
    run.add_argument("--partitions-dir", required=True)
    run.add_argument("--clusters", required=True)
    run.add_argument(
        "--engine-lengths", required=True, help="engine-lengths.jsonl written by recount-pool"
    )
    run.add_argument(
        "--recount-manifest", required=True, help="recount-pool-manifest.json of that file"
    )
    run.add_argument("--out-dir", required=True, help="slice directory; must not exist")
    run.add_argument("--repo-root", default=".")
    run.add_argument("--allow-dirty", action="store_true")
    run.add_argument("--count-tokens-snapshot", default=None)
    refit = sub.add_parser(
        "refit", help="rebuild only fixed-length.json of an existing label-free slice"
    )
    refit.add_argument("--slice-dir", required=True, help="existing label-free slice directory")
    refit.add_argument("--pool", required=True)
    refit.add_argument("--clusters", required=True)
    refit.add_argument("--out-dir", required=True, help="new slice directory; must not exist")
    refit.add_argument("--repo-root", default=".")
    refit.add_argument("--allow-dirty", action="store_true")
    refit.add_argument("--count-tokens-snapshot", default=None)
    args = parser.parse_args(argv)
    if args.command == "refit":
        return _refit(args, count_tokens, fixed_length_options)
    return _run(args, count_tokens, fixed_length_options)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
