"""Full labelling run (research plan Task 8): checkpointed, resumable, vault-safe.

``run`` labels the prompts of the requested partitions in a fixed order (sorted unit ids) with the
frozen labeller (``MlxLabeller`` over the pinned model) and appends one JSON line per prompt to
``<out>/<partition>/labels-raw.jsonl`` after every prompt (flush + fsync), so a crash loses at
most one answer and a re-run skips what is done. Slice-side partitions (P1A, OPEN) keep the raw
model answer; vault partitions keep only the parsed label and parse status (never the model's
text), and no prompt text is ever written. ``finalize`` turns completed partitions into a
write-once labels file (``write_labels``) plus a manifest bound to the pool, the pool manifest, the
frozen config and instruction, the engine identity and the code state.
"""

from __future__ import annotations

import argparse
import json
import os
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Final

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
from analysis.workload.provenance import code_state, sha256_file
from paper1.nvidia_raw_evidence import write_once

CHECKPOINT_NAME: Final = "labels-raw.jsonl"
ENGINE_INFO_NAME: Final = "engine.json"
LABELS_MANIFEST_SCHEMA: Final = "p1a-labels-manifest-v1"
DEFAULT_CONFIG: Final = "analysis/workload/labelling/labeller-config-v1.json"
DEFAULT_INSTRUCTION: Final = "analysis/workload/labelling/instruction-v1.md"
PROGRESS_EVERY: Final = 100
EngineFactory = Callable[[Mapping[str, Any], Path], tuple[Any, Any, dict[str, Any]]]


def read_checkpoint(path: Path) -> list[dict[str, Any]]:
    """Rows of a checkpoint file; a trailing partial line (crash mid-write) is dropped."""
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


def _refuse_dirty(repo_root: Path, allow_dirty: bool) -> dict[str, Any]:
    state = code_state(Path(repo_root))
    if state["dirty"] and not allow_dirty:
        raise RuntimeError(
            f"analysis/workload is dirty ({len(state['dirty'])} path(s)); commit first or pass "
            "--allow-dirty"
        )
    return state


def _default_engine_factory(cfg: Mapping[str, Any], model_path: Path):
    model, tokenizer, info = load_model(model_path, cfg)
    probe_engine, _ = build_engine(model, tokenizer)
    # Prefix ids come from the labeller itself (template rendered with the frozen instruction).
    return tokenizer, probe_engine, info, model


def _make_labeller(
    cfg: Mapping[str, Any],
    instruction_text: str,
    model_path: Path,
    engine_factory: EngineFactory | None,
) -> tuple[MlxLabeller, dict[str, Any]]:
    if engine_factory is not None:
        tokenizer, engine, info = engine_factory(cfg, model_path)
        return MlxLabeller(
            cfg, tokenizer=tokenizer, engine=engine, instruction_text=instruction_text
        ), info
    model, tokenizer, info = load_model(model_path, cfg)
    probe = MlxLabeller(
        cfg, tokenizer=tokenizer, engine=lambda *a, **k: "", instruction_text=instruction_text
    )
    engine, cache_info = build_engine(model, tokenizer, prefix_ids=probe.prefix_ids)
    info = {**info, "cache": cache_info}
    return MlxLabeller(
        cfg, tokenizer=tokenizer, engine=engine, instruction_text=instruction_text
    ), info


def run_partition(
    labeller: MlxLabeller,
    instruction_text: str,
    partition: str,
    unit_ids: Sequence[str],
    texts: Mapping[str, str],
    out_dir: Path,
    *,
    limit: int | None = None,
    progress: Callable[[str], None] = print,
) -> int:
    """Label ``unit_ids`` (sorted order) that are not yet in the checkpoint; return the count done
    in this call. Vault rows never carry the raw answer."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    ckpt = out_dir / CHECKPOINT_NAME
    done = {r["unit_id"] for r in read_checkpoint(ckpt)}
    todo = [u for u in sorted(unit_ids) if u not in done]
    if limit is not None:
        todo = todo[:limit]
    missing = [u for u in todo if u not in texts]
    if missing:
        raise ValueError(f"{len(missing)} unit(s) of {partition} not in the pool texts")
    vault = is_vault(partition)
    n_done = 0
    t0 = time.perf_counter()
    with ckpt.open("ab") as fh:
        for u in todo:
            before = len(labeller.raw_outputs)
            raw = labeller(instruction_text, texts[u])
            _, status = labeller.raw_outputs[-1]
            assert len(labeller.raw_outputs) == before + 1
            row: dict[str, Any] = {
                "unit_id": u,
                "label": parse_label(raw),
                "parse_status": status,
                "truncated": labeller.last_truncated,
                "special_token_strings": labeller.last_special,
            }
            if not vault:
                row["raw"] = raw
            fh.write((json.dumps(row, ensure_ascii=True, sort_keys=True) + "\n").encode("utf-8"))
            fh.flush()
            os.fsync(fh.fileno())
            n_done += 1
            if n_done % PROGRESS_EVERY == 0 or n_done == len(todo):
                rate = n_done / (time.perf_counter() - t0)
                left = (len(todo) - n_done) / rate if rate else float("inf")
                progress(
                    f"{partition}: {n_done}/{len(todo)} this run ({len(done) + n_done} total), "
                    f"{rate:.2f} prompts/s, ETA {left / 3600:.1f} h"
                )
    return n_done


def _run(args: argparse.Namespace, engine_factory: EngineFactory | None) -> int:
    state = _refuse_dirty(Path(args.repo_root), args.allow_dirty)
    cfg = load_frozen_config(Path(args.config), Path(args.instruction))
    instruction_text = Path(args.instruction).read_text(encoding="utf-8")
    for p in args.partitions:
        if p not in PARTITION_NAMES:
            raise ValueError(f"unknown partition {p!r}")
    labeller, info = _make_labeller(cfg, instruction_text, Path(args.model_path), engine_factory)
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for p in args.partitions:
        ids = sorted(load_partition_ids(Path(args.partitions_dir), p))
        done = {r["unit_id"] for r in read_checkpoint(out / p / CHECKPOINT_NAME)}
        todo = [u for u in ids if u not in done]
        if args.limit is not None:
            todo = todo[: args.limit]
        if not todo:
            print(f"{p}: complete ({len(done)} rows), nothing to do")
            continue
        texts = load_texts(Path(args.pool), todo)
        (out / p).mkdir(parents=True, exist_ok=True)
        engine_record = {
            "engine": info,
            "labeller": labeller.identity(),
            "code_state": state,
            "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        }
        (out / p / ENGINE_INFO_NAME).write_text(
            json.dumps(engine_record, indent=2, sort_keys=True) + "\n"
        )
        run_partition(labeller, instruction_text, p, todo, texts, out / p, limit=args.limit)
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
) -> dict[str, str]:
    """Write ``labels-<name>.json`` and ``labels-<name>-manifest.json`` (write-once) from the
    completed checkpoints of ``partitions``; an incomplete partition raises ``ValueError``."""
    out_dir = Path(out_dir)
    state = _refuse_dirty(repo_root, allow_dirty)
    cfg = load_frozen_config(config_path, instruction_path)
    labels: dict[str, str] = {}
    counts: dict[str, dict[str, int]] = {}
    fallback: dict[str, int] = {}
    truncated: dict[str, int] = {}
    specials: dict[str, int] = {}
    ckpt_sha: dict[str, str] = {}
    engine: dict[str, Any] = {}
    for p in partitions:
        ids = load_partition_ids(partitions_dir, p)
        rows = read_checkpoint(out_dir / p / CHECKPOINT_NAME)
        got = {r["unit_id"] for r in rows}
        if got != set(ids):
            raise ValueError(
                f"{p} is incomplete: {len(ids - got)} unit(s) unlabelled, {len(got - ids)} unexpected"
            )
        counts[p] = dict.fromkeys(FAMILIES, 0)
        fallback[p] = truncated[p] = specials[p] = 0
        for r in rows:
            labels[r["unit_id"]] = r["label"]
            counts[p][r["label"]] += 1
            fallback[p] += int(r["parse_status"] == "FALLBACK")
            truncated[p] += int(bool(r["truncated"]))
            specials[p] += int(bool(r["special_token_strings"]))
        ckpt_sha[p] = sha256_file(out_dir / p / CHECKPOINT_NAME)
        info_path = out_dir / p / ENGINE_INFO_NAME
        engine[p] = json.loads(info_path.read_text())["engine"] if info_path.exists() else None
    labels_name = f"labels-{name}.json"
    manifest_name = f"labels-{name}-manifest.json"
    for n in (labels_name, manifest_name):
        if (out_dir / n).exists():
            raise FileExistsError(f"{out_dir / n} exists; outputs are write-once")
    labels_sha = write_labels(labels, out_dir / labels_name)
    manifest = {
        "schema_version": LABELS_MANIFEST_SCHEMA,
        "name": name,
        "partitions": list(partitions),
        "labels_file": labels_name,
        "labels_sha256": labels_sha,
        "n_labels": len(labels),
        "counts": counts,
        "parse_fallback": fallback,
        "truncated": truncated,
        "special_token_strings": specials,
        "instruction_sha256": cfg["instruction"]["sha256"],
        "config_sha256": sha256_file(config_path),
        "checkpoint_sha256": ckpt_sha,
        "engine": engine,
        "bindings": {
            "pool_sha256": sha256_file(pool_path),
            "pool_manifest_sha256": sha256_file(Path(partitions_dir) / POOL_MANIFEST_NAME),
        },
        "code_state": state,
    }
    manifest_sha = write_once(out_dir / manifest_name, _canonical(manifest))
    return {labels_name: labels_sha, manifest_name: manifest_sha}


def _finalize(args: argparse.Namespace, engine_factory: EngineFactory | None) -> int:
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
    run.set_defaults(func=_run)
    fin = sub.add_parser(
        "finalize", help="write the labels file and manifest from completed partitions"
    )
    common(fin)
    fin.add_argument("--name", required=True)
    fin.set_defaults(func=_finalize)
    args = parser.parse_args(argv)
    return int(args.func(args, engine_factory))


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
