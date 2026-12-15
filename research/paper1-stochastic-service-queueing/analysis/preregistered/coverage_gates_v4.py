"""Coverage gates of campaign v4 on TRAIN rows (signed DR-4 section 5; DR-2 R2.6; DR-3 R3.3, R3.8,
R3.12). Checked before the freeze; a failed gate lists the pre-declared action, it never changes
data. FINAL rows are refused; SELECTION rows are refused for the TRAIN gates.

Row keys: ``split``, ``mark`` (the MIX1 mark, e.g. ``"1024x1024"``), ``prompt_id``, ``c_adm``,
``generation_mode``, ``output_tokens``, ``output_max_tokens``.

CLI (sample-size record 2026-12-04 §6A.4, item 14): ``python -m analysis.preregistered.coverage_gates_v4
--campaign-dir C --asset-root A --out R [--model-id M] [--topup-campaign-dir T] [--rehearsal]`` reads TRAIN rows only through
``campaign_rows.load_rows`` (``sealed-final/`` is never opened), writes the report once and exits 0 when
every gate passes, 1 when a gate fails and 2 on refusal.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from analysis.main.length_model import require_split
from analysis.main.service_rate import CL_LEVELS, ServiceRateEstimate

if TYPE_CHECKING:
    from analysis.preregistered.campaign_rows import CampaignRows

SCHEMA: Final = "p1-coverage-gates-v4"
# Signed uniform-cap amendment A1 (2026-11-25): one output cap for all four MIX1 marks.
MIX1_MARKS: Final = ("64x1024", "256x1024", "1024x1024", "4096x1024")
MIN_DISTINCT_PROMPTS_PER_MARK: Final = 200
MIN_ROWS_PER_C_ADM: Final = 100
K_SLOTS: Final = 16
MIN_CAP_HITS: Final = 50
MIN_NATURAL_STOPS: Final = 50
MIN_PROMPTS_PER_SLICE_CELL: Final = 64
MAX_TOP_UPS_PER_GATE_AND_CELL: Final = 1


def _natural(rows: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    return [r for r in rows if str(r.get("generation_mode", "NATURAL_EOS")) == "NATURAL_EOS"]


def distinct_prompts_gate(train: Sequence[Mapping[str, Any]]) -> dict[str, object]:
    """DR-3 R3.12: at least 200 distinct prompts per MIX1 mark in TRAIN."""
    prompts: dict[str, set[str]] = defaultdict(set)
    for row in train:
        prompts[str(row["mark"])].add(str(row["prompt_id"]))
    counts = {mark: len(prompts.get(mark, ())) for mark in MIX1_MARKS}
    failing = [m for m, c in counts.items() if c < MIN_DISTINCT_PROMPTS_PER_MARK]
    return {"gate": "DISTINCT_PROMPTS_PER_MARK", "threshold": MIN_DISTINCT_PROMPTS_PER_MARK,
            "counts": counts, "failing": failing, "passed": not failing,
            "action": "limitation stated; no top-up possible" if failing else None}


def c_adm_gate(train: Sequence[Mapping[str, Any]]) -> dict[str, object]:
    """WP5: at least 100 completed NATURAL_EOS TRAIN rows at every C_adm = 1..16 (contiguous)."""
    counts = dict.fromkeys(range(1, K_SLOTS + 1), 0)
    for row in _natural(train):
        level = int(row["c_adm"])
        if level in counts:
            counts[level] += 1
    failing = [c for c, n in counts.items() if n < MIN_ROWS_PER_C_ADM]
    return {"gate": "C_ADM_LEVELS", "threshold": MIN_ROWS_PER_C_ADM, "counts": counts,
            "failing": failing, "passed": not failing,
            "action": ("one more TRAIN seed for the OPEN-DEV cell nearest (in mean running count) "
                       "to each missing level; at most one per gate and cell") if failing else None}


def mu_precision_gate(estimate: ServiceRateEstimate) -> dict[str, object]:
    """DR-2 R2.6 (two tiers) as computed by ``estimate_mu``; top-up goes to the nearest CL-MIX1 k."""
    failing = [c + 1 for c, ok in enumerate(estimate.passes_precision) if not ok]
    top_up = {c: max(CL_LEVELS, key=lambda k: (-abs(k - c), k)) for c in failing}
    return {"gate": "MU_HAT_PRECISION", "failing": failing, "passed": not failing,
            "top_up_cl_mix1_k": top_up,
            "action": "one more TRAIN seed for the listed CL-MIX1 k (ties to the larger k)" if failing else None}


def hazard_support_gate(train: Sequence[Mapping[str, Any]]) -> dict[str, object]:
    """DR-3 R3.8: per mark, at least 50 cap hits (N = M) and 50 natural stops (N < M)."""
    caps = dict.fromkeys(MIX1_MARKS, 0)
    stops = dict.fromkeys(MIX1_MARKS, 0)
    for row in _natural(train):
        mark = str(row["mark"])
        if mark not in caps:
            continue
        if int(row["output_tokens"]) >= int(row["output_max_tokens"]):
            caps[mark] += 1
        else:
            stops[mark] += 1
    failing = [m for m in MIX1_MARKS if caps[m] < MIN_CAP_HITS or stops[m] < MIN_NATURAL_STOPS]
    return {"gate": "HAZARD_SUPPORT", "cap_hits": caps, "natural_stops": stops, "failing": failing,
            "passed": not failing,
            "action": "limitation of the N model stated for the mark; no data added" if failing else None}


def slice_cell_gate(prompts_by_cell: Mapping[tuple[str, str], int]) -> dict[str, object]:
    """DR-3 R3.3 floor: at least 64 prompts per (L bin, split) slice cell (design metadata)."""
    failing = sorted(f"{b}|{s}" for (b, s), n in prompts_by_cell.items() if n < MIN_PROMPTS_PER_SLICE_CELL)
    return {"gate": "SLICE_CELL_FLOOR", "threshold": MIN_PROMPTS_PER_SLICE_CELL,
            "counts": {f"{b}|{s}": n for (b, s), n in sorted(prompts_by_cell.items())},
            "failing": failing, "passed": not failing,
            "action": "limitation stated" if failing else None}


def coverage_report(
    train: Sequence[Mapping[str, Any]], *, mu_estimate: ServiceRateEstimate | None = None,
    prompts_by_cell: Mapping[tuple[str, str], int] | None = None,
) -> dict[str, object]:
    if not train:
        raise ValueError("train records must not be empty")
    require_split(train, "TRAIN", caller="coverage_report")
    gates = [distinct_prompts_gate(train), c_adm_gate(train), hazard_support_gate(train)]
    if mu_estimate is not None:
        gates.append(mu_precision_gate(mu_estimate))
    if prompts_by_cell is not None:
        gates.append(slice_cell_gate(prompts_by_cell))
    return {"schema": SCHEMA, "split": "TRAIN", "max_top_ups_per_gate_and_cell": MAX_TOP_UPS_PER_GATE_AND_CELL,
            "gates": gates, "all_passed": all(g["passed"] for g in gates)}


COVERAGE_L_BINS: Final = (64, 256, 1024, 4096)


def coverage_rows(
    loaded: CampaignRows, *, model_id: str = "main7b", with_stage: bool = False
) -> list[dict[str, object]]:
    """v4 row adapter: completed TRAIN rows of ``model_id`` with a MIX1 L bin and a recorded ``C_adm``.

    ``with_stage=True`` adds the row's ``stage`` (G3 support on the winning kernel's fit rows,
    WP5 F3); the default output is unchanged.
    """
    out: list[dict[str, object]] = []
    for row in loaded.rows:
        if row.split != "TRAIN" or row.request_status != "COMPLETED" or row.c_adm is None:
            continue
        if row.l_bin not in COVERAGE_L_BINS:
            continue
        if loaded.run_meta.get(row.run_id, {}).get("model_id") != model_id:
            continue
        entry: dict[str, object] = {
            "split": row.split,
            "mark": f"{row.l_bin}x{row.output_tokens_max}",
            "prompt_id": row.prompt_id,
            "c_adm": row.c_adm,
            "generation_mode": row.generation_mode,
            "output_tokens": row.output_tokens_actual,
            "output_max_tokens": row.output_tokens_max,
        }
        if with_stage:
            entry["stage"] = row.stage
        out.append(entry)
    return out


def build_coverage_report(campaign_dir: Path, asset_root: Path, *, model_id: str = "main7b",
                          topup_campaign_dir: Path | None = None) -> dict[str, object]:
    """The coverage report of a campaign tree's TRAIN rows (FINAL and SELECTION are never read).

    With ``topup_campaign_dir`` (reviewer ruling 2026-12-09 Q41; DR-4 §5) the COMPLETE seed-113 TRAIN runs of the
    self-qualified top-up campaign (``pipeline_v4.topup_loaded_v4``, the shared eligibility check) join the model's
    TRAIN rows; the gates are those of the pooled rows and ``topup`` reports the campaign, the runs with the gate and
    cell each was collected for, and each gate before and after the top-up. Without it the output is unchanged."""
    from analysis.preregistered.campaign_rows import load_rows

    loaded = load_rows(Path(campaign_dir), Path(asset_root), splits=["TRAIN"])
    rows = coverage_rows(loaded, model_id=model_id)
    topup: dict[str, object] | None = None
    if topup_campaign_dir is not None:
        from analysis.main.pipeline_v4 import TOPUP_KEY, topup_gate_changes, topup_loaded_v4

        top_loaded, block = topup_loaded_v4(Path(topup_campaign_dir), model_id)
        top_rows = coverage_rows(top_loaded, model_id=model_id)
        before = coverage_report(rows)
        rows = [*rows, *top_rows]
        topup = {**block, "before_topup": {"gates": before["gates"], "all_passed": before["all_passed"],
                                           "rows_used": len(rows) - len(top_rows)},
                 "rows_used_topup": len(top_rows)}
    report = coverage_report(rows)
    report.update({
        "ledger_sha256": loaded.ledger_sha256,
        "asset_manifest_sha256": loaded.asset_manifest_sha256,
        "model_id": model_id,
        "rows_used": len(rows),
    })
    if topup is not None:
        topup["gate_changes"] = topup_gate_changes(topup["before_topup"]["gates"], report["gates"])  # type: ignore[index]
        report[TOPUP_KEY] = topup
    return report


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Coverage gates of campaign v4 on TRAIN rows (pre-FINAL gate).")
    parser.add_argument("--campaign-dir", type=Path, required=True)
    parser.add_argument("--asset-root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--model-id", default="main7b")
    parser.add_argument("--topup-campaign-dir", type=Path, default=None,
                        help="the DR-4 §5 top-up campaign whose COMPLETE TRAIN runs join (reviewer ruling 2026-12-09 Q41)")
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
    from analysis.preregistered.campaign_rows import (
        AssetRootMismatchError,
        allow_rehearsal_data,
        check_asset_root,
    )
    from paper1.nvidia_rehearsal import RehearsalError, analysis_guard

    try:
        analysis_guard(args.campaign_dir, rehearsal_flag=args.rehearsal, out=args.out)
        check_asset_root(args.campaign_dir, args.asset_root)
        if args.topup_campaign_dir is not None:
            analysis_guard(args.topup_campaign_dir, rehearsal_flag=args.rehearsal, out=args.out)
    except (RehearsalError, AssetRootMismatchError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    # a load or integrity refusal after the guards is exit 2, never a gate failure (review I-2)
    try:
        if args.rehearsal:
            with allow_rehearsal_data():
                report = build_coverage_report(args.campaign_dir, args.asset_root, model_id=args.model_id,
                                               topup_campaign_dir=args.topup_campaign_dir)
        else:
            report = build_coverage_report(args.campaign_dir, args.asset_root, model_id=args.model_id,
                                           topup_campaign_dir=args.topup_campaign_dir)
    except (ValueError, OSError, KeyError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    if args.rehearsal:
        report["rehearsal"] = True
        report["rehearsal_note"] = "REHEARSAL_NOT_EVIDENCE: never cited, never used for any decision"
    from paper1.nvidia_raw_evidence import write_once

    try:
        write_once(args.out, (json.dumps(report, indent=2, sort_keys=True) + "\n").encode("utf-8"))
    except FileExistsError:
        print(f"refusing to overwrite {args.out}", file=sys.stderr)
        return 2
    gates: list[dict[str, Any]] = list(report["gates"])  # type: ignore[call-overload]
    print(json.dumps({"out": str(args.out), "all_passed": report["all_passed"], "rows_used": report["rows_used"],
                      "failing_gates": [g["gate"] for g in gates if not g["passed"]]}, sort_keys=True))
    return 0 if report["all_passed"] else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
