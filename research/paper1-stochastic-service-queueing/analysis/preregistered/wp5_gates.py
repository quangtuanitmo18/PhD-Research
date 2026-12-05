"""WP5 Q1-state qualification gates from DEV data (signed WP5 record ``WP5_RECORD`` §3; sample-size record
2026-12-04 §6A.4, item 14).

- **G2 (K semantics)** from the admission traces of the OPEN-DEV runs of the main model (TRAIN and
  SELECTION): (a) the running set never exceeds the configured ceiling ``K_CONFIGURED``; (b) the pooled
  fraction of scheduler decisions that leave a request waiting while fewer than K requests run is at most
  ``DELTA_BLK``, else K is estimated as the largest running set seen and the record is re-signed; (c) per
  cell, the fraction of attempts with a preemption is at most ``DELTA_PRE``, else the cell is out of scope.
- **G3 support** (rule F3): the largest c such that every level 1..c has at least ``N_MIN`` completed
  NATURAL_EOS TRAIN rows (the rows of ``coverage_gates_v4.coverage_rows``).

- **G1-G7 entry point** (``main``): G2 and G3 support from DEV data as above; G5 from the SELECTION
  adequacy report (``g5_from_selection_report``); G1, the G3 dry run, G4, G6 and G7 from attested gate
  files (``attested_gate``). ``wp5_decision`` applies WP5 §4 and never sets ``FROZEN_WP5``: an eligible
  contract is frozen only after the record is re-signed with values.

Thresholds are the signed values (WP5 record §3, chosen 2026-11-11); nothing here changes them. Rows are
read through ``campaign_rows.load_rows`` with TRAIN and SELECTION only; ``sealed-final/`` is never opened
and nothing is fitted. Gate outcomes are one of ``PASS``, ``FAIL``, ``INCONCLUSIVE``, ``NOT_EVALUATED``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any, Final

WP5_RECORD: Final = "docs/decisions/2026-11-11-paper1-wp5-q1-state-contract.md"
N_MIN: Final = 100
DELTA_BLK: Final = 0.05
DELTA_PRE: Final = 0.01
K_CONFIGURED: Final = 16
PASS, FAIL, INCONCLUSIVE, NOT_EVALUATED = "PASS", "FAIL", "INCONCLUSIVE", "NOT_EVALUATED"
OUTCOMES: Final = (PASS, FAIL, INCONCLUSIVE, NOT_EVALUATED)
OPEN_DEV_STAGE: Final = "OPEN-DEV"
MAIN_MODEL: Final = "main7b"
# WP5 §3 G2: "all DEV open-loop cells (RHO040/075/092, seeds 11/29/47/61/79)"; a missing one leaves G2
# NOT_EVALUATED (review m-4). Extra seeds (top-ups) are included.
G2_EXPECTED_CELLS: Final = ("RHO040", "RHO075", "RHO092")
G2_EXPECTED_SEEDS: Final = (11, 29, 47, 61, 79)
_JOIN_WAITING: Final = frozenset({"QUEUED", "PREEMPTED"})
_LEAVE_WAITING: Final = frozenset({"FIRST_SCHEDULED", "READMITTED", "COMPLETED", "CANCELLED", "FAILED"})


def k_semantics(
    events: Sequence[Mapping[str, Any]], *, initial_running_ids: Collection[str] = (), k: int = K_CONFIGURED,
) -> dict[str, int]:
    """Scheduler decisions, blocked decisions and the largest running set of one admission trace.

    WP5 §3 G2 (b) counts **scheduler decisions** (fix round 1, ruling C-1): a decision is one non-null
    ``decision_id``. The collector sets it on the FIRST_SCHEDULED / READMITTED events of one scheduling
    step (``src/paper1/vllm_admission.py`` ``record_schedule_decision``); QUEUED (enqueue), PREEMPTED and
    terminal events carry ``None`` and are not decisions. The events of one decision need not be
    consecutive (another thread's QUEUED may fall between them); the decision is evaluated at its last
    event, with the running set of that event. The waiting set, replayed over every event in trace order,
    gains QUEUED and PREEMPTED ids and loses FIRST_SCHEDULED, READMITTED, COMPLETED, CANCELLED and FAILED
    ids. A decision is blocked when, after it, a request waits while fewer than ``k`` run. The initial
    running set counts toward ``max_running``.

    Limitation (from the collector): a scheduling step that admits nothing writes no event, so it cannot be
    counted; the blocked fraction is over the steps that admitted at least one request.
    """
    last_index: dict[str, int] = {}
    previous: int | None = None
    for i, event in enumerate(events):
        t_ns = event.get("monotonic_ns")
        if isinstance(t_ns, bool) or not isinstance(t_ns, int):
            raise ValueError(f"event {i}: monotonic_ns must be an int, got {t_ns!r}")  # noqa: TRY004 (malformed trace)
        if previous is not None and t_ns < previous:
            raise ValueError(f"event {i}: monotonic_ns goes backwards")
        previous = t_ns
        if event.get("event_kind") == "QUEUED" and event.get("engine_request_id") is None:
            raise ValueError(f"event {i}: QUEUED event without engine_request_id")
        running = event.get("running_ids")
        if not isinstance(running, Sequence) or isinstance(running, str):
            raise ValueError(f"event {i}: running_ids must be a list")  # noqa: TRY004 (malformed trace)
        decision_id = event.get("decision_id")
        if decision_id is not None:
            last_index[str(decision_id)] = i
    closing = set(last_index.values())
    waiting: set[str] = set()
    max_running = len(set(initial_running_ids))
    blocked = 0
    for i, event in enumerate(events):
        kind = event.get("event_kind")
        rid = event.get("engine_request_id")
        if kind in _JOIN_WAITING:
            waiting.add(str(rid))
        elif kind in _LEAVE_WAITING and rid is not None:
            waiting.discard(str(rid))
        if i in closing:
            running_count = len(set(event["running_ids"]))
            max_running = max(max_running, running_count)
            if waiting and running_count < k:
                blocked += 1
    return {"decisions": len(last_index), "blocked_decisions": blocked, "max_running": max_running}


def g2_k_semantics(cells: Mapping[str, Sequence[Mapping[str, int]]]) -> dict[str, Any]:
    """WP5 G2 (a)-(c) on per-run summaries grouped by cell."""
    runs = [r for cell_runs in cells.values() for r in cell_runs]
    decisions = sum(int(r["decisions"]) for r in runs)
    blocked = sum(int(r["blocked_decisions"]) for r in runs)
    max_running = max((int(r["max_running"]) for r in runs), default=None)
    preempted_fraction: dict[str, float | None] = {}
    for cell, cell_runs in sorted(cells.items()):
        attempts = sum(int(r["attempts"]) for r in cell_runs)
        pre = sum(int(r["preempted_attempts"]) for r in cell_runs)
        preempted_fraction[cell] = pre / attempts if attempts else None
    base = {"thresholds": {"k_configured": K_CONFIGURED, "delta_blk": DELTA_BLK, "delta_pre": DELTA_PRE},
            "decisions": decisions, "blocked_decisions": blocked, "max_running": max_running,
            "preempted_fraction_by_cell": preempted_fraction, "record": WP5_RECORD}
    if max_running is None or decisions == 0 or any(v is None for v in preempted_fraction.values()):
        return {**base, "outcome": NOT_EVALUATED, "k_origin": None, "K": None, "resign_required": None,
                "blocked_fraction": None, "out_of_scope_cells": [],
                "reason": "no OPEN-DEV decisions or attempts to evaluate"}
    a_holds = max_running <= K_CONFIGURED
    blocked_fraction = blocked / decisions
    configured = blocked_fraction <= DELTA_BLK
    out_of_scope = [c for c, f in preempted_fraction.items() if f is not None and f > DELTA_PRE]
    return {
        **base,
        "outcome": PASS if a_holds else FAIL,
        "a_running_within_ceiling": a_holds,
        "blocked_fraction": blocked_fraction,
        "k_origin": "CONFIGURED" if configured else "ESTIMATED",
        "K": K_CONFIGURED if configured else max_running,
        "resign_required": not configured,
        "out_of_scope_cells": out_of_scope,
    }


G3_SUPPORT_BASIS: Final = "ALL_MIX1_TRAIN_ROWS_PROVISIONAL"
G3_SUPPORT_ROWS: Final = (
    "all completed NATURAL_EOS TRAIN rows of main7b with an L bin in {64, 256, 1024, 4096} and a recorded C_adm"
)
G3_SUPPORT_NOTE: Final = (
    "provisional upper bound: WP5 F3 is computed on the rows actually used to fit the SELECTION-winning "
    "admission-online kernel, which does not exist at the pre-FINAL gate; F3 is recomputed on those rows at "
    "the re-sign (review I-3)"
)


def g3_support(train_rows: Sequence[Mapping[str, Any]], *, k: int = K_CONFIGURED) -> dict[str, Any]:
    """Rule F3: the largest c <= ``k`` with at least ``N_MIN`` completed NATURAL_EOS TRAIN rows at every level 1..c.

    A row without ``generation_mode`` is excluded. The value is labelled provisional (``G3_SUPPORT_NOTE``).
    """
    counts: dict[int, int] = dict.fromkeys(range(1, K_CONFIGURED + 1), 0)
    for row in train_rows:
        if row.get("generation_mode") != "NATURAL_EOS" or row.get("c_adm") is None:
            continue
        level = int(row["c_adm"])
        counts[level] = counts.get(level, 0) + 1
    supported = 0
    while supported < k and counts.get(supported + 1, 0) >= N_MIN:
        supported += 1
    return {"max_supported_c_adm": supported, "counts": dict(sorted(counts.items())), "n_min": N_MIN,
            "k_cap": k, "rule": "WP5 record F3 (contiguous coverage, at most K)",
            "support_basis": G3_SUPPORT_BASIS, "provisional": True, "rows": G3_SUPPORT_ROWS,
            "note": G3_SUPPORT_NOTE}


def dev_wp5_inputs(campaign_dir: Path, asset_root: Path) -> dict[str, Any]:
    """G2 from the main model's OPEN-DEV traces (TRAIN and SELECTION) and G3 support from TRAIN rows."""
    from analysis.preregistered.campaign_rows import load_rows
    from analysis.preregistered.coverage_gates_v4 import coverage_rows
    from analysis.preregistered.raw_bundle_fields_v4 import read_raw_fields

    campaign_dir, asset_root = Path(campaign_dir), Path(asset_root)
    loaded = load_rows(campaign_dir, asset_root, splits=["TRAIN", "SELECTION"])
    raws = read_raw_fields(campaign_dir, loaded)
    split_of = {row.run_id: row.split for row in loaded.rows}
    seed_of = {row.run_id: row.seed for row in loaded.rows}
    cells: dict[str, list[dict[str, int]]] = {}
    runs: dict[str, dict[str, Any]] = {}
    rejected: list[dict[str, str]] = []
    for run_id in loaded.used_runs:
        meta = loaded.run_meta[run_id]
        if meta.get("stage") != OPEN_DEV_STAGE or meta.get("model_id") != MAIN_MODEL:
            continue
        raw = raws[run_id]
        if raw.trace_events is None:
            rejected.append({"run_id": run_id, "reason": raw.trace_problem or "no admission trace"})
            continue
        if raw.preempted_rows is None:
            rejected.append({"run_id": run_id, "reason": "a request row has no preemption_count"})
            continue
        try:
            summary = k_semantics(raw.trace_events, initial_running_ids=raw.initial_running_ids)
        except ValueError as exc:
            rejected.append({"run_id": run_id, "reason": f"admission trace: {exc}"})
            continue
        entry = {**summary, "attempts": raw.request_rows, "preempted_attempts": raw.preempted_rows}
        cell = str(meta.get("cell_id"))
        cells.setdefault(cell, []).append(entry)
        runs[run_id] = {"cell_id": cell, "split": split_of.get(run_id), "seed": seed_of.get(run_id), **entry}
    g2 = g2_k_semantics(cells)
    present = {(r["cell_id"], r["seed"]) for r in runs.values()}
    missing = [f"{c}|{s}" for c in G2_EXPECTED_CELLS for s in G2_EXPECTED_SEEDS if (c, s) not in present]
    if rejected:
        g2 = {**g2, "outcome": NOT_EVALUATED, "reason": "an OPEN-DEV run could not be evaluated"}
    elif missing:
        g2 = {**g2, "outcome": NOT_EVALUATED, "reason": "an expected OPEN-DEV cell/seed is not evaluated (WP5 §3 G2)"}
    g2["runs"] = runs
    g2["rejected_runs"] = rejected
    g2["missing_cells_or_seeds"] = missing
    g2["excluded_runs"] = list(loaded.excluded)
    train = coverage_rows(loaded, model_id=MAIN_MODEL)
    k_cap = g2["K"] if isinstance(g2.get("K"), int) and not isinstance(g2.get("K"), bool) else K_CONFIGURED
    return {
        "g2": g2,
        "g3_support": g3_support(train, k=k_cap),
        "ledger_sha256": loaded.ledger_sha256,
        "asset_manifest_sha256": loaded.asset_manifest_sha256,
    }


# --- G1-G7 evaluation entry point and the §4 decision (WP5 record §3-§4; item 14) -------------

GATES: Final = ("G1", "G2", "G3", "G4", "G5", "G6", "G7")
# attested files name their gate; the G3 dry-run file names "G3" (its support part comes from DEV rows)
ATTESTED_GATES: Final = ("G1", "G3", "G4", "G6", "G7")
G5_ABSTRACTION: Final = "Q1-state"
G5_OUTCOME_OF_DECISION: Final = {
    "ADEQUATE_IN_DECLARED_REGION": PASS,
    "NOT_ADEQUATE": FAIL,
    "INCONCLUSIVE": INCONCLUSIVE,
    "DIAGNOSTIC_ONLY_NOT_PREDICTIVE": NOT_EVALUATED,
}
G5_NOTE: Final = (
    "outcome read from the report whose SHA-256 was given; the full statistical re-verification is done at "
    "the freeze with analysis.main.evaluate.verify_selection_adequacy_report"
)
INCOMPLETE: Final = "INCOMPLETE"
UNSUPPORTED_SUPPORT_OR_TELEMETRY: Final = "UNSUPPORTED_SUPPORT_OR_TELEMETRY"
UNSUPPORTED_G5_FAIL: Final = "UNSUPPORTED_G5_FAIL_OPEN_MODEL_B_GATE_RECORD"
NOT_FROZEN_G5_INCONCLUSIVE: Final = "NOT_FROZEN_G5_INCONCLUSIVE"
NOT_FROZEN_G6: Final = "NOT_FROZEN_G6"
NOT_FROZEN_G4_OR_G7: Final = "NOT_FROZEN_G4_OR_G7"
NOT_FROZEN_GATE_INCONCLUSIVE: Final = "NOT_FROZEN_GATE_INCONCLUSIVE"
ELIGIBLE: Final = "ELIGIBLE_FOR_FROZEN_WP5_AFTER_RESIGN"
_ACTIONS: Final = {
    INCOMPLETE: "evaluate the missing gates; no decision before every gate has an outcome",
    UNSUPPORTED_SUPPORT_OR_TELEMETRY: (
        "status stays UNSUPPORTED; Q1-serial remains the baseline; the failing gate is reported as a limitation of "
        "measurement or support, not as evidence against request-level modelling; the Model B gate is not "
        "evaluated on this basis (WP5 record §4)"
    ),
    UNSUPPORTED_G5_FAIL: (
        "status stays UNSUPPORTED for FINAL; with G1-G3 passing, open a separate Model B gate record (design §16) "
        "with the pre-declared primary improvement metric, on a G5 FAIL on repeated seeds or adjacent regimes "
        "(WP5 record §4)"
    ),
    NOT_FROZEN_G5_INCONCLUSIVE: (
        "not frozen. Sample-size record 2026-12-04 6D.2 c and 6D.12 item 4: one additional OPEN-DEV collection "
        "(new seeds, same cells; seeds and amendment written before DEV) only on the same pod, after FINAL and S6, "
        "before the pod is released, with FINAL still sealed; never on another host; it must fit inside the "
        "whole-rental cap of 174.6 h (rental hours so far + 8.2 h + the export reserve); the pod waits at most 2 h "
        "after S6 for a G5 outcome in progress; otherwise M3 stays descriptive and H2 is reported as not tested. "
        "FINAL is never used to resolve G5"
    ),
    NOT_FROZEN_G6: "not frozen; investigate finite-window and drift semantics; report (WP5 record §4)",
    NOT_FROZEN_G4_OR_G7: "not frozen; G4 (reduction) or G7 (blocking records) must pass before the freeze",
    NOT_FROZEN_GATE_INCONCLUSIVE: (
        "not frozen; a gate other than G5 is INCONCLUSIVE; a G5 FAIL or INCONCLUSIVE is read only with G1-G3 "
        "passing (WP5 record §4); report it"
    ),
    ELIGIBLE: (
        "eligible only: fill F2-F5, F11, F15, F16, compute F17, and re-sign the WP5 record with the values and the "
        "code commit; status becomes FROZEN_WP5 only through that re-sign, never here"
    ),
}


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def g5_from_selection_report(report_path: Path, expected_sha256: str) -> dict[str, Any]:
    """G5 from a SELECTION adequacy report of the Q1-state pipeline, bound by its SHA-256."""
    path = Path(report_path)
    data = path.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    if sha != expected_sha256:
        raise ValueError(f"{path}: SHA-256 {sha} does not match the expected {expected_sha256}")
    report = json.loads(data)
    if not isinstance(report, Mapping):
        raise ValueError(f"{path}: not a JSON object")  # noqa: TRY004 (malformed file)
    if report.get("pipeline_abstraction") != G5_ABSTRACTION:
        raise ValueError(f"{path}: pipeline_abstraction {report.get('pipeline_abstraction')!r}, expected 'Q1-state'")
    decision = report.get("adequacy_decision")
    if decision not in G5_OUTCOME_OF_DECISION:
        raise ValueError(f"{path}: unknown adequacy_decision {decision!r}")
    return {"gate": "G5", "outcome": G5_OUTCOME_OF_DECISION[decision], "adequacy_decision": decision,
            "report_path": str(path), "report_sha256": sha, "note": G5_NOTE}


def attested_gate(gate: str, path: Path) -> dict[str, Any]:
    """An attested gate file ``{"gate", "outcome", "evidence": [...], "note"}`` with its SHA-256."""
    path = Path(path)
    sha = _file_sha256(path)
    body = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(body, Mapping):
        raise ValueError(f"{path}: not a JSON object")  # noqa: TRY004 (malformed file)
    if body.get("gate") != gate:
        raise ValueError(f"{path}: gate {body.get('gate')!r}, expected {gate!r}")
    if body.get("outcome") not in OUTCOMES:
        raise ValueError(f"{path}: outcome {body.get('outcome')!r} is not one of {list(OUTCOMES)}")
    evidence = body.get("evidence")
    if not isinstance(evidence, list):
        raise ValueError(f"{path}: evidence must be a list")  # noqa: TRY004 (malformed file)
    return {"gate": gate, "outcome": body["outcome"], "evidence": list(evidence), "note": body.get("note"),
            "path": str(path), "sha256": sha}


def g3_outcome(support: Mapping[str, Any], dry_run_outcome: str | None) -> str:
    """G3: FAIL without support at level 1; otherwise the attested dry run's outcome (PASS only if it passed)."""
    if int(support["max_supported_c_adm"]) < 1:
        return FAIL
    if dry_run_outcome is None:
        return NOT_EVALUATED
    if dry_run_outcome not in OUTCOMES:
        raise ValueError(f"G3 dry-run outcome {dry_run_outcome!r} is not one of {list(OUTCOMES)}")
    return dry_run_outcome


def wp5_decision(outcomes: Mapping[str, str]) -> dict[str, Any]:
    """WP5 record §4, in order; a gate without an outcome is NOT_EVALUATED. Never ``FROZEN_WP5``."""
    full = {g: outcomes.get(g, NOT_EVALUATED) for g in GATES}
    bad = {g: o for g, o in full.items() if o not in OUTCOMES}
    if bad:
        raise ValueError(f"unknown gate outcome {bad}; allowed {list(OUTCOMES)}")
    missing = [g for g in GATES if full[g] == NOT_EVALUATED]
    inconclusive = [g for g in GATES if full[g] == INCONCLUSIVE and g != "G5"]
    support_ok = all(full[g] == PASS for g in ("G1", "G2", "G3"))
    if missing:
        decision = INCOMPLETE
    elif FAIL in (full["G1"], full["G2"], full["G3"]):
        decision = UNSUPPORTED_SUPPORT_OR_TELEMETRY
    # WP5 §4 :125 "with G1-G3 passing" (review I-1): the G5 rows are read only when G1-G3 all PASS
    elif support_ok and full["G5"] == FAIL:
        decision = UNSUPPORTED_G5_FAIL
    elif support_ok and full["G5"] == INCONCLUSIVE:
        decision = NOT_FROZEN_G5_INCONCLUSIVE
    elif full["G6"] == FAIL:
        decision = NOT_FROZEN_G6
    elif FAIL in (full["G4"], full["G7"]):
        decision = NOT_FROZEN_G4_OR_G7
    elif all(o == PASS for o in full.values()):
        decision = ELIGIBLE
    else:
        decision = NOT_FROZEN_GATE_INCONCLUSIVE
    return {"decision": decision, "outcomes": full, "missing_gates": missing,
            "inconclusive_gates": inconclusive if decision == NOT_FROZEN_GATE_INCONCLUSIVE else [],
            "not_passing_gates": [g for g in GATES if full[g] != PASS],
            "action": _ACTIONS[decision], "record": WP5_RECORD, "status_set": None}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="WP5 G1-G7 evaluation and the section 4 decision (pre-FINAL gate).")
    parser.add_argument("--campaign-dir", type=Path, required=True)
    parser.add_argument("--asset-root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--selection-adequacy-report", type=Path, default=None)
    parser.add_argument("--expected-selection-adequacy-sha256", default=None)
    for flag in ("--g1", "--g3-dry-run", "--g4", "--g6", "--g7"):
        parser.add_argument(flag, type=Path, default=None)
    parser.add_argument(
        "--rehearsal", action="store_true",
        help="read a rehearsal campaign (output must be under ~/paper1-results/rehearsal/)",
    )
    args = parser.parse_args(argv)
    if args.out.exists() or args.out.is_symlink():
        print(f"refusing to overwrite {args.out}", file=sys.stderr)
        return 2
    from analysis.preregistered.campaign_rows import (
        AssetRootMismatchError,
        allow_rehearsal_data,
        check_asset_root,
    )
    from paper1.nvidia_rehearsal import RehearsalError, analysis_guard

    gates: dict[str, Any] = {}
    try:
        analysis_guard(args.campaign_dir, rehearsal_flag=args.rehearsal, out=args.out)
        check_asset_root(args.campaign_dir, args.asset_root)
        if (args.selection_adequacy_report is None) != (args.expected_selection_adequacy_sha256 is None):
            raise ValueError("--selection-adequacy-report and --expected-selection-adequacy-sha256 go together")
        if args.selection_adequacy_report is not None:
            gates["G5"] = g5_from_selection_report(args.selection_adequacy_report,
                                                   args.expected_selection_adequacy_sha256)
        attested = {"G1": args.g1, "G3": args.g3_dry_run, "G4": args.g4, "G6": args.g6, "G7": args.g7}
        for gate, path in attested.items():
            if path is not None:
                gates["G3_DRY_RUN" if gate == "G3" else gate] = attested_gate(gate, path)
    except (RehearsalError, AssetRootMismatchError, ValueError, OSError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    # a load or integrity refusal after the guards is exit 2, never a decision (review I-2)
    try:
        if args.rehearsal:
            with allow_rehearsal_data():
                dev = dev_wp5_inputs(args.campaign_dir, args.asset_root)
        else:
            dev = dev_wp5_inputs(args.campaign_dir, args.asset_root)
    except (ValueError, OSError, KeyError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    gates["G2"] = dev["g2"]
    dry = gates.get("G3_DRY_RUN")
    gates["G3"] = {"gate": "G3", "support": dev["g3_support"], "dry_run": dry,
                   "outcome": g3_outcome(dev["g3_support"], None if dry is None else dry["outcome"])}
    gates.pop("G3_DRY_RUN", None)
    for gate in GATES:
        gates.setdefault(gate, {"gate": gate, "outcome": NOT_EVALUATED, "reason": "no input given"})
    outcomes = {g: str(gates[g]["outcome"]) for g in GATES}
    decision = wp5_decision(outcomes)
    report = {
        "schema_version": "paper1-wp5-gates-v1",
        "record": WP5_RECORD,
        "ledger_sha256": dev["ledger_sha256"],
        "asset_manifest_sha256": dev["asset_manifest_sha256"],
        "gates": {g: gates[g] for g in GATES},
        "outcomes": outcomes,
        "decision": decision,
    }
    if args.rehearsal:
        report["rehearsal"] = True
        report["rehearsal_note"] = "REHEARSAL_NOT_EVIDENCE: never cited, never used for any decision"
    from paper1.nvidia_raw_evidence import write_once

    try:
        write_once(args.out, (json.dumps(report, indent=2, sort_keys=True) + "\n").encode("utf-8"))
    except FileExistsError:
        print(f"refusing to overwrite {args.out}", file=sys.stderr)
        return 2
    print(json.dumps({"out": str(args.out), "decision": decision["decision"], "outcomes": outcomes}, sort_keys=True))
    return 0 if decision["decision"] == ELIGIBLE else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
