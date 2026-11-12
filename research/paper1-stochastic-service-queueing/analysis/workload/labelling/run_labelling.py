"""Full labelling run (research plan Task 8): checkpointed, resumable, vault-safe.

``run`` labels the prompts of the requested partitions in a fixed order (sorted unit ids) with the
frozen labeller (``MlxLabeller`` over the pinned model) and appends one JSON line per prompt to
``<out>/<partition>/labels-raw.jsonl`` after every prompt (flush + fsync). A re-run truncates a
partial trailing line (crash mid-write), skips what is done and refuses to continue when the
labeller identity, model, runtime or code differ from the first session (``engine-runs.jsonl``
keeps one record per session). An exclusive lock file prevents two runs on one partition.

Vault rule 5: vault rows keep ``unit_id``, ``label`` and ``parse_status`` only (no raw answer, no
per-prompt length or content flag); vault unit ids never appear in messages; no prompt text is
ever written. ``finalize`` turns completed partitions of one kind (slice-side or vault, never
mixed) into a write-once labels file plus a manifest bound to the pool, the pool manifest, the
frozen config and instruction, every session record and the code state.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Final, Self

from analysis.workload.labelling.hand_sample import load_texts
from analysis.workload.labelling.labeller import (
    FAMILIES,
    PARTITION_NAMES,
    is_vault,
    parse_label,
    write_labels,
)
from analysis.workload.labelling.mlx_backend import (
    MlxLabeller,
    build_engine,
    load_frozen_config,
    load_model,
)
from analysis.workload.partition import POOL_MANIFEST_NAME, _canonical, load_partition_ids
from analysis.workload.provenance import _git, code_state, sha256_file
from paper1.nvidia_raw_evidence import write_once

CHECKPOINT_NAME: Final = "labels-raw.jsonl"
RUNS_NAME: Final = "engine-runs.jsonl"
LOCK_NAME: Final = "run.lock"
LABELS_MANIFEST_SCHEMA: Final = "p1a-labels-manifest-v1"
DEFAULT_CONFIG: Final = "analysis/workload/labelling/labeller-config-v1.json"
DEFAULT_INSTRUCTION: Final = "analysis/workload/labelling/instruction-v1.md"
PROGRESS_EVERY: Final = 100
VAULT_ROW_KEYS: Final = ("unit_id", "label", "parse_status")
CODE_PATHS: Final = ("analysis/workload", "src/paper1")
EXPECTED_VLLM_VERSION: Final = (
    "0.25.0"  # the campaign image's vLLM; override via PAPER1_EXPECT_VLLM_VERSION
)
# engine_factory(cfg, model_path) -> (tokenizer, engine, info) or (tokenizer, engine, info, batch_engine)
EngineFactory = Callable[[Mapping[str, Any], Path], tuple[Any, ...]]


def read_checkpoint(path: Path) -> list[dict[str, Any]]:
    """Rows of a checkpoint file; a trailing partial line (crash mid-write) is ignored."""
    path = Path(path)
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    with path.open("rb") as fh:
        for line in fh:
            if not line.endswith(b"\n"):
                break
            rows.append(json.loads(line))
    return rows


def truncate_partial_line(path: Path) -> int:
    """Cut a checkpoint back to its last complete line; return the number of bytes dropped."""
    path = Path(path)
    if not path.exists():
        return 0
    data = path.read_bytes()
    if not data or data.endswith(b"\n"):
        return 0
    keep = data.rfind(b"\n") + 1
    with path.open("r+b") as fh:
        fh.truncate(keep)
        fh.flush()
        os.fsync(fh.fileno())
    return len(data) - keep


def read_runs(path: Path) -> list[dict[str, Any]]:
    """Session records; a partial trailing line is ignored (same rule as the checkpoint)."""
    return read_checkpoint(path)


def _append_jsonl(path: Path, record: Mapping[str, Any]) -> None:
    truncate_partial_line(Path(path))
    with Path(path).open("ab") as fh:
        fh.write((json.dumps(record, ensure_ascii=True, sort_keys=True) + "\n").encode("utf-8"))
        fh.flush()
        os.fsync(fh.fileno())


def code_identity(repo_root: Path, paths: Sequence[str] = CODE_PATHS) -> dict[str, Any]:
    """What must be equal between sessions of one checkpoint: the git tree of each code path at
    HEAD, plus a digest of the uncommitted changes to those paths (diff and untracked contents),
    ``None`` when clean. A commit elsewhere in the repository does not change it."""
    root = Path(repo_root)
    # "HEAD:./p" is relative to root even when root is a subdirectory of the repository.
    trees = {
        p: _git(root, "rev-parse", f"HEAD:./{p}").strip() for p in paths if (root / p).exists()
    }
    diff = _git(
        root,
        "--no-optional-locks",
        "-c",
        "core.quotepath=false",
        "diff",
        "HEAD",
        "--no-color",
        "--no-ext-diff",
        "--no-textconv",
        "--binary",
        "--",
        *paths,
    )
    status = _git(
        root,
        "--no-optional-locks",
        "-c",
        "core.quotepath=false",
        "status",
        "--porcelain",
        "--untracked-files=all",
        "--",
        *paths,
    )
    toplevel = Path(_git(root, "rev-parse", "--show-toplevel").strip())
    h = hashlib.sha256(diff.encode("utf-8"))
    untracked = [line for line in sorted(status.splitlines()) if line.startswith("?? ")]
    for line in untracked:
        h.update(line.encode("utf-8"))
        f = toplevel / line[3:]  # porcelain paths are relative to the repository top level
        if f.is_file():
            h.update(f.read_bytes())
    dirty = bool(diff.strip()) or bool(untracked)
    return {"trees": trees, "dirty_digest": h.hexdigest() if dirty else None}


def _refuse_dirty(repo_root: Path, allow_dirty: bool) -> dict[str, Any]:
    state = code_state(
        Path(repo_root), paths=tuple(p for p in CODE_PATHS if (Path(repo_root) / p).exists())
    )
    if state["dirty"] and not allow_dirty:
        raise RuntimeError(
            f"analysis/workload is dirty ({len(state['dirty'])} path(s)); commit first or pass "
            "--allow-dirty"
        )
    return state


def _make_labeller(
    cfg: Mapping[str, Any],
    instruction_text: str,
    model_path: Path,
    engine_factory: EngineFactory | None,
    engine_kind: str = "mlx",
) -> tuple[MlxLabeller, dict[str, Any], dict[str, Any] | None]:
    """(labeller, engine info, live cache counters or None)."""
    if engine_factory is not None:
        made = engine_factory(cfg, model_path)
        tokenizer, engine, info = made[:3]
        batch_engine = made[3] if len(made) > 3 else None
        return (
            MlxLabeller(
                cfg,
                tokenizer=tokenizer,
                engine=engine,
                batch_engine=batch_engine,
                instruction_text=instruction_text,
            ),
            info,
            None,
        )
    if engine_kind == "vllm":
        from analysis.workload.labelling.vllm_backend import load_vllm

        tokenizer, batch_engine, info = load_vllm(
            model_path,
            cfg,
            expected_vllm_version=os.environ.get(
                "PAPER1_EXPECT_VLLM_VERSION", EXPECTED_VLLM_VERSION
            ),
        )
        return (
            MlxLabeller(
                cfg,
                tokenizer=tokenizer,
                engine=None,
                batch_engine=batch_engine,
                instruction_text=instruction_text,
            ),
            info,
            None,
        )
    if engine_kind != "mlx":
        raise ValueError(f"unknown engine {engine_kind!r}")
    model, tokenizer, info = load_model(model_path, cfg)
    # The probe only renders the template; its engine is never called.
    probe = MlxLabeller(
        cfg, tokenizer=tokenizer, engine=lambda *a, **k: "", instruction_text=instruction_text
    )
    engine, cache_info = build_engine(model, tokenizer, prefix_ids=probe.prefix_ids)
    return (
        MlxLabeller(cfg, tokenizer=tokenizer, engine=engine, instruction_text=instruction_text),
        info,
        cache_info,
    )


IDENTITY_KEYS: Final = ("engine", "labeller", "code_identity", "batch_size")


def _identity_record(
    labeller: MlxLabeller,
    info: Mapping[str, Any],
    state: Mapping[str, Any],
    code: Mapping[str, Any],
    batch_size: int,
) -> dict[str, Any]:
    return {
        "engine": {k: v for k, v in info.items() if k != "cache"},
        "labeller": labeller.identity(),
        "code_identity": dict(code),
        "batch_size": int(batch_size),  # bf16 batched inference is not batch-invariant
        "code_state": dict(state),
    }


def _end_record(
    session: str,
    partition: str,
    done: int,
    stats: Mapping[str, int],
    stats0: Mapping[str, int],
    cache: Mapping[str, Any] | None,
    cache0: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Per-partition deltas of this session. Vault partitions record only the work done and the
    cache hit/miss deltas (no parse, length or content statistics: vault rule 5)."""
    record: dict[str, Any] = {"event": "end", "session": session, "done": done}
    if cache is not None and cache0 is not None:
        record["cache"] = {
            "prefix_tokens": cache.get("prefix_tokens"),
            "cache_hits": cache["cache_hits"] - cache0["cache_hits"],
            "cache_misses": cache["cache_misses"] - cache0["cache_misses"],
        }
    else:
        record["cache"] = None
    if not is_vault(partition):
        record["stats"] = {k: stats[k] - stats0.get(k, 0) for k in stats}
    return record


def check_resume_identity(runs: Sequence[Mapping[str, Any]], current: Mapping[str, Any]) -> None:
    """The first session's identity is binding for every later session on the same checkpoint."""
    starts = [r for r in runs if r.get("event") == "start"]
    if not starts:
        return
    first = starts[0]
    for key in IDENTITY_KEYS:
        if first.get(key) != current.get(key):
            raise RuntimeError(
                f"resume refused: {key} differs from the first session of this checkpoint "
                "(same model, runtime, instruction, code tree and batch size are required)"
            )


class _PartitionLock:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def __enter__(self) -> Self:
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            raise RuntimeError(
                f"{self.path} exists: another run holds this partition (or crashed; remove it "
                "after checking no process is running)"
            ) from None
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        return self

    def __exit__(self, *exc: object) -> None:
        self.path.unlink(missing_ok=True)


def run_partition(
    labeller: MlxLabeller,
    instruction_text: str,
    partition: str,
    todo: Sequence[str],
    texts: Mapping[str, str],
    out_dir: Path,
    *,
    progress: Callable[[str], None] = print,
    already_done: int = 0,
    batch_size: int = 1,
) -> int:
    """Label ``todo`` in the given order, appending one fsynced row each; return the count done.

    Vault rows carry ``VAULT_ROW_KEYS`` only. ``texts`` must cover ``todo`` (checked by count,
    never naming ids: the partition may be a vault)."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    missing = sum(1 for u in todo if u not in texts)
    if missing:
        raise ValueError(f"{missing} unit(s) of {partition} have no text")
    ckpt = out_dir / CHECKPOINT_NAME
    vault = is_vault(partition)
    n_done = 0
    t0 = time.perf_counter()
    if batch_size < 1:
        raise ValueError("batch_size must be >= 1")
    report_every = max(batch_size, PROGRESS_EVERY - PROGRESS_EVERY % batch_size)
    with ckpt.open("ab") as fh:
        for start in range(0, len(todo), batch_size):
            chunk = todo[start : start + batch_size]
            results = labeller.call_many(instruction_text, [texts[u] for u in chunk])
            labeller.raw_outputs.clear()  # the checkpoint is the record; keep memory flat
            for u, res in zip(chunk, results, strict=True):
                row: dict[str, Any] = {
                    "unit_id": u,
                    "label": parse_label(res.raw),
                    "parse_status": res.parse_status,
                }
                if not vault:
                    row["raw"] = res.raw
                    row["truncated"] = res.truncated
                    row["special_token_strings"] = res.special_token_strings
                fh.write(
                    (json.dumps(row, ensure_ascii=True, sort_keys=True) + "\n").encode("utf-8")
                )
            fh.flush()
            os.fsync(fh.fileno())
            n_done += len(chunk)
            if n_done % report_every == 0 or n_done == len(todo):
                rate = n_done / (time.perf_counter() - t0)
                left = (len(todo) - n_done) / rate if rate else float("inf")
                progress(
                    f"{partition}: {n_done}/{len(todo)} this run ({already_done + n_done} total), "
                    f"{rate:.2f} prompts/s, ETA {left / 3600:.1f} h"
                )
    return n_done


def _run(args: argparse.Namespace, engine_factory: EngineFactory | None) -> int:
    if args.allow_dirty and args.limit is None:
        raise RuntimeError(
            "--allow-dirty is only accepted with --limit (a smoke run); use a separate --out-dir, "
            "because the first session's identity binds the checkpoint"
        )
    state = _refuse_dirty(Path(args.repo_root), args.allow_dirty)
    code = code_identity(Path(args.repo_root))
    cfg = load_frozen_config(Path(args.config), Path(args.instruction))
    instruction_text = Path(args.instruction).read_text(encoding="utf-8")
    for p in args.partitions:
        if p not in PARTITION_NAMES:
            raise ValueError(f"unknown partition {p!r}")
    labeller, info, cache_info = _make_labeller(
        cfg, instruction_text, Path(args.model_path), engine_factory, engine_kind=args.engine
    )
    identity = _identity_record(labeller, info, state, code, args.batch_size)
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    session = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    for p in args.partitions:
        pdir = out / p
        pdir.mkdir(parents=True, exist_ok=True)
        with _PartitionLock(pdir / LOCK_NAME):
            dropped = truncate_partial_line(pdir / CHECKPOINT_NAME)
            if dropped:
                print(f"{p}: dropped {dropped} bytes of a partial trailing checkpoint line")
            check_resume_identity(read_runs(pdir / RUNS_NAME), identity)
            ids = sorted(load_partition_ids(Path(args.partitions_dir), p))
            done = {r["unit_id"] for r in read_checkpoint(pdir / CHECKPOINT_NAME)}
            todo = [u for u in ids if u not in done]
            if args.limit is not None:
                todo = todo[: args.limit]
            if not todo:
                print(f"{p}: complete ({len(done)} rows), nothing to do")
                continue
            try:
                texts = load_texts(Path(args.pool), todo)
            except ValueError:
                if is_vault(p):
                    raise ValueError(
                        f"{p}: requested units missing from the pool (ids withheld)"
                    ) from None
                raise
            stats0 = dict(labeller.stats)
            cache0 = dict(cache_info) if cache_info is not None else None
            _append_jsonl(
                pdir / RUNS_NAME,
                {
                    "event": "start",
                    "session": session,
                    "dropped_bytes": dropped,
                    "todo": len(todo),
                    "already_done": len(done),
                    **identity,
                },
            )
            n = run_partition(
                labeller,
                instruction_text,
                p,
                todo,
                texts,
                pdir,
                already_done=len(done),
                batch_size=args.batch_size,
            )
            _append_jsonl(
                pdir / RUNS_NAME,
                _end_record(session, p, n, labeller.stats, stats0, cache_info, cache0),
            )
    return 0


def finalize(
    out_dir: Path,
    partitions_dir: Path,
    pool_path: Path,
    partitions: Sequence[str],
    *,
    name: str,
    repo_root: Path,
    config_path: Path = Path(DEFAULT_CONFIG),
    instruction_path: Path = Path(DEFAULT_INSTRUCTION),
    allow_dirty: bool = False,
    extra: Mapping[str, Any] | None = None,
) -> dict[str, str]:
    """Write ``labels-<name>.json`` and ``labels-<name>-manifest.json`` (write-once) from the
    completed checkpoints of ``partitions`` (all slice-side or all vault, never mixed)."""
    out_dir = Path(out_dir)
    state = _refuse_dirty(repo_root, allow_dirty)
    cfg = load_frozen_config(config_path, instruction_path)
    kinds = {is_vault(p) for p in partitions}
    if len(kinds) != 1:
        raise ValueError(
            "finalize takes either slice-side partitions or vault partitions, not both"
        )
    vault_kind = kinds.pop()
    labels: dict[str, str] = {}
    counts: dict[str, dict[str, int]] = {}
    fallback: dict[str, int] = {}
    flags: dict[str, dict[str, int]] = {}
    ckpt_sha: dict[str, str] = {}
    runs: dict[str, list[dict[str, Any]]] = {}
    for p in partitions:
        ids = load_partition_ids(partitions_dir, p)
        rows = read_checkpoint(out_dir / p / CHECKPOINT_NAME)
        got = {r["unit_id"] for r in rows}
        if len(rows) != len(got):
            raise ValueError(f"{p}: {len(rows) - len(got)} duplicate row(s) in the checkpoint")
        if got != set(ids):
            raise ValueError(
                f"{p} is incomplete: {len(ids - got)} unit(s) unlabelled, {len(got - ids)} unexpected"
            )
        if vault_kind and any(set(r) - set(VAULT_ROW_KEYS) for r in rows):
            raise ValueError(f"{p}: a vault checkpoint row carries fields beyond {VAULT_ROW_KEYS}")
        counts[p] = dict.fromkeys(FAMILIES, 0)
        fallback[p] = 0
        if not vault_kind:
            flags[p] = {"truncated": 0, "special_token_strings": 0}
        for r in rows:
            labels[r["unit_id"]] = r["label"]
            counts[p][r["label"]] += 1
            fallback[p] += int(r["parse_status"] == "FALLBACK")
            if not vault_kind:
                flags[p]["truncated"] += int(bool(r["truncated"]))
                flags[p]["special_token_strings"] += int(bool(r["special_token_strings"]))
        if (out_dir / p / LOCK_NAME).exists():
            raise RuntimeError(f"{p}: {LOCK_NAME} present; a run holds this partition")
        ckpt_sha[p] = sha256_file(out_dir / p / CHECKPOINT_NAME)
        runs[p] = read_runs(out_dir / p / RUNS_NAME)
        starts = [r for r in runs[p] if r.get("event") == "start"]
        if not starts:
            raise ValueError(f"{p}: no session record in {RUNS_NAME}")
        for r in starts[1:]:
            for key in IDENTITY_KEYS:
                if r.get(key) != starts[0].get(key):
                    raise ValueError(f"{p}: sessions disagree on {key}")
    labels_name = f"labels-{name}.json"
    manifest_name = f"labels-{name}-manifest.json"
    for n in (labels_name, manifest_name):
        if (out_dir / n).exists():
            raise FileExistsError(f"{out_dir / n} exists; outputs are write-once")
    labels_sha = write_labels(labels, out_dir / labels_name)
    first = {p: next(r for r in runs[p] if r.get("event") == "start") for p in partitions}
    manifest = {
        "schema_version": LABELS_MANIFEST_SCHEMA,
        "name": name,
        "kind": "vault" if vault_kind else "slice-side",
        "partitions": list(partitions),
        "labels_file": labels_name,
        "labels_sha256": labels_sha,
        "n_labels": len(labels),
        "counts": counts,
        "parse_fallback": fallback if not vault_kind else {"vaults_pooled": sum(fallback.values())},
        "flags": flags,
        "instruction_sha256": cfg["instruction"]["sha256"],
        "config_sha256": sha256_file(config_path),
        "checkpoint_sha256": ckpt_sha,
        "engine": {p: first[p]["engine"] for p in partitions},
        "labeller": {p: first[p]["labeller"] for p in partitions},
        "run_code_state": {p: first[p]["code_state"] for p in partitions},
        "run_code_identity": {p: first[p]["code_identity"] for p in partitions},
        "batch_size": {p: first[p].get("batch_size") for p in partitions},
        "extra": dict(extra) if extra else None,
        "sessions": runs,
        "bindings": {
            "pool_sha256": sha256_file(pool_path),
            "pool_manifest_sha256": sha256_file(Path(partitions_dir) / POOL_MANIFEST_NAME),
        },
        "code_state": state,
    }
    manifest_sha = write_once(out_dir / manifest_name, _canonical(manifest))
    return {labels_name: labels_sha, manifest_name: manifest_sha}


def compare_checkpoints(a: Path, b: Path) -> dict[str, Any]:
    """Agreement of two checkpoints on their common units (slice-side cross-check, e.g. Mac vs
    GPU labels). Vault checkpoints are refused, so the ``disagreements`` list (unit id and both
    labels, sorted by id) only ever names slice-side units (CUDA amendment §1.7)."""
    rows_a, rows_b = read_checkpoint(a), read_checkpoint(b)
    if any("raw" not in r for r in rows_a + rows_b):
        raise ValueError(
            "compare is for slice-side checkpoints only (vault rows carry no raw answer)"
        )
    la = {r["unit_id"]: r["label"] for r in rows_a}
    lb = {r["unit_id"]: r["label"] for r in rows_b}
    common = sorted(set(la) & set(lb))
    agree = sum(1 for u in common if la[u] == lb[u])
    confusion: dict[str, dict[str, int]] = {}
    for u in common:
        confusion.setdefault(la[u], {}).setdefault(lb[u], 0)
        confusion[la[u]][lb[u]] += 1
    return {
        "a": str(a),
        "b": str(b),
        "n_common": len(common),
        "agree": agree,
        "agreement": agree / len(common) if common else None,
        "confusion_a_vs_b": confusion,
        "disagreements": [
            {"unit_id": u, "a": la[u], "b": lb[u]} for u in common if la[u] != lb[u]
        ],
    }


def _compare(args: argparse.Namespace, engine_factory: EngineFactory | None) -> int:
    report = compare_checkpoints(Path(args.a), Path(args.b))
    print(json.dumps(report, indent=2, sort_keys=True))
    failed: list[str] = []
    if args.min_agree is not None and report["agree"] < args.min_agree:
        failed.append(f"agree {report['agree']} < {args.min_agree}")
    if args.min_agreement is not None and (
        report["agreement"] is None or report["agreement"] < args.min_agreement
    ):
        failed.append(f"agreement {report['agreement']} < {args.min_agreement}")
    if failed:
        print(
            "STOP (CUDA amendment §1.7): " + "; ".join(failed) + "; do not finalize, do not retune",
            file=sys.stderr,
        )
        return 1
    return 0


def _finalize(args: argparse.Namespace, engine_factory: EngineFactory | None) -> int:
    extra = json.loads(Path(args.extra).read_text(encoding="utf-8")) if args.extra else None
    shas = finalize(
        Path(args.out_dir),
        Path(args.partitions_dir),
        Path(args.pool),
        args.partitions,
        name=args.name,
        repo_root=Path(args.repo_root),
        config_path=Path(args.config),
        instruction_path=Path(args.instruction),
        allow_dirty=args.allow_dirty,
        extra=extra,
    )
    for n, sha in shas.items():
        print(f"{sha}  {n}")
    return 0


def main(argv: Sequence[str] | None = None, engine_factory: EngineFactory | None = None) -> int:
    parser = argparse.ArgumentParser(prog="run_labelling", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    def common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--pool", required=True)
        p.add_argument("--partitions-dir", required=True)
        p.add_argument("--out-dir", required=True)
        p.add_argument("--partitions", nargs="+", required=True)
        p.add_argument("--config", default=DEFAULT_CONFIG)
        p.add_argument("--instruction", default=DEFAULT_INSTRUCTION)
        p.add_argument("--repo-root", default=".")
        p.add_argument("--allow-dirty", action="store_true")

    run = sub.add_parser("run", help="label partitions, resuming from checkpoints")
    common(run)
    run.add_argument(
        "--model-path", required=True, help="snapshot directory of the pinned revision"
    )
    run.add_argument(
        "--limit", type=int, default=None, help="label at most N prompts per partition (smoke)"
    )
    run.add_argument("--engine", choices=("mlx", "vllm"), default="mlx")
    run.add_argument(
        "--batch-size", type=int, default=1, help="prompts per engine call (vLLM: 256)"
    )
    run.set_defaults(func=_run)
    fin = sub.add_parser(
        "finalize", help="write the labels file and manifest from completed partitions"
    )
    common(fin)
    fin.add_argument("--name", required=True)
    fin.add_argument(
        "--extra", default=None, help="JSON file merged into the manifest under 'extra'"
    )
    fin.set_defaults(func=_finalize)
    cmp = sub.add_parser("compare", help="agreement of two checkpoints on their common units")
    cmp.add_argument("--a", required=True)
    cmp.add_argument("--b", required=True)
    cmp.add_argument("--min-agree", type=int, default=None, help="stop rule: least agreeing count")
    cmp.add_argument(
        "--min-agreement", type=float, default=None, help="stop rule: least agreement rate"
    )
    cmp.set_defaults(func=_compare)
    args = parser.parse_args(argv)
    return int(args.func(args, engine_factory))


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
