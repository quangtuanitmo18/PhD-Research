"""MIX2 ("polarized") family weights from TRAIN NATURAL_EOS output lengths.

Implements the design's MIX2 algorithm (``docs/specs/2026-11-09-paper1-workload-dataset-design.md``)
under the rules signed before any data in
``docs/decisions/2026-11-13-paper1-mix2-rules-before-data.md`` (M-a to M-j):

- M-a: the input branch (pilot TRAIN seed 11, or DEVELOPMENT TRAIN 11 + 29) is decided from
  distinct-prompt counts only. The counting phase takes :class:`PromptRef` rows, which carry no
  output length, so no N value can influence the branch.
- M-b: a family with fewer than :data:`MIN_PROMPTS` distinct prompts at a mark is ineligible.
- M-c: lowest / highest by median N, then mean N, then cap-hit share, then family index.
- M-d: one eligible family -> 1.0; full tie -> the MIX1 weights of that mark; no mark dropped.
- M-e: cap-hit rows (finish_reason ``length``) count as N = cap.
- M-j: the signed rules record is pinned by :data:`SIGNED_RECORD_SHA256`.

Interpretation fixed here (not stated in the record): statistics are prompt-level. A prompt's N
is the median of its completed rows (two DEVELOPMENT seeds of one prompt count once); median and
mean are then taken over prompts. The cap-hit share is the share of completed rows.

The output is read by ``paper1.nvidia_workload`` with the MIX1 loader, so it uses the schema
``p1a-mix1-weights-v1``: exactly the four marks, every non-EMPTY family listed, weights summing to
1. The MIX2 provenance sits in an extra ``mix2_provenance`` key, which that loader does not read.
SELECTION, FINAL and WARMUP rows are refused, never filtered.
"""

from __future__ import annotations

import hashlib
import json
import math
import statistics
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from analysis.workload.partition import _canonical
from analysis.workload.slice_p1a import MIX_MARKS, SLICE_FAMILIES
from paper1.nvidia_raw_evidence import write_once

SCHEMA: Final = "p1a-mix1-weights-v1"  # the loader's schema; see module docstring
RULES_RECORD: Final = "docs/decisions/2026-11-13-paper1-mix2-rules-before-data.md"
SIGNED_RECORD_SHA256: Final = "b5be6004491dd5941a112e458c8b5c099950c461efc8e224e53b1fcb8149b41a"
MIN_PROMPTS: Final = 30  # M-a and M-b
PILOT: Final = "PILOT_TRAIN_SEED_11"
DEVELOPMENT: Final = "DEVELOPMENT_TRAIN_SEEDS_11_29"
CAP_FINISH_REASON: Final = "length"
WEIGHT_TOLERANCE: Final = 1e-9
_HEX: Final = frozenset("0123456789abcdef")
_BINDING_KEYS: Final = ("labels_sha256", "slice_manifest_sha256")
_FAMILY_INDEX: Final = {f: i for i, f in enumerate(SLICE_FAMILIES)}

Mark = tuple[int, int]


class ForbiddenSplitError(ValueError):
    """A row from a split other than TRAIN reached the MIX2 tool."""


class RecordMismatchError(ValueError):
    """The rules record on disk is not the signed one."""


@dataclass(frozen=True, slots=True)
class PromptRef:
    """One measurement row for the M-a count. Deliberately has no output-length field."""

    run_id: str
    seed: int
    split: str
    generation_mode: str
    mark: Mark
    prompt_id: str
    family: str | None
    completed: bool


@dataclass(frozen=True, slots=True)
class LengthRow:
    """One completed TRAIN NATURAL_EOS row, read only after the branch is fixed."""

    prompt_id: str
    family: str | None
    mark: Mark
    split: str
    seed: int
    output_tokens: int
    finish_reason: str | None


@dataclass(frozen=True, slots=True)
class FamilyStats:
    n_prompts: int
    median: float
    mean: float
    cap_hit_share: float


def mark_key(mark: Mark) -> str:
    return f"{mark[0]}|{mark[1]}"


def _require_train(split: str) -> None:
    if split != "TRAIN":
        raise ForbiddenSplitError(f"MIX2 reads TRAIN rows only; got a {split!r} row")


def _require_mark(mark: Mark) -> Mark:
    if tuple(mark) not in MIX_MARKS:
        raise ValueError(f"{mark} is not a MIX mark {list(MIX_MARKS)}")
    return tuple(mark)  # type: ignore[return-value]


def check_rules_record(path: Path) -> str:
    """Return the SHA-256 of ``path`` if it is the signed rules record, else raise."""
    digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    if digest != SIGNED_RECORD_SHA256:
        raise RecordMismatchError(
            f"{path}: SHA-256 {digest} is not the signed MIX2 rules record {SIGNED_RECORD_SHA256}"
        )
    return digest


# ------------------------------------------------------------------------------- M-a


def count_prompts(refs: Iterable[PromptRef]) -> dict[tuple[Mark, str], int]:
    """Distinct prompts with at least one completed row, per (mark, family)."""
    seen: dict[tuple[Mark, str], set[str]] = defaultdict(set)
    for ref in refs:
        _require_train(ref.split)
        if ref.generation_mode != "NATURAL_EOS":
            raise ValueError(f"MIX2 counts NATURAL_EOS rows only; got {ref.generation_mode!r}")
        mark = _require_mark(ref.mark)
        if ref.completed and ref.family in SLICE_FAMILIES:
            seen[(mark, ref.family)].add(ref.prompt_id)
    return {key: len(ids) for key, ids in sorted(seen.items())}


def choose_branch(
    counts: Mapping[tuple[Mark, str], int], non_empty: Mapping[int, Sequence[str]]
) -> str:
    """M-a: PILOT if every (mark, slice non-EMPTY family) has >= MIN_PROMPTS prompts."""
    for mark in MIX_MARKS:
        for family in non_empty.get(mark[0], ()):
            if counts.get((mark, family), 0) < MIN_PROMPTS:
                return DEVELOPMENT
    return PILOT


def short_cells(
    counts: Mapping[tuple[Mark, str], int], non_empty: Mapping[int, Sequence[str]]
) -> list[dict[str, object]]:
    """The (mark, family) cells below MIN_PROMPTS, for the record."""
    return [
        {"mark": mark_key(mark), "family": family, "prompts": counts.get((mark, family), 0)}
        for mark in MIX_MARKS
        for family in non_empty.get(mark[0], ())
        if counts.get((mark, family), 0) < MIN_PROMPTS
    ]


# ------------------------------------------------------------------------------- M-e


def family_stats(rows: Iterable[LengthRow]) -> dict[tuple[Mark, str], FamilyStats]:
    """Prompt-level median and mean N, and row-level cap-hit share, per (mark, family)."""
    per_prompt: dict[tuple[Mark, str], dict[str, list[int]]] = defaultdict(lambda: defaultdict(list))
    caps: dict[tuple[Mark, str], list[bool]] = defaultdict(list)
    for row in rows:
        _require_train(row.split)
        mark = _require_mark(row.mark)
        if row.family not in SLICE_FAMILIES:
            continue
        cap_hit = row.finish_reason == CAP_FINISH_REASON
        n = mark[1] if cap_hit else int(row.output_tokens)
        if n < 0 or n > mark[1]:
            raise ValueError(f"output length {n} outside [0, {mark[1]}] at mark {mark_key(mark)}")
        key = (mark, row.family)
        per_prompt[key][row.prompt_id].append(n)
        caps[key].append(cap_hit)
    out: dict[tuple[Mark, str], FamilyStats] = {}
    for key in sorted(per_prompt):
        values = [statistics.median(ns) for ns in per_prompt[key].values()]
        out[key] = FamilyStats(
            n_prompts=len(values),
            median=float(statistics.median(values)),
            mean=math.fsum(values) / len(values),
            cap_hit_share=sum(caps[key]) / len(caps[key]),
        )
    return out


# ------------------------------------------------------------------------------- M-b to M-d


def select_weights(
    stats: Mapping[tuple[Mark, str], FamilyStats],
    non_empty: Mapping[int, Sequence[str]],
    mix1_marks: Mapping[str, Mapping[str, float]],
    *,
    marks: Sequence[Mark] = MIX_MARKS,
) -> tuple[dict[str, dict[str, float]], dict[str, dict[str, object]]]:
    """Per mark: weights over every slice non-EMPTY family, and a flag record of the case."""
    weights: dict[str, dict[str, float]] = {}
    flags: dict[str, dict[str, object]] = {}
    for mark in marks:
        key = mark_key(_require_mark(mark))
        listed = tuple(f for f in SLICE_FAMILIES if f in non_empty.get(mark[0], ()))
        eligible = [
            f
            for f in listed
            if (mark, f) in stats and stats[(mark, f)].n_prompts >= MIN_PROMPTS
        ]
        if not eligible:
            raise ValueError(
                f"mark {key}: no eligible family (>= {MIN_PROMPTS} prompts); the signed rules do "
                "not cover this case, a new decision record is required"
            )
        def low(f: str, mark: Mark = mark) -> tuple[float, float, float, int]:
            s = stats[(mark, f)]
            return (s.median, s.mean, s.cap_hit_share, _FAMILY_INDEX[f])

        def high(f: str, mark: Mark = mark) -> tuple[float, float, float, int]:
            s = stats[(mark, f)]
            return (-s.median, -s.mean, -s.cap_hit_share, _FAMILY_INDEX[f])

        if len(eligible) == 1:
            only = eligible[0]
            weights[key] = {f: (1.0 if f == only else 0.0) for f in listed}
            flags[key] = {"case": "SINGLE_FAMILY", "lowest": only, "highest": only}
            continue
        lowest = min(eligible, key=low)
        highest = min(eligible, key=high)
        if lowest == highest:
            base = mix1_marks[key]
            if set(base) != set(listed):
                raise ValueError(f"mark {key}: MIX1 weights do not list the non-EMPTY families")
            weights[key] = {f: float(base[f]) for f in listed}
            flags[key] = {"case": "FULL_TIE_MIX1", "lowest": lowest, "highest": highest}
            continue
        weights[key] = {f: (0.5 if f in (lowest, highest) else 0.0) for f in listed}
        flags[key] = {"case": "PAIR", "lowest": lowest, "highest": highest}
    return weights, flags


# ------------------------------------------------------------------------------- body and write


def _check_bindings(bindings: Mapping[str, str]) -> dict[str, str]:
    if set(bindings) != set(_BINDING_KEYS):
        raise ValueError(f"bindings must have exactly the keys {list(_BINDING_KEYS)}")
    for key in _BINDING_KEYS:
        value = bindings[key]
        if not (isinstance(value, str) and len(value) == 64 and set(value) <= _HEX):
            raise ValueError(f"bindings[{key!r}] must be a 64-character lower-case hex SHA-256")
    return {key: bindings[key] for key in _BINDING_KEYS}


def stats_table(stats: Mapping[tuple[Mark, str], FamilyStats]) -> list[dict[str, object]]:
    return [
        {
            "mark": mark_key(mark),
            "family": family,
            "prompts": s.n_prompts,
            "median_n": s.median,
            "mean_n": s.mean,
            "cap_hit_share": s.cap_hit_share,
            "eligible": s.n_prompts >= MIN_PROMPTS,
        }
        for (mark, family), s in sorted(stats.items())
    ]


def build_body(
    stats: Mapping[tuple[Mark, str], FamilyStats],
    *,
    non_empty: Mapping[int, Sequence[str]],
    mix1_body: Mapping[str, object],
    bindings: Mapping[str, str],
    provenance: Mapping[str, object],
) -> dict[str, object]:
    marks, flags = select_weights(stats, non_empty, mix1_body["marks"])  # type: ignore[arg-type]
    for key, w in marks.items():
        if abs(math.fsum(w.values()) - 1.0) > WEIGHT_TOLERANCE:
            raise ValueError(f"mark {key}: weights sum to {math.fsum(w.values())!r}, not 1")
    body: dict[str, object] = {
        "schema_version": SCHEMA,
        "marks": {k: dict(sorted(v.items())) for k, v in sorted(marks.items())},
        # Required by the loader; MIX2 has no pool shares of its own, so MIX1's are carried.
        "family_shares_pool": dict(mix1_body["family_shares_pool"]),  # type: ignore[arg-type]
        "bindings": _check_bindings(bindings),
        "mix2_provenance": {
            **dict(provenance),
            "rules_record": RULES_RECORD,
            "rules_record_sha256": SIGNED_RECORD_SHA256,
            "min_prompts": MIN_PROMPTS,
            "cases": flags,
            "stats": stats_table(stats),
        },
    }
    if "VAULT" in json.dumps(body):
        raise ValueError("MIX2 weights would carry a VAULT string (the slice reader refuses it)")
    return body


def write_mix2_weights(
    stats: Mapping[tuple[Mark, str], FamilyStats],
    *,
    non_empty: Mapping[int, Sequence[str]],
    mix1_body: Mapping[str, object],
    bindings: Mapping[str, str],
    provenance: Mapping[str, object],
    out_path: Path,
) -> str:
    """Validate and write ``mix2-weights.json`` once (canonical JSON); return its SHA-256."""
    body = build_body(
        stats,
        non_empty=non_empty,
        mix1_body=mix1_body,
        bindings=bindings,
        provenance=provenance,
    )
    return write_once(Path(out_path), _canonical(body))


# ------------------------------------------------------------------------------- campaign + CLI

E1_STAGE: Final = "E1"
PILOT_SEEDS: Final = (11,)
DEVELOPMENT_SEEDS: Final = (11, 29)
CODE_PATHS: Final = ("analysis/workload", "analysis/preregistered")


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


PILOT_CAMPAIGN_ID: Final = "nvidia-campaign-v3-pilot"
DEVELOPMENT_CAMPAIGN_ID: Final = "nvidia-campaign-v3-dev"


def _campaign_rows(
    campaign: Path, asset_root: Path, seeds: Sequence[int], *, include_lengths: bool
):
    from analysis.preregistered.campaign_rows import load_rows

    loaded = load_rows(
        campaign,
        asset_root,
        splits=["TRAIN"],
        run_filter=lambda e: e.get("stage") == E1_STAGE and int(e["replicate_seed"]) in seeds,
        include_lengths=include_lengths,
    )
    rows = [
        r
        for r in loaded.rows
        if r.generation_mode == "NATURAL_EOS"
        and r.l_bin is not None
        and (r.l_bin, r.output_tokens_max) in MIX_MARKS
    ]
    return loaded, rows


def _completed(row) -> bool:
    return row.request_status == "COMPLETED"


def prompt_refs(rows) -> list[PromptRef]:
    """Project measurement rows to :class:`PromptRef` (the output length is dropped here)."""
    return [
        PromptRef(
            run_id=r.run_id,
            seed=r.seed,
            split=r.split,
            generation_mode=r.generation_mode,
            mark=(r.l_bin, r.output_tokens_max),
            prompt_id=r.prompt_id,
            family=r.family,
            completed=_completed(r),
        )
        for r in rows
    ]


def length_rows(rows) -> list[LengthRow]:
    return [
        LengthRow(
            prompt_id=r.prompt_id,
            family=r.family,
            mark=(r.l_bin, r.output_tokens_max),
            split=r.split,
            seed=r.seed,
            output_tokens=r.output_tokens_actual,
            finish_reason=r.finish_reason,
        )
        for r in rows
        if _completed(r) and r.output_tokens_actual is not None
    ]


def _slice_inputs(slice_dir: Path):
    from paper1.nvidia_workload import load_slice_assets

    assets = load_slice_assets(Path(slice_dir))
    empty = {(f, int(t)) for f, t in assets.coverage["empty"]}
    non_empty = {
        mark[0]: tuple(f for f in SLICE_FAMILIES if (f, mark[0]) not in empty) for mark in MIX_MARKS
    }
    bindings = {
        "slice_manifest_sha256": _sha256_file(Path(slice_dir) / "slice-manifest.json"),
        "labels_sha256": assets.manifest["bindings"]["labels_sha256"],
    }
    return assets, non_empty, bindings


def _code_state(repo_root: Path) -> dict:
    from analysis.workload.provenance import code_state

    state = code_state(repo_root, CODE_PATHS)
    if state["dirty"]:
        raise RuntimeError(f"code paths {list(CODE_PATHS)} are dirty; commit before running")
    return state


def run_branch(
    *, pilot_campaign: Path, asset_root: Path, slice_dir: Path, rules_record: Path,
    repo_root: Path, out_path: Path, receipt: Path, argv: Sequence[str] = (),
) -> dict[str, object]:
    """Phase 1 (M-a): count prompts in the pilot, choose the branch, write it once.

    The rows are parsed with ``include_lengths=False``: no output length is held in memory.
    """
    from analysis.preregistered.campaign_rows import check_receipt

    check_rules_record(rules_record)
    receipt_sha = check_receipt(receipt, pilot_campaign, PILOT_CAMPAIGN_ID)
    state = _code_state(repo_root)
    _assets, non_empty, bindings = _slice_inputs(slice_dir)
    loaded, rows = _campaign_rows(pilot_campaign, asset_root, PILOT_SEEDS, include_lengths=False)
    counts = count_prompts(prompt_refs(rows))
    branch = choose_branch(counts, non_empty)
    body = {
        "schema_version": "p1a-mix2-branch-v1",
        "branch": branch,
        "min_prompts": MIN_PROMPTS,
        "counts": [
            {"mark": mark_key(m), "family": f, "prompts": n} for (m, f), n in sorted(counts.items())
        ],
        "short_cells": short_cells(counts, non_empty),
        "pilot_ledger_sha256": _sha256_file(Path(pilot_campaign) / "manifest" / "campaign-ledger.json"),
        "pilot_runs_used": loaded.used_runs,
        "pilot_runs_excluded": loaded.excluded,
        "pilot_receipt_sha256": receipt_sha,
        "asset_manifest_sha256": loaded.asset_manifest_sha256,
        "inventory_sha256": loaded.inventory_sha256,
        "argv": list(argv),
        "bindings": bindings,
        "rules_record_sha256": SIGNED_RECORD_SHA256,
        "code_state": state,
    }
    if "VAULT" in json.dumps(body):
        raise ValueError("branch record would carry a VAULT string")
    write_once(Path(out_path), _canonical(body))
    return body


def run_weights(
    *, branch_path: Path, campaign: Path, asset_root: Path, slice_dir: Path, rules_record: Path,
    repo_root: Path, out_path: Path, receipt: Path, argv: Sequence[str] = (),
) -> str:
    """Phase 2: read N from the campaign the branch names, then write ``mix2-weights.json``."""
    from analysis.preregistered.campaign_rows import check_receipt

    check_rules_record(rules_record)
    state = _code_state(repo_root)
    branch_body = json.loads(Path(branch_path).read_text(encoding="utf-8"))
    branch = branch_body.get("branch")
    if branch_body.get("rules_record_sha256") != SIGNED_RECORD_SHA256 or branch not in (PILOT, DEVELOPMENT):
        raise ValueError(f"{branch_path}: not a branch record of the signed rules")
    assets, non_empty, bindings = _slice_inputs(slice_dir)
    if branch_body.get("bindings") != bindings:
        raise ValueError("slice bindings differ from those of the branch record")
    ledger_sha = _sha256_file(Path(campaign) / "manifest" / "campaign-ledger.json")
    if branch == PILOT and ledger_sha != branch_body["pilot_ledger_sha256"]:
        raise ValueError("branch is PILOT but the campaign is not the counted pilot campaign")
    if branch == DEVELOPMENT and ledger_sha == branch_body["pilot_ledger_sha256"]:
        raise ValueError("branch is DEVELOPMENT but the pilot campaign was given")
    campaign_id = PILOT_CAMPAIGN_ID if branch == PILOT else DEVELOPMENT_CAMPAIGN_ID
    receipt_sha = check_receipt(receipt, campaign, campaign_id)
    seeds = PILOT_SEEDS if branch == PILOT else DEVELOPMENT_SEEDS
    loaded, rows = _campaign_rows(campaign, asset_root, seeds, include_lengths=True)
    stats = family_stats(length_rows(rows))
    provenance = {
        "branch": branch,
        "branch_record_sha256": _sha256_file(branch_path),
        "campaign_ledger_sha256": ledger_sha,
        "campaign_id": campaign_id,
        "receipt_sha256": receipt_sha,
        "asset_manifest_sha256": loaded.asset_manifest_sha256,
        "inventory_sha256": loaded.inventory_sha256,
        "argv": list(argv),
        "seeds": list(seeds),
        "run_ids": loaded.used_runs,
        "runs_excluded": loaded.excluded,
        "code_state": state,
    }
    return write_mix2_weights(
        stats,
        non_empty=non_empty,
        mix1_body=assets.mix1_weights,
        bindings=bindings,
        provenance=provenance,
        out_path=out_path,
    )


def main(argv: Sequence[str] | None = None) -> int:
    import argparse
    import sys

    parser = argparse.ArgumentParser(prog="python -m analysis.workload.mix2_weights")
    sub = parser.add_subparsers(dest="cmd", required=True)
    common = argparse.ArgumentParser(add_help=False)
    for flag in ("--asset-root", "--slice-dir", "--rules-record", "--repo-root", "--out", "--receipt"):
        common.add_argument(flag, type=Path, required=True)
    b = sub.add_parser("branch", parents=[common])
    b.add_argument("--pilot-campaign", type=Path, required=True)
    w = sub.add_parser("weights", parents=[common])
    w.add_argument("--branch-record", type=Path, required=True)
    w.add_argument("--campaign", type=Path, required=True)
    args = parser.parse_args(argv)
    kw = {
        "asset_root": args.asset_root,
        "slice_dir": args.slice_dir,
        "rules_record": args.rules_record,
        "repo_root": args.repo_root,
        "out_path": args.out,
        "receipt": args.receipt,
        "argv": list(argv) if argv is not None else sys.argv[1:],
    }
    try:
        if args.cmd == "branch":
            body = run_branch(pilot_campaign=args.pilot_campaign, **kw)
            print(f"branch: {body['branch']}; cells below {MIN_PROMPTS}: {body['short_cells']}")
        else:
            sha = run_weights(branch_path=args.branch_record, campaign=args.campaign, **kw)
            body = json.loads(Path(args.out).read_text(encoding="utf-8"))
            print(f"mix2-weights.json sha256 {sha}")
            for row in body["mix2_provenance"]["stats"]:
                print(json.dumps(row, sort_keys=True))
            print(json.dumps(body["mix2_provenance"]["cases"], sort_keys=True))
    except RecordMismatchError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 3
    except (ValueError, FileNotFoundError, FileExistsError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
