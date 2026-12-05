"""H1b: SCV1 and its predicted direction, written before FINAL is collected.

Rule (DR-1 H1b, ``RULE_RECORD``; sample-size record 2026-12-04 §6A.1 row H1b, §6A.4): SCV1 is the
squared coefficient of variation of S in the TRAIN CL-MIX1 k = 1 runs (cell K01, seeds 11 and 29) of
the main model, with a 95 % request-bootstrap interval. Interval entirely below 1: L1 over-predicts
the p99 at 0.92 (ē_p99 > 0); entirely above 1: L1 under-predicts it; containing 1: no direction (H1b
not applicable).

Split isolation: rows come from ``campaign_rows.load_rows`` with TRAIN only; SELECTION and FINAL are
never read and nothing is fitted. The output is written once (``write_once``) and the console shows
only the direction and the interval.
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Final

from analysis.main.uncertainty import hyndman_fan_type7_quantile
from analysis.preregistered import sealed_final

STAGE: Final = "CL-MIX1"
CELL: Final = "K01"
SEEDS: Final = (11, 29)
MODEL: Final = "main7b"
REPETITIONS = 2000
SEED_LABEL: Final = "20261013|H1b-SCV1"
RULE_RECORD: Final = "docs/decisions/2026-11-14-paper1-dr1-scope-questions-hypotheses.md"
METHOD: Final = "REQUEST_BOOTSTRAP_PERCENTILE_HF7"
WRITTEN_BEFORE_FINAL_ASSERTED_BY: Final = (
    "operator sequence of the pre-FINAL gate (sample-size record 2026-12-04 §6A.4): run between the DEV export "
    "and the FINAL collection; not proven by this code"
)
OVER, UNDER, NOT_APPLICABLE = (
    "L1_OVER_PREDICTS_P99_AT_0_92", "L1_UNDER_PREDICTS_P99_AT_0_92", "NOT_APPLICABLE",
)


def scv(values: Sequence[float]) -> float:
    """Unbiased sample variance divided by the squared mean."""
    if len(values) < 2:
        raise ValueError("SCV needs at least two values")
    mean = statistics.fmean(values)
    if mean == 0.0:
        raise ValueError("SCV is undefined for a zero mean")
    return statistics.variance(values) / (mean * mean)


def scv1_interval(service_s: Sequence[float], *, repetitions: int = REPETITIONS) -> dict[str, Any]:
    """Point SCV and the 95 % percentile interval (HF type 7) of a request bootstrap."""
    values = [float(v) for v in service_s]
    n = len(values)
    if isinstance(repetitions, bool) or not isinstance(repetitions, int) or repetitions < 1:
        raise ValueError(f"repetitions must be a positive int, got {repetitions!r}")
    point = scv(values)
    rng = random.Random(SEED_LABEL)
    draws = [scv(rng.choices(values, k=n)) for _ in range(repetitions)]
    lo = hyndman_fan_type7_quantile(draws, 0.025)
    hi = hyndman_fan_type7_quantile(draws, 0.975)
    return {"n": n, "scv1": point, "ci95": [lo, hi], "repetitions": repetitions, "method": METHOD}


def predicted_direction(ci95: Sequence[float]) -> str:
    lo, hi = float(ci95[0]), float(ci95[1])
    if hi < 1.0:
        return OVER
    if lo > 1.0:
        return UNDER
    return NOT_APPLICABLE


def h1b_from_campaign(campaign_dir: Path, asset_root: Path) -> dict[str, Any]:
    """SCV1 of the TRAIN K01 runs (seeds 11 and 29) of the main model, with its predicted direction."""
    from analysis.preregistered.campaign_rows import load_rows

    loaded = load_rows(Path(campaign_dir), Path(asset_root), splits=["TRAIN"])
    service_s: list[float] = []
    run_ids: set[str] = set()
    seeds: set[int] = set()
    for row in loaded.rows:
        if row.split != "TRAIN" or row.stage != STAGE or row.cell_id != CELL or row.seed not in SEEDS:
            continue
        if loaded.run_meta.get(row.run_id, {}).get("model_id") != MODEL:
            continue
        run_ids.add(row.run_id)
        seeds.add(row.seed)
        if row.request_status == "COMPLETED" and row.s_ms is not None:
            service_s.append(row.s_ms / 1000.0)
    if seeds != set(SEEDS):
        raise ValueError(
            f"H1b needs the TRAIN {STAGE} {CELL} runs of seeds 11 and 29 ({MODEL}); found seeds {sorted(seeds)}"
        )
    interval = scv1_interval(service_s, repetitions=REPETITIONS)
    return {
        "schema_version": "paper1-h1b-scv1-v1",
        "rule_record": RULE_RECORD,
        "stage": STAGE, "cell_id": CELL, "seeds": list(SEEDS), "model_id": MODEL, "split": "TRAIN",
        "seed_label": SEED_LABEL,
        **interval,
        "direction": predicted_direction(interval["ci95"]),
        "ledger_sha256": loaded.ledger_sha256,
        "asset_manifest_sha256": loaded.asset_manifest_sha256,
        "run_ids": sorted(run_ids),
        "written_before_final_collection": True,
        # review m-1: the claim is checkable against the FINAL collection start recorded in the ledger
        "computed_at_utc": sealed_final.utc_now(),
        "written_before_final_asserted_by": WRITTEN_BEFORE_FINAL_ASSERTED_BY,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="H1b SCV1 and its predicted direction (pre-FINAL gate).")
    parser.add_argument("--campaign-dir", type=Path, required=True)
    parser.add_argument("--asset-root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--rehearsal", action="store_true",
        help="read a rehearsal campaign (output must be under ~/paper1-results/rehearsal/)",
    )
    args = parser.parse_args(argv)
    if args.out.exists() or args.out.is_symlink():
        print(f"refusing to overwrite {args.out}", file=sys.stderr)
        return 2
    from analysis.preregistered.campaign_rows import allow_rehearsal_data, check_asset_root
    from paper1.nvidia_rehearsal import RehearsalError, analysis_guard

    try:
        analysis_guard(args.campaign_dir, rehearsal_flag=args.rehearsal, out=args.out)  # review m-5
        check_asset_root(args.campaign_dir, args.asset_root)
        if args.rehearsal:
            with allow_rehearsal_data():
                result = h1b_from_campaign(args.campaign_dir, args.asset_root)
            result["rehearsal"] = True
            result["rehearsal_note"] = "REHEARSAL_NOT_EVIDENCE: never cited, never used for any decision"
        else:
            result = h1b_from_campaign(args.campaign_dir, args.asset_root)
    except (RehearsalError, ValueError, OSError, KeyError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    from paper1.nvidia_raw_evidence import write_once

    try:
        write_once(args.out, (json.dumps(result, indent=2, sort_keys=True) + "\n").encode("utf-8"))
    except FileExistsError:
        print(f"refusing to overwrite {args.out}", file=sys.stderr)
        return 2
    print(json.dumps({"direction": result["direction"], "ci95": result["ci95"]}, sort_keys=True))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
