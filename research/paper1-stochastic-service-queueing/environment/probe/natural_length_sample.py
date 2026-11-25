"""Fixed sample and pod transfer file for the natural-length probe (plan 2026-11-25, section 2).

Mode 1 (``sample``): reads ``slice-manifest.json`` and uses ONLY the cells ``64|TRAIN``,
``256|TRAIN``, ``1024|TRAIN`` and ``4096|TRAIN``. Any other cell (SELECTION, FINAL, WARMUP,
other marks) is never indexed. Writes ``natural-length-sample.json`` (unit ids, mark, role; no
text) and prints its SHA-256.

Draw order (``rng = random.Random("paper1-step2-natural-length-2026-11-25")``, one generator,
consumed strictly in this order; each pool is the manifest list sorted lexicographically):

  1. main: for mark in (64, 256, 1024, 4096): ``rng.sample(sorted(pool[mark]), 120)``;
  2. repeat subset: for mark in the same order: ``rng.sample(main_ids_in_drawn_order[mark], 25)``
     (a subset of the main units; they are served a second time at concurrency 1);
  3. warm-up: for mark in the same order: ``rng.sample(sorted(pool[mark] - main[mark]), 5)``
     (5 per mark = 20 units; the plan fixes 20 but not the split, an equal split is used).

Main and warm-up units are pairwise distinct; repeat units are by construction main units.
Stored ids per mark are sorted. Roles: ``main`` or ``warmup``; ``repeat`` is true for the 100
repeat units (all of role ``main``).

Mode 2 (``transfer``): joins the sample with ``pool-texts.jsonl`` (keys ``unit_id``, ``text``,
``l_tokens``) and writes ``unit_id, mark, role, repeat, l_tokens, text`` rows to a path given on
the command line. The path must lie outside the repository. Only units of the sample are
written; a unit missing from the sample is refused. This is the only place where text is copied.

Request construction reused by the client (not by this script): the v4 harness sends the pool
text unchanged as the single user message, ``[{"role": "user", "content": text}]``
(``src/paper1/nvidia_workload.py:3594-3599`` builds ``prompt_text`` = pool text;
``src/paper1/nvidia_commands.py:2742-2757`` ``_request_spec`` passes it as ``prompt``;
``src/paper1/backends/openai_stream.py:445`` wraps it as the user message). The signed chat
template is applied by the vLLM server; the token count it implies is defined in
``src/paper1/tokenization.py:17-32`` (``count_chat_input_tokens``: one user message, default
system prompt, generation prefix).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
P = HERE.parent.parent
SLICE_DIR = P / "environment" / "nvidia" / "release-assets-v2" / "slice"
MANIFEST = SLICE_DIR / "slice-manifest.json"
POOL_TEXTS = SLICE_DIR / "pool-texts.jsonl"
SAMPLE_PATH = HERE / "natural-length-sample.json"

SEED = "paper1-step2-natural-length-2026-11-25"
MARKS = (64, 256, 1024, 4096)
MAIN_PER_MARK = 120
REPEAT_PER_MARK = 25
WARMUP_PER_MARK = 5
SCHEMA = "paper1-natural-length-sample-v1"


def draw_sample(pools: dict[int, list[str]]) -> dict:
    """Pure function: pools (mark -> TRAIN unit ids) to the sample document."""
    rng = random.Random(SEED)
    pools_sorted = {m: sorted(pools[m]) for m in MARKS}
    main = {m: rng.sample(pools_sorted[m], MAIN_PER_MARK) for m in MARKS}
    repeat = {m: rng.sample(main[m], REPEAT_PER_MARK) for m in MARKS}
    warmup = {
        m: rng.sample(sorted(set(pools_sorted[m]) - set(main[m])), WARMUP_PER_MARK) for m in MARKS
    }
    units = []
    for m in MARKS:
        rep = set(repeat[m])
        units += [
            {"unit_id": u, "mark": m, "role": "main", "repeat": u in rep} for u in sorted(main[m])
        ]
    for m in MARKS:
        units += [
            {"unit_id": u, "mark": m, "role": "warmup", "repeat": False} for u in sorted(warmup[m])
        ]
    ids = [u["unit_id"] for u in units]
    if len(ids) != len(set(ids)):
        raise AssertionError("sample units are not distinct")
    return {
        "schema": SCHEMA,
        "seed": SEED,
        "cells": [f"{m}|TRAIN" for m in MARKS],
        "counts": {
            "main": MAIN_PER_MARK * len(MARKS),
            "repeat": REPEAT_PER_MARK * len(MARKS),
            "warmup": WARMUP_PER_MARK * len(MARKS),
        },
        "units": units,
    }


def read_pools(manifest_path: Path = MANIFEST) -> dict[int, list[str]]:
    cells = json.loads(manifest_path.read_text(encoding="utf-8"))["cells"]
    return {m: list(cells[f"{m}|TRAIN"]) for m in MARKS}


def sample_bytes(doc: dict) -> bytes:
    return (json.dumps(doc, indent=1, sort_keys=True) + "\n").encode("utf-8")


def validate_sample(doc: dict) -> None:
    units = doc["units"]
    ids = [u["unit_id"] for u in units]
    if len(ids) != len(set(ids)):
        raise ValueError("sample units are not distinct")
    for u in units:
        if u["mark"] not in MARKS or u["role"] not in ("main", "warmup"):
            raise ValueError("bad sample unit")
        if u["repeat"] and u["role"] != "main":
            raise ValueError("repeat unit must be a main unit")


def build_transfer(
    sample_path: Path,
    pool_texts_path: Path,
    out_path: Path,
    repo_root: Path,
    manifest_path: Path | None = MANIFEST,
) -> int:
    doc = json.loads(sample_path.read_text(encoding="utf-8"))
    validate_sample(doc)
    if manifest_path is not None:
        pools = {m: set(ids) for m, ids in read_pools(manifest_path).items()}
        if any(u["unit_id"] not in pools[u["mark"]] for u in doc["units"]):
            raise ValueError("a sample unit is not in the TRAIN cell of its mark")
    by_id = {u["unit_id"]: u for u in doc["units"]}
    out = out_path.resolve()
    if out == repo_root or repo_root in out.parents:
        raise ValueError("the transfer file must be written outside the repository")
    rows: dict[str, dict] = {}
    with pool_texts_path.open(encoding="utf-8") as fh:
        for line in fh:
            row = json.loads(line)
            uid = row["unit_id"]
            if uid not in by_id:
                continue
            rows[uid] = row
    missing = sorted(set(by_id) - set(rows))
    if missing:
        raise ValueError(f"{len(missing)} sample units have no pool text")
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as fh:
        for u in doc["units"]:
            r = rows[u["unit_id"]]
            fh.write(
                json.dumps(
                    {**u, "l_tokens": r["l_tokens"], "text": r["text"]},
                    ensure_ascii=False,
                    sort_keys=True,
                )
                + "\n"
            )
    return len(doc["units"])


def write_transfer_rows(
    units: list[dict], texts: dict[str, dict], sample_ids: set[str], out_path: Path
) -> int:
    """Helper used by tests: refuses any unit not in the sample."""
    for u in units:
        if u["unit_id"] not in sample_ids:
            raise ValueError("unit is not in the sample")
    with out_path.open("w", encoding="utf-8") as fh:
        for u in units:
            fh.write(json.dumps({**u, **texts[u["unit_id"]]}, sort_keys=True) + "\n")
    return len(units)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="mode", required=True)
    s = sub.add_parser("sample", help="draw the sample and write natural-length-sample.json")
    s.add_argument("--manifest", type=Path, default=MANIFEST)
    s.add_argument("--out", type=Path, default=SAMPLE_PATH)
    t = sub.add_parser("transfer", help="write the pod transfer file (contains text)")
    t.add_argument("--sample", type=Path, default=SAMPLE_PATH)
    t.add_argument("--pool-texts", type=Path, default=POOL_TEXTS)
    t.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    if args.mode == "sample":
        data = sample_bytes(draw_sample(read_pools(args.manifest)))
        args.out.write_bytes(data)
        print(f"{args.out}\nsha256 {hashlib.sha256(data).hexdigest()}")
        return 0
    repo_root = P.parent.parent.resolve()
    n = build_transfer(args.sample, args.pool_texts, args.out, repo_root)
    print(f"wrote {n} rows to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
