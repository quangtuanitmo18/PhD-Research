"""Engine lengths of the P1A pool for the label-free slice (DR-3 R3.2; decisions of 2026-11-16).

Two halves of one hand-over:

``export`` (host): write the P1A prompts of the pool as a JSONL of ``{"unit_id", "text"}`` for
``paper1ctl recount-pool`` in the image. The file holds FINAL texts and is handled like the
pool: it must lie outside the repository or under a git-ignored path, it is written once, its
SHA-256 is printed (and recorded by the recount manifest as ``input_sha256``), and nothing else
about it is printed. Only P1A ids are read from the pool (row filter); no vault row is read.

``load_engine_lengths`` (host, used by the packer and the audit): read the two files the image
wrote (``engine-lengths.jsonl`` and ``recount-pool-manifest.json``), check that the manifest is
a ``PASS`` of schema ``paper1-recount-pool-v1`` and binds the lengths file, and that the lengths
cover the P1A ids exactly. Refusals carry counts only, never ids.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from analysis.workload.partition import _canonical, load_partition_ids
from analysis.workload.provenance import sha256_file
from analysis.workload.slice_p1a import L_BINS
from paper1.nvidia_raw_evidence import write_once

RECOUNT_POOL_SCHEMA: Final = "paper1-recount-pool-v1"
ENGINE_LENGTH_BINDING_KEYS: Final = ("engine_lengths_sha256", "recount_manifest_sha256")


def _inside_untracked_or_outside(path: Path, repo_root: Path) -> bool:
    """True when ``path`` is outside ``repo_root`` or git-ignored inside it."""
    path, repo_root = path.resolve(), repo_root.resolve()
    try:
        path.relative_to(repo_root)
    except ValueError:
        return True
    done = subprocess.run(
        ["git", "-C", str(repo_root), "check-ignore", "-q", str(path)],
        check=False,
        capture_output=True,
    )
    return done.returncode == 0


def export_p1a_texts(
    pool_path: Path, partitions_dir: Path, out_path: Path, *, repo_root: Path
) -> dict[str, Any]:
    """Write the P1A ``{"unit_id", "text"}`` JSONL once; return its row count and SHA-256."""
    import pyarrow.parquet as pq

    out_path = Path(out_path)
    if not _inside_untracked_or_outside(out_path, Path(repo_root)):
        raise ValueError(
            "the export holds FINAL texts: write it outside the repository or under a "
            "git-ignored path"
        )
    wanted = sorted(load_partition_ids(Path(partitions_dir), "P1A"))
    table = pq.read_table(
        Path(pool_path), columns=["unit_id", "text"], filters=[("unit_id", "in", wanted)]
    ).to_pydict()
    rows = dict(zip(table["unit_id"], table["text"], strict=True))
    if len(rows) != len(table["unit_id"]):
        raise ValueError(f"{len(table['unit_id']) - len(rows)} P1A id(s) occur twice in the pool")
    missing = sum(1 for u in wanted if u not in rows)
    if missing:
        raise ValueError(f"{missing} P1A id(s) are not in the pool")
    empty = sum(1 for u in wanted if not isinstance(rows[u], str) or not rows[u])
    if empty:
        raise ValueError(f"{empty} P1A prompt(s) have an empty text")
    data = b"".join(_canonical({"unit_id": u, "text": rows[u]}) for u in wanted)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    return {"rows": len(wanted), "sha256": write_once(out_path, data)}


@dataclass(frozen=True)
class EngineLengths:
    lengths: dict[str, int]
    engine_lengths_sha256: str
    recount_manifest_sha256: str
    image_id: str | None
    input_sha256: str

    def bindings(self) -> dict[str, str]:
        return {
            "engine_lengths_sha256": self.engine_lengths_sha256,
            "recount_manifest_sha256": self.recount_manifest_sha256,
        }


def load_engine_lengths(
    lengths_path: Path, manifest_path: Path, p1a_ids: frozenset[str]
) -> EngineLengths:
    """Read and cross-check the two files written by ``recount-pool`` (see module docstring)."""
    lengths_path, manifest_path = Path(lengths_path), Path(manifest_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or manifest.get("schema_version") != RECOUNT_POOL_SCHEMA:
        raise ValueError(f"recount manifest schema_version is not {RECOUNT_POOL_SCHEMA}")
    probe = manifest.get("probe")
    if (
        manifest.get("verdict") != "PASS"
        or manifest.get("exit_code") != 0
        or not isinstance(probe, dict)
        or probe.get("passed") is not True
    ):
        raise ValueError("recount manifest is not a PASS with a passed R1 probe")
    lengths_sha = sha256_file(lengths_path)
    if manifest.get("engine_lengths_sha256") != lengths_sha:
        raise ValueError("the recount manifest does not bind this engine-lengths file (SHA-256)")
    lengths: dict[str, int] = {}
    malformed = duplicates = 0
    for line in lengths_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if (
            not isinstance(row, dict)
            or set(row) != {"unit_id", "l_tokens"}
            or type(row["unit_id"]) is not str
            or type(row["l_tokens"]) is not int
            or row["l_tokens"] <= 0
        ):
            malformed += 1
            continue
        duplicates += row["unit_id"] in lengths
        lengths[row["unit_id"]] = row["l_tokens"]
    if malformed or duplicates:
        raise ValueError(
            f"engine-lengths file has {malformed} malformed and {duplicates} duplicate row(s)"
        )
    missing, extra = len(p1a_ids - lengths.keys()), len(lengths.keys() - p1a_ids)
    if missing or extra or manifest.get("input_rows") != len(p1a_ids):
        raise ValueError(
            f"engine lengths must cover the P1A ids exactly: {missing} missing, {extra} extra, "
            f"manifest input_rows {manifest.get('input_rows')} for {len(p1a_ids)} P1A ids"
        )
    return EngineLengths(
        lengths=lengths,
        engine_lengths_sha256=lengths_sha,
        recount_manifest_sha256=sha256_file(manifest_path),
        image_id=manifest.get("image_id"),
        input_sha256=str(manifest.get("input_sha256")),
    )


def _bin_of(n: int | None) -> int | None:
    if n is None:
        return None
    return next((t for t, (lo, hi) in L_BINS.items() if lo <= n <= hi), None)


def compare_lengths(pool: Mapping[str, int | None], engine: Mapping[str, int]) -> dict[str, Any]:
    """Counts only: how the engine lengths differ from the pool's (host-side) lengths."""
    equal = changed = bin_changed = pool_none = 0
    moves: dict[str, int] = {}
    for unit_id, n_engine in engine.items():
        n_pool = pool.get(unit_id)
        if n_pool is None:
            pool_none += 1
        if n_pool == n_engine:
            equal += 1
            continue
        changed += 1
        a, b = _bin_of(n_pool), _bin_of(n_engine)
        if a != b:
            bin_changed += 1
            key = f"{a if a is not None else 'none'}->{b if b is not None else 'none'}"
            moves[key] = moves.get(key, 0) + 1
    return {
        "prompts": len(engine),
        "equal": equal,
        "changed": changed,
        "pool_length_none": pool_none,
        "bin_changed": bin_changed,
        "bin_moves": dict(sorted(moves.items())),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="engine_lengths", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    exp = sub.add_parser("export", help="write the P1A {unit_id, text} JSONL for recount-pool")
    exp.add_argument("--pool", required=True)
    exp.add_argument("--partitions-dir", required=True)
    exp.add_argument("--out", required=True)
    exp.add_argument("--repo-root", default=".")
    args = parser.parse_args(argv)
    try:
        result = export_p1a_texts(
            Path(args.pool), Path(args.partitions_dir), Path(args.out), repo_root=Path(args.repo_root)
        )
    except (ValueError, FileExistsError) as exc:
        print(f"export refused: {exc}", file=sys.stderr)
        return 2
    print(f"{result['sha256']}  rows={result['rows']}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
