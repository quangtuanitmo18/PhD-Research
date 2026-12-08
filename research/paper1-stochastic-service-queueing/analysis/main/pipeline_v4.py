"""v4 analysis chain (Plan D, ``docs/plans/2026-12-05-paper1-main-d-s10-s11-plan.md``).

This file starts with the two FINAL report blocks that wire signed rules whose code already exists
(Category A, reviewer ruling 2026-12-07 C.4; phase-1 audit §6, C6):

- ``s7_block_v4``: the S7 capacity sensitivity at E3 0.85 and 0.92 (signed sample-size record
  2026-12-04 §5 S7, §6D.9), through ``s7_capacity_sensitivity.s7_report``. Reported beside the
  primary verdicts; it never changes them.
- ``m8_final_v4``: M8 N repeatability on FINAL (DR-4 §4 M8, from DR-3 R3.11), over all FINAL runs
  and per E3 load, through ``measurement_checks_v4.m8_n_repeatability``. Reported only, no gate.

Plan D Task 1 extends this file (``dev_row_sets`` and the rest of the chain); ``evaluate_final_v4``
(Plan D Task 10) adds the two blocks to its report as ``rep["s7"]`` and ``rep["m8_final"]``.
Nothing here reads request rows of the FINAL split by itself: the caller passes the per-run
summaries and records it obtained after the freeze receipt was verified.
"""

from __future__ import annotations

import dataclasses
import json
import math
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from analysis.main.length_model import FinalSplitLeakageError, require_split
from analysis.main.uncertainty import UncertaintyPolicy
from analysis.preregistered import measurement_checks_v4, s7_capacity_sensitivity

M8_FINAL_SCHEMA: Final = "paper1-m8-final-v4"
M8_FINAL_SCOPE: Final = "DR-4 §4 M8 (DR-3 R3.11): N repeatability on FINAL, reported only, no gate"


S6_CLOSING_REPORT_SCHEMA: Final = "paper1-nvidia-closing-capacity-v1"


def s6_ratio_from_closing_report(report: Mapping[str, Any]) -> float | None:
    """The S6 ratio S7 reads: the closing report's headline ``ratio``, mean(closing) / mean(opening) over
    seeds 1101 and 1102 (record 1 of 2026-12-07 §2, which replaces pre-DEV note §3 "the 1101 pair
    only"). The per-seed ratios in ``paired`` are reported beside it and never used by S7. None when the
    report has no headline (a seed not paired)."""
    if report.get("schema") != S6_CLOSING_REPORT_SCHEMA or report.get("pairing") != "REPLICATE_MEANS":
        raise ValueError(
            f"S7: not a {S6_CLOSING_REPORT_SCHEMA} report paired on replicate means (record 1 of 2026-12-07 §2)"
        )
    ratio = report.get("ratio")
    if ratio is None:
        return None
    if isinstance(ratio, bool) or not isinstance(ratio, (int, float)) or not (ratio > 0 and ratio < float("inf")):
        raise ValueError(f"S7: the closing report's ratio {ratio!r} is not a positive finite number")
    return float(ratio)


def s7_block_v4(
    *,
    measured: Mapping[str, Mapping[str, Mapping[str, Any]]],
    predict: Callable[[float], Mapping[str, Mapping[str, Mapping[str, Mapping[str, Any]]]]],
    primary_verdicts: Mapping[str, Mapping[str, Mapping[str, str]]],
    wald: Mapping[str, Any],
    s6_ratio: float | None,
    host_changed_run_ids: Collection[str] = (),
    batch_means: Mapping[str, Any] | None = None,
    policy: UncertaintyPolicy | None = None,
) -> dict[str, Any]:
    """The S7 block of the FINAL report (sample-size record §5 S7, §6D.9).

    ``measured`` and ``primary_verdicts`` are keyed by the S7 cells ``E3:0.85`` and ``E3:0.92``;
    ``predict(f)`` returns every model's per-run predictions at the uniform speed factor ``f``;
    ``wald`` is ``s7_capacity_sensitivity.mu16_wald_interval`` (or a NOT_COMPUTED record) and
    ``s6_ratio`` the S6 closing-to-opening ratio on the replicate means (record 1 of 2026-12-07 §2,
    ``s6_ratio_from_closing_report``), or ``None``. The primary verdicts passed in are left exactly as
    they were.
    """
    before = json.dumps(primary_verdicts, sort_keys=True)
    block = s7_capacity_sensitivity.s7_report(
        measured=measured, predict=predict, primary_verdicts=primary_verdicts, wald=wald,
        s6_ratio=s6_ratio, host_changed_run_ids=host_changed_run_ids, batch_means=batch_means,
        policy=policy,
    )
    if json.dumps(primary_verdicts, sort_keys=True) != before or block.get("primary_verdicts_changed") is not False:
        raise ValueError("S7 must never change a primary verdict (sample-size record §5 S7)")
    return block


def _m8_rows(
    records: Sequence[Mapping[str, Any]], inventory_by_request: Mapping[str, Mapping[str, Any]], run_id: str
) -> list[dict[str, Any]]:
    """The three fields M8 reads: prompt_id and l_bin from the inventory, N from the record."""
    rows: list[dict[str, Any]] = []
    for rec in records:
        request_id = str(rec["request_id"])
        inv = inventory_by_request.get(request_id)
        if inv is None:
            raise ValueError(f"M8: {run_id}: request {request_id} is not in the measurement inventory")
        rows.append({"prompt_id": inv.get("prompt_id"), "l_bin": inv.get("l_bin"),
                     "output_tokens_actual": rec.get("output_tokens")})
    return rows


def m8_final_v4(
    final_records_by_run: Mapping[str, Sequence[Mapping[str, Any]]],
    *,
    inventory_by_request: Mapping[str, Mapping[str, Any]],
    repeat_subset: Mapping[int, Sequence[str]],
    load_by_run: Mapping[str, float],
) -> dict[str, Any]:
    """M8 on FINAL (DR-4 §4 M8, DR-3 R3.11): over all FINAL runs and per E3 load. Reported, no gate.

    ``final_records_by_run`` maps a FINAL run id to its request records; only ``request_id`` (the
    join key) and ``output_tokens`` are read from them. ``inventory_by_request`` is the measurement
    inventory by request id (``prompt_id``, ``l_bin``); ``repeat_subset`` maps a MIX1 mark to the
    FINAL repeat prompt ids; ``load_by_run`` maps each E3 FINAL run to its rho_nominal.
    """
    unknown = sorted(set(load_by_run) - set(final_records_by_run))
    if unknown:
        raise ValueError(f"M8: load_by_run names runs that are not FINAL runs given: {unknown}")
    rows_by_run = {run: _m8_rows(recs, inventory_by_request, run) for run, recs in sorted(final_records_by_run.items())}
    by_load: dict[str, Any] = {}
    for load in sorted({float(v) for v in load_by_run.values()}):
        runs = {r: rows_by_run[r] for r, v in load_by_run.items() if float(v) == load}
        by_load[f"{load:.2f}"] = measurement_checks_v4.m8_n_repeatability(runs, repeat_subset)
    return {
        "schema_version": M8_FINAL_SCHEMA,
        "status": measurement_checks_v4.REPORTED,
        "gate": None,
        "scope": M8_FINAL_SCOPE,
        "all_runs": measurement_checks_v4.m8_n_repeatability(rows_by_run, repeat_subset),
        "by_e3_load": by_load,
    }


# ------------------------------------------------------------------------------------------------
# Plan D Task 1: DEV row sets (DR-2 R4.4; reviewer ruling 2026-12-07 C.2 A1; record 2 of 2026-12-07
# §2.2; H3 amendment 2026-12-07 §2.8; reviewer ruling 2026-12-08 Q3)

# Record 2 of 2026-12-07 (pre-DEV analysis amendment) §2.2: the candidate set is the six kernels
# {lognormal, gamma, Weibull} x {base, _rho}; the *_q names left. (Plan D's "12 kernels" is read with
# this set, record 2 §2.6.)
FAMILIES_V4: Final = ("lognormal", "lognormal_rho", "gamma", "gamma_rho", "weibull", "weibull_rho")
OPEN_DEV_SELECTION_SEEDS: Final = (47, 61, 79)
OPEN_DEV_SELECTION_LOADS: Final = (0.40, 0.75, 0.92)
# Seeds of a replacement run of a lost OPEN-DEV SELECTION run (R1 §6.1 a). Their analysis role
# (reviewer ruling 2026-12-08 Q3) waits for a signed Category B note; until then they are refused.
REPLACEMENT_SEEDS: Final = (127, 131, 137)
REPLACEMENT_ROLE_PENDING: Final = (
    "REPLACEMENT_RUN_ROLE_PENDING: a replacement run (seeds 127/131/137) takes the lost run's place "
    "only under the Category B note that reviewer ruling 2026-12-08 Q3 requires; that note is not signed"
)
_STAGES: Final = {"main7b": ("CL-MIX1", "OPEN-DEV"), "external3b": ("CL-MIX1-3B", "OPEN-DEV-3B")}
S0_CELL: Final = "K01"
E1_STAGE: Final = "E1"



@dataclass(frozen=True)
class DevRows:
    """The DEV row sets of one model (Plan D Task 1). Rows are ``model_rows_v4`` rows."""

    model_id: str
    train_kernel: tuple[Mapping[str, Any], ...]  # NATURAL_EOS TRAIN rows of CL-MIX1 and OPEN-DEV
    train_rho: tuple[Mapping[str, Any], ...]  # the OPEN-DEV ones (DR-2 R4.4 point 1)
    train_length: tuple[Mapping[str, Any], ...]  # = train_kernel
    s0_rows: tuple[Mapping[str, Any], ...]  # E1 FIXED_LENGTH TRAIN + CL-MIX1 K01 TRAIN
    selection_family: tuple[Mapping[str, Any], ...]  # OPEN-DEV SELECTION, seeds 47/61/79
    selection_other: tuple[Mapping[str, Any], ...]  # every other SELECTION row of the model


def _require_nonempty(rows: Sequence[Mapping[str, Any]], name: str, model_id: str) -> None:
    if not rows:
        raise ValueError(f"dev_row_sets: {model_id}: the {name} subset is empty")


def dev_row_sets(
    rows: Sequence[Mapping[str, Any]], *, model_id: str, require_selection: bool = True
) -> DevRows:
    """Split DEV rows of one model into the sets of Plan D Task 1.

    Stages are matched by model (7B ``CL-MIX1`` / ``OPEN-DEV``, 3B ``CL-MIX1-3B`` / ``OPEN-DEV-3B``).
    A FINAL row raises ``FinalSplitLeakageError``. An empty ``train_kernel``, ``train_rho`` or
    ``s0_rows`` (and ``selection_family`` when ``require_selection``) raises ``ValueError`` naming the
    subset. With ``require_selection`` the OPEN-DEV SELECTION rows must be exactly 9 runs, one per
    seed 47/61/79 and load 0.40/0.75/0.92; a run of a replacement seed (127/131/137) is refused
    until its analysis role is signed (reviewer ruling 2026-12-08 Q3).
    """
    if model_id not in _STAGES:
        raise ValueError(f"dev_row_sets: unknown model_id {model_id!r}")
    closed, open_dev = _STAGES[model_id]
    for row in rows:
        if str(row.get("split", "")).strip().upper() == "FINAL":
            raise FinalSplitLeakageError("dev_row_sets forbidden from reading FINAL split")
    mine = [r for r in rows if r.get("model_id") == model_id]
    train = [r for r in mine if r.get("split") == "TRAIN"]
    selection = [r for r in mine if r.get("split") == "SELECTION"]
    train_kernel = [r for r in train if r.get("stage") in (closed, open_dev) and r.get("generation_mode") == "NATURAL_EOS"]
    train_rho = [r for r in train_kernel if r.get("stage") == open_dev]
    s0_rows = [r for r in train if (r.get("stage") == E1_STAGE and r.get("generation_mode") == "FIXED_LENGTH")
               or (r.get("stage") == closed and r.get("cell_id") == S0_CELL)]
    family = [r for r in selection if r.get("stage") == open_dev]
    other = [r for r in selection if r.get("stage") != open_dev]
    for name, subset in (("train_kernel", train_kernel), ("train_rho", train_rho), ("s0_rows", s0_rows)):
        _require_nonempty(subset, name, model_id)
    if require_selection:
        _require_nonempty(family, "selection_family", model_id)
        _check_selection_family(family)
    for name, subset in (("train_kernel", train_kernel), ("s0_rows", s0_rows)):
        require_split(subset, "TRAIN", caller=f"dev_row_sets({name})")
    if family:
        require_split(family, "SELECTION", caller="dev_row_sets(selection_family)")
    return DevRows(
        model_id=model_id, train_kernel=tuple(train_kernel), train_rho=tuple(train_rho),
        train_length=tuple(train_kernel), s0_rows=tuple(s0_rows), selection_family=tuple(family),
        selection_other=tuple(other),
    )


def _check_selection_family(family: Sequence[Mapping[str, Any]]) -> None:
    runs: dict[str, tuple[int, float]] = {}
    for row in family:
        seed, rho = int(row["seed"]), row.get("rho_target")
        if seed in REPLACEMENT_SEEDS:
            raise ValueError(f"dev_row_sets: run {row['run_id']}: {REPLACEMENT_ROLE_PENDING}")
        if seed not in OPEN_DEV_SELECTION_SEEDS or rho is None:
            raise ValueError(f"dev_row_sets: run {row['run_id']} (seed {seed}, rho {rho!r}) is not an OPEN-DEV SELECTION run")
        key = (seed, round(float(rho), 6))
        if runs.setdefault(str(row["run_id"]), key) != key:
            raise ValueError(f"dev_row_sets: run {row['run_id']} mixes seeds or loads")
    cells = sorted(runs.values())
    want = sorted((s, round(l, 6)) for s in OPEN_DEV_SELECTION_SEEDS for l in OPEN_DEV_SELECTION_LOADS)
    if cells != want:
        raise ValueError(
            f"dev_row_sets: the family selection needs 9 OPEN-DEV SELECTION runs, one per seed "
            f"{list(OPEN_DEV_SELECTION_SEEDS)} and load {list(OPEN_DEV_SELECTION_LOADS)}; got {cells}"
        )


# ------------------------------------------------------------------------------------------------
# Plan D Task 4, H3 part: DevFit.h3 (signed H3 amendment 2026-12-07 §2, §3, §5, §9)

H3_MODEL_ID: Final = "main7b"


def _kernel_x_z(model: Any, row: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, int]]:
    """x and z of the frozen kernel for a row, as ``service_model._oracle_mean_s`` builds them."""
    from analysis.main.length_model import default_task_class
    from analysis.main.service_model import family_parts

    x: dict[str, Any] = {
        "input_tokens": int(row["input_tokens"]),
        "task_class": str(row.get("task_class", default_task_class(model.task_classes))),
        "generation_mode": str(row.get("generation_mode", "NATURAL_EOS")),
    }
    if family_parts(model.family)[1]:
        x["rho_target"] = row.get("rho_target")
    return x, {"c_adm": int(row["c_adm"]), "q_adm": int(row.get("q_adm", 0))}


def h3_request_row(row: Mapping[str, Any]) -> bool:
    """The request filter of H3 amendment 2026-12-07 §2: a completed, state-qualified NATURAL_EOS row.
    Shared by ``h3_dev_v4`` and ``q_adm_residual_diagnostic`` (reviewer ruling 2026-12-08 (second)
    Q26 (c)); ``model_rows_v4`` rows are completed by construction (``completed`` is True)."""
    return (row.get("completed") is True and row.get("state_qualified") is True
            and row.get("generation_mode") == "NATURAL_EOS")


def h3_dev_v4(
    dev: DevRows,
    admissions_by_run: Mapping[str, Sequence[Mapping[str, Any]]],
    *,
    selection_report: Any | None,
    lambda_cap_rps: float,
    policy: UncertaintyPolicy | None = None,
) -> dict[str, Any]:
    """H3 on the OPEN-DEV SELECTION runs of main7b (H3 amendment §2-§3, §5), for ``DevFit.h3``.

    ``selection_report`` is the ``SelectionReport`` of ``select_service_family_v4`` (``None`` when no
    kernel qualified: H3 is NOT_EVALUATED, NO_QUALIFIED_KERNEL, §2.7). Its ``winning_model`` (with the
    Duan factor already in its intercept, §2.1) gives S-hat_i = E[S | x, z, N] and E[ln S | x, z, N].
    ``admissions_by_run`` is ``model_rows_v4``'s report entry. ``lambda_cap_rps`` is lambda-hat_cap of
    main7b from the capacity report; lambda_r = rho_nom,r x lambda_cap (§2.6). Requests i are the
    completed, state-qualified NATURAL_EOS rows of ``dev.selection_family`` (§2); A_i is always
    counted on the full run (§2.8).
    """
    from analysis.main import evaluation_v4 as ev
    from analysis.main.service_model import (
        distribution_moments,
        expected_log_s,
        service_distribution_spec,
    )

    if dev.model_id != H3_MODEL_ID:
        raise ValueError(f"H3 is computed on {H3_MODEL_ID} only (H3 amendment §2.8), not {dev.model_id!r}")
    if selection_report is None:
        return ev.h3_not_evaluated(ev.H3_NO_QUALIFIED_KERNEL)
    if not (isinstance(lambda_cap_rps, (int, float)) and lambda_cap_rps > 0 and lambda_cap_rps < float("inf")):
        raise ValueError(f"H3 needs a positive finite lambda_cap, got {lambda_cap_rps!r}")
    _check_selection_family(dev.selection_family)
    model = selection_report.winning_model
    by_run: dict[str, list[Mapping[str, Any]]] = {}
    for row in dev.selection_family:
        by_run.setdefault(str(row["run_id"]), []).append(row)
    runs: dict[str, dict[str, Any]] = {}
    for run_id, rows in sorted(by_run.items()):
        if run_id not in admissions_by_run:
            raise ValueError(f"H3: run {run_id} has no admission list (no readable admission trace)")
        admissions = [(int(a["native_scheduled_ns"]), a.get("decision_id")) for a in admissions_by_run[run_id]]
        requests = []
        for row in rows:
            if not h3_request_row(row):
                continue
            if row.get("native_scheduled_ns") is None:
                raise ValueError(f"H3: {run_id}: attempt {row.get('attempt_index')} has no FIRST_SCHEDULED time")
            x, z = _kernel_x_z(model, row)
            spec = service_distribution_spec(model, x, z, int(row["output_tokens"]))
            requests.append({
                "native_scheduled_ns": int(row["native_scheduled_ns"]), "decision_id": row.get("decision_id"),
                "s_hat_s": float(distribution_moments(spec)[0]), "e_log_s": expected_log_s(spec),
                "service_s": float(row["service_s"]), "c_adm": z["c_adm"], "q_adm": z["q_adm"],
            })
        rho_nom = float(rows[0]["rho_target"])
        runs[run_id] = {
            "seed": int(rows[0]["seed"]), "rho_nom": rho_nom,
            "series": ev.h3_run_series(requests, admissions, lambda_r_rps=rho_nom * float(lambda_cap_rps),
                                       run_id=run_id),
        }
    result = ev.h3_admission_independence(runs, kernel_family=model.family, kernel_dispersion=model.dispersion,
                                          policy=policy)
    result["lambda_cap_rps"] = float(lambda_cap_rps)
    result["winning_family"] = selection_report.winning_family
    return result


# ------------------------------------------------------------------------------------------------
# Batch plan A3: the Q_adm residual diagnostic (record 2 of 2026-12-07 §2.4; Category A, reviewer
# ruling 2026-12-08 Q2). Diagnostic only: it gates nothing and Q_adm is never a kernel covariate.

Q_ADM_DIAGNOSTIC_N_MIN: Final = 100  # record 2 §2.4: "mean residual per Q_adm level with n >= 100"
Q_ADM_DIAGNOSTIC_RECORD: Final = "record 2 of 2026-12-07 §2.4"


def _ols(xs: Sequence[float], ys: Sequence[float]) -> tuple[float, float]:
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True)) / sxx
    return slope, my - slope * mx


def q_adm_residual_diagnostic(model: Any, rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Record 2 §2.4: on SELECTION, the residual r = ln S - E[ln S | x, z, N] under the frozen kernel
    ``model`` against ln(1+Q_adm): the mean residual per Q_adm level with n >= ``Q_ADM_DIAGNOSTIC_N_MIN``
    (a level below it is counted, its mean not reported) and the descriptive OLS slope (with intercept)
    of r on ln(1+Q_adm) over every row. ``model`` is used as frozen (a Duan factor in its intercept
    shifts every residual by the same constant). Gates nothing; changes no kernel.

    Rows: those passing the H3 §2 filter ``h3_request_row`` (completed, state-qualified, NATURAL_EOS;
    reviewer ruling 2026-12-08 (second) Q26 (c)); the others are excluded and counted."""
    import math

    from analysis.main.service_model import expected_log_s, service_distribution_spec

    if not rows:
        raise ValueError("Q_adm residual diagnostic: no rows")
    if getattr(model, "uses_q_adm", False):
        raise ValueError(f"Q_adm residual diagnostic: kernel {model.family!r} reads Q_adm ({Q_ADM_DIAGNOSTIC_RECORD}, §2.2)")
    for row in rows:
        if str(row.get("split", "")).strip().upper() != "SELECTION":
            raise ValueError(f"Q_adm residual diagnostic: row {row.get('request_id')} is not a SELECTION row")
    kept = [row for row in rows if h3_request_row(row)]
    if not kept:
        raise ValueError("Q_adm residual diagnostic: no row passes the H3 §2 filter (completed, state-qualified, "
                         "NATURAL_EOS)")
    by_level: dict[int, list[float]] = {}
    xs: list[float] = []
    ys: list[float] = []
    for row in kept:
        q = row.get("q_adm")
        if isinstance(q, bool) or not isinstance(q, int) or q < 0:
            raise ValueError(f"Q_adm residual diagnostic: row {row.get('request_id')} has q_adm {q!r}")
        s_val = row.get("service_s")
        if isinstance(s_val, bool) or not isinstance(s_val, (int, float)) or not (0.0 < float(s_val) < math.inf):
            raise ValueError(f"Q_adm residual diagnostic: row {row.get('request_id')} has service_s {s_val!r}")
        x, z = _kernel_x_z(model, row)
        spec = service_distribution_spec(model, x, z, int(row["output_tokens"]))
        r = math.log(float(s_val)) - expected_log_s(spec)
        by_level.setdefault(q, []).append(r)
        xs.append(math.log1p(q))
        ys.append(r)
    levels = {}
    for q in sorted(by_level):
        vals = by_level[q]
        enough = len(vals) >= Q_ADM_DIAGNOSTIC_N_MIN
        levels[str(q)] = {"n": len(vals), "mean_residual": sum(vals) / len(vals) if enough else None,
                          "reported": enough}
    if len(by_level) < 2:
        slope = {"slope": None, "intercept": None, "n": len(ys), "reason": "fewer than two distinct Q_adm levels"}
    else:
        b, a = _ols(xs, ys)
        slope = {"slope": b, "intercept": a, "n": len(ys)}
    return {
        "diagnostic": "Q_ADM_RESIDUAL",
        "record": Q_ADM_DIAGNOSTIC_RECORD,
        "split": "SELECTION",
        "gate": False,
        "kernel_covariate": False,
        "kernel_family": str(model.family),
        "residual": "ln S - E[ln S | x, z, N] under the frozen kernel",
        "n_min": Q_ADM_DIAGNOSTIC_N_MIN,
        "row_filter": "H3 amendment 2026-12-07 §2: completed, state-qualified, NATURAL_EOS (h3_request_row)",
        "n_rows": len(ys),
        "n_rows_excluded": len(rows) - len(kept),
        "by_q_adm": levels,
        "slope_on_ln1p_q_adm": slope,
    }


Q_ADM_NOT_EVALUATED: Final = {"status": "NOT_EVALUATED", "reason": "NO_QUALIFIED_KERNEL", "gate": False}


# ------------------------------------------------------------------------------------------------
# Plan D Task 4: fit_dev_v4 and DevFit (no FINAL input). Record 2 of 2026-12-07 §2.2 (six kernels),
# §3 (mean-preservation gate as the code computes it; train_rho per DR-2 R4.4 point 1); record 1 of
# 2026-12-07 §5e and §12 item 2 (mu-hat pools every OPEN-DEV TRAIN cell of the model, 0.20
# included); H3 amendment 2026-12-07 (DevFit.h3); reviewer ruling 2026-12-05 B point 7 and C
# (non-rho kernels and the hazard on CL-MIX1 + OPEN-DEV NATURAL_EOS TRAIN, without E1); reviewer
# ruling 2026-12-08.

DEV_FIT_SCHEMA: Final = "paper1-dev-fit-v4"
DEV_FIT_FILE: Final = "dev-fit.json"
DEV_FIT_EVIDENCE_KIND: Final = "CAMPAIGN_V4_DEV"
B0_FAMILY: Final = "token_linear"  # B0, never a candidate (b4 record §8 point 1)
MU_HAT_K: Final = 16
S0_NOT_FITTED_NO_KERNEL: Final = (
    "NOT_FITTED: no qualified kernel, so no winning base family for S0 (fit_s0 takes the winner's "
    "base family); Plan D Task 4 states no other family"
)


@dataclass(frozen=True)
class DevFit:
    """The DEV fit of one model (Plan D Task 4). Every mapping is JSON-normalised, so that
    ``load_dev_fit(write_dev_fit(fit)) == fit``. ``s0_identity`` is the ``s0_identity_payload`` of the
    S0 fit (the form the freeze stores; ``None`` when S0 was not fitted, see ``s0_status``)."""

    model_id: str
    length_model: Any
    selection_report: Any | None
    mean_preservation: dict[str, Any]
    baseline: Any
    s0_identity: dict[str, Any] | None
    s0_status: str
    mu_hat: dict[str, Any]
    lambda_cap_rps: float | None
    deadlines_s: tuple[float, ...]
    deadline_source: dict[str, Any]
    d0_s: float
    h3: dict[str, Any]
    q_adm_residual: dict[str, Any]  # record 2 §2.4 (batch plan A3): diagnostic only
    hazard_side_check: dict[str, Any]
    provenance: dict[str, Any]
    b4_fallback_rows_by_family: dict[str, int]
    timing_s: dict[str, float]


def _jsonable(value: Any) -> Any:
    from analysis.main.service_model import _canonical_json_bytes

    return json.loads(_canonical_json_bytes({"v": value}))["v"]


def b4_fallback_rows(diag: Mapping[str, Any]) -> int:
    """Rows of one family's SELECTION scoring that fell back from b4 to the current routine (b4
    record §8 point 4). The only reader of the per-routine counts: ``crps_routine_counts`` under the
    key ``probability_scores.CRPS_ROUTINE_FALLBACK``, cross-checked with ``crps_fallback_rows``.
    (Plan D sketched a ``routine_counts`` dict keyed ``"B4"``; the b4 code writes these keys.)"""
    from analysis.main.probability_scores import CRPS_ROUTINE_FALLBACK

    counts = diag.get("crps_routine_counts")
    if not isinstance(counts, Mapping) or CRPS_ROUTINE_FALLBACK not in counts:
        raise ValueError("b4 fallback count: the diagnostics carry no b4 routine counts (not a b4 scoring)")
    rows = counts[CRPS_ROUTINE_FALLBACK]
    if type(rows) is not int or rows < 0 or diag.get("crps_fallback_rows", rows) != rows:
        raise ValueError(f"b4 fallback count: inconsistent fallback rows {rows!r} / {diag.get('crps_fallback_rows')!r}")
    return rows


def deadline_source_v4(freeze: Any, model_id: str) -> dict[str, Any]:
    """The v4 ``deadline_source``: the adapter's (model, grid in ms, scenario-freeze SHA-256) plus the
    model's labelled DEADLINE-CAL quantiles (DR-5 R5.6), which ``primary_deadline_s`` requires."""
    from analysis.adapter.common import deadline_source

    labelled = (getattr(freeze, "deadline_quantiles_ms", None) or {}).get(model_id)
    if not labelled:
        raise ValueError(f"the scenario freeze has no labelled deadline quantiles for {model_id} (DR-5 R5.6)")
    return {**deadline_source(freeze, model_id), "deadline_quantiles_ms": {k: float(v) for k, v in labelled.items()}}


def _mu_hat_of_model(campaign_dir: Path, asset_root: Path, model_id: str) -> dict[str, Any]:
    """mu-hat(c) of the model from its CL-MIX1 + OPEN-DEV TRAIN runs at every load (DR-2 R2.5 as
    amended by record 1 of 2026-12-07 §5e / §12 item 2), through ``diagnostics_v4.mu_hat_section``."""
    from analysis.preregistered.campaign_rows import load_rows
    from analysis.preregistered.diagnostics_v4 import mu_hat_section
    from analysis.preregistered.raw_bundle_fields_v4 import read_raw_fields

    loaded = load_rows(campaign_dir, asset_root, splits=["TRAIN"])
    raws = read_raw_fields(campaign_dir, loaded)
    runs = {run_id: {"split": "TRAIN", "stage": meta.get("stage"), "cell_id": meta.get("cell_id"),
                     "model_id": meta.get("model_id")}
            for run_id, meta in loaded.run_meta.items() if run_id in raws}
    section = mu_hat_section(campaign_dir, runs, raws, k=MU_HAT_K)
    model = (section.get("models") or {}).get(model_id)
    if model is None:
        return {"status": "NOT_COMPUTED", "reason": section.get("reason"), "lambda_cap_hat_rps": None}
    return dict(model)


def fit_dev_v4(campaign_dir: Path, asset_root: Path, campaign_config: Path, *, model_id: str = "main7b") -> DevFit:
    """The DEV fit of main7b from a collected campaign v4 DEV tree (Plan D Task 4). TRAIN and
    SELECTION rows only (``model_rows_v4`` refuses FINAL; ``load_rows`` never opens ``sealed-final/``).

    Fits: the length hazard on ``train_length``; the six kernels of ``FAMILIES_V4`` selected on the 9
    OPEN-DEV SELECTION runs (``*_rho`` on ``train_rho``); B0 (token_linear) on ``train_kernel``; S0 on
    ``s0_rows`` with the winner's base family; mu-hat(c) and lambda-hat_cap; the deadline grid and d0;
    H3 (``h3_dev_v4``); the R3.7 hazard side check (reported). 3B (no SELECTION) is fitted by Plan D
    Task 6, not here.
    """
    import time

    from analysis.adapter.common import frozen_deadlines_s, load_scenario_freeze, run_plans
    from analysis.adapter.model_rows import model_rows_v4, split_sha256
    from analysis.main import service_model as sm
    from analysis.main.evaluate import compute_fitted_model_sha256
    from analysis.main.length_model import (
        fit_length,
        fit_length_augmented,
        score_hazard_on_selection,
        v4_contract,
    )

    if model_id != H3_MODEL_ID:
        raise ValueError(f"fit_dev_v4 fits {H3_MODEL_ID}; {model_id!r} has no SELECTION (DR-4) and is fitted by "
                         "fit_3b_v4 (Plan D Task 6)")
    campaign_dir, asset_root = Path(campaign_dir), Path(asset_root)
    timing: dict[str, float] = {}
    clock = time.perf_counter()

    def lap(name: str) -> None:
        nonlocal clock
        now = time.perf_counter()
        timing[name] = now - clock
        clock = now

    cfg = v4_contract()
    plans = run_plans(Path(campaign_config))
    rows, rows_report = model_rows_v4(campaign_dir, asset_root, splits=["TRAIN", "SELECTION"], plans=plans)
    dev = dev_row_sets(rows, model_id=model_id, require_selection=True)
    lap("rows")
    length_model = fit_length(list(dev.train_length), cfg)
    lap("length_model")
    # R3.7 side check (reported, never used for the freeze): fitted on the hazard's TRAIN rows and
    # scored on the SELECTION rows of the same stages and mode (CL-MIX1 + OPEN-DEV NATURAL_EOS).
    closed, open_dev = _STAGES[model_id]
    side_sel = [r for r in (*dev.selection_family, *dev.selection_other)
                if r.get("stage") in (closed, open_dev) and r.get("generation_mode") == "NATURAL_EOS"]
    augmented = fit_length_augmented(list(dev.train_length), cfg)
    hazard_side_check = score_hazard_on_selection(length_model, augmented, side_sel)
    lap("hazard_side_check")
    report, mean_record = sm.select_service_family_v4(
        list(dev.train_kernel), list(dev.selection_family), families=FAMILIES_V4, contract=cfg,
        length_model=length_model, train_rho=list(dev.train_rho),
    )
    lap("selection")
    baseline = sm.fit_service(list(dev.train_kernel), B0_FAMILY, cfg)
    lap("baseline")
    if report is None:
        s0_identity, s0_status = None, S0_NOT_FITTED_NO_KERNEL
    else:
        s0_fit = sm.fit_s0(list(dev.s0_rows), winning_family=report.winning_family, contract=cfg,
                           length_model=length_model)
        s0_identity, s0_status = sm.s0_identity_payload(s0_fit), s0_fit.status
    lap("s0")
    mu_hat = _mu_hat_of_model(campaign_dir, asset_root, model_id)
    lambda_cap = mu_hat.get("lambda_cap_hat_rps")
    lap("mu_hat")
    freeze = load_scenario_freeze(campaign_dir)
    deadlines = frozen_deadlines_s(freeze, model_id)
    source = deadline_source_v4(freeze, model_id)
    d0 = sm.primary_deadline_s({"deadlines_s": list(deadlines), "deadline_source": source})
    lap("deadlines")
    if report is None:
        h3 = h3_dev_v4(dev, rows_report["admissions_by_run"], selection_report=None, lambda_cap_rps=0.0)
    elif lambda_cap is None:
        # no signed NOT_EVALUATED reason covers a missing capacity report: refused, not labelled
        raise ValueError(f"H3 needs lambda-hat_cap of {model_id}: {mu_hat.get('lambda_cap_problem') or mu_hat.get('reason')}")
    else:
        h3 = h3_dev_v4(dev, rows_report["admissions_by_run"], selection_report=report,
                       lambda_cap_rps=float(lambda_cap))
    lap("h3")
    q_adm_residual = (dict(Q_ADM_NOT_EVALUATED) if report is None
                      else q_adm_residual_diagnostic(report.winning_model, dev.selection_family))
    lap("q_adm_residual")
    fallback = ({} if report is None else
                {fam: b4_fallback_rows(diag) for fam, diag in sorted(report.numerical_diagnostics_by_family.items())})
    provenance = {
        "train_split_sha256": split_sha256(dev.train_kernel),
        "train_rho_split_sha256": split_sha256(dev.train_rho),
        "s0_split_sha256": split_sha256(dev.s0_rows),
        "selection_split_sha256": split_sha256(dev.selection_family),
        "train_run_ids": sorted({str(r["run_id"]) for r in dev.train_kernel}),
        "train_rho_run_ids": sorted({str(r["run_id"]) for r in dev.train_rho}),
        "selection_run_ids": sorted({str(r["run_id"]) for r in dev.selection_family}),
        "evidence_kind": DEV_FIT_EVIDENCE_KIND,
        "ledger_sha256": rows_report["ledger_sha256"],
        "asset_manifest_sha256": rows_report["asset_manifest_sha256"],
        "fitted_model_sha256": None if report is None or s0_identity is None
        else compute_fitted_model_sha256(report, length_model, s0_fit),
    }
    return DevFit(
        model_id=model_id, length_model=length_model, selection_report=report,
        mean_preservation=_jsonable(mean_record), baseline=baseline, s0_identity=_jsonable(s0_identity),
        s0_status=s0_status, mu_hat=_jsonable(mu_hat),
        lambda_cap_rps=None if lambda_cap is None else float(lambda_cap),
        deadlines_s=tuple(float(d) for d in deadlines), deadline_source=_jsonable(source), d0_s=float(d0),
        h3=_jsonable(h3), q_adm_residual=_jsonable(q_adm_residual),
        hazard_side_check=_jsonable(hazard_side_check), provenance=_jsonable(provenance),
        b4_fallback_rows_by_family=fallback, timing_s=_jsonable(timing),
    )


def _dev_fit_payload(fit: DevFit) -> dict[str, Any]:
    from analysis.main import service_model as sm

    return {
        "schema_version": DEV_FIT_SCHEMA,
        "model_id": fit.model_id,
        "length_model": sm._length_model_to_payload(fit.length_model),
        "selection_report": None if fit.selection_report is None else sm._selection_report_to_payload(fit.selection_report),
        "mean_preservation": fit.mean_preservation,
        "baseline": sm._service_model_to_payload(fit.baseline, "baseline"),
        "s0_identity": fit.s0_identity,
        "s0_status": fit.s0_status,
        "mu_hat": fit.mu_hat,
        "lambda_cap_rps": fit.lambda_cap_rps,
        "deadlines_s": list(fit.deadlines_s),
        "deadline_source": fit.deadline_source,
        "d0_s": fit.d0_s,
        "h3": fit.h3,
        "q_adm_residual": fit.q_adm_residual,
        "hazard_side_check": fit.hazard_side_check,
        "provenance": fit.provenance,
        "b4_fallback_rows_by_family": fit.b4_fallback_rows_by_family,
        "timing_s": fit.timing_s,
    }


def write_dev_fit(fit: DevFit, out_dir: Path) -> dict[str, str]:
    """Write ``dev-fit.json`` (canonical bytes) into a new directory; never overwrites."""
    import hashlib

    from analysis.main.service_model import _canonical_json_bytes

    out_dir = Path(out_dir)
    if out_dir.exists() or out_dir.is_symlink():
        raise FileExistsError(f"{out_dir} exists; the DEV fit is written once")
    data = _canonical_json_bytes(_dev_fit_payload(fit))
    out_dir.mkdir(parents=True)
    path = out_dir / DEV_FIT_FILE
    with path.open("xb") as handle:
        handle.write(data)
    return {"path": str(path), "sha256": hashlib.sha256(data).hexdigest()}


def load_dev_fit(path: Path, *, expected_sha256: str) -> DevFit:
    """Read ``dev-fit.json`` whose bytes hash to ``expected_sha256`` (``ManifestIntegrityError``
    otherwise) and rebuild the ``DevFit``."""
    import hashlib

    from analysis.main import service_model as sm

    data = Path(path).read_bytes()
    actual = hashlib.sha256(data).hexdigest()
    if actual != expected_sha256:
        raise sm.ManifestIntegrityError(f"{path}: SHA-256 {actual} is not the expected {expected_sha256}")
    body = sm._strict_json_loads(data.decode("utf-8"), context=str(path))
    if body.get("schema_version") != DEV_FIT_SCHEMA:
        raise sm.ManifestIntegrityError(f"{path}: schema_version {body.get('schema_version')!r} is not {DEV_FIT_SCHEMA}")
    if _canonical_bytes_of(body) != data:
        raise sm.ManifestIntegrityError(f"{path}: not the canonical bytes of its payload")
    sel = body["selection_report"]
    return DevFit(
        model_id=str(body["model_id"]),
        length_model=sm._length_model_from_payload(body["length_model"]),
        selection_report=None if sel is None else sm._selection_report_from_payload(sel),
        mean_preservation=body["mean_preservation"],
        baseline=sm._service_model_from_payload(body["baseline"], "baseline"),
        s0_identity=body["s0_identity"],
        s0_status=str(body["s0_status"]),
        mu_hat=body["mu_hat"],
        lambda_cap_rps=body["lambda_cap_rps"],
        deadlines_s=tuple(float(d) for d in body["deadlines_s"]),
        deadline_source=body["deadline_source"],
        d0_s=float(body["d0_s"]),
        h3=body["h3"],
        q_adm_residual=body["q_adm_residual"],
        hazard_side_check=body["hazard_side_check"],
        provenance=body["provenance"],
        b4_fallback_rows_by_family={str(k): int(v) for k, v in body["b4_fallback_rows_by_family"].items()},
        timing_s=body["timing_s"],
    )


def _canonical_bytes_of(body: Mapping[str, Any]) -> bytes:
    from analysis.main.service_model import _canonical_json_bytes

    return _canonical_json_bytes(body)


# ------------------------------------------------------------------------------------------------
# Batch plan A4: the v4 G5 report producer (audit D2) and the D3 order. Record 2 of 2026-12-07 §1.2
# (G5 computed exactly as signed, pre-DEV note §1 reading, region RHO040/075/092, on SELECTION; a
# reported diagnostic: in the WP5 re-sign, the receipt and the paper), §1.3 (claim rule), §1.4 (Table 3
# and Fig. 5b / Fig. 6 captions print the G5 status with the failing sub-gates). Reviewer ruling
# 2026-12-08 Q7 (Category A under record 2 §1): no candidate contract; order = TSV gates -> freeze
# FROZEN_WP5 -> G5 on the frozen contract -> G5 status in the model-freeze receipt. G5 never blocks.

G5_REPORT_FILE: Final = "selection-adequacy-v4.json"
G5_RECORD: Final = "record 2 of 2026-12-07 §1.2-§1.4; reviewer ruling 2026-12-08 Q7"
_G5_OUTCOME: Final = {"ADEQUATE_IN_DECLARED_REGION": "PASS", "NOT_ADEQUATE": "FAIL", "INCONCLUSIVE": "INCONCLUSIVE",
                      "DIAGNOSTIC_ONLY_NOT_PREDICTIVE": "NOT_EVALUATED"}
_G5_STATUS_KEYS: Final = ("gate", "role", "blocks", "outcome", "adequacy_decision", "report_sha256",
                          "failing_sub_gates", "table3_g5_status", "caption_g5_status", "adequacy_claim_allowed",
                          "record")
_G5_NOT_A_FAILURE: Final = ("PASS", "NOT_TAIL_CELL")


def _g5_kernel_and_contract(fit: DevFit, q1_state_contract: Mapping[str, Any]) -> tuple[Any, dict[str, Any]]:
    """D3 (Q7): the G5 inputs are the DEV fit's eligible kernel and a validated FROZEN_WP5 contract
    calibrated on this fit. A non-frozen ("candidate") contract is refused."""
    from analysis.preregistered.wp5_contract import validate_frozen_wp5_contract

    if fit.model_id != H3_MODEL_ID:
        raise ValueError(f"G5 is computed on {H3_MODEL_ID} (WP5 G5), not {fit.model_id!r}")
    if fit.selection_report is None:
        raise ValueError("G5: the DEV fit has no eligible kernel (select_service_family_v4 step 3): no M3, "
                         "no FROZEN_WP5 contract, G5 not computed (record 2 of 2026-12-07 §1.1)")
    # Plan D Task 3 (reviewer ruling 2026-12-08 (second) Q27): a *_rho winner is evaluated like any
    # other; evaluate_selection_adequacy passes each cell's rho_target with the stored clamp.
    winner = fit.selection_report.winning_model
    if not isinstance(q1_state_contract, Mapping) or q1_state_contract.get("status") != "FROZEN_WP5":
        status = q1_state_contract.get("status") if isinstance(q1_state_contract, Mapping) else None
        raise ValueError(f"G5 is computed only on the frozen FROZEN_WP5 contract (reviewer ruling 2026-12-08 Q7: "
                         f"no candidate contract), got status {status!r}")
    contract = validate_frozen_wp5_contract(q1_state_contract, kernel_uses_q_adm=bool(winner.uses_q_adm))
    prov, cal = fit.provenance, contract["calibration_provenance"]
    for key in ("train_split_sha256", "selection_split_sha256", "fitted_model_sha256"):
        if cal[key] != prov.get(key):
            raise ValueError(f"G5: the contract's calibration_provenance.{key} is not this DEV fit's")
    if list(cal["selection_run_ids"]) != list(prov.get("selection_run_ids") or []):
        raise ValueError("G5: the contract's calibration_provenance.selection_run_ids are not this DEV fit's")
    return winner, contract


def _s0_of_fit(fit: DevFit, dev: DevRows) -> Any:
    """S0 refitted on the DEV fit's S0 rows (deterministic); its identity must equal the stored one."""
    from analysis.main import service_model as sm
    from analysis.main.length_model import v4_contract

    s0_fit = sm.fit_s0(list(dev.s0_rows), winning_family=fit.selection_report.winning_family, contract=v4_contract(),
                       length_model=fit.length_model)
    if _jsonable(sm.s0_identity_payload(s0_fit)) != fit.s0_identity:
        raise ValueError("G5: S0 refitted on the re-read S0 rows differs from the DEV fit's s0_identity")
    return s0_fit


def g5_selection_report_v4(
    fit: DevFit,
    dev: DevRows,
    selection_records: Sequence[Mapping[str, Any]],
    selection_bundles: Sequence[Mapping[str, Any]],
    *,
    q1_state_contract: Mapping[str, Any],
    uncertainty_policy: UncertaintyPolicy | None = None,
) -> dict[str, Any]:
    """The v4 SELECTION adequacy report (G5) of the DEV fit's frozen kernel on the frozen contract.

    ``dev`` is the re-read DEV row set (``dev_row_sets`` of ``model_rows_v4``), bound to the fit by
    its split digests; ``selection_records`` / ``selection_bundles`` are the OPEN-DEV SELECTION runs of
    the fit (``analysis.adapter.selection_bundles``). Called with ``selection_contract`` =
    ``SELECTION_CONTRACT_V4`` and the declared region RHO040/075/092 (pre-DEV note §1). The report's
    decision is any of the four; it never blocks (record 2 §1.2).
    """
    from analysis.adapter.model_rows import split_sha256
    from analysis.main.evaluate import (
        SELECTION_CONTRACT_V4,
        V4_G5_DECLARED_OPERATING_REGION,
        evaluate_selection_adequacy,
    )
    from analysis.main.service_model import QueuePolicy

    _winner, contract = _g5_kernel_and_contract(fit, q1_state_contract)
    prov = fit.provenance
    if dev.model_id != fit.model_id:
        raise ValueError(f"G5: DEV rows of {dev.model_id!r}, fit of {fit.model_id!r}")
    if split_sha256(dev.train_kernel) != prov["train_split_sha256"] or (
            split_sha256(dev.selection_family) != prov["selection_split_sha256"]):
        raise ValueError("G5: the re-read DEV rows are not the rows of the DEV fit (split digests differ)")
    runs = sorted({str(r["run_id"]) for r in selection_records})
    if runs != list(prov["selection_run_ids"]) or sorted(str(b["run_id"]) for b in selection_bundles) != runs:
        raise ValueError(f"G5: SELECTION records/bundles of runs {runs}, the fit selected on "
                         f"{prov['selection_run_ids']}")
    s0_fit = _s0_of_fit(fit, dev)
    anchors = {str(b["run_id"]): str(b["schedule_sha256"]) for b in selection_bundles}
    queue_policy = QueuePolicy(arrival_source="FROZEN_CONCRETE_SCHEDULE", final_schedule_sha256_by_run=anchors,
                               q1_state_contract=contract)
    report = evaluate_selection_adequacy(
        selection_records, selection_report=fit.selection_report, length_model=fit.length_model, s0_fit=s0_fit,
        queue_policy=queue_policy, uncertainty_policy=uncertainty_policy or UncertaintyPolicy.default(),
        deadlines_s=fit.deadlines_s, train_split_sha256=prov["train_split_sha256"],
        selection_split_sha256=prov["selection_split_sha256"], fitted_model_sha256=prov["fitted_model_sha256"],
        declared_operating_region=V4_G5_DECLARED_OPERATING_REGION, selection_bundles=selection_bundles,
        selection_contract=SELECTION_CONTRACT_V4,
    )
    if report.get("pipeline_abstraction") != "Q1-state":
        raise ValueError(f"G5: pipeline_abstraction {report.get('pipeline_abstraction')!r}, expected 'Q1-state'")
    return report


def _g5_inputs_from_campaign(
    campaign_dir: Path, asset_root: Path, campaign_config: Path, *, dev_fit_path: Path,
    expected_dev_fit_sha256: str, q1_state_contract: Mapping[str, Any],
) -> tuple[DevFit, DevRows, list[dict[str, Any]], list[dict[str, Any]]]:
    from analysis.adapter.common import load_scenario_freeze, run_plans
    from analysis.adapter.model_rows import model_rows_v4
    from analysis.adapter.selection_bundles import selection_bundles

    fit = load_dev_fit(Path(dev_fit_path), expected_sha256=expected_dev_fit_sha256)
    _g5_kernel_and_contract(fit, q1_state_contract)  # refuse before any row is read
    plans = run_plans(Path(campaign_config))
    rows, rows_report = model_rows_v4(campaign_dir, asset_root, splits=["TRAIN", "SELECTION"], plans=plans)
    for key in ("ledger_sha256", "asset_manifest_sha256"):
        if rows_report[key] != fit.provenance.get(key):
            raise ValueError(f"G5: the campaign's {key} is not the DEV fit's")
    dev = dev_row_sets(rows, model_id=fit.model_id, require_selection=True)
    records, bundles, _report = selection_bundles(
        campaign_dir, asset_root, plans=plans, freeze=load_scenario_freeze(Path(campaign_dir)),
        run_ids=fit.provenance["selection_run_ids"])
    return fit, dev, records, bundles


def g5_report_from_campaign_v4(
    campaign_dir: Path, asset_root: Path, campaign_config: Path, *, dev_fit_path: Path,
    expected_dev_fit_sha256: str, q1_state_contract: Mapping[str, Any], out_dir: Path,
) -> dict[str, str]:
    """Write ``selection-adequacy-v4.json`` (canonical bytes, once) for the DEV fit at ``dev_fit_path``
    on the frozen contract; return its path and SHA-256 (the input of ``wp5_gates.g5_from_selection_report``
    and of ``g5_status``). TRAIN and SELECTION only; ``sealed-final/`` is never opened."""
    import hashlib

    from analysis.main.service_model import _canonical_json_bytes

    out_dir = Path(out_dir)
    if out_dir.exists() or out_dir.is_symlink():
        raise FileExistsError(f"{out_dir} exists; the G5 report is written once")
    fit, dev, records, bundles = _g5_inputs_from_campaign(
        campaign_dir, asset_root, campaign_config, dev_fit_path=dev_fit_path,
        expected_dev_fit_sha256=expected_dev_fit_sha256, q1_state_contract=q1_state_contract)
    report = g5_selection_report_v4(fit, dev, records, bundles, q1_state_contract=q1_state_contract)
    data = _canonical_json_bytes(report)
    out_dir.mkdir(parents=True)
    path = out_dir / G5_REPORT_FILE
    with path.open("xb") as handle:
        handle.write(data)
    return {"path": str(path), "sha256": hashlib.sha256(data).hexdigest()}


def verify_g5_selection_report_v4(
    report_path: Path, expected_sha256: str, campaign_dir: Path, asset_root: Path, campaign_config: Path, *,
    dev_fit_path: Path, expected_dev_fit_sha256: str, q1_state_contract: Mapping[str, Any],
) -> dict[str, Any]:
    """Re-verify a G5 report of any decision: its bytes hash to ``expected_sha256`` and equal the
    canonical bytes of the report recomputed from the DEV fit and the re-read SELECTION runs
    (``evaluate.verify_selection_adequacy_report`` accepts only ADEQUATE reports, so G5 as a diagnostic
    is verified by recomputation)."""
    import hashlib

    from analysis.main.service_model import _canonical_json_bytes

    data = Path(report_path).read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    if sha != expected_sha256:
        raise ValueError(f"{report_path}: SHA-256 {sha} is not the expected {expected_sha256}")
    fit, dev, records, bundles = _g5_inputs_from_campaign(
        campaign_dir, asset_root, campaign_config, dev_fit_path=dev_fit_path,
        expected_dev_fit_sha256=expected_dev_fit_sha256, q1_state_contract=q1_state_contract)
    recomputed = _canonical_json_bytes(g5_selection_report_v4(fit, dev, records, bundles,
                                                              q1_state_contract=q1_state_contract))
    if recomputed != data:
        raise ValueError(f"{report_path}: not the recomputed G5 report of this DEV fit and contract")
    return {"path": str(report_path), "sha256": sha, "report": json.loads(data)}


def _failing_sub_gates(report: Mapping[str, Any]) -> list[str]:
    out = []
    for cid, cell in sorted((report.get("cells") or {}).items()):
        if not cell.get("in_declared_region"):
            continue
        for target, entry in sorted((cell.get("pipeline_targets") or {}).items()):
            status = entry.get("status") if isinstance(entry, Mapping) else None
            if status is not None and status not in _G5_NOT_A_FAILURE:
                out.append(f"{cid}:{target}={status}")
    return out


def g5_status(report: Mapping[str, Any], *, report_sha256: str) -> dict[str, Any]:
    """The G5 status block of a v4 G5 report: what the model-freeze receipt, the WP5 re-sign, Table 3
    and the Fig. 5b / Fig. 6 captions carry (record 2 §1.2, §1.4). Failing sub-gates are the in-region
    cell targets whose status is FAIL or INCONCLUSIVE (``NOT_TAIL_CELL`` is not a failure, pre-DEV
    note §1). ``adequacy_claim_allowed`` states record 2 §1.3: an "adequate in R" claim needs G5 PASS
    and the FINAL verdicts in R."""
    from analysis.main.evaluate import SELECTION_CONTRACT_V4

    if not isinstance(report_sha256, str) or len(report_sha256) != 64 or any(
            c not in "0123456789abcdef" for c in report_sha256):
        raise ValueError(f"G5 status: report_sha256 must be a 64-hex SHA-256, got {report_sha256!r}")
    if report.get("pipeline_abstraction") != "Q1-state":
        raise ValueError("G5 status: the report is not a Q1-state report (G5 needs the frozen contract)")
    if report.get("selection_contract") != SELECTION_CONTRACT_V4:
        raise ValueError(f"G5 status: the report is not a {SELECTION_CONTRACT_V4} report")
    decision = report.get("adequacy_decision")
    if decision not in _G5_OUTCOME:
        raise ValueError(f"G5 status: unknown adequacy_decision {decision!r}")
    outcome = _G5_OUTCOME[decision]
    failing = _failing_sub_gates(report) if outcome != "PASS" else []
    label = f"G5 {outcome}" + (f" ({'; '.join(failing)})" if failing else "")
    return {"gate": "G5", "role": "DIAGNOSTIC", "blocks": False, "outcome": outcome, "adequacy_decision": decision,
            "report_sha256": report_sha256, "failing_sub_gates": failing, "table3_g5_status": label,
            "caption_g5_status": label,
            "adequacy_claim_allowed": "ONLY_WITH_FINAL_PASS_IN_REGION" if outcome == "PASS" else False,
            "record": G5_RECORD}


def g5_not_evaluated_status(reason: str) -> dict[str, Any]:
    """The G5 status when no G5 report exists (no FROZEN_WP5 contract, so G5 was not computed)."""
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError("G5 not-evaluated status needs a non-empty reason")
    label = f"G5 not evaluated ({reason})"
    return {"gate": "G5", "role": "DIAGNOSTIC", "blocks": False, "outcome": "NOT_EVALUATED",
            "adequacy_decision": None, "report_sha256": None, "failing_sub_gates": [], "table3_g5_status": label,
            "caption_g5_status": label, "adequacy_claim_allowed": False, "record": G5_RECORD}


# ------------------------------------------------------------------------------------------------
# Plan D Task 5: the 7B v4 freeze and the model-freeze receipt v2. Sample-size record 2026-12-04
# §6D.2 a (the receipt commits to the sealed-final inventory digest, passed as a string; sealed-final/
# is never opened here); reviewer ruling 2026-12-08 Q7 and Q26 (a) (second ruling Q27): technical
# gates -> freeze FROZEN_WP5 (freeze_v4) -> G5 on the frozen contract (g5_report_from_campaign_v4) ->
# G5 status into the v2 receipt (write_v4_freeze_bundle, ``g5_diagnostic`` covered by receipt_sha256).
# Record 1 of 2026-12-07 §5b / reviewer ruling 2026-12-08 Q13: a *_rho winner is frozen with its
# train_rho rows so that freeze_models checks its stored per-model clamp.

V4_BLOCK_KEY: Final = "v4"
V4_RHO_FIT_ROWS: Final = "OPEN-DEV TRAIN"  # DR-2 R4.4 point 1
_V4_BLOCK_KEYS: Final = frozenset({
    "mu_hat_used", "mu_hat_status", "lambda_cap_rps", "d0_s", "d0_definition", "mean_preservation",
    "family_set", "rho_fit_rows", "wp5_status", "h1b", "b4_fallback_rows_by_family", "dev_fit_sha256",
})
NO_ELIGIBLE_KERNEL_OPEN: Final = (
    "no eligible kernel (select_service_family_v4 step 3): the DEV fit has no SelectionReport; the "
    "descriptive best-CRPS NOT_QUALIFIED manifest of Plan D Task 5 needs the non-eligible candidates "
    "scored again (rows the DEV fit does not carry, and an estimator choice the records leave open); "
    "not frozen by Plan D Task 5"
)


def _dev_fit_sha256(fit: DevFit) -> str:
    import hashlib

    return hashlib.sha256(_canonical_bytes_of(_dev_fit_payload(fit))).hexdigest()


def _wp5_status_of(q1_state_contract: Mapping[str, Any], fit: DevFit) -> tuple[dict[str, Any], dict[str, Any]]:
    """(queue-policy contract, wp5_status). FROZEN_WP5 is validated and bound to this DEV fit (the same
    check as G5's, reviewer ruling 2026-12-08 Q7); UNSUPPORTED needs a non-empty reason."""
    status = q1_state_contract.get("status") if isinstance(q1_state_contract, Mapping) else None
    if status == "FROZEN_WP5":
        _winner, contract = _g5_kernel_and_contract(fit, q1_state_contract)
        return contract, {"status": "FROZEN_WP5", "contract_sha256": contract["contract_sha256"]}
    if status == "UNSUPPORTED":
        return _unsupported_q1(q1_state_contract)
    raise ValueError(f"q1_state_contract must be a FROZEN_WP5 contract or UNSUPPORTED with a reason, got status {status!r}")


def _unsupported_q1(q1_state_contract: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    reason = q1_state_contract.get("reason")
    if set(q1_state_contract) != {"status", "reason"} or not isinstance(reason, str) or not reason.strip():
        raise ValueError("an UNSUPPORTED q1_state_contract is {'status': 'UNSUPPORTED', 'reason': <non-empty>}")
    return dict(q1_state_contract), {"status": "UNSUPPORTED", "reason": reason}


def _check_final_schedule_hashes(hashes: Mapping[str, str], final_plans: Mapping[str, Any], model_id: str) -> dict[str, str]:
    from analysis.adapter.common import plan_field

    expected = {rid for rid, p in final_plans.items()
                if plan_field(p, "split") == "FINAL" and plan_field(p, "model_id") == model_id}
    if not expected:
        raise ValueError(f"final_plans hold no FINAL run of {model_id}")
    if not isinstance(hashes, Mapping) or set(hashes) != expected:
        got = set(hashes) if isinstance(hashes, Mapping) else set()
        raise ValueError(f"final_schedule_hashes must hold exactly the FINAL runs of {model_id} "
                         f"(missing {sorted(expected - got)[:3]}, foreign {sorted(got - expected)[:3]})")
    return {str(k): str(v) for k, v in sorted(hashes.items())}


def _check_train_rho_rows(fit: DevFit, train_rho_rows: Sequence[Mapping[str, Any]] | None) -> list[dict[str, Any]] | None:
    from analysis.adapter.model_rows import split_sha256
    from analysis.main.service_model import family_parts

    if not family_parts(fit.selection_report.winning_family)[1]:
        if train_rho_rows is not None:
            raise ValueError("train_rho_rows are given only for a *_rho winner")
        return None
    if not train_rho_rows:
        raise ValueError(f"the *_rho winner {fit.selection_report.winning_family!r} is frozen with its train_rho rows "
                         "(the clamp check of freeze_models)")
    rows = [dict(r) for r in train_rho_rows]
    if split_sha256(rows) != fit.provenance.get("train_rho_split_sha256"):
        raise ValueError("train_rho_rows are not the train_rho rows of the DEV fit (split digest differs)")
    return rows


def freeze_v4(
    fit: DevFit,
    *,
    q1_state_contract: Mapping[str, Any],
    final_schedule_hashes: Mapping[str, str],
    final_plans: Mapping[str, Any],
    h1b: Mapping[str, Any] | None,
    train_rho_rows: Sequence[Mapping[str, Any]] | None = None,
) -> Any:
    """Freeze the 7B v4 model manifest from a DEV fit (Plan D Task 5).

    Freezes length model, winning kernel and B0 with a T10 evaluation policy whose queue policy holds
    ``final_schedule_hashes`` (exactly the FINAL runs of ``fit.model_id`` in ``final_plans``: E3 and E6
    for 7B; from ``adapter.schedule.final_schedule_hashes``, design data only) and
    ``q1_state_contract`` (a FROZEN_WP5 contract calibrated on this fit, or UNSUPPORTED with a
    reason), plus the ``v4`` block (``v4_block``). No clock and no G5 input: G5 is computed on the
    frozen contract afterwards and its status goes into the receipt (``write_v4_freeze_bundle``).
    A DEV fit without an eligible kernel is refused (``NO_ELIGIBLE_KERNEL_OPEN``).
    """
    if fit.model_id != H3_MODEL_ID:
        raise ValueError(f"freeze_v4 freezes {H3_MODEL_ID}; {fit.model_id!r} is frozen by freeze_3b_v4 (Plan D Task 6)")
    if fit.selection_report is None:
        raise ValueError(NO_ELIGIBLE_KERNEL_OPEN)
    contract, wp5_status = _wp5_status_of(q1_state_contract, fit)
    return _freeze_fit(fit, contract=contract, wp5_status=wp5_status, final_schedule_hashes=final_schedule_hashes,
                       final_plans=final_plans, h1b=h1b, train_rho_rows=train_rho_rows,
                       rho_fit_rows=V4_RHO_FIT_ROWS, extra_block={})


def _freeze_fit(
    fit: DevFit, *, contract: Mapping[str, Any], wp5_status: Mapping[str, Any],
    final_schedule_hashes: Mapping[str, str], final_plans: Mapping[str, Any], h1b: Mapping[str, Any] | None,
    train_rho_rows: Sequence[Mapping[str, Any]] | None, rho_fit_rows: str, extra_block: Mapping[str, Any],
) -> Any:
    """The freeze shared by ``freeze_v4`` (7B) and ``freeze_3b_v4`` (3B): length model, kernel and B0
    under a T10 policy with the model's FINAL schedule hashes, its queue contract and the v4 block."""
    from analysis.main import service_model as sm

    hashes = _check_final_schedule_hashes(final_schedule_hashes, final_plans, fit.model_id)
    rho_rows = _check_train_rho_rows(fit, train_rho_rows)
    if fit.s0_identity is None:
        raise ValueError(f"freeze: the DEV fit has no S0 identity ({fit.s0_status})")
    if h1b is not None and (not isinstance(h1b, Mapping) or not h1b):
        raise ValueError("h1b must be the pre-FINAL gate's H1b mapping or None")
    estimate = fit.mu_hat.get("estimate") if isinstance(fit.mu_hat, Mapping) else None
    levels = estimate.get("levels") if isinstance(estimate, Mapping) else None
    mu_used = [None] * MU_HAT_K if not levels else [None if lv.get("used") is None else float(lv["used"]) for lv in levels]
    block = _jsonable({
        "mu_hat_used": mu_used,
        "mu_hat_status": estimate.get("status") if isinstance(estimate, Mapping) else fit.mu_hat.get("status"),
        "lambda_cap_rps": fit.lambda_cap_rps,
        "d0_s": fit.d0_s,
        "d0_definition": sm.PRIMARY_DEADLINE_DEFINITION,
        "mean_preservation": fit.mean_preservation,
        "family_set": list(FAMILIES_V4),
        "rho_fit_rows": rho_fit_rows,
        "wp5_status": dict(wp5_status),
        "h1b": dict(h1b) if h1b is not None else {"status": "NOT_RECORDED"},
        "b4_fallback_rows_by_family": dict(fit.b4_fallback_rows_by_family),
        "dev_fit_sha256": _dev_fit_sha256(fit),
        **extra_block,
    })
    queue_policy = sm.QueuePolicy(final_schedule_sha256_by_run=hashes, q1_state_contract=contract)
    policy = sm.build_t10_evaluation_policy(deadlines_s=list(fit.deadlines_s), queue_policy=queue_policy,
                                            uncertainty_policy=UncertaintyPolicy(), deadline_source=fit.deadline_source)
    policy[V4_BLOCK_KEY] = block
    report = fit.selection_report
    src_digests, lock_sha = sm.compute_analysis_source_digests()
    ctx = sm.FreezeContext(
        feature_policy=sm.build_default_feature_policy(report.winning_model.contract, fit.length_model.contract),
        selection_provenance=dict(fit.provenance),
        source_file_digests=src_digests,
        dependency_lock_sha256=lock_sha,
        evaluation_policy=policy,
        s0_identity=dict(fit.s0_identity),
        crps_policy=report.crps_policy,
    )
    manifest = sm.freeze_models({"length": fit.length_model, "service": report.winning_model, "baseline": fit.baseline},
                                report, freeze_context=ctx, train_rho_rows=rho_rows)
    v4_block(manifest)
    return manifest


def v4_block(manifest: Any) -> dict[str, Any]:
    """The ``v4`` block of a frozen v4 manifest's ``evaluation_policy``, validated on read."""
    from analysis.main import service_model as sm

    ctx = getattr(manifest, "freeze_context", None)
    policy = getattr(ctx, "evaluation_policy", None)
    if not isinstance(policy, Mapping) or V4_BLOCK_KEY not in policy:
        raise ValueError(f"the manifest has no {V4_BLOCK_KEY!r} block in evaluation_policy (not a v4 freeze)")
    b = policy[V4_BLOCK_KEY]
    report = getattr(manifest, "selection_report", None)
    carried = getattr(report, "scoring_mode", None) == sm.CARRIED_SCORING_MODE  # the 3B freeze (Plan D Task 6)
    keys = _V4_BLOCK_KEYS | {REFIT_3B_BLOCK_KEY} if carried else _V4_BLOCK_KEYS
    if not isinstance(b, Mapping) or set(b) != keys:
        got = sorted(b) if isinstance(b, Mapping) else type(b).__name__
        raise ValueError(f"v4 block keys must be {sorted(keys)}, got {got}")
    if list(b["family_set"]) != list(FAMILIES_V4):
        raise ValueError(f"v4 block family_set {b['family_set']} is not FAMILIES_V4")
    rho_rows = V4_RHO_FIT_ROWS_3B if carried else V4_RHO_FIT_ROWS
    if b["rho_fit_rows"] != rho_rows:
        raise ValueError(f"v4 block rho_fit_rows {b['rho_fit_rows']!r} is not {rho_rows!r}")
    if carried:
        try:
            refit = sm._validate_refit_3b_block(b[REFIT_3B_BLOCK_KEY])
        except sm.ManifestIntegrityError as exc:
            raise ValueError(f"v4 block: {exc}") from exc
        if refit["family"] != manifest.winning_family:
            raise ValueError(f"v4 block refit_3b family {refit['family']!r} is not the frozen family")
    used = b["mu_hat_used"]
    if not isinstance(used, list) or len(used) != MU_HAT_K or not all(
            u is None or (isinstance(u, (int, float)) and not isinstance(u, bool) and u > 0) for u in used):
        raise ValueError(f"v4 block mu_hat_used must be {MU_HAT_K} positive floats or nulls")
    if b["d0_definition"] != sm.PRIMARY_DEADLINE_DEFINITION or b["d0_s"] != sm.primary_deadline_s(policy):
        raise ValueError("v4 block d0 is not the DEADLINE-CAL q0.90 entry of the policy")
    wp5 = b["wp5_status"]
    q1 = (policy.get("queue_policy") or {}).get("q1_state_contract") or {}
    if not isinstance(wp5, Mapping) or wp5.get("status") != q1.get("status") or (
            wp5.get("status") == "FROZEN_WP5" and wp5.get("contract_sha256") != q1.get("contract_sha256")):
        raise ValueError("v4 block wp5_status does not match the queue policy's q1_state_contract")
    digest = b["dev_fit_sha256"]
    if not isinstance(digest, str) or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
        raise ValueError("v4 block dev_fit_sha256 must be a 64-hex SHA-256")
    if not isinstance(b["h1b"], Mapping) or not b["h1b"].get("status"):
        raise ValueError("v4 block h1b must carry a status")
    return dict(b)


def _is_hex64_str(value: Any) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def analysis_code_hash(*, project_root: Path | None = None) -> str:
    """The analysis code hash (Plan D Task 7), computed live from ``REQUIRED_ANALYSIS_SOURCE_FILES`` and uv.lock.

    It is the freeze receipt's ``source_inventory_sha256``: the canonical SHA-256 of
    ``{"source_file_digests", "dependency_lock_sha256"}`` as ``write_frozen_model_bundle`` computes it."""
    from analysis.main import service_model as sm

    digests, lock_sha = (sm.compute_analysis_source_digests() if project_root is None
                         else sm.compute_analysis_source_digests(Path(project_root)))
    return sm._canonical_payload_sha256({"source_file_digests": digests, "dependency_lock_sha256": lock_sha})


def write_v4_freeze_bundle(
    manifest: Any,
    out_dir: Path,
    *,
    sealed_final_inventory_sha256: str,
    g5_diagnostic: Mapping[str, Any],
    parent_manifest_sha256: str | None = None,
) -> dict[str, Any]:
    """Write ``manifest.json`` and the v2 ``freeze-receipt.json`` of a v4 freeze (Q7 order: after G5).

    The receipt carries ``sealed_final_inventory_sha256`` (hex64, required; §6D.2 a),
    ``parent_manifest_sha256`` (null for 7B) and ``g5_diagnostic`` (``g5_status`` of the G5 report on
    the frozen contract, or ``g5_not_evaluated_status`` when the freeze is UNSUPPORTED). A FROZEN_WP5
    freeze needs an evaluated G5 status (``report_sha256`` set); an UNSUPPORTED one carries G5
    NOT_EVALUATED. G5 never blocks: any outcome is written (record 2 §1.2)."""
    from analysis.main import service_model as sm

    if not _is_hex64_str(sealed_final_inventory_sha256):
        raise ValueError(f"sealed_final_inventory_sha256 must be a 64-hex SHA-256, got {sealed_final_inventory_sha256!r}")
    if parent_manifest_sha256 is not None and not _is_hex64_str(parent_manifest_sha256):
        raise ValueError(f"parent_manifest_sha256 must be a 64-hex SHA-256 or None, got {parent_manifest_sha256!r}")
    if not isinstance(g5_diagnostic, Mapping):
        raise TypeError("g5_diagnostic (the G5 status block) is required in the v4 freeze receipt (Q7, Q26 (a))")
    block = v4_block(manifest)
    wp5 = block["wp5_status"]["status"]
    refit = block.get(REFIT_3B_BLOCK_KEY)
    if refit is not None:  # the 3B freeze (Plan D Task 6): receipt names its parent, G5 is a 7B diagnostic
        recorded = manifest.freeze_context.selection_provenance["parent_manifest_sha256"]
        if parent_manifest_sha256 != recorded:
            raise ValueError(f"parent_manifest_sha256 {parent_manifest_sha256!r} is not the 3B manifest's parent "
                             f"{recorded}")
        if g5_diagnostic.get("outcome") != "NOT_EVALUATED":
            raise ValueError(f"the 3B freeze carries G5 NOT_EVALUATED ({G5_NOT_EVALUATED_3B})")
        try:
            return sm.write_frozen_model_bundle(manifest, Path(out_dir),
                                                sealed_final_inventory_sha256=sealed_final_inventory_sha256,
                                                g5_diagnostic=g5_diagnostic,
                                                parent_manifest_sha256=parent_manifest_sha256, refit_3b=refit)
        except sm.ManifestIntegrityError as exc:
            raise ValueError(str(exc)) from exc
    if parent_manifest_sha256 is not None:
        raise ValueError("parent_manifest_sha256 is null for a 7B freeze (only the 3B manifest has a parent)")
    if wp5 == "FROZEN_WP5" and g5_diagnostic.get("report_sha256") is None:
        raise ValueError("a FROZEN_WP5 freeze carries the G5 status of its G5 report (computed on the frozen "
                         "contract before the receipt; reviewer ruling 2026-12-08 Q7)")
    if wp5 == "UNSUPPORTED" and g5_diagnostic.get("outcome") != "NOT_EVALUATED":
        raise ValueError("an UNSUPPORTED freeze has no FROZEN_WP5 contract, so its G5 status is NOT_EVALUATED")
    try:
        return sm.write_frozen_model_bundle(manifest, Path(out_dir),
                                            sealed_final_inventory_sha256=sealed_final_inventory_sha256,
                                            g5_diagnostic=g5_diagnostic, parent_manifest_sha256=parent_manifest_sha256)
    except sm.ManifestIntegrityError as exc:
        raise ValueError(str(exc)) from exc


# ------------------------------------------------------------------------------------------------
# DR-2 R4.6 3B kernel refit with the family frozen on 7B (Plan D Task 6 additions A5, A6, reviewer
# ruling 2026-12-07 C.2; index ruling 2026-12-05 §4.2 D: the Duan factor is re-estimated on 3B TRAIN
# when the 7B winner needed smearing). The step fit_3b_v4 (Plan D Task 6) calls; the 3B v4_block and
# receipt (Tasks 5-6) record what it returns.

EXTERNAL_MODEL_ID: Final = "external3b"


def refit_3b_kernel(dev: DevRows, *, family: str, smeared: bool) -> tuple[Any, dict[str, Any]]:
    """theta re-estimated on 3B TRAIN with the 7B family: a ``*_rho`` family on OPEN-DEV-3B TRAIN
    only (``dev.train_rho``), any other on ``dev.train_kernel``. A ``*_rho`` row without a positive
    finite ``rho_target`` is refused. With fewer than 2 distinct loads gamma_rho is recorded as not
    identified (A6). No 3B row is scored (no 3B SELECTION)."""
    from analysis.main import service_model as sm
    from analysis.main.length_model import v4_contract

    if dev.model_id != EXTERNAL_MODEL_ID:
        raise ValueError(f"refit_3b_kernel refits {EXTERNAL_MODEL_ID}, not {dev.model_id!r}")
    if family not in FAMILIES_V4:
        raise ValueError(f"refit_3b_kernel: {family!r} is not one of FAMILIES_V4")
    closed, open_dev = _STAGES[EXTERNAL_MODEL_ID]
    uses_rho = sm.family_parts(family)[1]
    rows = list(dev.train_rho if uses_rho else dev.train_kernel)
    if uses_rho:
        if {r.get("stage") for r in rows} != {open_dev}:
            raise ValueError(f"refit_3b_kernel: a *_rho kernel is refitted on {open_dev} TRAIN rows only")
        for row in rows:
            rho = row.get("rho_target")
            if isinstance(rho, bool) or not isinstance(rho, (int, float)) or not (0.0 < float(rho) < float("inf")):
                raise ValueError(f"refit_3b_kernel: {row.get('request_id')}: a *_rho refit row needs a positive "
                                 f"finite rho_target, got {rho!r} (Plan D Task 6 A5)")
    model = sm.fit_service(rows, family, v4_contract())
    scale = None
    if smeared:
        scale = sm.duan_mean_scale(model, rows)
        model = sm.apply_mean_scale(model, scale)
    record: dict[str, Any] = {
        "family": family,
        "fit_rows": f"{open_dev} TRAIN" if uses_rho else f"{closed} + {open_dev} NATURAL_EOS TRAIN",
        "run_ids": sorted({str(r["run_id"]) for r in rows}),
        "n_rows": len(rows),
        "mean_scale": scale,
        "mean_preservation": "NOT_CHECKED: no 3B SELECTION (DR-4)",
    }
    if uses_rho:
        loads = sorted({round(float(r["rho_target"]), 6) for r in rows})
        n_base = len(sm.build_default_feature_policy(model.contract, model.contract)["ordered_service_base_features"])
        record.update(loads=loads, gamma_rho_identified=len(loads) >= 2, gamma_rho=float(model.weights_natural[n_base]))
    return model, record


# ------------------------------------------------------------------------------------------------
# Plan D Task 6: the 3B fit and freeze; the 3B manifest refers to the 7B selection report (index
# ruling 2026-12-05: scoring_mode CARRIED_FROM_7B; reviewer ruling 2026-12-08 Q7/Q26, second ruling
# Q27). DR-2 R4.6: family, features, K rule kept from 7B; theta, B0, the hazard, mu-hat_3B and the 3B
# DEADLINE-CAL grid re-estimated on 3B TRAIN only. No 3B row is scored (no 3B SELECTION, DR-4).

V4_RHO_FIT_ROWS_3B: Final = "OPEN-DEV-3B TRAIN"  # Plan D Task 6 A5
REFIT_3B_BLOCK_KEY: Final = "refit_3b"
NOT_CHECKED_NO_3B_SELECTION: Final = "NOT_CHECKED: no 3B SELECTION (DR-4)"
G5_NOT_EVALUATED_3B: Final = "3B has no SELECTION (DR-4); G5 is computed on main7b only"
_NOT_EVALUATED_3B: Final = {"status": "NOT_EVALUATED", "reason": "NO_3B_SELECTION", "gate": False}


def carried_selection_report(parent: Any, refit: Any) -> Any:
    """The 3B SelectionReport: the 7B report's fields verbatim, ``winning_model`` = the 3B refit of the
    7B family, ``scoring_mode`` = CARRIED_FROM_7B."""
    from analysis.main import service_model as sm

    if not isinstance(parent, sm.SelectionReport) or parent.scoring_mode == sm.CARRIED_SCORING_MODE:
        raise ValueError("carried_selection_report: the parent must be the 7B (not carried) SelectionReport")
    if not isinstance(refit, sm.ServiceModel) or refit.family != parent.winning_family:
        raise ValueError(f"carried_selection_report: the refit must be of the 7B family {parent.winning_family!r}")
    return dataclasses.replace(parent, winning_model=refit, scoring_mode=sm.CARRIED_SCORING_MODE)


def _verified_7b_parent(parent: Any) -> dict[str, Any]:
    """Verify the parent 7B v4 manifest (digest, live sources) and return its v4 block."""
    from analysis.main import service_model as sm

    if not isinstance(parent, sm.ModelManifest):
        raise TypeError("the 3B fit and freeze need the parent 7B v4 ModelManifest")
    sm.verify_model_manifest(parent, parent.manifest_sha256)
    if parent.selection_report.scoring_mode == sm.CARRIED_SCORING_MODE or (
            parent.freeze_context.selection_provenance.get("evidence_kind") != DEV_FIT_EVIDENCE_KIND):
        raise ValueError("the parent must be the 7B v4 freeze (a DEV fit with SELECTION), not a carried manifest")
    block = v4_block(parent)
    if block["rho_fit_rows"] != V4_RHO_FIT_ROWS:
        raise ValueError("the parent's v4 block is not a 7B block")
    return block


def fit_3b_v4(campaign_dir: Path, asset_root: Path, campaign_config: Path, *, parent: Any) -> DevFit:
    """The DEV-3B fit (Plan D Task 6) from a collected v4 DEV-3B tree, TRAIN rows only, and the verified
    parent 7B manifest: the 7B family refitted on 3B TRAIN (``refit_3b_kernel``; a ``*_rho`` family on
    OPEN-DEV-3B TRAIN only; the Duan factor re-estimated on 3B TRAIN when the 7B winner was smeared),
    the length hazard, B0, S0 (the 7B base family), mu-hat_3B and the 3B deadline grid. The selection
    report is the 7B one carried (``carried_selection_report``). H3, the Q_adm diagnostic and the R3.7
    side check need SELECTION and are NOT_EVALUATED."""
    from analysis.adapter.common import frozen_deadlines_s, load_scenario_freeze, run_plans
    from analysis.adapter.model_rows import model_rows_v4, split_sha256
    from analysis.main import service_model as sm
    from analysis.main.evaluate import compute_fitted_model_sha256
    from analysis.main.length_model import fit_length, v4_contract

    parent_block = _verified_7b_parent(parent)
    model_id = EXTERNAL_MODEL_ID
    campaign_dir, asset_root = Path(campaign_dir), Path(asset_root)
    cfg = v4_contract()
    rows, rows_report = model_rows_v4(campaign_dir, asset_root, splits=["TRAIN"], plans=run_plans(Path(campaign_config)))
    dev = dev_row_sets(rows, model_id=model_id, require_selection=False)
    length_model = fit_length(list(dev.train_length), cfg)
    parent_status = parent_block["mean_preservation"].get("status")
    smeared = parent_status == sm.MEAN_ELIGIBLE_AFTER_SMEARING
    refit_model, refit = refit_3b_kernel(dev, family=parent.winning_family, smeared=smeared)
    report = carried_selection_report(parent.selection_report, refit_model)
    baseline = sm.fit_service(list(dev.train_kernel), B0_FAMILY, cfg)
    s0_fit = sm.fit_s0(list(dev.s0_rows), winning_family=report.winning_family, contract=cfg,
                       length_model=length_model)
    mu_hat = _mu_hat_of_model(campaign_dir, asset_root, model_id)
    lambda_cap = mu_hat.get("lambda_cap_hat_rps")
    freeze = load_scenario_freeze(campaign_dir)
    deadlines = frozen_deadlines_s(freeze, model_id)
    source = deadline_source_v4(freeze, model_id)
    d0 = sm.primary_deadline_s({"deadlines_s": list(deadlines), "deadline_source": source})
    psp = parent.freeze_context.selection_provenance
    provenance = {
        "train_split_sha256": split_sha256(dev.train_kernel),
        "train_rho_split_sha256": split_sha256(dev.train_rho),
        "s0_split_sha256": split_sha256(dev.s0_rows),
        "selection_split_sha256": psp["selection_split_sha256"],  # the 7B SELECTION the report was scored on
        "train_run_ids": sorted({str(r["run_id"]) for r in dev.train_kernel}),
        "train_rho_run_ids": sorted({str(r["run_id"]) for r in dev.train_rho}),
        "selection_run_ids": list(psp["selection_run_ids"]),
        "evidence_kind": sm.CARRIED_EVIDENCE_KIND,
        "ledger_sha256": rows_report["ledger_sha256"],
        "asset_manifest_sha256": rows_report["asset_manifest_sha256"],
        "fitted_model_sha256": compute_fitted_model_sha256(report, length_model, s0_fit),
        "parent_manifest_sha256": parent.manifest_sha256,
        "parent_selection_report_sha256": sm.carried_selection_report_sha256(parent.selection_report),
    }
    mean_preservation = {"status": NOT_CHECKED_NO_3B_SELECTION, "parent_status": parent_status,
                         REFIT_3B_BLOCK_KEY: refit}
    return DevFit(
        model_id=model_id, length_model=length_model, selection_report=report,
        mean_preservation=_jsonable(mean_preservation), baseline=baseline,
        s0_identity=_jsonable(sm.s0_identity_payload(s0_fit)), s0_status=s0_fit.status, mu_hat=_jsonable(mu_hat),
        lambda_cap_rps=None if lambda_cap is None else float(lambda_cap),
        deadlines_s=tuple(float(d) for d in deadlines), deadline_source=_jsonable(source), d0_s=float(d0),
        h3={**_NOT_EVALUATED_3B, "reason": "H3 is evaluated on main7b (H3 amendment 2026-12-07)"},
        q_adm_residual=dict(_NOT_EVALUATED_3B), hazard_side_check=dict(_NOT_EVALUATED_3B),
        provenance=_jsonable(provenance), b4_fallback_rows_by_family={}, timing_s={},
    )


def freeze_3b_v4(
    fit3b: DevFit,
    *,
    parent: Any,
    q1_state_contract: Mapping[str, Any],
    final_schedule_hashes: Mapping[str, str],
    final_plans: Mapping[str, Any],
    train_rho_rows: Sequence[Mapping[str, Any]] | None = None,
    h1b: Mapping[str, Any] | None = None,
) -> Any:
    """Freeze the 3B v4 manifest (Plan D Task 6) from ``fit_3b_v4``'s DEV-3B fit and its parent 7B
    manifest. ``final_schedule_hashes`` are exactly the E5 runs of ``final_plans``. The queue contract
    is the parent's frozen FROZEN_WP5 contract (DR-2 R4.6: the K rule is kept) or UNSUPPORTED with a
    reason. A ``*_rho`` refit is frozen with its OPEN-DEV-3B TRAIN rows (clamp (0.20, 0.85) checked by
    ``freeze_models``). The v4 block adds ``refit_3b``; ``rho_fit_rows`` is "OPEN-DEV-3B TRAIN"."""
    from analysis.main import service_model as sm
    from analysis.preregistered.wp5_contract import validate_frozen_wp5_contract

    if fit3b.model_id != EXTERNAL_MODEL_ID:
        raise ValueError(f"freeze_3b_v4 freezes {EXTERNAL_MODEL_ID}; {fit3b.model_id!r} is frozen by freeze_v4")
    _verified_7b_parent(parent)
    if fit3b.provenance.get("parent_manifest_sha256") != parent.manifest_sha256:
        raise ValueError("freeze_3b_v4: the DEV-3B fit was made from another parent manifest")
    report = fit3b.selection_report
    if (report is None or report.scoring_mode != sm.CARRIED_SCORING_MODE
            or sm.carried_selection_report_sha256(report) != sm.carried_selection_report_sha256(parent.selection_report)):
        raise ValueError("freeze_3b_v4: the DEV-3B fit does not carry the parent's selection report")
    status = q1_state_contract.get("status") if isinstance(q1_state_contract, Mapping) else None
    parent_q1 = parent.freeze_context.evaluation_policy["queue_policy"]["q1_state_contract"]
    if status == "FROZEN_WP5":
        if _jsonable(dict(q1_state_contract)) != _jsonable(dict(parent_q1)):
            raise ValueError("freeze_3b_v4: a FROZEN_WP5 q1_state_contract must be the parent's frozen contract "
                             "(DR-2 R4.6: the K rule frozen on 7B is kept)")
        contract = validate_frozen_wp5_contract(q1_state_contract, kernel_uses_q_adm=bool(report.winning_model.uses_q_adm))
        wp5_status = {"status": "FROZEN_WP5", "contract_sha256": contract["contract_sha256"]}
    elif status == "UNSUPPORTED":
        contract, wp5_status = _unsupported_q1(q1_state_contract)
    else:
        raise ValueError(f"q1_state_contract must be the parent's FROZEN_WP5 contract or UNSUPPORTED with a reason, "
                         f"got status {status!r}")
    if REFIT_3B_BLOCK_KEY not in (fit3b.mean_preservation or {}):
        raise ValueError("freeze_3b_v4: the DEV-3B fit carries no refit_3b record")
    refit = fit3b.mean_preservation[REFIT_3B_BLOCK_KEY]
    return _freeze_fit(fit3b, contract=contract, wp5_status=wp5_status, final_schedule_hashes=final_schedule_hashes,
                       final_plans=final_plans, h1b=h1b, train_rho_rows=train_rho_rows,
                       rho_fit_rows=V4_RHO_FIT_ROWS_3B, extra_block={REFIT_3B_BLOCK_KEY: dict(refit)})


def verify_carried_manifest(manifest3b: Any, *, parent: Any) -> None:
    """Bind a verified 3B manifest to its verified parent 7B manifest: the recorded parent digest, the
    carried report fields (digest), the 7B SELECTION provenance and the family. ``ValueError`` if not."""
    from analysis.main import service_model as sm

    _verified_7b_parent(parent)
    sm.verify_model_manifest(manifest3b, manifest3b.manifest_sha256)
    if manifest3b.selection_report.scoring_mode != sm.CARRIED_SCORING_MODE:
        raise ValueError("verify_carried_manifest: not a CARRIED_FROM_7B manifest")
    sp, psp = manifest3b.freeze_context.selection_provenance, parent.freeze_context.selection_provenance
    if sp["parent_manifest_sha256"] != parent.manifest_sha256:
        raise ValueError("verify_carried_manifest: the 3B manifest names another parent manifest")
    if sp["parent_selection_report_sha256"] != sm.carried_selection_report_sha256(parent.selection_report):
        raise ValueError("verify_carried_manifest: the carried report is not the parent's selection report")
    for key in ("selection_split_sha256", "selection_run_ids"):
        if _jsonable(sp[key]) != _jsonable(psp[key]):
            raise ValueError(f"verify_carried_manifest: selection_provenance.{key} is not the parent's")
    if manifest3b.winning_family != parent.winning_family:
        raise ValueError("verify_carried_manifest: the 3B family is not the parent's")



# ------------------------------------------------------------------------------------------------
# Plan D Task 9: per-run measured metrics and model predictions; batch plan A5, per-run part:
# M3-empPMF and the e_spec / e_cond decomposition (record 2 of 2026-12-07 §4; DR-2 R4.5, R6.2-R6.4;
# record 1 §5b per-model clamp; reviewer ruling 2026-12-08 Q7/Q26, second ruling Q27).

MODELS_V4: Final = ("L1-const", "L1", "M3-online", "M3-oracle")
# record 2 §4.2: a diagnostic variant, no verdict of its own and no Table 3 column
DIAGNOSTIC_MODELS_V4: Final = ("M3-empPMF",)
DECOMPOSITION_MODELS: Final = ("M3-online", "M3-empPMF", "M3-oracle")
DECOMPOSITION_CELLS: Final = ("E3:0.85", "E3:0.92")
DECOMPOSITION_SCHEMA: Final = "paper1-h2-decomposition-v4"
EMP_PMF_SCHEMA: Final = "paper1-m3-emppmf-v1"
REQUEST_TIMEOUT_S: Final = 300.0  # DR-2 R6.4
OUT_OF_SUPPORT_STATE: Final = "OUT_OF_SUPPORT_STATE"
_IDENTITY_TOL: Final = 1e-12
# The signed prompt L_bins (workload amendment 2026-11-10; tokenizer gate 2026-11-11, recount R3 keeps
# a prompt only inside its bin), copied from ``analysis/workload/slice_p1a.py`` ``L_BINS`` so that the
# v4 chain's import closure does not grow; a test pins the copy to the source.
L_BIN_RANGES_V4: Final = {
    32: (24, 42),
    64: (48, 85),
    128: (96, 170),
    256: (192, 341),
    1024: (768, 1365),
    2048: (1536, 2730),
    4096: (3072, 5461),
}


def l_bin_of(input_tokens: Any) -> int:
    """The L_bin of a request from its served input length (the bins do not overlap)."""
    if isinstance(input_tokens, bool) or not isinstance(input_tokens, int):
        raise TypeError(f"L_bin: input_tokens must be an int, got {input_tokens!r}")
    for target, (lo, hi) in L_BIN_RANGES_V4.items():
        if lo <= input_tokens <= hi:
            return target
    raise ValueError(f"L_bin: input_tokens={input_tokens} is outside every signed L_bin {L_BIN_RANGES_V4}")


def measured_run(
    bundle: Mapping[str, Any], *, deadlines_s: Sequence[float], timeout_s: float = REQUEST_TIMEOUT_S
) -> dict[str, Any]:
    """``run_metrics`` of one FINAL bundle (DR-5 §1, DR-2 R6.2-R6.4): T, W, S of the completed records,
    ``n_attempts`` = the scheduled measurement attempts of ``planned_schedule``. A record of an
    attempt that is not scheduled, or a second record of one attempt, is refused."""
    sched = bundle.get("planned_schedule")
    if not isinstance(sched, (list, tuple)) or not sched:
        raise ValueError(f"measured_run: {bundle.get('run_id')!r} has no planned_schedule")
    meas = [str(s["request_id"]) for s in sched if str(s.get("phase", "MEASUREMENT")) == "MEASUREMENT"]
    if not meas or len(set(meas)) != len(meas):
        raise ValueError(f"measured_run: {bundle.get('run_id')!r}: no or duplicate scheduled measurement attempts")
    scheduled, seen = set(meas), set()
    totals: list[float] = []
    waits: list[float] = []
    services: list[float] = []
    for rec in bundle.get("records", ()):
        rid = str(rec.get("request_id"))
        if rid not in scheduled:
            raise ValueError(f"measured_run: record {rid!r} is not a scheduled measurement attempt")
        if rid in seen:
            raise ValueError(f"measured_run: duplicate record for {rid!r}")
        seen.add(rid)
        if rec.get("completed") is not True:
            continue
        vals = [rec.get(k) for k in ("total_s", "wait_s", "service_s")]
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in vals):
            raise ValueError(f"measured_run: completed record {rid!r} lacks total_s, wait_s or service_s")
        totals.append(float(vals[0]))
        waits.append(float(vals[1]))
        services.append(float(vals[2]))
    from analysis.main.queue_models import run_metrics

    return run_metrics(totals, n_attempts=len(meas), deadlines_s=deadlines_s, waits_s=waits,
                       services_s=services, timeout_s=timeout_s)


@dataclass(frozen=True)
class EmpiricalLengthPmf:
    """M3-empPMF's length law (record 2 §4.2): the TRAIN empirical PMF of N within each L_bin, over
    0..``cap_m`` (index 0 is 0; N = M carries the capped mass), fitted on the length-fit TRAIN rows.
    ``train_split_sha256`` (``split_sha256`` of those rows) binds it to the frozen manifest."""

    schema_version: str
    cap_m: int
    pmf_by_l_bin: Mapping[int, tuple[float, ...]]
    n_rows_by_l_bin: Mapping[int, int]
    train_split_sha256: str

    def __post_init__(self) -> None:
        if self.schema_version != EMP_PMF_SCHEMA:
            raise ValueError(f"EmpiricalLengthPmf: schema {self.schema_version!r} is not {EMP_PMF_SCHEMA}")
        for b, probs in self.pmf_by_l_bin.items():
            if b not in L_BIN_RANGES_V4 or len(probs) != self.cap_m + 1 or probs[0] != 0.0:
                raise ValueError(f"EmpiricalLengthPmf: L_bin {b}: not a PMF over 1..{self.cap_m}")
            if any(not (p >= 0.0) for p in probs) or abs(math.fsum(probs) - 1.0) > 1e-9:
                raise ValueError(f"EmpiricalLengthPmf: L_bin {b}: probabilities do not sum to 1")

    def to_payload(self) -> dict[str, Any]:
        return {"schema_version": self.schema_version, "cap_m": self.cap_m,
                "pmf_by_l_bin": {str(b): list(p) for b, p in sorted(self.pmf_by_l_bin.items())},
                "n_rows_by_l_bin": {str(b): n for b, n in sorted(self.n_rows_by_l_bin.items())},
                "train_split_sha256": self.train_split_sha256}

    @property
    def sha256(self) -> str:
        import hashlib

        return hashlib.sha256(_canonical_bytes_of(self.to_payload())).hexdigest()


def fit_emp_pmf_v4(rows: Sequence[Mapping[str, Any]]) -> EmpiricalLengthPmf:
    """Fit M3-empPMF's PMF on the length-fit TRAIN rows (record 2 §4.2). A FINAL row raises
    ``FinalSplitLeakageError`` and any other non-TRAIN row ``SplitIsolationError`` before anything is
    counted; rows must be NATURAL_EOS (the hazard's rows), inside a signed L_bin, with one cap M."""
    from analysis.adapter.model_rows import split_sha256
    from analysis.main.service_model import validate_output_token_count

    rows = list(rows)
    if not rows:
        raise ValueError("fit_emp_pmf_v4: no TRAIN rows")
    require_split(rows, "TRAIN", caller="fit_emp_pmf_v4")
    caps: set[int] = set()
    by_bin: dict[int, list[int]] = {}
    for row in rows:
        if row.get("generation_mode") != "NATURAL_EOS":
            raise ValueError(f"fit_emp_pmf_v4: row {row.get('request_id')!r} is not NATURAL_EOS (the length-fit rows)")
        caps.add(validate_output_token_count(row["output_max_tokens"], cap=True))
        by_bin.setdefault(l_bin_of(row["input_tokens"]), []).append(validate_output_token_count(row["output_tokens"]))
    if len(caps) != 1:
        raise ValueError(f"fit_emp_pmf_v4: the rows mix output caps M {sorted(caps)}; one cap is required")
    cap_m = caps.pop()
    pmf_by_bin: dict[int, tuple[float, ...]] = {}
    for b, ns in sorted(by_bin.items()):
        if any(n < 1 or n > cap_m for n in ns):
            raise ValueError(f"fit_emp_pmf_v4: L_bin {b}: N outside 1..{cap_m} (cap M)")
        counts = [0] * (cap_m + 1)
        for n in ns:
            counts[n] += 1
        pmf_by_bin[b] = tuple(c / len(ns) for c in counts)
    return EmpiricalLengthPmf(schema_version=EMP_PMF_SCHEMA, cap_m=cap_m, pmf_by_l_bin=pmf_by_bin,
                              n_rows_by_l_bin={b: len(ns) for b, ns in sorted(by_bin.items())},
                              train_split_sha256=split_sha256(rows))


def fit_emp_pmf_from_dev(dev: DevRows) -> EmpiricalLengthPmf:
    """M3-empPMF's PMF from a DEV row set: ``dev.train_length`` only (the rows of the length fit)."""
    return fit_emp_pmf_v4(dev.train_length)


def _queue_policy_of(manifest: Any) -> Any:
    from analysis.main.service_model import QueuePolicy

    policy = getattr(getattr(manifest, "freeze_context", None), "evaluation_policy", None)
    if not isinstance(policy, Mapping) or "queue_policy" not in policy:
        raise ValueError("predict_run: the manifest has no frozen queue_policy (not a T9/T10 freeze)")
    return QueuePolicy.from_payload(policy["queue_policy"])


def oracle_scenario(scenario: Any, bundle: Mapping[str, Any]) -> Any:
    """``scenario`` with ``oracle_output_tokens`` = the realised N of each completed record of
    ``bundle`` (DR-2 R4.5: the oracle's only extra information). Attempts without one keep None."""
    from analysis.main.service_model import validate_output_token_count

    if str(bundle.get("run_id")) != scenario.run_id:
        raise ValueError(f"oracle_scenario: bundle {bundle.get('run_id')!r} is not run {scenario.run_id!r}")
    realised: dict[str, int] = {}
    for rec in bundle.get("records", ()):
        if rec.get("completed") is True and rec.get("output_tokens") is not None:
            realised[str(rec["request_id"])] = validate_output_token_count(rec["output_tokens"])
    known = {a.request_id for a in (*scenario.warmup_attempts, *scenario.measurement_attempts)}
    unknown = sorted(set(realised) - known)
    if unknown:
        raise ValueError(f"oracle_scenario: records {unknown[:3]} are not attempts of {scenario.run_id!r}")

    def fill(atts: Sequence[Any]) -> tuple[Any, ...]:
        return tuple(dataclasses.replace(a, oracle_output_tokens=realised.get(a.request_id)) for a in atts)

    return dataclasses.replace(scenario, warmup_attempts=fill(scenario.warmup_attempts),
                               measurement_attempts=fill(scenario.measurement_attempts))


def _emp_n(emp: EmpiricalLengthPmf, att: Any, m_cap: int, rng: Any) -> int:
    """N of M3-empPMF: one uniform and the inverse-CDF walk of ``CachedServiceSampler.online``, over the
    empirical PMF of the attempt's L_bin, capped at the attempt's M."""
    if m_cap > emp.cap_m:
        raise ValueError(f"M3-empPMF: attempt cap M={m_cap} exceeds the TRAIN cap {emp.cap_m}")
    b = l_bin_of(int(att.input_tokens))
    dist = emp.pmf_by_l_bin.get(b)
    if dist is None:
        raise ValueError(f"M3-empPMF: no TRAIN rows in L_bin {b} (attempt {att.request_id!r})")
    u = rng.random()
    cum = 0.0
    n_draw = emp.cap_m
    for n_tok, prob in enumerate(dist):
        if prob > 0.0:
            cum += float(prob)
            if u <= cum:
                n_draw = n_tok
                break
    return min(n_draw, m_cap)


def _predict(
    scenario: Any, manifest: Any, policy: Any, *, model: str, mu: Sequence[float] | None,
    deadlines_s: Sequence[float], timeout_s: float, emp_pmf: EmpiricalLengthPmf | None,
) -> Any:
    from analysis.main.evaluate import CachedServiceSampler
    from analysis.main.queue_models import (
        UNSUPPORTED_INITIAL_CONDITION,
        UnsupportedStateError,
        _no_number_prediction,
        initial_condition_support,
        simulate_scenario_lps,
        simulate_scenario_state,
    )
    from analysis.main.service_model import validate_output_token_count

    if model not in (*MODELS_V4, *DIAGNOSTIC_MODELS_V4):
        raise ValueError(f"predict_run: unknown model {model!r}; expected one of {MODELS_V4 + DIAGNOSTIC_MODELS_V4}")
    if model in ("L1", "L1-const"):
        if mu is None:
            raise ValueError(f"predict_run: {model} needs mu = (mu_hat(1), ..., mu_hat(K))")
        return simulate_scenario_lps(scenario, mu, policy=policy, deadlines_s=deadlines_s, queue_model=model,
                                     timeout_s=timeout_s)
    if model == "M3-empPMF":
        if emp_pmf is None:
            raise ValueError("predict_run: M3-empPMF needs emp_pmf (fit_emp_pmf_v4 on the length-fit TRAIN rows)")
        frozen_train = manifest.freeze_context.selection_provenance.get("train_split_sha256")
        if emp_pmf.train_split_sha256 != frozen_train:
            raise ValueError("predict_run: emp_pmf.train_split_sha256 is not the frozen manifest's TRAIN rows")
    if str(policy.q1_state_contract.get("status", "UNSUPPORTED")) != "FROZEN_WP5":
        # M3 has no number without FROZEN_WP5; the status is returned, never caught (Plan D Task 9)
        return simulate_scenario_state(scenario, lambda *_a: math.nan, policy=policy, deadlines_s=deadlines_s,
                                       timeout_s=timeout_s)
    supported, why = initial_condition_support(scenario)
    if not supported:
        return _no_number_prediction(scenario, policy, "Q1-state", UNSUPPORTED_INITIAL_CONDITION, str(why))
    svc = manifest.service_model
    # a *_rho kernel is evaluated at this run's planned load, refused without one (Q14, Q27)
    smp = CachedServiceSampler(svc, manifest.length_model, rho_target=scenario.rho_target)
    extra: dict[str, Any] = {"variant": model}
    if model == "M3-online":
        kernel = smp.online
        extra = {}
    elif model == "M3-oracle":
        def kernel(att: Any, c_adm: int, q_adm: int, rng: Any) -> float:
            n_real = att.oracle_output_tokens
            if n_real is None:
                return smp.online(att, c_adm, q_adm, rng)  # no realised N: drawn as M3-online draws it
            if str(att.generation_mode) != "FIXED_LENGTH":
                rng.random()  # the uniform M3-online spends on N: common random numbers (DR-2 R4.5)
            return smp.oracle(att, c_adm, q_adm, rng, n_real)

        sim_atts = (*scenario.measurement_attempts,
                    *(scenario.warmup_attempts if scenario.initial_condition == "FROZEN_WARMUP_PREFIX_MIN" else ()))
        extra["oracle_fallback_attempts"] = sum(1 for a in sim_atts if a.oracle_output_tokens is None)
    else:
        assert emp_pmf is not None

        def kernel(att: Any, c_adm: int, q_adm: int, rng: Any) -> float:
            m_cap = validate_output_token_count(att.output_max_tokens, cap=True)
            n = m_cap if str(att.generation_mode) == "FIXED_LENGTH" else _emp_n(emp_pmf, att, m_cap, rng)
            return smp.oracle(att, c_adm, q_adm, rng, n)

        extra["emp_pmf_sha256"] = emp_pmf.sha256
    try:
        pred = simulate_scenario_state(scenario, kernel, policy=policy, deadlines_s=deadlines_s, timeout_s=timeout_s,
                                       kernel_uses_q_adm=bool(svc.uses_q_adm))
    except UnsupportedStateError as exc:
        return _no_number_prediction(scenario, policy, "Q1-state", OUT_OF_SUPPORT_STATE, str(exc))
    if extra:
        pred = dataclasses.replace(pred, diagnostics={**dict(pred.diagnostics), **extra})
    return pred


def predict_run(
    scenario: Any, manifest: Any, *, model: str, mu: Sequence[float] | None, deadlines_s: Sequence[float],
    timeout_s: float = REQUEST_TIMEOUT_S, emp_pmf: EmpiricalLengthPmf | None = None,
) -> Any:
    """Finite-window prediction of one FINAL run (Plan D Task 9) under the manifest's frozen queue policy.

    L1 / L1-const: ``simulate_scenario_lps`` with ``mu``. M3-online / M3-oracle / M3-empPMF: the frozen
    kernel through ``simulate_scenario_state`` (seed label ``"Q1-state"`` for all three: common random
    numbers); a ``*_rho`` kernel at the run's ``rho_target`` (per-model clamp stored on the kernel).
    M3-oracle reads ``att.oracle_output_tokens`` (``oracle_scenario``); M3-empPMF draws N from
    ``emp_pmf`` (record 2 §4.2). Without FROZEN_WP5 an M3 model returns ``UNSUPPORTED_STATE_CONTRACT``.
    """
    return _predict(scenario, manifest, _queue_policy_of(manifest), model=model, mu=mu, deadlines_s=deadlines_s,
                    timeout_s=timeout_s, emp_pmf=emp_pmf)


def cdf_grid_run(
    scenario: Any, manifest: Any, *, model: str, grid_s: Sequence[float], replications: int = 20,
    mu: Sequence[float] | None = None, emp_pmf: EmpiricalLengthPmf | None = None,
) -> list[float]:
    """P(T <= d) on ``grid_s`` for one run (Fig. 6, descriptive): the mean over ``replications`` of the
    per-replication on-time share, attempts as denominator (R6.4)."""
    from analysis.main.queue_models import deadline_key

    policy = dataclasses.replace(_queue_policy_of(manifest), mc_replications=int(replications))
    pred = _predict(scenario, manifest, policy, model=model, mu=mu, deadlines_s=grid_s,
                    timeout_s=REQUEST_TIMEOUT_S, emp_pmf=emp_pmf)
    if pred.status != "SIMULATED":
        raise ValueError(f"cdf_grid_run: {model} has no prediction ({pred.status}: {pred.reason})")
    return [1.0 - float(pred.miss_prob_by_deadline[deadline_key(d)]) for d in grid_s]


def h2_decomposition_v4(
    cell_key: str,
    measured: Mapping[str, Mapping[str, Any]],
    predicted: Mapping[str, Mapping[str, Mapping[str, Any]]],
) -> dict[str, Any]:
    """Per FINAL run at 0.85 or 0.92 (record 2 §4.3): e_spec,r = |e_p99,r(M3-online)| -
    |e_p99,r(M3-empPMF)|, e_cond,r = |e_p99,r(M3-empPMF)| - |e_p99,r(M3-oracle)|, and Delta_r of H2
    (DR-5 R5.7, as ``paired_difference``), with e_spec,r + e_cond,r = Delta_r. ``measured`` maps run ->
    ``measured_summary``; ``predicted`` maps each of ``DECOMPOSITION_MODELS`` to run ->
    ``prediction_summary``. The errors are ``cell_errors(..., "p99")``. No verdict (diagnostic); the
    secondary comparison of e_cond is Plan D Task 10."""
    from analysis.main.evaluation_v4 import cell_errors

    if cell_key not in DECOMPOSITION_CELLS:
        raise ValueError(f"h2_decomposition_v4: {cell_key!r}; the decomposition is per run at {DECOMPOSITION_CELLS}")
    missing = [m for m in DECOMPOSITION_MODELS if m not in predicted]
    if missing:
        raise ValueError(f"h2_decomposition_v4: no predictions of {missing}")
    errs = {m: cell_errors(measured, predicted[m], "p99") for m in DECOMPOSITION_MODELS}
    kinds = {e["error_kind"] for e in errs.values()}
    if len(kinds) != 1:
        raise ValueError(f"h2_decomposition_v4: the three models disagree on the error kind {sorted(kinds)}")
    by_run: dict[str, dict[str, float]] = {}
    worst = 0.0
    for r in sorted(measured):
        e_on = errs["M3-online"]["errors_by_run"][r]
        e_emp = errs["M3-empPMF"]["errors_by_run"][r]
        e_or = errs["M3-oracle"]["errors_by_run"][r]
        e_spec = abs(e_on) - abs(e_emp)
        e_cond = abs(e_emp) - abs(e_or)
        delta = abs(e_on) - abs(e_or)
        worst = max(worst, abs(e_spec + e_cond - delta))
        by_run[r] = {"e_p99_online": e_on, "e_p99_emppmf": e_emp, "e_p99_oracle": e_or,
                     "e_spec": e_spec, "e_cond": e_cond, "delta": delta}
    if worst > _IDENTITY_TOL:
        raise ValueError(f"h2_decomposition_v4: e_spec + e_cond differs from Delta_r by {worst}")
    return {"schema_version": DECOMPOSITION_SCHEMA, "cell_key": cell_key, "metric": "p99",
            "error_kind": kinds.pop(), "by_run": by_run, "max_identity_residual": worst, "verdict": None,
            "role": "record 2 of 2026-12-07 §4: diagnostic decomposition of H2's Delta_r; no verdict"}


__all__ = [
    "B0_FAMILY",
    "DECOMPOSITION_CELLS",
    "DECOMPOSITION_MODELS",
    "DEV_FIT_SCHEMA",
    "DIAGNOSTIC_MODELS_V4",
    "FAMILIES_V4",
    "G5_NOT_EVALUATED_3B",
    "H3_MODEL_ID",
    "L_BIN_RANGES_V4",
    "M8_FINAL_SCHEMA",
    "MODELS_V4",
    "NO_ELIGIBLE_KERNEL_OPEN",
    "OPEN_DEV_SELECTION_LOADS",
    "OPEN_DEV_SELECTION_SEEDS",
    "V4_BLOCK_KEY",
    "V4_RHO_FIT_ROWS_3B",
    "DevFit",
    "DevRows",
    "EmpiricalLengthPmf",
    "b4_fallback_rows",
    "carried_selection_report",
    "cdf_grid_run",
    "deadline_source_v4",
    "dev_row_sets",
    "fit_3b_v4",
    "fit_dev_v4",
    "fit_emp_pmf_from_dev",
    "fit_emp_pmf_v4",
    "freeze_3b_v4",
    "freeze_v4",
    "g5_not_evaluated_status",
    "g5_report_from_campaign_v4",
    "g5_selection_report_v4",
    "g5_status",
    "h2_decomposition_v4",
    "h3_dev_v4",
    "l_bin_of",
    "load_dev_fit",
    "m8_final_v4",
    "measured_run",
    "oracle_scenario",
    "predict_run",
    "q_adm_residual_diagnostic",
    "refit_3b_kernel",
    "s7_block_v4",
    "v4_block",
    "verify_carried_manifest",
    "verify_g5_selection_report_v4",
    "write_dev_fit",
    "write_v4_freeze_bundle",
]
