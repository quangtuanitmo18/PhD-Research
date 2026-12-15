"""H1b: SCV1 and its predicted direction, written before FINAL is collected.

Rule (DR-1 H1b, ``RULE_RECORD``; sample-size record 2026-12-04 §6A.1 row H1b, §6A.4): SCV1 is the
squared coefficient of variation of S in the TRAIN CL-MIX1 k = 1 runs (cell K01, seeds 11 and 29) of
the main model, with a 95 % request-bootstrap interval. Interval entirely below 1: L1 over-predicts
the p99 at 0.92 (ē_p99 > 0); entirely above 1: L1 under-predicts it; containing 1: no direction (H1b
not applicable).

Prompt-cluster sensitivity (record 2 of 2026-12-07 §5.1, §5.2): the request interval is conditional on the
fixed TRAIN prompt set (seeds 11 and 29 serve largely the same prompts). ``scv1_cluster_interval``
resamples prompt_id clusters whole (every row of a drawn prompt, from both seeds) and is reported beside
the request interval as a descriptive sensitivity; it never decides H1b and never replaces ``ci95``.

Split isolation: rows come from ``campaign_rows.load_rows`` with TRAIN only; SELECTION and FINAL are
never read and nothing is fitted. The output is written once (``write_once``) and the console shows
only the direction and the interval.

A lost K01 run (reviewer round-19 ruling item 66, Category A; a reading of DR-1 H1b with a missing input): when one
(or both) of the two K01 runs is not COMPLETE in the DEV ledger and has no run-limits L5 rerun still due (PARTIAL or FAILED,
``nvidia_replacement.l5_rerun_still_due`` false), the report has status ``NOT_EVALUATED`` with the reason and the run
id; SCV1 is never computed on other data (no top-up rows, no third seed; rule Q41 does not apply to H1b). ``freeze``
accepts that report, writes no prediction, and H1b is NOT_EVALUATED at ``evaluate``. A run not yet run, or one whose
L5 rerun is still due, is refused (DEV is not complete), as is a seed with no ledger entry.
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
from collections.abc import Mapping, Sequence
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
# the report schema (= analysis.main.pipeline_v4.H1B_REPORT_SCHEMA, which freeze --pre-final-gate accepts)
SCHEMA_VERSION: Final = "paper1-h1b-scv1-v1"
CLUSTER_METHOD: Final = "PROMPT_CLUSTER_BOOTSTRAP_PERCENTILE_HF7"
CLUSTER_SEED_LABEL: Final = "20261013|H1b-SCV1-prompt-cluster"
CLUSTER_RECORD: Final = "docs/decisions/2026-12-07-paper1-pre-dev-analysis-amendment.md §5.2"
WRITTEN_BEFORE_FINAL_ASSERTED_BY: Final = (
    "operator sequence of the pre-FINAL gate (sample-size record 2026-12-04 §6A.4): run between the DEV export "
    "and the FINAL collection; not proven by this code"
)
OVER, UNDER, NOT_APPLICABLE = (
    "L1_OVER_PREDICTS_P99_AT_0_92", "L1_UNDER_PREDICTS_P99_AT_0_92", "NOT_APPLICABLE",
)
# reviewer round-19 ruling item 66: one K01 run lost (not COMPLETE, no L5 rerun still due)
NOT_EVALUATED: Final = "NOT_EVALUATED"
K01_RUN_LOST: Final = "H1B_K01_RUN_LOST"
LOST_STATUSES: Final = ("PARTIAL", "FAILED")  # = wp5_gates.G2_LOST_STATUSES (a run ended without being COMPLETE)
NOT_EVALUATED_RULE: Final = (
    "reviewer round-19 ruling item 66 (Category A): a reading of DR-1 H1b with a missing input; SCV1 is not computed "
    "on other data; freeze records no prediction; H1b is NOT_EVALUATED at evaluate"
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


def scv1_cluster_interval(
    prompt_ids: Sequence[str], service_s: Sequence[float], *, repetitions: int = REPETITIONS
) -> dict[str, Any]:
    """Point SCV and the 95 % percentile interval (HF type 7) of a prompt-cluster bootstrap.

    Rows are grouped by prompt_id; each repetition draws as many clusters as there are prompts, with
    replacement, and keeps every row of each drawn cluster. Descriptive only (record 2 §5.2): it is
    reported beside the request interval and does not decide H1b.
    """
    if len(prompt_ids) != len(service_s):
        raise ValueError("prompt_ids and service_s must have the same length")
    if isinstance(repetitions, bool) or not isinstance(repetitions, int) or repetitions < 1:
        raise ValueError(f"repetitions must be a positive int, got {repetitions!r}")
    grouped: dict[str, list[float]] = {}
    for pid, value in zip(prompt_ids, service_s, strict=True):
        grouped.setdefault(str(pid), []).append(float(value))
    if len(grouped) < 2:
        raise ValueError("the prompt-cluster bootstrap needs at least two prompt clusters")
    # sorted ids and sorted rows: the result does not depend on the row order of the input
    clusters = [sorted(grouped[pid]) for pid in sorted(grouped)]
    values = [v for cluster in clusters for v in cluster]
    point = scv(values)
    rng = random.Random(CLUSTER_SEED_LABEL)
    k = len(clusters)
    draws = [
        scv([v for cluster in rng.choices(clusters, k=k) for v in cluster]) for _ in range(repetitions)
    ]
    lo = hyndman_fan_type7_quantile(draws, 0.025)
    hi = hyndman_fan_type7_quantile(draws, 0.975)
    return {
        "n": len(values), "clusters": k, "scv1": point, "ci95": [lo, hi], "repetitions": repetitions,
        "method": CLUSTER_METHOD, "seed_label": CLUSTER_SEED_LABEL, "decides_h1b": False,
        "record": CLUSTER_RECORD,
    }


def predicted_direction(ci95: Sequence[float]) -> str:
    lo, hi = float(ci95[0]), float(ci95[1])
    if hi < 1.0:
        return OVER
    if lo > 1.0:
        return UNDER
    return NOT_APPLICABLE


def _k01_ledger_entries(campaign_dir: Path, seed: int) -> list[tuple[str, Mapping[str, Any]]]:
    """(run id, ledger entry) of the main model's TRAIN CL-MIX1 K01 runs of ``seed`` (the v4 run id names the stage
    and the cell, ``<campaign>-<model>-CL-MIX1-K01-<mode>-seed<n>``; the ledger has no cell field)."""
    ledger = json.loads((Path(campaign_dir) / "manifest" / "campaign-ledger.json").read_text(encoding="utf-8"))
    runs = ledger.get("runs") if isinstance(ledger, dict) else None
    if not isinstance(runs, dict):
        raise ValueError("H1b: the DEV ledger has no runs")  # noqa: TRY004 (malformed file)
    return sorted(
        (str(rid), e) for rid, e in runs.items()
        if isinstance(e, Mapping) and e.get("model_id") == MODEL and e.get("stage") == STAGE
        and str(e.get("split")).upper() == "TRAIN" and e.get("replicate_seed") == seed
        and f"-{STAGE}-{CELL}-" in str(rid))


def _lost_k01_runs(campaign_dir: Path, missing: Sequence[int]) -> list[dict[str, Any]]:
    """The lost K01 run of each seed in ``missing`` (no COMPLETE rows loaded): PARTIAL or FAILED with no L5 rerun
    still due. Anything else refuses (a seed with no ledger entry, a run not yet run, a rerun still due, a COMPLETE
    run whose rows were not loaded)."""
    from paper1.nvidia_replacement import l5_rerun_still_due

    out: list[dict[str, Any]] = []
    for seed in missing:
        entries = _k01_ledger_entries(campaign_dir, seed)
        if len(entries) != 1:
            raise ValueError(
                f"H1b needs the TRAIN {STAGE} {CELL} runs of seeds 11 and 29 ({MODEL}); seed {seed} has "
                f"{len(entries)} K01 ledger entr{'y' if len(entries) == 1 else 'ies'}")
        rid, entry = entries[0]
        status = entry.get("status")
        if status not in LOST_STATUSES or l5_rerun_still_due(entry):
            why = "an L5 rerun is still due" if l5_rerun_still_due(entry) else f"ledger status {status!r}"
            raise ValueError(
                f"H1b: the K01 run {rid} (seed {seed}) has no rows and is not lost ({why}); DEV is not complete")
        out.append({"run_id": rid, "seed": seed, "ledger_status": status, "ledger_reason": entry.get("reason")})
    return out


def h1b_from_campaign(campaign_dir: Path, asset_root: Path) -> dict[str, Any]:
    """SCV1 of the TRAIN K01 runs (seeds 11 and 29) of the main model, with its predicted direction; or, with one of
    the two runs lost, a NOT_EVALUATED report naming it (reviewer round-19 ruling item 66)."""
    from analysis.preregistered.campaign_rows import load_rows

    loaded = load_rows(Path(campaign_dir), Path(asset_root), splits=["TRAIN"])
    service_s: list[float] = []
    prompt_ids: list[str] = []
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
            prompt_ids.append(row.prompt_id)
    if seeds != set(SEEDS):
        lost = _lost_k01_runs(Path(campaign_dir), [s for s in SEEDS if s not in seeds])
        named = "; ".join(f"{e['run_id']} (seed {e['seed']}) is {e['ledger_status']} ({e['ledger_reason']})"
                          for e in lost)
        return {
            "schema_version": SCHEMA_VERSION,
            "rule_record": RULE_RECORD,
            "stage": STAGE, "cell_id": CELL, "seeds": list(SEEDS), "model_id": MODEL, "split": "TRAIN",
            "status": NOT_EVALUATED,
            "reason": (f"{K01_RUN_LOST}: the K01 run {named}, with no L5 rerun still due; SCV1 is not computed on "
                       "other data"),
            "lost_runs": lost,
            "not_evaluated_rule": NOT_EVALUATED_RULE,
            "ledger_sha256": loaded.ledger_sha256,
            "asset_manifest_sha256": loaded.asset_manifest_sha256,
            "run_ids": sorted(run_ids),
            "written_before_final_collection": True,
            "computed_at_utc": sealed_final.utc_now(),
            "written_before_final_asserted_by": WRITTEN_BEFORE_FINAL_ASSERTED_BY,
        }
    interval = scv1_interval(service_s, repetitions=REPETITIONS)
    return {
        "schema_version": SCHEMA_VERSION,
        "rule_record": RULE_RECORD,
        "stage": STAGE, "cell_id": CELL, "seeds": list(SEEDS), "model_id": MODEL, "split": "TRAIN",
        "seed_label": SEED_LABEL,
        **interval,
        "direction": predicted_direction(interval["ci95"]),
        # record 2 of 2026-12-07 §5.2: descriptive, beside the request interval; never decides H1b
        "prompt_cluster_sensitivity": scv1_cluster_interval(prompt_ids, service_s, repetitions=REPETITIONS),
        "ledger_sha256": loaded.ledger_sha256,
        "asset_manifest_sha256": loaded.asset_manifest_sha256,
        "run_ids": sorted(run_ids),
        "written_before_final_collection": True,
        # review m-1: the claim is checkable against the FINAL collection start recorded in the ledger
        "computed_at_utc": sealed_final.utc_now(),
        "written_before_final_asserted_by": WRITTEN_BEFORE_FINAL_ASSERTED_BY,
    }


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="H1b SCV1 and its predicted direction (pre-FINAL gate).")
    parser.add_argument("--campaign-dir", type=Path, required=True)
    parser.add_argument("--asset-root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--rehearsal", action="store_true",
        help="read a rehearsal campaign (output must be under ~/paper1-results/rehearsal/)",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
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
    if result.get("status") == NOT_EVALUATED:
        print(json.dumps({"status": NOT_EVALUATED, "reason": result["reason"]}, sort_keys=True))
        return 0
    print(json.dumps({"direction": result["direction"], "ci95": result["ci95"]}, sort_keys=True))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
