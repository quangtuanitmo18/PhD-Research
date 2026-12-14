"""S11 on the v4 chain: comparators (Plan D Task 15) and the planning probabilities (Plan D Task 16 additions).

Not part of the analysis code hash. Pure Python.

**Task 15, built here:** the near-threshold rule and the reference-verdict comparison
(``compare_reference``), the mu-hat check (``mu_check``) and gate A3 (``a3_compare``); the world runner
``run_world`` (built after Plan D Task 14's tree writer ``v4_tree``) drives the production chain through
``pipeline_v4.main`` with ``--rehearsal``: tree -> fit-dev -> freeze -> fit-dev 3B -> freeze-3b -> evaluate
(Plan C's sealed gate) -> ``display_v4.render_all``. Running S11 on the frozen chain is Plan D Task 16.

**Task 16 additions** (record 2 of 2026-12-07 §1.6, ruling part D; batch plan A8; reviewer ruling
2026-12-08): the S11 stop rule on P(G5 = PASS) lapses. From the planning world WP with the record 1
TRAIN cells (``worlds_v4.WP_DEV_RUNS``) S11 reports **P(at least one eligible kernel)**
(``select_service_family_v4`` step 1 or the Duan step 2) and **P(all TSV gates pass, including c support
to 16)**, each against the stop line 0.8. ``planning_replication`` simulates the DEV design once and
evaluates, with the production functions:

- the eligible-kernel step: ``fit_service`` on TRAIN (``*_rho`` on OPEN-DEV TRAIN, DR-2 R4.4 point 1),
  ``mean_preservation_check`` on the 9 OPEN-DEV SELECTION runs, then the Duan step
  (``duan_mean_scale`` / ``apply_mean_scale``), as ``select_service_family_v4`` does (pinned by a test);
- G3 support (``wp5_gates.g3_support``, rule F3, n_min 100) on the rows that fit the winning kernel.
  The winner is chosen by CRPS among the eligible kernels; the CRPS step is not run here (it needs the
  length model and changes nothing but the winner). So support is read two ways: **conservative**
  (if any eligible kernel is ``*_rho``, the winner may be one, so support must reach 16 on the OPEN-DEV
  TRAIN rows) and **optimistic** (16 on the rows of at least one eligible kernel). The true value lies
  between them.

Not modelled in WP (stated in the output): G1 (telemetry qualification), G4 (K = 1 reduction test),
G7 (decision records) are not world quantities; G2 holds by construction (the world's ceiling is K = 16
with no other blocking and no preemption); the G3 dry run cannot leave the support once support is 16
= K; G6 (simulated drift) is not simulated. The 3B support count is reported beside (WP5's G3 is
main7b's; ``dev_wp5_inputs`` adds the 3B count without a gate). G5 is not computed here.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Final

# --- Task 15: comparators -------------------------------------------------------------------------

EQUAL: Final = "EQUAL"
NEAR_THRESHOLD_ACCEPTED: Final = "NEAR_THRESHOLD_ACCEPTED"
MISMATCH: Final = "MISMATCH"
REPORT_TO_RESEARCHER: Final = "REPORT_TO_RESEARCHER"
INCONCLUSIVE: Final = "INCONCLUSIVE"
NOT_COMPARED_MODELS: Final = ("L1(mu true)",)
REFERENCE_VERDICTS: Final = Path(__file__).resolve().parents[2] / "tests/analysis/fixtures/v4_reference/verdicts.json"
H4_LOADS: Final = (0.20, 0.40, 0.60, 0.75)
CL_LEVELS: Final = (1, 2, 4, 8, 12, 16)
A3_RATIO: Final = 1.5
SIGNED_E3_N: Final = {"0.20": 1000, "0.40": 1000, "0.60": 1000, "0.75": 5000, "0.85": 10333, "0.92": 10333}
EIGHT_SEED_LOADS: Final = ("0.85", "0.92")
PLANNING_METRIC: Final = {"P_d0": "deadline"}


def mc_se(runs: Sequence[tuple[float, float]], *, metric: str) -> float:
    """MC SE of a cell from per-run (pred_mcse_r, measured_r): sqrt(sum_r (pred_mcse_r / measured_r)^2) / q,
    absolute (no division) for P_d0."""
    q = len(runs)
    if q == 0:
        raise ValueError("no runs")
    if metric == "P_d0":
        return math.sqrt(math.fsum(m * m for m, _ in runs)) / q
    return math.sqrt(math.fsum((m / v) ** 2 for m, v in runs)) / q


def is_near_threshold(*, ci_lo: float, ci_hi: float, tol: float, mc_se: float) -> bool:
    """Near-threshold iff min over {ci_lo, ci_hi} x {-tol, +tol} of |endpoint - bound| < 2 MC SE."""
    gap = min(abs(e - b) for e in (ci_lo, ci_hi) for b in (-tol, tol))
    return gap < 2.0 * mc_se


def is_key_cell(world: str, model: str, rho_nom: float, metric: str) -> bool:
    """H1 (L1, p99, 0.92) in W1-W3; H4 (mean, loads 0.20-0.75, L1 and L1-const)."""
    rho = round(float(rho_nom), 6)
    if world in ("W1", "W2", "W3") and model == "L1" and metric == "p99" and rho == 0.92:
        return True
    return model in ("L1", "L1-const") and metric == "mean" and rho in {round(x, 6) for x in H4_LOADS}


def load_reference_verdicts(path: Path = REFERENCE_VERDICTS) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def compare_reference(
    verdicts: Mapping[tuple[str, float, str], str],
    world: str,
    *,
    reference: Mapping[str, Any] | None = None,
    mc_se_by_cell: Mapping[tuple[str, float, str], float],
) -> dict[str, Any]:
    """Compare the chain's verdicts ``{(model, rho_nom, metric): verdict}`` of one world with the reference.

    A near-threshold cell (``is_near_threshold`` with the cell's MC SE from ``mc_se_by_cell``) accepts
    {reference, INCONCLUSIVE}; every other cell must be equal. A key cell must be equal; a key cell
    that is near-threshold is returned as REPORT_TO_RESEARCHER, never accepted. ``L1(mu true)`` is
    listed as not compared. A reference cell without a chain verdict is a mismatch.
    """
    ref = reference if reference is not None else load_reference_verdicts()
    cols = list(ref["columns"])
    cells: list[dict[str, Any]] = []
    not_compared: list[dict[str, Any]] = []
    for raw in ref["rows"]:
        row = dict(zip(cols, raw, strict=True))
        if row["world"] != world:
            continue
        model, rho, metric = str(row["model"]), float(row["rho_nom"]), str(row["metric"])
        if model in NOT_COMPARED_MODELS:
            not_compared.append({"model": model, "rho_nom": rho, "metric": metric})
            continue
        key = (model, rho, metric)
        got = verdicts.get(key)
        se = mc_se_by_cell.get(key)
        near = se is not None and is_near_threshold(ci_lo=float(row["ci_lo"]), ci_hi=float(row["ci_hi"]),
                                                    tol=float(row["tol"]), mc_se=float(se))
        key_cell = is_key_cell(world, model, rho, metric)
        if key_cell and near:
            status = REPORT_TO_RESEARCHER
        elif got == row["verdict"]:
            status = EQUAL
        elif near and got == INCONCLUSIVE:
            status = NEAR_THRESHOLD_ACCEPTED
        else:
            status = MISMATCH
        cells.append({"model": model, "rho_nom": rho, "metric": metric, "reference": row["verdict"], "got": got,
                      "near_threshold": near, "mc_se": se, "key_cell": key_cell, "status": status})
    reported = [c for c in cells if c["status"] == REPORT_TO_RESEARCHER]
    accepted = all(c["status"] in (EQUAL, NEAR_THRESHOLD_ACCEPTED) for c in cells)
    return {"world": world, "cells": cells, "not_compared": not_compared, "report_to_researcher": reported,
            "mismatches": [c for c in cells if c["status"] == MISMATCH], "accepted": accepted}


def mu_check(estimates: Mapping[int, tuple[float, float]], mu: Sequence[float]) -> dict[str, Any]:
    """|mu-hat(c) - mu(c)| <= 3 SE at every c, and < 3 % at the CL levels (W1, W3)."""
    failing: list[int] = []
    rows = {}
    for c in range(1, len(mu) + 1):
        if c not in estimates:
            failing.append(c)
            rows[c] = {"estimate": None}
            continue
        est, se = estimates[c]
        true = float(mu[c - 1])
        rel = abs(est - true) / true
        ok = abs(est - true) <= 3.0 * se and (c not in CL_LEVELS or rel < 0.03)
        rows[c] = {"estimate": est, "se": se, "true": true, "relative_error": rel, "ok": ok}
        if not ok:
            failing.append(c)
    return {"status": "PASS" if not failing else "FAIL", "failing": failing, "by_c": rows}


def _interval(value: Any) -> tuple[float, float]:
    if isinstance(value, Mapping):
        return float(value["ci_lo"]), float(value["ci_hi"])
    lo, hi = value
    return float(lo), float(hi)


def a3_compare(report: Mapping[str, Any], planning: Mapping[str, Any]) -> dict[str, Any]:
    """Gate A3 (sample-size record §3): every S11 half-width against 1.5 x the planning half-width of the
    same cell ``"<load>:<n>"`` of the signed design; ``hw8`` at 0.85 and 0.92 (8 seeds), else ``hw6``.

    ``report["cells"]`` maps ``"E3:<load>"`` to ``{model: {metric: (ci_lo, ci_hi)}}``; H2 is the model
    ``"H2"`` with metric ``"p99"`` (its paired-difference interval). P_d0 is the planning ``deadline``.
    Keys without a planning counterpart (L1-const, absolute-error cells, loads absent from the file)
    are listed under ``not_gated``. STOP iff any ratio > 1.5.
    """
    plan_cells = planning.get("cells", {})
    rows: list[dict[str, Any]] = []
    not_gated: list[dict[str, str]] = []
    for cell_key, models in sorted(report.get("cells", {}).items()):
        load = cell_key.split(":", 1)[1]
        load = f"{float(load):.2f}"
        if load not in SIGNED_E3_N:
            raise ValueError(f"A3: {cell_key} is not a load of the signed E3 design")
        cell = f"{load}:{SIGNED_E3_N[load]}"
        planned = plan_cells.get(cell, {})
        for model, metrics in sorted(models.items()):
            for metric, value in sorted(metrics.items()):
                key = f"{model}:{PLANNING_METRIC.get(metric, metric)}"
                if key not in planned:
                    not_gated.append({"cell": cell, "key": key})
                    continue
                lo, hi = _interval(value)
                hw = (hi - lo) / 2.0
                plan_hw = float(planned[key]["hw8" if load in EIGHT_SEED_LOADS else "hw6"])
                ratio = hw / plan_hw
                rows.append({"cell": cell, "key": key, "s11_hw": hw, "planning_hw": plan_hw, "ratio": ratio,
                             "stop": ratio > A3_RATIO})
    return {"status": "STOP" if any(r["stop"] for r in rows) else "PASS", "threshold": A3_RATIO, "rows": rows,
            "not_gated": not_gated}


# --- Task 15: the world runner (needs Plan D Task 14's tree writer, ``v4_tree``) -------------------

DESIGNS: Final = ("reference", "signed")
REFERENCE_FINAL_SEEDS: Final = (11, 29, 47, 1001, 1002, 1003)
SYNTHETIC_DATA_LABEL: Final = "synthetic rehearsal"
WP5_K: Final = 16  # the world's known K (Plan D Task 15: the FROZEN_WP5 contract is built from it)
# Reviewer ruling 2026-12-09 WP5 contract writer, rule 5: the world contract is synthetic and labelled so; it is never
# a rehearsal's (R2) or the rental's contract (those come from ``pipeline_v4 wp5-contract``), and ``pipeline_v4
# freeze`` takes it only with --rehearsal and does not compare it with DEV records.
WP5_SYNTHETIC_NOTE: Final = (
    "S11 synthetic world contract: K = 16 hard-coded (the world's known K), capacity_workload_sha256 = the world's "
    "asset manifest, synthetic release_json_sha256 / decision_record_sha256; not from pipeline_v4 wp5-contract, "
    "never used by a rehearsal (R2) or the rental"
)
CONTRACT_FILE: Final = "wp5-contract.json"
FINAL_HASHES_FILE: Final = "final-schedule-hashes.json"
# run_world's WP5 modes. "synthetic" (default; S11 planning runs): the labelled synthetic contract
# (``world_wp5_contract``). "gates" (reviewer ruling 2026-12-10 Q47 (2), the ELIGIBLE branch): the real
# ``wp5_gates`` CLI on the world DEV tree (G2, G3 support from the tree; G1, the G3 dry run, G4, G6, G7 from
# stand-in files labelled ``REHEARSAL_NOT_AN_ATTESTATION`` as R2 run 1 did), then ``pipeline_v4 wp5-contract
# --rehearsal`` (dry run, a re-sign record with the stand-in signer REHEARSAL_NOT_A_SIGNATURE, write).
WP5_MODES: Final = ("synthetic", "gates")
ATTESTED_STANDINS: Final = (("--g1", "G1"), ("--g3-dry-run", "G3"), ("--g4", "G4"), ("--g6", "G6"), ("--g7", "G7"))
# Reviewer ruling 2026-12-11 round 11 point 5: the "gates" mode computes G3, G6 and G7 with wp5-attest
# (``analysis.preregistered.wp5_attest``); stand-ins remain only where the world has no input:
# G1 (no qualification report, no admission session traces, no raw_metrics in a world tree) and G4 (a clean
# checkout at a release commit with its release Python, not a world quantity).
ATTESTED_COMPUTED: Final = (("--g3-dry-run", "G3"), ("--g6", "G6"), ("--g7", "G7"))
STANDINS_LEFT: Final = {
    "G1": "world tree has no qualification/qualification-report.json, no admission session traces and no "
          "raw_metrics: wp5_attest --gate G1 refuses WP5_ATTEST_INPUT_MISSING on it",
    "G4": "needs a clean checkout at the release commit and the release Python (not world data)",
}
STANDIN_NOTE: Final = "REHEARSAL_NOT_AN_ATTESTATION"
STANDIN_EVIDENCE: Final = ("REHEARSAL stand-in on synthetic world data (reviewer ruling 2026-12-10 Q47 (2)); "
                           "not an attestation")
RESIGN_TEMPLATE: Final = Path(__file__).resolve().parents[2] / "docs/plans/2026-12-09-paper1-wp5-resign-template-plan.md"


def design_sizes(design: str) -> dict[str, int | None]:
    """Attempts per run (``v4_tree`` keys) of a design. ``reference``: the reference archive's sizes (CL k = 1
    2 000, other k 1 000; OPEN-DEV 2 000; FINAL E3 2 000), the config's targets elsewhere (the SELECTION, E1,
    E5, E6 and 3B runs the production chain needs). ``signed``: the config's targets (sample-size §2 design)."""
    if design == "reference":
        return {"CL-MIX1:K01": 2000, "CL-MIX1": 1000, "OPEN-DEV": 2000, "E3": 2000, "*": None}
    if design == "signed":
        return {"*": None}
    raise ValueError(f"design must be one of {list(DESIGNS)}, got {design!r}")


def design_seeds(design: str) -> dict[str, tuple[int, ...]] | None:
    """World seeds by stage (``v4_tree.write_world_tree(seeds_override=)``). ``reference``: FINAL E3 seeds 11, 29,
    47, 1001, 1002, 1003 in place of the config's first six; the config's seeds 103 and 107 of 0.85 and 0.92
    keep their own streams (the reference archive has six seeds per load; the run ids stay the config's)."""
    if design == "reference":
        return {"E3": REFERENCE_FINAL_SEEDS}
    if design == "signed":
        return None
    raise ValueError(f"design must be one of {list(DESIGNS)}, got {design!r}")


def _synthetic_sha(label: str) -> str:
    return hashlib.sha256(f"synthetic world run: {label}".encode()).hexdigest()


def world_wp5_contract(fit: Any, *, asset_manifest_sha256: str) -> dict[str, Any]:
    """The WP5 contract of a world run: FROZEN_WP5 with K = max_supported_c_adm = 16 (the world's known K) when the
    DEV fit has an eligible kernel and a fitted-model digest; otherwise UNSUPPORTED with the reason (record 2
    §1.1, F6). The provenance digests the world has no source for are labelled synthetic digests. A FROZEN_WP5 world
    contract carries ``synthetic: true`` and ``synthetic_note`` (reviewer ruling 2026-12-09 WP5 contract writer)."""
    from analysis.preregistered.wp5_contract import SYNTHETIC_KEY, compute_contract_sha256

    prov = fit.provenance
    if fit.selection_report is None:
        return {"status": "UNSUPPORTED", "reason": "world run: no eligible kernel in the DEV fit"}
    if prov.get("fitted_model_sha256") is None:
        return {"status": "UNSUPPORTED", "reason": "world run: the DEV fit has no fitted-model digest (S0 not fitted)"}
    body = {
        "status": "FROZEN_WP5", "K": WP5_K, "k_origin": "CONFIGURED", "k_sensitivity": [12, WP5_K],
        "max_supported_c_adm": WP5_K, "max_supported_q_adm": None, "state_subset": ["c_adm"],
        "calibration_provenance": {
            "train_split_sha256": prov["train_split_sha256"],
            "selection_split_sha256": prov["selection_split_sha256"],
            "selection_run_ids": list(prov["selection_run_ids"]),
            "fitted_model_sha256": prov["fitted_model_sha256"],
            "capacity_workload_sha256": asset_manifest_sha256,
            "admission_receipt_schema": "paper1-admission-receipt-v1",
            "release_json_sha256": _synthetic_sha("no release.json"),
            "decision_record_sha256": _synthetic_sha("no WP5 decision record"),
        },
        SYNTHETIC_KEY: True, "synthetic_note": WP5_SYNTHETIC_NOTE,
    }
    body["contract_sha256"] = compute_contract_sha256(body)
    return body


class WorldRunRefused(RuntimeError):
    """A ``pipeline_v4`` step of ``run_world`` refused. ``partial`` holds what ran before it (trees, steps, run
    files) and ``stderr`` the refusal, so the stop is reported with its evidence."""

    def __init__(self, message: str, *, partial: Mapping[str, Any], stderr: str) -> None:
        super().__init__(message)
        self.partial = dict(partial)
        self.stderr = stderr


def _pv4(argv: Sequence[Any]) -> tuple[int, str]:
    """``pipeline_v4.main`` exactly as on the command line; (exit code, stderr)."""
    import contextlib
    import io

    from analysis.main import pipeline_v4 as pv4

    err, out = io.StringIO(), io.StringIO()
    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
        code = pv4.main([str(a) for a in argv])
    return code, err.getvalue()


def _step(partial: dict[str, Any], argv: list[Any]) -> dict[str, Any]:
    from analysis.main import pipeline_v4 as pv4

    t0 = time.perf_counter()
    code, err = _pv4(argv)
    out = Path(argv[argv.index("--out") + 1])
    partial["steps"].append({"cmd": str(argv[0]), "argv": [str(a) for a in argv], "exit_code": code, "out": str(out),
                             "seconds": time.perf_counter() - t0})
    if code != 0:
        raise WorldRunRefused(f"pipeline_v4 {argv[0]} refused (exit {code}): {err.strip()[-2000:]}",
                              partial=partial, stderr=err)
    return json.loads((out / pv4.CLI_RUN_FILE).read_text(encoding="utf-8"))


def _final_schedule_hashes(tree: Any, path: Path) -> Path:
    """``final-schedule-hashes.json`` with the adapter's functions (``python -m analysis.adapter schedule-hashes``
    computes the same; its CLI also refuses a dirty work tree, which a test run has)."""
    from analysis.adapter.common import canonical_bytes, load_scenario_freeze, plan_field, run_plans
    from analysis.adapter.schedule import final_schedule_hashes
    from analysis.preregistered.campaign_rows import inventory_rows

    plans = run_plans(tree.config)
    ids = [rid for rid, p in plans.items() if plan_field(p, "split") == "FINAL"]
    by_run, _ = inventory_rows(tree.asset_root, ids)
    hashes = final_schedule_hashes(plans, by_run, load_scenario_freeze(tree.campaign_dir), splits=("FINAL",))
    path.write_bytes(canonical_bytes({"final_schedule_sha256_by_run": hashes, "splits": ["FINAL"]}))
    return path


def _tree_info(tree: Any) -> dict[str, Any]:
    return {"campaign_dir": str(tree.campaign_dir), "asset_root": str(tree.asset_root), "config": str(tree.config),
            "campaign_id": tree.campaign_id, "runs": len(tree.run_ids),
            "sealed_final_inventory_sha256": tree.sealed_final_inventory_sha256,
            "lambda_cap_rps": tree.lambda_cap_rps, "deadline_grid_ms": {k: list(v) for k, v in tree.deadline_grid_ms.items()}}


def write_standin_attestation(path: Path, gate: str) -> Path:
    """One attested-gate file as ``wp5_gates.attested_gate`` reads it: outcome PASS, labelled exactly as R2 run 1's
    stand-ins (``note`` = REHEARSAL_NOT_AN_ATTESTATION). Never an attestation."""
    path.write_text(json.dumps({"gate": gate, "outcome": "PASS", "evidence": [STANDIN_EVIDENCE], "note": STANDIN_NOTE},
                               indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def rehearsal_resign_record(dry_run_stdout: str, *, code_commit: str, date: str) -> str:
    """The re-sign template (``RESIGN_TEMPLATE``) with the dry run's printed rows in place of its value rows,
    ``code_commit`` filled and the stand-in signer row ``REHEARSAL_NOT_A_SIGNATURE`` (accepted only with
    ``--rehearsal``; written outside docs/decisions). As R2 run 1's ``make_resign_record``; never a signature."""
    from analysis.preregistered.wp5_contract import REHEARSAL_SIGNER

    printed = {}
    for ln in dry_run_stdout.splitlines():
        if ln.startswith("|") and ln.count("|") >= 4:
            cells = [c.strip() for c in ln.strip().strip("|").split("|")]
            if len(cells) >= 3 and cells[1].startswith("`"):
                printed[cells[1]] = ln.rstrip()
    lines = []
    for ln in RESIGN_TEMPLATE.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in ln.strip().strip("|").split("|")] if ln.startswith("|") else []
        if len(cells) >= 3 and cells[1] == "`code_commit`":
            lines.append(f'| code | `code_commit` | `"{code_commit}"` |')
        elif len(cells) >= 3 and cells[1] in printed:
            lines.append(printed[cells[1]])
        elif ln.startswith("| Researcher | | | |"):
            lines.append(f'| Researcher | {REHEARSAL_SIGNER} | {date} | "rehearsal, not a signature" |')
        else:
            lines.append(ln)
    return "\n".join(lines) + "\n"


def _code_commit() -> str:
    import subprocess

    done = subprocess.run(["git", "rev-parse", "HEAD"], cwd=RESIGN_TEMPLATE.parent, capture_output=True, text=True,
                          check=False)
    commit = done.stdout.strip()
    if done.returncode != 0 or len(commit) != 40:
        raise ValueError("run_world wp5='gates': no git commit for the re-sign record's code_commit; pass code_commit")
    return commit


def _pv4_out(argv: Sequence[Any]) -> tuple[int, str, str]:
    """``pipeline_v4.main`` as on the command line; (exit code, stdout, stderr)."""
    import contextlib
    import io

    from analysis.main import pipeline_v4 as pv4

    err, out = io.StringIO(), io.StringIO()
    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
        code = pv4.main([str(a) for a in argv])
    return code, out.getvalue(), err.getvalue()


def _world_attest(partial: dict[str, Any], dev: Any, fit_path: Path, fit_sha: str, att: Path, *,
                  code_commit: str | None) -> list[Any]:
    """G3, G6, G7 by ``wp5_attest`` on the world DEV tree (``--rehearsal``); returns the ``wp5_gates`` flags. G7 reads
    this checkout's records and the ancestry of its HEAD (the release commit of a world run)."""
    import contextlib
    import io

    from analysis.preregistered import wp5_attest as wa

    head = _code_commit()
    flags: list[Any] = []
    for flag, gate in ATTESTED_COMPUTED:
        path = att / f"{gate.lower()}.json"
        if gate == "G7":
            argv = ["--gate", gate, "--out", path, "--rehearsal", "--code-commit", code_commit or head,
                    "--repo", RESIGN_TEMPLATE.parents[2], "--release-commit", head]
        else:
            argv = ["--gate", gate, "--out", path, "--rehearsal", "--code-commit", code_commit or head,
                    "--campaign-dir", dev.campaign_dir, "--asset-root", dev.asset_root, "--config", dev.config,
                    "--dev-fit", fit_path, "--expected-dev-fit-sha256", fit_sha]
        t0 = time.perf_counter()
        err, sout = io.StringIO(), io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(sout):
            code = wa.main([str(a) for a in argv])
        partial["steps"].append({"cmd": f"wp5-attest {gate}", "argv": [str(a) for a in argv], "exit_code": code,
                                 "out": str(path), "seconds": time.perf_counter() - t0})
        if code != 0:
            raise WorldRunRefused(f"wp5_attest --gate {gate} refused (exit {code}): {err.getvalue().strip()[-2000:]}",
                                  partial=partial, stderr=err.getvalue())
        flags += [flag, path]
    partial["wp5_standins_left"] = dict(STANDINS_LEFT)
    return flags


def _world_wp5_gates(partial: dict[str, Any], dev: Any, fit_run: Mapping[str, Any], out: Path, *,
                     code_commit: str | None) -> Path:
    """The ELIGIBLE branch (reviewer ruling 2026-12-10 Q47 (2)): ``wp5_gates`` CLI -> ``wp5-contract --rehearsal``
    dry run -> rehearsal re-sign record -> ``wp5-contract --rehearsal`` write. An UNSUPPORTED decision
    (``pipeline_v4.WP5_UNSUPPORTED_DECISIONS``) takes the sheet's UNSUPPORTED branch, ``wp5-contract --unsupported``
    (reviewer ruling 2026-12-14 item 52). Returns the written contract's path. INCOMPLETE, or a refused step, raises
    ``WorldRunRefused``."""
    import contextlib
    import io

    from analysis.preregistered import wp5_gates as wg

    fit_path = Path(fit_run["dev_fit_path"])
    fit_sha = str(fit_run["dev_fit_sha256"])
    winner = (json.loads(fit_path.read_text(encoding="utf-8")).get("selection_report") or {}).get("winning_family")
    att = out / "attest"
    att.mkdir()
    standins = [x for flag, gate in ATTESTED_STANDINS if gate in STANDINS_LEFT
                for x in (flag, write_standin_attestation(att / f"{gate.lower()}.json", gate))]
    computed = _world_attest(partial, dev, fit_path, fit_sha, att, code_commit=code_commit)
    decision = out / "wp5-decision.json"
    argv = ["--rehearsal", "--campaign-dir", dev.campaign_dir, "--asset-root", dev.asset_root,
            *(["--winning-family", winner] if winner else []), "--dev-fit", fit_path,
            "--expected-dev-fit-sha256", fit_sha, *standins, *computed, "--out", decision]
    t0 = time.perf_counter()
    err, sout = io.StringIO(), io.StringIO()
    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(sout):
        code = wg.main([str(a) for a in argv])
    partial["steps"].append({"cmd": "wp5-gates", "argv": [str(a) for a in argv], "exit_code": code,
                             "out": str(decision), "seconds": time.perf_counter() - t0})
    report = json.loads(decision.read_text(encoding="utf-8")) if decision.is_file() else None
    partial["wp5_decision_path"] = str(decision)
    partial["wp5_decision"] = None if report is None else report["decision"]["decision"]
    from analysis.main import pipeline_v4 as pv4

    unsupported = code == 1 and partial["wp5_decision"] in pv4.WP5_UNSUPPORTED_DECISIONS
    if code != 0 and not unsupported:
        raise WorldRunRefused(f"wp5_gates: decision {partial['wp5_decision']} (exit {code}); the 'gates' mode needs "
                              f"{wg.ELIGIBLE} or an UNSUPPORTED decision: {err.getvalue().strip()[-2000:]}",
                              partial=partial, stderr=err.getvalue())
    dsha = hashlib.sha256(decision.read_bytes()).hexdigest()
    partial["wp5_decision_sha256"] = dsha
    common = ["wp5-contract", "--rehearsal", "--campaign-dir", dev.campaign_dir, "--wp5-decision", decision,
              "--wp5-decision-sha256", dsha, "--dev-fit", fit_path, "--dev-fit-sha256", fit_sha]
    if unsupported:
        # reviewer ruling 2026-12-10 Q47 (1) / 2026-12-14 item 52: the UNSUPPORTED branch of the sheet (C.2)
        written = _step(partial, [*common[:1], "--unsupported", *common[1:], "--out", out / "wp5-contract"])
        partial["wp5_contract_run"] = written
        return Path(written["wp5_contract_path"])
    dry_argv = [*common, "--out", out / "wp5-contract-dry", "--dry-run"]
    t0 = time.perf_counter()
    code, dry_out, dry_err = _pv4_out(dry_argv)
    partial["steps"].append({"cmd": "wp5-contract --dry-run", "argv": [str(a) for a in dry_argv], "exit_code": code,
                             "out": None, "seconds": time.perf_counter() - t0})
    if code != 0:
        raise WorldRunRefused(f"pipeline_v4 wp5-contract --dry-run refused (exit {code}): {dry_err.strip()[-2000:]}",
                              partial=partial, stderr=dry_err)
    record = out / "wp5-resign-values.md"
    record.write_text(rehearsal_resign_record(dry_out, code_commit=code_commit or _code_commit(),
                                              date=time.strftime("%Y-%m-%d")), encoding="utf-8")
    partial["wp5_resign_record"] = str(record)
    written = _step(partial, [*common, "--resign-record", record, "--out", out / "wp5-contract"])
    partial["wp5_contract_run"] = written
    return Path(written["wp5_contract_path"])


def run_world(world: Any, root: Path, *, design: str, sizes: Mapping[str, int | None] | None = None,
              world_3b: Any | None = None, wp5: str = "synthetic", code_commit: str | None = None) -> dict[str, Any]:
    """One S11 world run on the production chain (Plan D Task 15), driven through ``pipeline_v4.main`` with
    ``--rehearsal`` as on real data:

    1. trees (``v4_tree.write_world_tree``): the 7B DEV, the 3B DEV (``world_3b``, default ``world``) and the
       FINAL campaign, sizes from ``design`` (``design_sizes``; ``sizes`` replaces them, for small test runs);
    2. ``fit-dev`` (main7b); the WP5 contract (``world_wp5_contract``); the FINAL schedule hashes;
    3. ``freeze`` (Q7 order: FROZEN_WP5 -> G5 -> G5 status into the v2 receipt, committed to the FINAL tree's
       sealed-final digest); ``fit-dev`` (external3b, parent = the 7B freeze); ``freeze-3b``;
    4. ``evaluate``: Plan C's sealed gate opens FINAL once (opening log beside the FINAL campaign), then
       ``score_final_v4`` / ``score_e5_v4``;
    5. ``display_v4.render_all`` with ``data_label = "synthetic rehearsal"``.

    ``wp5`` (``WP5_MODES``): ``"synthetic"`` (default, the S11 planning runs) writes the labelled synthetic contract of
    step 2; ``"gates"`` (reviewer ruling 2026-12-10 Q47 (2)) writes the DEV tree with the WP5 records
    (``write_world_tree(wp5_records=True)``) and replaces it by the real ``wp5_gates`` CLI and ``pipeline_v4
    wp5-contract --rehearsal`` (``_world_wp5_gates``; ``code_commit`` default ``git rev-parse HEAD``).

    ``root`` must lie under ``~/paper1-results/rehearsal/`` (the CLI's rehearsal rule) and must not exist. Returns
    the paths, the step records and the CLI run files; FINAL values stay in the written reports (never printed).
    A refused step raises ``WorldRunRefused`` with everything that ran before it.
    """
    from analysis.main import pipeline_v4 as pv4
    from analysis.preregistered import sealed_final as sf
    from analysis.rehearsal import display_v4 as dv
    from analysis.rehearsal import v4_tree as vt
    from paper1.nvidia_rehearsal import results_destination_ok

    if wp5 not in WP5_MODES:
        raise ValueError(f"run_world: wp5 must be one of {list(WP5_MODES)}, got {wp5!r}")
    design_sz = design_sizes(design)
    seeds = design_seeds(design)
    root = Path(root)
    if not results_destination_ok(root):
        raise ValueError(f"run_world: {root} is not under ~/paper1-results/rehearsal/ (pipeline_v4 --rehearsal rule)")
    if root.exists():
        raise FileExistsError(f"run_world: {root} exists; a world run is written once")
    sz = dict(sizes) if sizes is not None else design_sz
    t0 = time.perf_counter()
    trees_dir, out = root / "trees", root / "chain"
    out.mkdir(parents=True)
    worlds = {"main7b": world, "external3b": world_3b if world_3b is not None else world}
    dev = vt.write_world_tree(trees_dir, world, config=vt.WORLD_CONFIGS["dev"], sizes=sz, seeds_override=seeds,
                              worlds=worlds, **({"wp5_records": True} if wp5 == "gates" else {}))
    dev3 = vt.write_world_tree(trees_dir, world, config=vt.WORLD_CONFIGS["dev-3b"], sizes=sz, seeds_override=seeds,
                               worlds=worlds)
    final = vt.write_world_tree(trees_dir, world, config=vt.WORLD_CONFIGS["final"], sizes=sz, seeds_override=seeds,
                                worlds=worlds)
    partial: dict[str, Any] = {
        "world": world.name, "design": design, "sizes": sz, "seeds_override": seeds,
        **({"wp5_mode": wp5} if wp5 != "synthetic" else {}),
        "trees": {"dev": _tree_info(dev), "dev-3b": _tree_info(dev3), "final": _tree_info(final)},
        "steps": [], "opening_log": str(sf.opening_log_path(final.campaign_dir, final.campaign_id)),
        "seconds": {"trees": time.perf_counter() - t0},
    }
    fit7_run = _step(partial, ["fit-dev", "--campaign-dir", dev.campaign_dir, "--asset-root", dev.asset_root,
                             "--config", dev.config, "--model-id", "main7b", "--rehearsal", "--out", out / "fit-7b"])
    fit7 = pv4.load_dev_fit(Path(fit7_run["dev_fit_path"]), expected_sha256=fit7_run["dev_fit_sha256"])
    partial.update(fit_7b=fit7_run, eligible_kernel=fit7.selection_report is not None)
    if wp5 == "gates":
        contract_path = _world_wp5_gates(partial, dev, fit7_run, out, code_commit=code_commit)
        contract = json.loads(contract_path.read_text(encoding="utf-8"))
        partial.update(wp5_contract_path=str(contract_path), wp5_contract_synthetic=bool(contract.get("synthetic")),
                       wp5_contract_rehearsal=bool(contract.get("rehearsal")))
    else:
        contract = world_wp5_contract(fit7, asset_manifest_sha256=hashlib.sha256(
            (dev.asset_root / "manifest.json").read_bytes()).hexdigest())
        contract_path = out / CONTRACT_FILE
        contract_path.write_text(json.dumps(contract, sort_keys=True), encoding="utf-8")
        partial.update(wp5_contract_path=str(contract_path),
                       wp5_contract_synthetic=bool(contract.get("synthetic")), wp5_contract_note=WP5_SYNTHETIC_NOTE)
    hashes = _final_schedule_hashes(final, out / FINAL_HASHES_FILE)
    sealed = final.sealed_final_inventory_sha256
    common_freeze = ["--wp5-contract", contract_path, "--final-config", final.config, "--final-schedule-hashes", hashes,
                     "--sealed-final-inventory-sha256", sealed, "--rehearsal"]
    frz7 = _step(partial, ["freeze", "--dev-fit", fit7_run["dev_fit_path"], "--dev-fit-sha256", fit7_run["dev_fit_sha256"],
                         "--campaign-dir", dev.campaign_dir, "--asset-root", dev.asset_root, "--config", dev.config,
                         *common_freeze, "--out", out / "freeze-7b"])
    mf = frz7["model_freeze"]
    parent = ["--parent-manifest", mf["manifest_path"], "--parent-receipt", mf["receipt_path"],
              "--parent-receipt-sha256", mf["receipt_sha256"]]
    if fit7.selection_report is None and wp5 == "gates":
        # item 52 end to end: the 7B freeze has no M3, so the 3B fit has no 7B family to carry (fit-dev refuses it);
        # evaluate runs with --external3b-not-frozen
        fit3_run, fit3, frz3 = None, None, None
        three_b = ["--external3b-not-frozen"]
    else:
        fit3_run = _step(partial, ["fit-dev", "--campaign-dir", dev3.campaign_dir, "--asset-root", dev3.asset_root,
                                   "--config", dev3.config, "--model-id", "external3b", *parent, "--rehearsal",
                                   "--out", out / "fit-3b"])
        fit3 = pv4.load_dev_fit(Path(fit3_run["dev_fit_path"]), expected_sha256=fit3_run["dev_fit_sha256"])
        frz3 = _step(partial, ["freeze-3b", "--dev-fit", fit3_run["dev_fit_path"], "--dev-fit-sha256",
                               fit3_run["dev_fit_sha256"], *parent, "--campaign-dir", dev3.campaign_dir,
                               "--asset-root", dev3.asset_root, "--config", dev3.config, *common_freeze,
                               "--out", out / "freeze-3b"])
        m3 = frz3["model_freeze"]
        three_b = ["--manifest-3b", m3["manifest_path"], "--receipt-3b", m3["receipt_path"], "--receipt-3b-sha256",
                   m3["receipt_sha256"]]
    partial.update(freeze_7b=frz7, fit_3b=fit3_run, freeze_3b=frz3, final_schedule_hashes_path=str(hashes))
    opening_log = sf.opening_log_path(final.campaign_dir, final.campaign_id)
    ev = _step(partial, ["evaluate", "--manifest", mf["manifest_path"], "--receipt", mf["receipt_path"],
                       "--receipt-sha256", mf["receipt_sha256"], *three_b,
                       "--campaign-dir", final.campaign_dir, "--copy-receipt", final.copy_receipt,
                       "--asset-root", final.asset_root, "--final-config", final.config, "--opening-log", opening_log,
                       "--dev-campaign-dir", dev.campaign_dir, "--dev-config", dev.config, "--dev-asset-root",
                       dev.asset_root, "--rehearsal", "--out", out / "evaluate"])
    final_path, e5_path = out / "evaluate" / pv4.FINAL_REPORT_FILE, out / "evaluate" / pv4.E5_REPORT_FILE
    report = json.loads(final_path.read_text(encoding="utf-8"))
    report_e5 = json.loads(e5_path.read_text(encoding="utf-8"))
    labels = {**dv.ENGLISH_LABELS, "data_label": SYNTHETIC_DATA_LABEL}
    display = dv.render_all(report, report_e5, fit7, fit3, labels=labels)
    display_dir = root / "display"
    display_dir.mkdir()
    for name, text in display.items():
        (display_dir / name).write_text(text, encoding="utf-8")
    partial.update(
        evaluate=ev, final_report_path=str(final_path), e5_report_path=str(e5_path), display_dir=str(display_dir),
        display=sorted(display), data_label=SYNTHETIC_DATA_LABEL)
    partial["seconds"]["total"] = time.perf_counter() - t0
    return partial


# --- Task 16 additions: the planning probabilities ---------------------------------------------------

FAMILIES: Final = ("lognormal", "lognormal_rho", "gamma", "gamma_rho", "weibull", "weibull_rho")  # = FAMILIES_V4
STOP_LINE: Final = 0.8
RECORD_2: Final = "docs/decisions/2026-12-07-paper1-pre-dev-analysis-amendment.md §1.6 (ruling part D)"
NOT_MODELLED: Final = {
    "G1": "not a world quantity (telemetry qualification); attested on the pod",
    "G2": "PASS by construction in WP: ceiling K = 16, no other blocking, no preemption",
    "G3_dry_run": "cannot leave the support once max_supported_c_adm = 16 = K",
    "G4": "not a world quantity (K = 1 reduction test on the frozen code)",
    "G6": "not simulated (simulated drift / completion accounting of the frozen M3 on SELECTION)",
    "G7": "not a world quantity (decision records)",
    "G5": "not computed here (a diagnostic, record 2 §1.2; computed in the S11 world runs of Plan D Task 16)",
    "lambda_cap": "arrival rates use the world's true lambda_cap; the two-replicate estimate's error is not "
                  "modelled (the signed planning bundle's part d covers a mu(16) shift)",
}


def eligible_kernels(
    train: Sequence[Mapping[str, Any]], train_rho: Sequence[Mapping[str, Any]], selection: Sequence[Mapping[str, Any]],
    *, families: Sequence[str] = FAMILIES,
) -> dict[str, Any]:
    """Steps 1-2 of ``select_service_family_v4`` without the CRPS ranking: the eligible kernels and the
    step that found them (1, 2, or 3 = none). Same production calls, same order, same rows."""
    from analysis.main.length_model import v4_contract
    from analysis.main.service_model import (
        apply_mean_scale,
        duan_mean_scale,
        family_parts,
        fit_service,
        mean_preservation_check,
    )

    cfg = v4_contract()

    def fit_rows(fam: str) -> Sequence[Mapping[str, Any]]:
        return train_rho if family_parts(fam)[1] else train

    models: dict[str, Any] = {}
    checks: dict[str, dict[str, Any]] = {}
    failures: dict[str, str] = {}
    for fam in families:
        try:
            models[fam] = fit_service(fit_rows(fam), fam, cfg)
            checks[fam] = mean_preservation_check(models[fam], selection)
        except (ValueError, ZeroDivisionError, OverflowError) as exc:
            failures[fam] = str(exc)
            models.pop(fam, None)
    summary = {f: {"ratio": c["ratio"], "ci95": c["ci95"]} for f, c in checks.items()}
    eligible = [f for f in families if f in checks and checks[f]["eligible"]]
    if eligible:
        return {"eligible": eligible, "step": 1, "checks": summary, "failures": failures}
    after: dict[str, dict[str, Any]] = {}
    for fam, model in models.items():
        corrected = apply_mean_scale(model, duan_mean_scale(model, fit_rows(fam)))
        chk = mean_preservation_check(corrected, selection)
        after[fam] = {"ratio": chk["ratio"], "ci95": chk["ci95"], "eligible": chk["eligible"]}
    eligible = [f for f in families if f in after and after[f]["eligible"]]
    return {"eligible": eligible, "step": 2 if eligible else 3, "checks": summary, "checks_after_smearing": after,
            "failures": failures}


def support_by_basis(train_rows: Sequence[Mapping[str, Any]], *, model_id: str) -> dict[str, int]:
    """F3 support (``wp5_gates.g3_support``) on the fit rows of a ``*_rho`` kernel and of a non-rho kernel."""
    from analysis.preregistered.wp5_gates import g3_support

    return {"rho": int(g3_support(train_rows, winning_family="lognormal_rho", model_id=model_id)["max_supported_c_adm"]),
            "non_rho": int(g3_support(train_rows, winning_family="lognormal", model_id=model_id)["max_supported_c_adm"])}


def tsv_outcome(eligible: Sequence[str], support: Mapping[str, int]) -> dict[str, bool]:
    """Eligible kernel and c support to 16 on the winner's fit rows, read conservatively (any eligible
    ``*_rho`` kernel may win) and optimistically (some eligible kernel's rows reach 16)."""
    from analysis.main.service_model import family_parts

    if not eligible:
        return {"eligible_kernel": False, "support16_conservative": False, "support16_optimistic": False}
    needs = [support["rho"] if family_parts(f)[1] else support["non_rho"] for f in eligible]
    return {"eligible_kernel": True, "support16_conservative": min(needs) >= 16,
            "support16_optimistic": max(needs) >= 16}


def planning_replication(world: Any, replication: int) -> dict[str, Any]:
    """One simulated DEV design in WP and its eligible-kernel / support outcomes."""
    from analysis.rehearsal.worlds_v4 import WP_DEV_RUNS, dev_rows

    t0 = time.perf_counter()
    rows_by_model: dict[str, list[dict[str, Any]]] = {"main7b": [], "external3b": []}
    for run in WP_DEV_RUNS:
        rows_by_model[run.model_id].extend(dev_rows(world, run, replication=replication))
    seven = rows_by_model["main7b"]
    train = [r for r in seven if r["split"] == "TRAIN"]
    train_rho = [r for r in train if r["stage"] == "OPEN-DEV"]
    selection = [r for r in seven if r["split"] == "SELECTION"]
    t_sim = time.perf_counter() - t0
    elig = eligible_kernels(train, train_rho, selection)
    support = support_by_basis(train, model_id="main7b")
    support_3b = support_by_basis(rows_by_model["external3b"], model_id="external3b")
    out = tsv_outcome(elig["eligible"], support)
    return {"replication": replication, **out, "eligible": elig["eligible"], "step": elig["step"],
            "checks": elig["checks"], "checks_after_smearing": elig.get("checks_after_smearing"),
            "fit_failures": elig["failures"], "support_7b": support, "support_3b": support_3b,
            "c1_rows_7b_rho": sum(1 for r in train_rho if r["c_adm"] == 1),
            "c1_rows_3b_rho": sum(1 for r in rows_by_model["external3b"]
                                  if r["stage"] == "OPEN-DEV-3B" and r["c_adm"] == 1),
            "seconds": {"simulate": t_sim, "total": time.perf_counter() - t0}}


def _wilson(k: int, n: int, z: float = 1.959964) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    den = 1 + z * z / n
    mid = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (max(0.0, mid - half), min(1.0, mid + half))


def summarise_probabilities(reps: Sequence[Mapping[str, Any]], *, stop_line: float = STOP_LINE) -> dict[str, Any]:
    n = len(reps)

    def prob(pred: Any) -> dict[str, Any]:
        k = sum(1 for r in reps if pred(r))
        p = k / n if n else float("nan")
        return {"k": k, "n": n, "p": p, "wilson95": list(_wilson(k, n)), "stop_line": stop_line,
                "below_stop_line": p < stop_line}

    def s3b(r: Mapping[str, Any]) -> bool:
        return r["support_3b"]["rho"] >= 16

    return {
        "replications": n,
        "P_eligible_kernel": prob(lambda r: r["eligible_kernel"]),
        "P_all_tsv_conservative": prob(lambda r: r["support16_conservative"]),
        "P_all_tsv_optimistic": prob(lambda r: r["support16_optimistic"]),
        "P_support16_3b_rho_rows": prob(s3b),
        "P_all_tsv_conservative_and_3b_rho_rows": prob(lambda r: r["support16_conservative"] and s3b(r)),
    }


def _sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def run_planning(repo_dir: Path, out_path: Path, *, replications: int, start: int = 0) -> dict[str, Any]:
    from analysis.rehearsal.worlds_v4 import (
        WP_CAL_PATH,
        WP_DEV_RUNS,
        make_wp,
        planning_world_summary,
    )

    world = make_wp(repo_dir)
    t0 = time.time()
    reps = []
    for r in range(start, start + replications):
        reps.append(planning_replication(world, r))
        last = reps[-1]
        print(f"rep {r}: eligible {last['eligible']} step {last['step']} support7b {last['support_7b']} "
              f"support3b {last['support_3b']} {time.time() - t0:.0f}s", flush=True)
    out = {
        "schema": "paper1-s11-planning-probabilities-v1",
        "record": RECORD_2,
        "world": planning_world_summary(world),
        "world_calibration": {"path": str(WP_CAL_PATH), "sha256": _sha256(Path(repo_dir) / WP_CAL_PATH)},
        "dev_runs": [{"run_id": r.run_id, "model_id": r.model_id, "stage": r.stage, "cell_id": r.cell_id,
                      "split": r.split, "seed": r.seed, "n": r.n, "rho": r.rho, "closed_k": r.closed_k}
                     for r in WP_DEV_RUNS],
        "families": list(FAMILIES),
        "not_modelled": NOT_MODELLED,
        "probabilities": summarise_probabilities(reps),
        "replications": reps,
        "runtime_s": time.time() - t0,
    }
    Path(out_path).write_text(json.dumps(out, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return out


def merge_planning(parts: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Merge planning outputs of disjoint replication ranges (run in parallel) into one."""
    if not parts:
        raise ValueError("nothing to merge")
    same = ("schema", "world", "world_calibration", "dev_runs", "families", "not_modelled")
    for part in parts[1:]:
        for key in same:
            if part[key] != parts[0][key]:
                raise ValueError(f"planning parts differ in {key!r}")
    reps = sorted((r for p in parts for r in p["replications"]), key=lambda r: r["replication"])
    ids = [r["replication"] for r in reps]
    if len(set(ids)) != len(ids):
        raise ValueError("planning parts overlap in replications")
    out = {key: parts[0][key] for key in (*same, "record")}
    out.update(probabilities=summarise_probabilities(reps), replications=reps,
               runtime_s_by_part=[p["runtime_s"] for p in parts])
    return out


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    plan = sub.add_parser("planning", help="P(eligible kernel) and P(all TSV gates) in WP (Plan D Task 16)")
    plan.add_argument("--repo-dir", type=Path, default=Path.cwd())
    plan.add_argument("--replications", type=int, required=True)
    plan.add_argument("--start", type=int, default=0)
    plan.add_argument("--out", type=Path, required=True)
    merge = sub.add_parser("merge", help="merge planning outputs of disjoint replication ranges")
    merge.add_argument("parts", type=Path, nargs="+")
    merge.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command == "merge":
        out = merge_planning([json.loads(p.read_text(encoding="utf-8")) for p in args.parts])
        args.out.write_text(json.dumps(out, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    else:
        out = run_planning(args.repo_dir, args.out, replications=args.replications, start=args.start)
    json.dump(out["probabilities"], sys.stdout, indent=1, sort_keys=True)
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
