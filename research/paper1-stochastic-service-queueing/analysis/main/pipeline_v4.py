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

import json
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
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
            if row.get("generation_mode") != "NATURAL_EOS" or row.get("state_qualified") is not True:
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


__all__ = [
    "FAMILIES_V4",
    "H3_MODEL_ID",
    "M8_FINAL_SCHEMA",
    "OPEN_DEV_SELECTION_LOADS",
    "OPEN_DEV_SELECTION_SEEDS",
    "DevRows",
    "dev_row_sets",
    "h3_dev_v4",
    "m8_final_v4",
    "s7_block_v4",
]
