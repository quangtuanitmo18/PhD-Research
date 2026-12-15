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
import hashlib
import json
import math
import re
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
# Seeds of a replacement run of a lost OPEN-DEV SELECTION run (record 1 of 2026-12-07 §6.1 a). Signed
# clarification note of 2026-12-08 line 1: the replacement takes the lost run's place in every SELECTION
# analysis (family selection, mean preservation, G5, H3 labelled); rows of a PARTIAL run are never used.
REPLACEMENT_SEEDS: Final = (127, 131, 137)
REPLACEMENT_LOSS_REASON: Final = "CLIENT_TIMEOUT_CONFIRMED_STOP"
REPLACEMENT_SELECTION_FILE: Final = "manifest/replacement-selection.json"
REPLACEMENT_SELECTION_SCHEMA: Final = "paper1-v4-replacement-selection-v1"
REPLACEMENT_UNLABELLED: Final = (
    "REPLACEMENT_RUN_UNLABELLED: a replacement run (seeds 127/131/137) enters only in the place of the run it "
    "replaces (replacement_of; signed note of 2026-12-08 line 1)"
)
# Signed FEWER_SELECTION_RUNS record of 2026-12-09 (Category B; F13): an OPEN-DEV SELECTION run of main7b still
# lost after the replacement rule (the replacement itself lost, the seeds 127/131/137 used up, or the
# replacement's 5 % start stop; §1.1) is accepted only while each load keeps >= 2 runs and each seed keeps >= 2
# loads (§1.2); the signed formulas run unchanged on the runs present (§2); every output carries the flag (§3).
FEWER_SELECTION_RUNS: Final = "FEWER_SELECTION_RUNS"
FEWER_SELECTION_RUNS_KEY: Final = "fewer_selection_runs"
FEWER_SELECTION_RUNS_RECORD: Final = (
    "docs/decisions/2026-12-09-paper1-fewer-selection-runs-record.md (signed 2026-12-09)"
)
FEWER_SELECTION_RUNS_MIN_RUNS_PER_LOAD: Final = 2  # record §1.2
FEWER_SELECTION_RUNS_MIN_LOADS_PER_SEED: Final = 2  # record §1.2
# the §1.1 reasons, as the replacement tooling names them (paper1.nvidia_replacement / nvidia_capacity_qualification)
LOST_REPLACEMENT_LOST: Final = "REPLACEMENT_LOST_ACCEPTED_FEWER_RUNS"
LOST_SEEDS_USED_UP: Final = "MORE_LOST_RUNS_THAN_REPLACEMENT_SEEDS"
LOST_START_STOP: Final = "REPLACEMENT_START_NOT_COLLECTED"
# Signed second addendum of 2026-12-14 (D10, reviewer round-16 ruling item 57): §1.1 fourth cause, a run that is not
# COMPLETE, has no run-limits L5 rerun still due and is not replaceable under record 1 §6.1 (a) (loss reason not
# CLIENT_TIMEOUT_CONFIRMED_STOP), read from the ledger; §2.1: the flag lists the run's ledger status, stop reason and,
# when present, its unconfirmed-stop reason.
LOST_NOT_REPLACEABLE: Final = "LOST_NOT_REPLACEABLE_NO_RERUN_DUE"
# reviewer round-17 ruling item 60: no resolution record the ledger names matches the run (the flag then gives the
# run status, the campaign-level ledger stop reason and this text; the reason is never inferred)
UNCONFIRMED_STOP_REASON_NOT_RECORDED: Final = "unconfirmed-stop reason: not recorded"
FEWER_SELECTION_RUNS_ADDENDUM_2: Final = (
    "docs/decisions/2026-12-14-paper1-fewer-selection-runs-addendum-2.md (signed 2026-12-14)"
)
REPLACEMENT_START_CHECK_FILE: Final = "qualification/replacement-start-capacity-main7b.json"
REPLACEMENT_START_CHECK_SCHEMA: Final = "paper1-nvidia-replacement-start-capacity-v1"
_LOST_RUN_SLOT = re.compile(r"-OPEN-DEV-RHO(\d{3})(?:-[A-Z_]+)?-seed(\d+)$")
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
    # replacement run id -> lost run id (signed note of 2026-12-08 line 1); empty without replacements
    replacement_of: tuple[tuple[str, str], ...] = ()
    # the FEWER_SELECTION_RUNS flag block (signed record of 2026-12-09); None when no run is lost
    fewer_selection_runs: Mapping[str, Any] | None = None


def _require_nonempty(rows: Sequence[Mapping[str, Any]], name: str, model_id: str) -> None:
    if not rows:
        raise ValueError(f"dev_row_sets: {model_id}: the {name} subset is empty")


def dev_row_sets(
    rows: Sequence[Mapping[str, Any]], *, model_id: str, require_selection: bool = True,
    replacement_of: Mapping[str, str] | None = None,
    fewer_selection_runs: Mapping[str, Any] | None = None,
) -> DevRows:
    """Split DEV rows of one model into the sets of Plan D Task 1.

    Stages are matched by model (7B ``CL-MIX1`` / ``OPEN-DEV``, 3B ``CL-MIX1-3B`` / ``OPEN-DEV-3B``).
    A FINAL row raises ``FinalSplitLeakageError``. An empty ``train_kernel``, ``train_rho`` or
    ``s0_rows`` (and ``selection_family`` when ``require_selection``) raises ``ValueError`` naming the
    subset. With ``require_selection`` the OPEN-DEV SELECTION rows must be exactly 9 runs, one per
    seed 47/61/79 and load 0.40/0.75/0.92. A run of a replacement seed (127/131/137) fills the place of
    the run named in ``replacement_of`` (replacement run id -> lost run id): same load, one replacement per
    lost run, and no row of the lost run present (signed note of 2026-12-08 line 1; record 1 §6.1 a). An
    unlabelled replacement run is refused. A lost run without a completed replacement is accepted only with
    ``fewer_selection_runs`` (the flag block of ``fewer_selection_runs_v4``, signed FEWER_SELECTION_RUNS record
    of 2026-12-09): the missing runs must be exactly the block's lost runs, and each load keeps >= 2 runs and
    each seed >= 2 loads (§1.2); otherwise refused as today.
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
    labels = {str(k): str(v) for k, v in (replacement_of or {}).items()}
    if require_selection:
        _require_nonempty(family, "selection_family", model_id)
        _check_selection_family(family, labels, fewer_selection_runs)
    elif labels or fewer_selection_runs is not None:
        raise ValueError("dev_row_sets: replacement_of / fewer_selection_runs apply to the OPEN-DEV SELECTION "
                         "family only")
    for name, subset in (("train_kernel", train_kernel), ("s0_rows", s0_rows)):
        require_split(subset, "TRAIN", caller=f"dev_row_sets({name})")
    if family:
        require_split(family, "SELECTION", caller="dev_row_sets(selection_family)")
    return DevRows(
        model_id=model_id, train_kernel=tuple(train_kernel), train_rho=tuple(train_rho),
        train_length=tuple(train_kernel), s0_rows=tuple(s0_rows), selection_family=tuple(family),
        selection_other=tuple(other), replacement_of=tuple(sorted(labels.items())),
        fewer_selection_runs=None if fewer_selection_runs is None else _jsonable(fewer_selection_runs),
    )


def lost_run_slot(lost_run_id: str) -> tuple[int, float]:
    """(seed, load) of a lost OPEN-DEV SELECTION run, read from its id (``...-OPEN-DEV-RHO075-...-seed61``)."""
    match = _LOST_RUN_SLOT.search(str(lost_run_id))
    seed, load = (int(match.group(2)), int(match.group(1)) / 100.0) if match else (None, None)
    if seed not in OPEN_DEV_SELECTION_SEEDS or load not in OPEN_DEV_SELECTION_LOADS:
        raise ValueError(f"REPLACEMENT_CELL_MISMATCH: {lost_run_id!r} is not an OPEN-DEV SELECTION run (seeds "
                         f"{list(OPEN_DEV_SELECTION_SEEDS)}, loads {list(OPEN_DEV_SELECTION_LOADS)})")
    return seed, load  # type: ignore[return-value]


def _check_replacement_labels(family: Sequence[Mapping[str, Any]], labels: Mapping[str, str]) -> dict[str, int]:
    """Replacement run id -> the seed of the slot it fills; refuses what note line 1 does not allow."""
    present = {str(r["run_id"]) for r in family}
    for run_id in labels:
        if run_id not in present:
            raise ValueError(f"dev_row_sets: replacement_of names {run_id}, which has no OPEN-DEV SELECTION row "
                             "(not a replacement run of this family)")
    lost = list(labels.values())
    for lost_id in sorted(set(lost)):
        if lost.count(lost_id) > 1:
            raise ValueError(f"dev_row_sets: MAX_REPLACEMENTS_PER_LOST_RUN: {lost_id} has {lost.count(lost_id)} "
                             "replacements (record 1 §6.1 a: at most one per lost run)")
        if lost_id in present:
            raise ValueError(f"dev_row_sets: LOST_RUN_ROWS_PRESENT: rows of {lost_id}, which a replacement "
                             "replaces, are in the family; rows of a PARTIAL run are never used (note line 1)")
    slots: dict[str, int] = {}
    for run_id, lost_id in labels.items():
        seed, load = lost_run_slot(lost_id)
        rows = [r for r in family if str(r["run_id"]) == run_id]
        if int(rows[0]["seed"]) not in REPLACEMENT_SEEDS:
            raise ValueError(f"dev_row_sets: {run_id} (seed {rows[0]['seed']}) is not a replacement seed run")
        if any(r.get("rho_target") is None or round(float(r["rho_target"]), 6) != round(load, 6) for r in rows):
            raise ValueError(f"dev_row_sets: REPLACEMENT_CELL_MISMATCH: {run_id} is not at the load {load} of "
                             f"{lost_id} (same cell, record 1 §6.1 a)")
        slots[run_id] = seed
    return slots


_NINE_RUNS: Final = (
    f"the family selection needs 9 OPEN-DEV SELECTION runs, one per seed {list(OPEN_DEV_SELECTION_SEEDS)} and "
    f"load {list(OPEN_DEV_SELECTION_LOADS)}"
)


def fewer_runs_out_of_scope(why: str) -> ValueError:
    """The refusal outside the signed FEWER_SELECTION_RUNS record (§1.3: the selection step does not run)."""
    return ValueError(f"FEWER_SELECTION_RUNS_OUT_OF_SCOPE: {_NINE_RUNS}; {why}; outside the signed "
                      f"FEWER_SELECTION_RUNS record ({FEWER_SELECTION_RUNS_RECORD}, §1) the selection step does not "
                      "run (§1.3)")


def fewer_runs_scope_check(lost_slots: Sequence[tuple[int, float]]) -> None:
    """Record §1.2: each load keeps at least 2 runs and each seed keeps at least 2 loads."""
    lost = {(int(s), round(float(x), 6)) for s, x in lost_slots}
    for load in OPEN_DEV_SELECTION_LOADS:
        kept = sum(1 for s in OPEN_DEV_SELECTION_SEEDS if (s, round(load, 6)) not in lost)
        if kept < FEWER_SELECTION_RUNS_MIN_RUNS_PER_LOAD:
            raise fewer_runs_out_of_scope(f"load {load:.2f} keeps {kept} run{'s' if kept != 1 else ''} "
                                          f"(at least {FEWER_SELECTION_RUNS_MIN_RUNS_PER_LOAD}, record §1.2)")
    for seed in OPEN_DEV_SELECTION_SEEDS:
        kept = sum(1 for x in OPEN_DEV_SELECTION_LOADS if (seed, round(x, 6)) not in lost)
        if kept < FEWER_SELECTION_RUNS_MIN_LOADS_PER_SEED:
            raise fewer_runs_out_of_scope(f"seed {seed} keeps {kept} load{'s' if kept != 1 else ''} "
                                          f"(at least {FEWER_SELECTION_RUNS_MIN_LOADS_PER_SEED}, record §1.2)")


def fewer_runs_lost_slots(block: Mapping[str, Any]) -> list[tuple[int, float]]:
    """(seed, load) of each lost run of a FEWER_SELECTION_RUNS block, checked against its run id."""
    if not isinstance(block, Mapping) or block.get("flag") != FEWER_SELECTION_RUNS or not isinstance(
            block.get("lost_runs"), list) or not block["lost_runs"]:
        raise ValueError(f"not a {FEWER_SELECTION_RUNS} block with at least one lost run")
    slots = []
    for entry in block["lost_runs"]:
        seed, load = lost_run_slot(str(entry.get("lost_run_id")))
        if entry.get("seed") != seed or round(float(entry.get("rho_nom", -1)), 6) != round(load, 6):
            raise ValueError(f"{FEWER_SELECTION_RUNS}: {entry.get('lost_run_id')}: seed/load do not match the run id")
        slots.append((seed, round(load, 6)))
    if len(set(slots)) != len(slots):
        raise ValueError(f"{FEWER_SELECTION_RUNS}: a lost run is listed twice")
    return slots


def _check_selection_family(family: Sequence[Mapping[str, Any]], labels: Mapping[str, str] | None = None,
                            fewer_selection_runs: Mapping[str, Any] | None = None) -> None:
    slots = _check_replacement_labels(family, labels or {})
    runs: dict[str, tuple[int, float]] = {}
    for row in family:
        seed, rho = int(row["seed"]), row.get("rho_target")
        if seed in REPLACEMENT_SEEDS:
            if str(row["run_id"]) not in slots:
                raise ValueError(f"dev_row_sets: run {row['run_id']}: {REPLACEMENT_UNLABELLED}")
            seed = slots[str(row["run_id"])]
        if seed not in OPEN_DEV_SELECTION_SEEDS or rho is None:
            raise ValueError(f"dev_row_sets: run {row['run_id']} (seed {seed}, rho {rho!r}) is not an OPEN-DEV SELECTION run")
        key = (seed, round(float(rho), 6))
        if runs.setdefault(str(row["run_id"]), key) != key:
            raise ValueError(f"dev_row_sets: run {row['run_id']} mixes seeds or loads")
    cells = sorted(runs.values())
    want = sorted((s, round(l, 6)) for s in OPEN_DEV_SELECTION_SEEDS for l in OPEN_DEV_SELECTION_LOADS)
    if fewer_selection_runs is not None:
        lost = fewer_runs_lost_slots(fewer_selection_runs)
        fewer_runs_scope_check(lost)
        want = sorted(set(want) - set(lost))
    if cells != want:
        raise ValueError(
            f"dev_row_sets: {_NINE_RUNS}; got {cells}. A lost run without a completed replacement is accepted only "
            f"under the signed FEWER_SELECTION_RUNS record ({FEWER_SELECTION_RUNS_RECORD}), with its flag block "
            f"naming exactly the missing runs (lost per the block: "
            f"{[] if fewer_selection_runs is None else sorted(set(fewer_runs_lost_slots(fewer_selection_runs)))})"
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
    labels = dict(dev.replacement_of)
    _check_selection_family(dev.selection_family, labels, dev.fewer_selection_runs)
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
        # signed note of 2026-12-08 line 1: a replacement fills the lost run's R_{s,l}, labelled
        label = ({"replacement_of": labels[run_id], "replaces_seed": lost_run_slot(labels[run_id])[0]}
                 if run_id in labels else {})
        runs[run_id] = {
            **label,
            "seed": int(rows[0]["seed"]), "rho_nom": rho_nom,
            "series": ev.h3_run_series(requests, admissions, lambda_r_rps=rho_nom * float(lambda_cap_rps),
                                       run_id=run_id),
        }
    # signed FEWER_SELECTION_RUNS record of 2026-12-09 §2 (H3 row) and §3: passed only when a run is lost
    fewer = {} if dev.fewer_selection_runs is None else {"fewer_selection_runs": dev.fewer_selection_runs}
    result = ev.h3_admission_independence(runs, kernel_family=model.family, kernel_dispersion=model.dispersion,
                                          policy=policy, **fewer)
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


def _mu_hat_of_model(campaign_dir: Path, asset_root: Path, model_id: str, *,
                     topup_campaign_dir: Path | None = None) -> dict[str, Any]:
    """mu-hat(c) of the model from its CL-MIX1 + OPEN-DEV TRAIN runs at every load (DR-2 R2.5 as
    amended by record 1 of 2026-12-07 §5e / §12 item 2), through ``diagnostics_v4.mu_hat_section``.

    With ``topup_campaign_dir`` the model's COMPLETE top-up TRAIN runs join (reviewer ruling 2026-12-09 Q41; the
    capacity stays the DEV campaign's); the result then carries ``topup``: the runs pooled and the R2.6 precision
    gate before and after the top-up. Without it the output is unchanged."""
    from analysis.preregistered.campaign_rows import load_rows
    from analysis.preregistered.diagnostics_v4 import mu_hat_section
    from analysis.preregistered.raw_bundle_fields_v4 import read_raw_fields

    def meta_of(loaded: Any, raws: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
        return {run_id: {"split": "TRAIN", "stage": meta.get("stage"), "cell_id": meta.get("cell_id"),
                         "model_id": meta.get("model_id")}
                for run_id, meta in loaded.run_meta.items() if run_id in raws}

    def of_model(section: Mapping[str, Any]) -> dict[str, Any]:
        model = (section.get("models") or {}).get(model_id)
        if model is None:
            return {"status": "NOT_COMPUTED", "reason": section.get("reason"), "lambda_cap_hat_rps": None}
        return dict(model)

    loaded = load_rows(campaign_dir, asset_root, splits=["TRAIN"])
    raws = read_raw_fields(campaign_dir, loaded)
    runs = meta_of(loaded, raws)
    if topup_campaign_dir is None:
        return of_model(mu_hat_section(campaign_dir, runs, raws, k=MU_HAT_K))
    top_loaded, block = topup_loaded_v4(Path(topup_campaign_dir), model_id)
    top_raws = read_raw_fields(Path(topup_campaign_dir), top_loaded)
    before = of_model(mu_hat_section(campaign_dir, runs, raws, k=MU_HAT_K))
    after = of_model(mu_hat_section(campaign_dir, {**runs, **meta_of(top_loaded, top_raws)}, {**raws, **top_raws},
                                    k=MU_HAT_K))
    after[TOPUP_KEY] = {"run_ids_pooled": block["run_ids_pooled"], "ledger_sha256": block["ledger_sha256"],
                        "precision_before_topup": _mu_precision(before),
                        "precision_after_topup": _mu_precision(after)}
    return after


def _topup_kw(topup_campaign_dir: Path | None) -> dict[str, Any]:
    """``topup_campaign_dir`` as a keyword only when given: without a top-up the call is today's."""
    return {} if topup_campaign_dir is None else {"topup_campaign_dir": topup_campaign_dir}


def _mu_precision(mu_hat: Mapping[str, Any]) -> dict[str, Any]:
    """The DR-2 R2.6 precision gate of a mu-hat result: the failing c levels (1-based), or NOT_COMPUTED."""
    estimate = mu_hat.get("estimate") if isinstance(mu_hat, Mapping) else None
    levels = estimate.get("levels") if isinstance(estimate, Mapping) else None
    if not levels:
        return {"status": mu_hat.get("status"), "failing_c": None, "passed": None}
    failing = [c for c, lv in enumerate(levels, start=1) if lv.get("passes_precision") is not True]
    return {"status": estimate.get("status"), "failing_c": failing, "passed": not failing}


def _read_replacement_selection(replacement_campaign_dir: Path) -> tuple[list[dict[str, Any]], str]:
    """The entries of the replacement campaign's selection file and the file's SHA-256 (batch plan I3)."""
    import hashlib

    path = Path(replacement_campaign_dir) / REPLACEMENT_SELECTION_FILE
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"replacement: {path} is missing (the run-limits tool writes it)")
    data = path.read_bytes()
    body = json.loads(data)
    entries = body.get("replacements") if isinstance(body, dict) else None
    keys = {"lost_run_id", "lost_reason", "stage", "cell_id", "seed", "replacement_run_id"}
    if (not isinstance(body, dict) or body.get("schema") != REPLACEMENT_SELECTION_SCHEMA or not isinstance(entries, list)
            or any(not isinstance(e, dict) or set(e) != keys for e in entries)):
        raise ValueError(f"replacement: {path} is not a {REPLACEMENT_SELECTION_SCHEMA} file")
    return [dict(e) for e in entries], hashlib.sha256(data).hexdigest()


def _check_replacement_entries(entries: Sequence[Mapping[str, Any]], dev_ledger_runs: Mapping[str, Any]) -> None:
    """Record 1 §6.1 (a) on the selection: seeds 127, 131, 137 in order, one per lost run, same cell, and each
    lost run is PARTIAL CLIENT_TIMEOUT_CONFIRMED_STOP in the DEV ledger."""
    lost_seen: set[str] = set()
    for k, entry in enumerate(entries):
        lost = str(entry["lost_run_id"])
        if k >= len(REPLACEMENT_SEEDS) or entry["seed"] != REPLACEMENT_SEEDS[k]:
            raise ValueError(f"replacement: REPLACEMENT_SEED_ORDER: entry {k + 1} has seed {entry['seed']!r}; seeds "
                             f"are taken in the order {list(REPLACEMENT_SEEDS)}")
        if lost in lost_seen:
            raise ValueError(f"replacement: MAX_REPLACEMENTS_PER_LOST_RUN: {lost} is named twice")
        lost_seen.add(lost)
        _seed, load = lost_run_slot(lost)
        if entry["cell_id"] != f"RHO{round(load * 100):03d}" or f"-{entry['cell_id']}-" not in str(
                entry["replacement_run_id"]) or not str(entry["replacement_run_id"]).endswith(f"-seed{entry['seed']}"):
            raise ValueError(f"replacement: REPLACEMENT_CELL_MISMATCH: {entry['replacement_run_id']} for {lost}")
        ledger_entry = dev_ledger_runs.get(lost)
        status = ledger_entry.get("status") if isinstance(ledger_entry, Mapping) else None
        reason = ledger_entry.get("reason") if isinstance(ledger_entry, Mapping) else None
        if status != "PARTIAL" or reason != REPLACEMENT_LOSS_REASON or entry["lost_reason"] != REPLACEMENT_LOSS_REASON:
            raise ValueError(f"replacement: REPLACEMENT_NOT_A_CLIENT_TIMEOUT_LOSS: {lost} is {status} ({reason}) in the "
                             f"DEV ledger; only a run lost to a client timeout is replaced (record 1 §6.1 a)")


def replacement_rows_v4(
    campaign_dir: Path, replacement_campaign_dir: Path, replacement_campaign_config: Path,
) -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, str], dict[str, Any]]:
    """(rows, admissions_by_run, replacement_of, provenance block) of the replacement campaign (batch plan I3).

    SELECTION rows of the COMPLETE replacement runs only (``model_rows_v4``: a lost replacement's PARTIAL rows
    are dropped by the loader and never used; record 1 §6.1 a accepts it). ``replacement_of`` maps each
    replacement run with rows to the DEV run it replaces (signed note of 2026-12-08 line 1); the provenance
    block binds the replacement ledger, the selection file and that mapping. The rows are read with the replacement
    export's own asset root (``companion_asset_root``; D9, reviewer round-16 ruling item 56)."""
    from analysis.adapter.common import run_plans
    from analysis.adapter.model_rows import model_rows_v4
    from analysis.preregistered.campaign_rows import companion_asset_root

    entries, selection_sha = _read_replacement_selection(replacement_campaign_dir)
    ledger = json.loads((Path(campaign_dir) / "manifest" / "campaign-ledger.json").read_text(encoding="utf-8"))
    _check_replacement_entries(entries, ledger.get("runs", {}) if isinstance(ledger, dict) else {})
    rep_ledger = Path(replacement_campaign_dir) / "manifest" / "campaign-ledger.json"
    if not rep_ledger.exists() and not rep_ledger.is_symlink():
        # FEWER_SELECTION_RUNS record §1.1 (5 % start stop): nothing was collected, so there is no ledger and no
        # row; the lost runs stay lost (fewer_selection_runs_v4 names the reason)
        block = {"ledger_sha256": None, "asset_manifest_sha256": None, "selection_sha256": selection_sha,
                 "replacement_of": {}, "not_present": sorted(str(e["replacement_run_id"]) for e in entries)}
        return [], {}, {}, block
    rows, report = model_rows_v4(Path(replacement_campaign_dir), companion_asset_root(replacement_campaign_dir),
                                 splits=["SELECTION"],
                                 plans=run_plans(Path(replacement_campaign_config)))
    named = {str(e["replacement_run_id"]): str(e["lost_run_id"]) for e in entries}
    present = {str(r["run_id"]) for r in rows}
    if present - set(named):
        raise ValueError(f"replacement: rows of runs the selection does not name: {sorted(present - set(named))}")
    replacement_of = {rid: lost for rid, lost in sorted(named.items()) if rid in present}
    block = {"ledger_sha256": report["ledger_sha256"], "asset_manifest_sha256": report["asset_manifest_sha256"],
             "selection_sha256": selection_sha, "replacement_of": dict(replacement_of),
             "not_present": sorted(set(named) - present)}
    admissions = {k: v for k, v in report["admissions_by_run"].items() if k in present}
    return rows, admissions, replacement_of, block


def _replacement_start_may_collect(replacement_campaign_dir: Path) -> bool | None:
    """``replacement_collect_may_start`` of the replacement campaign's start-check report (batch plan I3; written
    by ``qualify --model main7b``), or None when there is no such report."""
    path = Path(replacement_campaign_dir) / REPLACEMENT_START_CHECK_FILE
    if path.is_symlink() or not path.is_file():
        return None
    body = json.loads(path.read_text(encoding="utf-8"))
    if (not isinstance(body, dict) or body.get("schema") != REPLACEMENT_START_CHECK_SCHEMA
            or body.get("model_id") != H3_MODEL_ID or type(body.get("replacement_collect_may_start")) is not bool):
        raise ValueError(f"replacement: {path} is not a {REPLACEMENT_START_CHECK_SCHEMA} report of {H3_MODEL_ID}")
    return bool(body["replacement_collect_may_start"])


# Item 48 (b) (ii) (reviewer ruling 2026-12-11 item 48): the DEV config F13 reads for DEV's run-table order (the
# checkout's configs/nvidia-campaign-v4-dev.toml, via nvidia_replacement) must be the config the DEV campaign ran
# with: its copy in the campaign's manifest directory (written by init-campaign, named by campaign_config_path; the
# main manifest's config_sha256 is its SHA-256).
DEV_CONFIG_COPY_FILE: Final = "manifest/nvidia-campaign-v4-dev.toml"
REPLACEMENT_DEV_CONFIG_NOT_THE_CAMPAIGNS: Final = "REPLACEMENT_DEV_CONFIG_NOT_THE_CAMPAIGNS"


def dev_config_campaign_copy_check(campaign_dir: Path) -> str:
    """The SHA-256 of the checkout's DEV config once it equals the DEV campaign's own copy; ValueError
    (REPLACEMENT_DEV_CONFIG_NOT_THE_CAMPAIGNS) when the copy is missing, a symlink or differs."""
    from paper1.nvidia_replacement import DEV_CONFIG_RELPATH, _repo_root

    copy = Path(campaign_dir) / DEV_CONFIG_COPY_FILE
    if copy.is_symlink() or not copy.is_file():
        raise ValueError(f"{REPLACEMENT_DEV_CONFIG_NOT_THE_CAMPAIGNS}: {copy} is missing or a symlink; the DEV "
                         f"run table ({DEV_CONFIG_RELPATH}) is not used unchecked")
    checkout = Path(_repo_root()) / DEV_CONFIG_RELPATH
    want, got = _sha256_bytes(copy.read_bytes()), _sha256_bytes(checkout.read_bytes())
    if want != got:
        raise ValueError(f"{REPLACEMENT_DEV_CONFIG_NOT_THE_CAMPAIGNS}: {checkout} has SHA-256 {got}, the DEV "
                         f"campaign ran with {copy} ({want})")
    return got


def _unconfirmed_stop_reason_of_run(campaign_dir: Path, ledger: Mapping[str, Any], run_id: str) -> str | None:
    """The unconfirmed-stop reason of ``run_id`` as the campaign ledger records it (second addendum §1.2, §2.1): the
    resolution records the ledger names in ``unconfirmed_stop_resolution_history`` (each SHA-256 checked) whose
    ``run_id`` is this run; ``stop_reason`` (v2) or ``original_unconfirmed_stop_reason`` (v1). None when no record
    names the run (the reason is then left out of the flag)."""
    history = ledger.get("unconfirmed_stop_resolution_history")
    found: list[str] = []
    for ref in history if isinstance(history, list) else []:
        if not (isinstance(ref, Mapping) and isinstance(ref.get("path"), str) and isinstance(ref.get("sha256"), str)):
            raise ValueError(f"{FEWER_SELECTION_RUNS}: the ledger's unconfirmed_stop_resolution_history entry {ref!r} "  # noqa: TRY004
                             "has no path and sha256")
        rel = Path(ref["path"])
        if rel.is_absolute() or ".." in rel.parts:
            raise ValueError(f"{FEWER_SELECTION_RUNS}: resolution record path {ref['path']!r} leaves the campaign")
        path = Path(campaign_dir) / rel
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"{FEWER_SELECTION_RUNS}: the resolution record {rel} the ledger names is missing")
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != ref["sha256"]:
            raise ValueError(f"{FEWER_SELECTION_RUNS}: the resolution record {rel} differs from the SHA-256 the "
                             "ledger records")
        body = json.loads(data)
        if isinstance(body, Mapping) and body.get("run_id") == run_id:
            reason = body.get("stop_reason") or body.get("original_unconfirmed_stop_reason")
            if isinstance(reason, str) and reason:
                found.append(reason)
    if len(set(found)) > 1:
        raise ValueError(f"{FEWER_SELECTION_RUNS}: the resolution records of {run_id} name different stop reasons "
                         f"{sorted(set(found))}")
    return found[0] if found else None


def fewer_selection_runs_v4(campaign_dir: Path, replacement_campaign_dir: Path | None) -> dict[str, Any] | None:
    """The FEWER_SELECTION_RUNS flag block (signed record of 2026-12-09 §1, §3), or None when every OPEN-DEV
    SELECTION run of main7b is COMPLETE in the DEV ledger or has a COMPLETE replacement.

    Chain (no new source): the DEV ledger names the lost runs (an OPEN-DEV SELECTION run of the DEV run table,
    ``nvidia_replacement.replaceable_dev_runs``, that is not COMPLETE); ``nvidia_replacement.replacement_plan`` (F11:
    DEV run-table order, the first three replaced, the rest MORE_LOST_RUNS_THAN_REPLACEMENT_SEEDS) says which are
    replaced; the replacement selection (``manifest/replacement-selection.json``) must name exactly those; the
    replacement ledger gives each replacement's outcome as ``nvidia_commands.v4_replacement_report`` reads it
    (COMPLETE fills the slot; PARTIAL/FAILED = REPLACEMENT_LOST_ACCEPTED_FEWER_RUNS); a replacement not run with
    the start-check report's ``replacement_collect_may_start`` false = REPLACEMENT_START_NOT_COLLECTED (5 %
    stop). Signed second addendum of 2026-12-14 §1.1 (fourth cause, ``LOST_NOT_REPLACEABLE``): a lost run with no
    run-limits L5 rerun still due whose ledger loss reason is not the replaceable client timeout (replacement rule
    eligibility, ``nvidia_replacement._replacement_eligibility_refusal``); it needs no replacement campaign
    (``replacement_campaign_dir`` may be None). Any other lost run (a replaceable loss without its replacement, a
    rerun still due, a run not yet run, a replacement not yet ended) and any loss outside §1.2 refuse
    (``FEWER_SELECTION_RUNS_OUT_OF_SCOPE``)."""
    from paper1.nvidia_replacement import (  # reviewer ruling 2026-12-09 Q42/Q43 (was paper1.nvidia_commands)
        _DEV_RUN_PENDING,
        REPLACEMENT_LOSS_REASON,
        REPLACEMENT_LOST_ACCEPTED,
        REPLACEMENT_NOT_REPLACED_REASON,
        l5_rerun_still_due,
        replaceable_dev_runs,
        replacement_plan,
    )

    if (REPLACEMENT_LOST_ACCEPTED, REPLACEMENT_NOT_REPLACED_REASON) != (LOST_REPLACEMENT_LOST, LOST_SEEDS_USED_UP):
        raise RuntimeError("the FEWER_SELECTION_RUNS reasons differ from the replacement tool's names")
    ledger = json.loads((Path(campaign_dir) / "manifest" / "campaign-ledger.json").read_text(encoding="utf-8"))
    dev_runs = ledger.get("runs") if isinstance(ledger, dict) else None
    if not isinstance(dev_runs, dict):
        raise ValueError(f"{FEWER_SELECTION_RUNS}: the DEV ledger has no runs")  # noqa: TRY004 (malformed file)
    lost = sorted(rid for rid in replaceable_dev_runs()
                  if not (isinstance(dev_runs.get(rid), Mapping) and dev_runs[rid].get("status") == "COMPLETE"))
    if not lost:
        return None
    if replacement_campaign_dir is None:
        entries: list[dict[str, Any]] = []  # no replacement campaign: only the second addendum's cause can apply
    else:
        entries, _sha = _read_replacement_selection(Path(replacement_campaign_dir))
    _check_replacement_entries(entries, dev_runs)
    named = {str(e["lost_run_id"]): e for e in entries}
    dev_config_campaign_copy_check(Path(campaign_dir))  # item 48 (b) (ii): before the run table is read
    to_replace, not_replaced = replacement_plan(dev_runs)
    if set(named) != set(to_replace):
        raise fewer_runs_out_of_scope(
            f"the replacement selection names {sorted(named)}, but the replacement rule replaces {sorted(to_replace)} "
            "(the first three lost runs in DEV run-table order; record 1 of 2026-12-07 §6.1 a, F11)")
    rep_runs: Mapping[str, Any] = {}
    rep_ledger_path = None if replacement_campaign_dir is None else (
        Path(replacement_campaign_dir) / "manifest" / "campaign-ledger.json")
    if rep_ledger_path is not None and (rep_ledger_path.exists() or rep_ledger_path.is_symlink()):
        body = json.loads(rep_ledger_path.read_text(encoding="utf-8"))
        rep_runs = body.get("runs", {}) if isinstance(body, dict) and isinstance(body.get("runs", {}), dict) else {}
    may_collect = (None if replacement_campaign_dir is None
                   else _replacement_start_may_collect(Path(replacement_campaign_dir)))
    out: list[dict[str, Any]] = []
    for rid in lost:
        dev_entry = dev_runs.get(rid) if isinstance(dev_runs.get(rid), Mapping) else {}
        seed, load = lost_run_slot(rid)
        entry = {"lost_run_id": rid, "seed": seed, "rho_nom": load, "reason": None,
                 "dev_status": dev_entry.get("status"), "dev_reason": dev_entry.get("reason"),
                 "replacement_run_id": None, "replacement_status": None, "replacement_reason": None}
        if rid in named:
            rep_id = str(named[rid]["replacement_run_id"])
            rec = rep_runs.get(rep_id) if isinstance(rep_runs.get(rep_id), Mapping) else None
            status = None if rec is None else rec.get("status")
            entry.update(replacement_run_id=rep_id, replacement_status=status,
                         replacement_reason=None if rec is None else rec.get("reason"))
            if status == "COMPLETE":
                continue  # the replacement takes the slot (signed note of 2026-12-08 line 1)
            if status in ("PARTIAL", "FAILED"):
                entry["reason"] = LOST_REPLACEMENT_LOST
            elif may_collect is False:
                entry["reason"] = LOST_START_STOP
            else:
                raise fewer_runs_out_of_scope(
                    f"REPLACEMENT_NOT_YET_RUN: the replacement {rep_id} of {rid} has not ended (status {status!r}, "
                    f"start check {'absent' if may_collect is None else 'passed'})")
        elif rid in not_replaced:
            entry["reason"] = LOST_SEEDS_USED_UP
        elif (dev_entry.get("status") is not None and dev_entry.get("status") not in _DEV_RUN_PENDING
              and not l5_rerun_still_due(dev_entry) and rid not in to_replace
              and not (dev_entry.get("status") == "PARTIAL" and dev_entry.get("reason") == REPLACEMENT_LOSS_REASON)):
            # signed second addendum of 2026-12-14 §1.1 (fourth cause), §1.2 (read from the ledger), §2.1 (listed)
            entry["reason"] = LOST_NOT_REPLACEABLE
            entry["addendum"] = FEWER_SELECTION_RUNS_ADDENDUM_2
            stop = _unconfirmed_stop_reason_of_run(Path(campaign_dir), ledger, rid)
            if stop is not None:
                entry["unconfirmed_stop_reason"] = stop
            else:  # reviewer round-17 ruling item 60: no record matches the run; say so, never infer
                entry["campaign_ledger_stop_reason"] = ledger.get("stop_reason")
                entry["unconfirmed_stop_reason_note"] = UNCONFIRMED_STOP_REASON_NOT_RECORDED
        else:
            raise fewer_runs_out_of_scope(
                f"{rid} is {entry['dev_status']} ({entry['dev_reason']}) in the DEV ledger: not a run the replacement "
                "rule leaves lost (record §1.1: a lost replacement, used-up seeds, the 5 % start stop)")
        out.append(entry)
    if not out:
        return None
    fewer_runs_scope_check([(e["seed"], e["rho_nom"]) for e in out])
    n_planned = len(OPEN_DEV_SELECTION_SEEDS) * len(OPEN_DEV_SELECTION_LOADS)
    return {"flag": FEWER_SELECTION_RUNS, "record": FEWER_SELECTION_RUNS_RECORD, "n_runs_planned": n_planned,
            "n_runs_present": n_planned - len(out), "lost_runs": out}


# ------------------------------------------------------------------------------------------------
# Reviewer ruling 2026-12-09 Q41 (Category A; DR-4 §5 "one more TRAIN seed", "Each top-up is reported"; signed
# clarification note of 2026-12-08 lines 2 and 7). The COMPLETE runs of a self-qualified top-up campaign
# (``nvidia-campaign-v4-dev-topup``, seed 113, TRAIN) join their model's TRAIN rows at every step that reads TRAIN
# rows of the same stage: coverage gates, G3 support, mu-hat(c), the kernel fit, the length/hazard fit, empPMF,
# train_rho (G2 per the signed G2 addendum). Never SELECTION; PARTIAL never used. ``topup_eligibility_v4`` is the
# one eligibility check every pooling step (and G2) uses. Without a top-up campaign nothing changes.

TOPUP_KEY: Final = "topup"
TOPUP_RULE: Final = (
    "reviewer ruling 2026-12-09 Q41 (DR-4 §5; signed note of 2026-12-08 lines 2 and 7): COMPLETE seed-113 TRAIN runs "
    "of the self-qualified top-up campaign join the model's TRAIN rows; never SELECTION; PARTIAL never used"
)
TOPUP_SELECTION_FILE: Final = "manifest/topup-selection.json"  # = nvidia_commands.TOPUP_SELECTION_NAME
TOPUP_SELECTION_SCHEMA: Final = "paper1-v4-topup-selection-v1"  # = nvidia_commands.TOPUP_SELECTION_SCHEMA
# = nvidia_capacity_qualification.start_check_report_name("TOPUP", model) / TOPUP_START_REPORT_SCHEMA
TOPUP_START_CHECK_FILE: Final = "qualification/topup-start-capacity-{model}.json"
TOPUP_START_CHECK_SCHEMA: Final = "paper1-nvidia-topup-start-capacity-v1"
# the keys that identify one top-up campaign state and its pooled runs (support and fit must agree on them)
TOPUP_IDENTITY_KEYS: Final = ("campaign_id", "model_id", "ledger_sha256", "selection_sha256", "start_check_sha256",
                              "run_ids_pooled")


def _topup_refusal(code: str, why: str) -> ValueError:
    return ValueError(f"{code}: {why} ({TOPUP_RULE})")


def _read_topup_selection(topup_dir: Path) -> tuple[list[dict[str, str]], str]:
    """The selection file's entries (``stage``, ``cell_id``, ``gate``), checked as the pod-side
    ``v4_topup_selection`` checks them (top-up cell table, gate of the stage, at most one per gate and cell)."""
    import hashlib

    from paper1.nvidia_contract import (
        MAX_TOP_UPS_PER_GATE_AND_CELL,
        V4_TOPUP_GATE_BY_STAGE,
        v4_topup_cell_table,
    )

    path = Path(topup_dir) / TOPUP_SELECTION_FILE
    if path.is_symlink() or not path.is_file():
        raise _topup_refusal("TOPUP_SELECTION_MISSING", f"{path} names the top-up cells and the gate of each")
    data = path.read_bytes()
    try:
        body = json.loads(data)
    except ValueError as exc:
        raise _topup_refusal("TOPUP_SELECTION_INVALID", f"{path} is not JSON ({exc})") from exc
    entries = body.get("cells") if isinstance(body, dict) else None
    if (not isinstance(body, dict) or body.get("schema") != TOPUP_SELECTION_SCHEMA or set(body) != {"schema", "cells"}
            or not isinstance(entries, list) or not entries
            or any(not isinstance(e, dict) or set(e) != {"stage", "cell_id", "gate"}
                   or not all(type(v) is str for v in e.values()) for e in entries)):
        raise _topup_refusal("TOPUP_SELECTION_INVALID", f"{path} is not a non-empty {TOPUP_SELECTION_SCHEMA} file")
    table = v4_topup_cell_table()
    seen: dict[tuple[str, str, str], int] = {}
    for e in entries:
        key = (e["stage"], e["cell_id"])
        if key not in table:
            raise _topup_refusal("TOPUP_CELL_UNKNOWN", f"{key[0]}/{key[1]} is not a cell of the top-up table")
        if e["gate"] != V4_TOPUP_GATE_BY_STAGE[key[0]]:
            raise _topup_refusal("TOPUP_GATE_MISMATCH", f"{key[0]}/{key[1]} feeds gate "
                                 f"{V4_TOPUP_GATE_BY_STAGE[key[0]]}, not {e['gate']}")
        gk = (e["gate"], *key)
        seen[gk] = seen.get(gk, 0) + 1
        if seen[gk] > MAX_TOP_UPS_PER_GATE_AND_CELL:
            raise _topup_refusal("MAX_TOP_UPS_PER_GATE_AND_CELL", f"{e['gate']} {key[0]}/{key[1]} is named twice")
    return [dict(e) for e in entries], hashlib.sha256(data).hexdigest()


def topup_eligibility_v4(topup_campaign_dir: Path, model_id: str) -> dict[str, Any]:
    """The shared eligibility check of a top-up campaign for one model (reviewer ruling 2026-12-09 Q41 point 1; used
    by every pooling step and by G2). Returns the report block: the campaign id, ledger, selection and start-check
    digests, the model's selected cells (gate, stage, cell, run id) and every top-up run of the model with its ledger
    status and whether it is used (COMPLETE only). Refuses (ValueError ``TOPUP_*``):

    - not the top-up campaign (ledger ``campaign_id``), or no ledger;
    - a selection file that is missing or not the pod-side schema (cells of the top-up table, the gate of the stage,
      at most one per gate and cell);
    - a model with selected cells whose own start check (``qualification/topup-start-capacity-<model>.json``) is
      missing, not that schema, names other gates, or has ``topup_collect_may_start`` not true
      (``TOPUP_NOT_SELF_QUALIFIED``; note of 2026-12-08 line 7: the top-up is not collected, the gate stays failed);
    - a COMPLETE run of the model that is not a selected cell's seed-113 TRAIN run (``TOPUP_RUN_NOT_SELECTED``).

    A model without selected cells gets an empty block (no start check is read; nothing is pooled)."""
    import hashlib

    from paper1.nvidia_contract import V4_TOPUP_CAMPAIGN_ID, V4_TOPUP_SEED, v4_topup_cell_table

    if model_id not in _STAGES:
        raise ValueError(f"topup: unknown model_id {model_id!r}")
    topup_dir = Path(topup_campaign_dir)
    ledger_path = topup_dir / "manifest" / "campaign-ledger.json"
    if ledger_path.is_symlink() or not ledger_path.is_file():
        raise _topup_refusal("TOPUP_LEDGER_MISSING", f"{ledger_path} is missing")
    ledger_bytes = ledger_path.read_bytes()
    ledger = json.loads(ledger_bytes)
    runs = ledger.get("runs") if isinstance(ledger, dict) else None
    if not isinstance(ledger, dict) or ledger.get("campaign_id") != V4_TOPUP_CAMPAIGN_ID or not isinstance(runs, dict):
        raise _topup_refusal("TOPUP_NOT_THE_TOPUP_CAMPAIGN", f"{ledger_path} is not the ledger of {V4_TOPUP_CAMPAIGN_ID}")
    entries, selection_sha = _read_topup_selection(topup_dir)
    table = v4_topup_cell_table()
    stages = _STAGES[model_id]
    cells: list[dict[str, Any]] = []
    for e in entries:
        if e["stage"] not in stages:
            continue
        cell = table[(e["stage"], e["cell_id"])]
        for mode in cell.generation_modes:
            rid = (f"{V4_TOPUP_CAMPAIGN_ID}-{cell.model_id}-{e['stage']}-{e['cell_id']}-"
                   f"{getattr(mode, 'value', mode)}-seed{V4_TOPUP_SEED}")
            cells.append({"gate": e["gate"], "stage": e["stage"], "cell_id": e["cell_id"], "run_id": rid})
    block: dict[str, Any] = {"rule": TOPUP_RULE, "campaign_id": V4_TOPUP_CAMPAIGN_ID, "model_id": model_id,
                             "ledger_sha256": hashlib.sha256(ledger_bytes).hexdigest(),
                             "selection_sha256": selection_sha, "start_check_sha256": None, "start_check": None,
                             "cells": cells, "runs": []}
    selected = {c["run_id"]: c for c in cells}
    mine = {rid: e for rid, e in runs.items()
            if isinstance(e, Mapping) and (e.get("model_id") == model_id or e.get("stage") in stages)}
    for rid, entry in sorted(mine.items()):
        if entry.get("status") == "COMPLETE" and (
                rid not in selected or entry.get("replicate_seed") != V4_TOPUP_SEED
                or str(entry.get("split", "")).upper() != "TRAIN"):
            raise _topup_refusal("TOPUP_RUN_NOT_SELECTED", f"{rid} is COMPLETE in the top-up ledger but is not the "
                                 f"seed {V4_TOPUP_SEED} TRAIN run of a cell named in {TOPUP_SELECTION_FILE}")
    if not cells:
        return block
    name = TOPUP_START_CHECK_FILE.format(model=model_id)
    path = topup_dir / name
    if path.is_symlink() or not path.is_file():
        raise _topup_refusal("TOPUP_NOT_SELF_QUALIFIED", f"no {name}: the top-up of {model_id} qualifies on itself "
                             "(note of 2026-12-08 line 7)")
    raw = path.read_bytes()
    report = json.loads(raw)
    if not isinstance(report, dict) or report.get("schema") != TOPUP_START_CHECK_SCHEMA or report.get(
            "model_id") != model_id:
        raise _topup_refusal("TOPUP_NOT_SELF_QUALIFIED", f"{name} is not the {TOPUP_START_CHECK_SCHEMA} of {model_id}")
    gates = report.get("gates")
    named = sorted((c["gate"], c["stage"], c["cell_id"]) for c in cells)
    if not isinstance(gates, list) or sorted(
            (str(g.get("gate")), str(g.get("stage")), str(g.get("cell_id"))) for g in gates
            if isinstance(g, Mapping)) != sorted(set(named)):
        raise _topup_refusal("TOPUP_NOT_SELF_QUALIFIED", f"{name} names other gates than {TOPUP_SELECTION_FILE}")
    if report.get("topup_collect_may_start") is not True:
        raise _topup_refusal("TOPUP_NOT_SELF_QUALIFIED", f"{name} has topup_collect_may_start = "
                             f"{report.get('topup_collect_may_start')!r} (ratio {report.get('ratio')!r}, 5 % rule): "
                             f"the top-up of {model_id} is not collected and its gates stay failed (note line 7)")
    block["start_check_sha256"] = hashlib.sha256(raw).hexdigest()
    block["start_check"] = {"report": name, "topup_collect_may_start": True, "ratio": report.get("ratio")}
    for c in cells:
        entry = runs.get(c["run_id"]) if isinstance(runs.get(c["run_id"]), Mapping) else None
        status = None if entry is None else entry.get("status")
        block["runs"].append({**{k: c[k] for k in ("run_id", "gate", "stage", "cell_id")},
                              "ledger_status": status, "ledger_reason": None if entry is None else entry.get("reason"),
                              "used": status == "COMPLETE"})
    return block


def topup_identity(block: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """The keys that identify the top-up campaign state and the runs pooled (Q41 point 2: support and fit agree)."""
    return None if block is None else {k: _jsonable(block.get(k)) for k in TOPUP_IDENTITY_KEYS}


def _pooled_check(block: dict[str, Any], present: Collection[str]) -> dict[str, Any]:
    used = {r["run_id"] for r in block["runs"] if r["used"]}
    extra = sorted(set(present) - used)
    if extra:
        raise _topup_refusal("TOPUP_RUN_NOT_SELECTED", f"rows of top-up runs the eligibility check does not use: {extra}")
    block["run_ids_pooled"] = sorted(present)
    block["runs"] = [{**r, "pooled": r["run_id"] in present} for r in block["runs"]]
    return block


def topup_loaded_v4(topup_campaign_dir: Path, model_id: str) -> tuple[Any, dict[str, Any]]:
    """(``load_rows`` TRAIN result restricted to the model's eligible COMPLETE runs, the top-up block with
    ``run_ids_pooled`` and the asset digest). For the steps that read ``load_rows`` rows (coverage gates, G3 support,
    mu-hat, G2). The rows are read with the top-up export's own asset root (``companion_asset_root``; D9, reviewer
    round-16 ruling item 56)."""
    from analysis.preregistered.campaign_rows import companion_asset_root, load_rows

    block = topup_eligibility_v4(topup_campaign_dir, model_id)
    used = {r["run_id"] for r in block["runs"] if r["used"]}
    loaded = load_rows(Path(topup_campaign_dir), companion_asset_root(topup_campaign_dir), splits=["TRAIN"])
    loaded = dataclasses.replace(
        loaded, rows=[r for r in loaded.rows if r.run_id in used],
        used_runs=[r for r in loaded.used_runs if r in used],
        run_meta={k: v for k, v in loaded.run_meta.items() if k in used})
    if any(str(r.split).upper() != "TRAIN" for r in loaded.rows):
        raise _topup_refusal("TOPUP_NOT_TRAIN", "a top-up row is not TRAIN (SELECTION never receives top-up rows)")
    block["asset_manifest_sha256"] = loaded.asset_manifest_sha256
    block["excluded_runs"] = [e for e in loaded.excluded if e.get("run_id") in used]
    return loaded, _pooled_check(block, list(loaded.used_runs))


def topup_rows_v4(topup_campaign_dir: Path, topup_campaign_config: Path,
                  model_id: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """(``model_rows_v4`` TRAIN rows of the model's eligible COMPLETE top-up runs, the top-up block) for the DEV fit
    (kernel, length/hazard, empPMF, train_rho, S0) and its re-reads. The rows are read with the top-up export's own
    asset root (``companion_asset_root``; D9, reviewer round-16 ruling item 56); the block records its digest."""
    from analysis.adapter.common import run_plans
    from analysis.adapter.model_rows import model_rows_v4
    from analysis.preregistered.campaign_rows import companion_asset_root

    block = topup_eligibility_v4(topup_campaign_dir, model_id)
    used = {r["run_id"] for r in block["runs"] if r["used"]}
    if not used:
        block["asset_manifest_sha256"] = None
        block["excluded_runs"] = []
        return [], _pooled_check(block, [])
    rows, report = model_rows_v4(Path(topup_campaign_dir), companion_asset_root(topup_campaign_dir), splits=["TRAIN"],
                                 plans=run_plans(Path(topup_campaign_config)))
    if report["ledger_sha256"] != block["ledger_sha256"]:
        raise _topup_refusal("TOPUP_LEDGER_CHANGED", "the top-up ledger changed between the check and the read")
    mine = [r for r in rows if r.get("model_id") == model_id]
    if any(str(r.get("split", "")).upper() != "TRAIN" for r in mine):
        raise _topup_refusal("TOPUP_NOT_TRAIN", "a top-up row is not TRAIN (SELECTION never receives top-up rows)")
    present = sorted({str(r["run_id"]) for r in mine})
    block["asset_manifest_sha256"] = report["asset_manifest_sha256"]
    block["excluded_runs"] = [e for e in report.get("runs_excluded", []) if isinstance(e, Mapping) and e.get("run_id") in used]
    return mine, _pooled_check(block, present)


def topup_gate_changes(before: Sequence[Mapping[str, Any]], after: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Each gate's result before and after the top-up (Q41 point 3)."""
    prior = {str(g["gate"]): g for g in before}
    return [{"gate": str(g["gate"]), "passed_before_topup": bool(prior[str(g["gate"])]["passed"]),
             "passed_after_topup": bool(g["passed"]),
             "failing_before_topup": list(prior[str(g["gate"])].get("failing") or []),
             "failing_after_topup": list(g.get("failing") or [])} for g in after]


def fit_dev_v4(campaign_dir: Path, asset_root: Path, campaign_config: Path, *, model_id: str = "main7b",
               replacement_campaign_dir: Path | None = None,
               replacement_campaign_config: Path | None = None,
               topup_campaign_dir: Path | None = None, topup_campaign_config: Path | None = None) -> DevFit:
    """The DEV fit of main7b from a collected campaign v4 DEV tree (Plan D Task 4). TRAIN and
    SELECTION rows only (``model_rows_v4`` refuses FINAL; ``load_rows`` never opens ``sealed-final/``).

    Fits: the length hazard on ``train_length``; the six kernels of ``FAMILIES_V4`` selected on the 9
    OPEN-DEV SELECTION runs (``*_rho`` on ``train_rho``); B0 (token_linear) on ``train_kernel``; S0 on
    ``s0_rows`` with the winner's base family; mu-hat(c) and lambda-hat_cap; the deadline grid and d0;
    H3 (``h3_dev_v4``); the R3.7 hazard side check (reported). 3B (no SELECTION) is fitted by Plan D
    Task 6, not here. With ``replacement_campaign_dir`` (and its config), the COMPLETE replacement runs of
    ``nvidia-campaign-v4-dev-replacement`` take their lost runs' places in every SELECTION analysis (signed
    note of 2026-12-08 line 1; ``replacement_rows_v4``); the provenance then carries ``replacement``.
    With ``topup_campaign_dir`` (and its config) the COMPLETE seed-113 TRAIN runs of the self-qualified top-up
    campaign join the TRAIN rows (kernel, length/hazard, train_rho, S0, mu-hat; never SELECTION; reviewer ruling
    2026-12-09 Q41, ``topup_rows_v4``); the provenance then carries ``topup`` with the top-up ledger digest.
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
    replacement_of: dict[str, str] = {}
    replacement_block: dict[str, Any] | None = None
    fewer: dict[str, Any] | None = None
    if (replacement_campaign_dir is None) != (replacement_campaign_config is None):
        raise ValueError("fit_dev_v4: replacement_campaign_dir and replacement_campaign_config go together")
    if replacement_campaign_dir is not None:
        rep_rows, rep_adm, replacement_of, replacement_block = replacement_rows_v4(
            campaign_dir, Path(replacement_campaign_dir), Path(replacement_campaign_config))
        rows = [*rows, *rep_rows]
        rows_report = {**rows_report, "admissions_by_run": {**rows_report["admissions_by_run"], **rep_adm}}
        # signed FEWER_SELECTION_RUNS record of 2026-12-09 §1 (None when nothing stays lost)
        fewer = fewer_selection_runs_v4(campaign_dir, Path(replacement_campaign_dir))
    else:
        # signed second addendum of 2026-12-14 §1.1: a lost run no replacement covers needs no replacement campaign
        fewer = fewer_selection_runs_v4(campaign_dir, None)
    topup_block = None
    if (topup_campaign_dir is None) != (topup_campaign_config is None):
        raise ValueError("fit_dev_v4: topup_campaign_dir and topup_campaign_config go together")
    if topup_campaign_dir is not None:
        top_rows, topup_block = topup_rows_v4(Path(topup_campaign_dir), Path(topup_campaign_config), model_id)
        rows = [*rows, *top_rows]
    dev = dev_row_sets(rows, model_id=model_id, require_selection=True, replacement_of=replacement_of,
                       fewer_selection_runs=fewer)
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
    mu_hat = _mu_hat_of_model(campaign_dir, asset_root, model_id, **_topup_kw(topup_campaign_dir))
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
    if replacement_block is not None:
        provenance["replacement"] = replacement_block  # batch plan I3; absent without replacements
    if topup_block is not None:
        provenance[TOPUP_KEY] = topup_block  # reviewer ruling 2026-12-09 Q41; absent without a top-up campaign
    if dev.fewer_selection_runs is not None:
        # signed FEWER_SELECTION_RUNS record §3: the selection record (stored in the freeze's v4 block), the DevFit
        # provenance (the freeze's selection_provenance) and the H3 report carry the flag; absent when nothing is lost
        block = dict(dev.fewer_selection_runs)
        provenance[FEWER_SELECTION_RUNS_KEY] = block
        mean_record = {**mean_record, FEWER_SELECTION_RUNS_KEY: block}
        h3 = {**h3, FEWER_SELECTION_RUNS_KEY: block}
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
    if dev.fewer_selection_runs != prov.get(FEWER_SELECTION_RUNS_KEY):
        raise ValueError(f"G5: the re-read DEV rows and the DEV fit disagree on {FEWER_SELECTION_RUNS}")
    if dev.fewer_selection_runs is not None:
        # signed FEWER_SELECTION_RUNS record §2 (G5 as signed, on the runs present) and §3 (the flag)
        report = {**report, FEWER_SELECTION_RUNS_KEY: dict(dev.fewer_selection_runs)}
    return report


def _dev_rows_of_provenance(
    provenance: Mapping[str, Any], model_id: str, campaign_dir: Path, asset_root: Path, campaign_config: Path, *,
    label: str, replacement_campaign_dir: Path | None = None, replacement_campaign_config: Path | None = None,
    topup_campaign_dir: Path | None = None, topup_campaign_config: Path | None = None,
) -> tuple[DevRows, dict[str, str]]:
    """The DEV row sets a DEV fit (or a frozen manifest's ``selection_provenance``) was made from, re-read from
    the campaign: TRAIN and SELECTION for main7b (with the replacement runs the fit read, batch plan I3), TRAIN
    for external3b. Refused when the campaign's ledger or asset digest, the replacement block, or the TRAIN /
    train_rho split digests are not the recorded ones. ``sealed-final/`` is never opened."""
    from analysis.adapter.common import run_plans
    from analysis.adapter.model_rows import model_rows_v4, split_sha256

    main = model_id == H3_MODEL_ID
    rows, rows_report = model_rows_v4(Path(campaign_dir), Path(asset_root),
                                      splits=["TRAIN", "SELECTION"] if main else ["TRAIN"],
                                      plans=run_plans(Path(campaign_config)))
    for key in ("ledger_sha256", "asset_manifest_sha256"):
        if rows_report[key] != provenance.get(key):
            raise ValueError(f"{label}: the campaign's {key} is not the DEV fit's")
    # batch plan I3, signed note of 2026-12-08 line 1: G5 reads the replacement runs the DEV fit selected on
    fit_block = provenance.get("replacement")
    if (replacement_campaign_dir is None) != (fit_block is None):
        raise ValueError(f"{label}: the DEV fit and this call disagree on the replacement campaign (give it exactly "
                         "when the DEV fit read one)")
    replacement_of: dict[str, str] = {}
    fewer: dict[str, Any] | None = None
    if replacement_campaign_dir is not None:
        if replacement_campaign_config is None:
            raise ValueError(f"{label}: replacement_campaign_dir needs replacement_campaign_config")
        rep_rows, _adm, replacement_of, block = replacement_rows_v4(
            Path(campaign_dir), Path(replacement_campaign_dir), Path(replacement_campaign_config))
        if _jsonable(block) != fit_block:
            raise ValueError(f"{label}: the replacement campaign is not the one the DEV fit read")
        rows = [*rows, *rep_rows]
        if main:
            fewer = fewer_selection_runs_v4(Path(campaign_dir), Path(replacement_campaign_dir))
    elif main:
        fewer = fewer_selection_runs_v4(Path(campaign_dir), None)  # signed second addendum of 2026-12-14 §1.1
    # reviewer ruling 2026-12-09 Q41: the top-up TRAIN runs the fit pooled, re-read through the same check
    rows = [*rows, *_topup_rows_of_provenance(provenance, model_id, label, topup_campaign_dir,
                                              topup_campaign_config)]
    # signed FEWER_SELECTION_RUNS record §3: the lost runs re-derived from the campaigns are the fit's
    recorded = provenance.get(FEWER_SELECTION_RUNS_KEY)
    if (None if fewer is None else _jsonable(fewer)) != recorded:
        raise ValueError(f"{label}: the {FEWER_SELECTION_RUNS} lost runs of the campaigns are not the DEV fit's")
    dev = dev_row_sets(rows, model_id=model_id, require_selection=main, replacement_of=replacement_of,
                       fewer_selection_runs=fewer)
    for key, part in (("train_split_sha256", dev.train_kernel), ("train_rho_split_sha256", dev.train_rho)):
        if split_sha256(part) != provenance.get(key):
            raise ValueError(f"{label}: the campaign's {key} is not the DEV fit's")
    return dev, replacement_of


def _topup_rows_of_provenance(
    provenance: Mapping[str, Any], model_id: str, label: str, topup_campaign_dir: Path | None,
    topup_campaign_config: Path | None,
) -> list[dict[str, Any]]:
    """The top-up TRAIN rows a DEV fit pooled (reviewer ruling 2026-12-09 Q41), re-read; refused when the fit and
    this call disagree on the top-up campaign or the campaign is not the one the fit read."""
    fit_block = provenance.get(TOPUP_KEY)
    if (topup_campaign_dir is None) != (fit_block is None):
        raise ValueError(f"{label}: the DEV fit and this call disagree on the top-up campaign (give it exactly when the "
                         "DEV fit read one; reviewer ruling 2026-12-09 Q41)")
    if topup_campaign_dir is None:
        return []
    if topup_campaign_config is None:
        raise ValueError(f"{label}: topup_campaign_dir needs topup_campaign_config")
    rows, block = topup_rows_v4(Path(topup_campaign_dir), Path(topup_campaign_config), model_id)
    if _jsonable(block) != fit_block:
        raise ValueError(f"{label}: the top-up campaign is not the one the DEV fit read")
    return rows


def _g5_inputs_from_campaign(
    campaign_dir: Path, asset_root: Path, campaign_config: Path, *, dev_fit_path: Path,
    expected_dev_fit_sha256: str, q1_state_contract: Mapping[str, Any],
    replacement_campaign_dir: Path | None = None, replacement_campaign_config: Path | None = None,
    topup_campaign_dir: Path | None = None, topup_campaign_config: Path | None = None,
) -> tuple[DevFit, DevRows, list[dict[str, Any]], list[dict[str, Any]]]:
    from analysis.adapter.common import load_scenario_freeze, run_plans
    from analysis.adapter.selection_bundles import selection_bundles

    fit = load_dev_fit(Path(dev_fit_path), expected_sha256=expected_dev_fit_sha256)
    _g5_kernel_and_contract(fit, q1_state_contract)  # refuse before any row is read
    plans = run_plans(Path(campaign_config))
    dev, replacement_of = _dev_rows_of_provenance(
        fit.provenance, fit.model_id, campaign_dir, asset_root, campaign_config, label="G5",
        replacement_campaign_dir=replacement_campaign_dir, replacement_campaign_config=replacement_campaign_config,
        topup_campaign_dir=topup_campaign_dir, topup_campaign_config=topup_campaign_config)
    dev_ids = [r for r in fit.provenance["selection_run_ids"] if r not in replacement_of]
    records, bundles, _report = selection_bundles(
        campaign_dir, asset_root, plans=plans, freeze=load_scenario_freeze(Path(campaign_dir)), run_ids=dev_ids)
    if replacement_of:
        # D9, round-16 ruling item 56: the replacement export's own asset root
        from analysis.preregistered.campaign_rows import companion_asset_root

        rep_records, rep_bundles, _rep_report = selection_bundles(
            Path(replacement_campaign_dir), companion_asset_root(replacement_campaign_dir),
            plans=run_plans(Path(replacement_campaign_config)),
            freeze=load_scenario_freeze(Path(replacement_campaign_dir)), run_ids=sorted(replacement_of))
        records, bundles = [*records, *rep_records], [*bundles, *rep_bundles]
    return fit, dev, records, bundles


def g5_report_from_campaign_v4(
    campaign_dir: Path, asset_root: Path, campaign_config: Path, *, dev_fit_path: Path,
    expected_dev_fit_sha256: str, q1_state_contract: Mapping[str, Any], out_dir: Path,
    replacement_campaign_dir: Path | None = None, replacement_campaign_config: Path | None = None,
    topup_campaign_dir: Path | None = None, topup_campaign_config: Path | None = None,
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
        expected_dev_fit_sha256=expected_dev_fit_sha256, q1_state_contract=q1_state_contract,
        replacement_campaign_dir=replacement_campaign_dir, replacement_campaign_config=replacement_campaign_config,
        topup_campaign_dir=topup_campaign_dir, topup_campaign_config=topup_campaign_config)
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
    replacement_campaign_dir: Path | None = None, replacement_campaign_config: Path | None = None,
    topup_campaign_dir: Path | None = None, topup_campaign_config: Path | None = None,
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
        expected_dev_fit_sha256=expected_dev_fit_sha256, q1_state_contract=q1_state_contract,
        replacement_campaign_dir=replacement_campaign_dir, replacement_campaign_config=replacement_campaign_config,
        topup_campaign_dir=topup_campaign_dir, topup_campaign_config=topup_campaign_config)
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
# Reviewer ruling 2026-12-08 (third) Q30 (F6; record 2 of 2026-12-07 §1.1: step 3 = no eligible kernel
# = no M3). There is no "best-CRPS" candidate: freeze_v4 freezes no M3 model and does not refuse the
# freeze; every M3-dependent item is NOT_EVALUATED with a reason; L1 and L1-const are frozen and scored.
M3_NO_ELIGIBLE_KERNEL: Final = "UNSUPPORTED_NO_ELIGIBLE_KERNEL"
M3_STATUS_KEY: Final = "m3_status"
# Reviewer ruling 2026-12-08 (third) Q31, clamp check (F7): a 3B *_rho refit whose OPEN-DEV-3B TRAIN rows
# do not span the signed (0.20, 0.85) gives no 3B kernel; 3B M3 is UNSUPPORTED with the reason, and the
# 3B length model, B0 and L1 / L1-const inputs are frozen and scored (E5 L1).
M3_3B_RHO_NOM_RANGE: Final = "UNSUPPORTED_3B_RHO_NOM_RANGE"
M3_EXCLUDED_KEY: Final = "m3_excluded"
NO_KERNEL_REASON: Final = (
    "no eligible kernel (select_service_family_v4 step 3; record 2 of 2026-12-07 §1.1): no M3 is frozen "
    "(reviewer ruling 2026-12-08 Q30)"
)
NO_KERNEL_NOT_EVALUATED: Final = {
    "H2": f"{M3_NO_ELIGIBLE_KERNEL}: H2 compares M3-online with M3-oracle; {NO_KERNEL_REASON}",
    "RQ3": f"{M3_NO_ELIGIBLE_KERNEL}: RQ3 decomposes M3 errors; {NO_KERNEL_REASON}",
    "e_spec_e_cond": f"{M3_NO_ELIGIBLE_KERNEL}: the record 2 §4 decomposition needs the M3 variants; {NO_KERNEL_REASON}",
    "G5": f"{M3_NO_ELIGIBLE_KERNEL}: G5 is computed on the frozen kernel and FROZEN_WP5 contract; {NO_KERNEL_REASON}",
    "H3": f"{M3_NO_ELIGIBLE_KERNEL}: H3 is evaluated with the qualified kernel (DevFit.h3 NO_QUALIFIED_KERNEL); "
          f"{NO_KERNEL_REASON}",
}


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
    A DEV fit without an eligible kernel (reviewer ruling 2026-12-08 Q30, F6) freezes no M3 model: the
    length model, B0 and the L1 / L1-const inputs under an UNSUPPORTED queue contract, with the v4
    block's ``m3_status`` = UNSUPPORTED_NO_ELIGIBLE_KERNEL and the NOT_EVALUATED reasons of H2, RQ3,
    e_spec/e_cond, G5 and H3. Such a fit takes no ``train_rho_rows`` and no FROZEN_WP5 contract.
    """
    if fit.model_id != H3_MODEL_ID:
        raise ValueError(f"freeze_v4 freezes {H3_MODEL_ID}; {fit.model_id!r} is frozen by freeze_3b_v4 (Plan D Task 6)")
    if fit.selection_report is None:
        _check_no_kernel_fit(fit)
        status = q1_state_contract.get("status") if isinstance(q1_state_contract, Mapping) else None
        if status != "UNSUPPORTED":
            raise ValueError(f"{NO_KERNEL_REASON}: the queue contract is UNSUPPORTED with a reason, not {status!r} "
                             "(no FROZEN_WP5 contract without a kernel)")
        if train_rho_rows is not None:
            raise ValueError("train_rho_rows are given only for a *_rho winner; this fit has no eligible kernel")
        contract, wp5_status = _unsupported_q1(q1_state_contract)
        m3 = {"status": M3_NO_ELIGIBLE_KERNEL, "reason": NO_KERNEL_REASON,
              "kernel_status": fit.mean_preservation.get("kernel_status"),
              "not_evaluated": dict(NO_KERNEL_NOT_EVALUATED)}
        return _freeze_fit(fit, contract=contract, wp5_status=wp5_status, final_schedule_hashes=final_schedule_hashes,
                           final_plans=final_plans, h1b=h1b, train_rho_rows=None, rho_fit_rows=V4_RHO_FIT_ROWS,
                           extra_block={M3_STATUS_KEY: m3})
    contract, wp5_status = _wp5_status_of(q1_state_contract, fit)
    return _freeze_fit(fit, contract=contract, wp5_status=wp5_status, final_schedule_hashes=final_schedule_hashes,
                       final_plans=final_plans, h1b=h1b, train_rho_rows=train_rho_rows,
                       rho_fit_rows=V4_RHO_FIT_ROWS, extra_block={})


def _check_no_kernel_fit(fit: DevFit) -> None:
    """A DEV fit with no eligible kernel is the one ``fit_dev_v4`` returns at step 3: no S0, no fitted-model
    digest, mean preservation NOT_QUALIFIED (a fit with its report merely dropped is refused)."""
    from analysis.main import service_model as sm

    if (fit.s0_identity is not None or fit.s0_status != S0_NOT_FITTED_NO_KERNEL
            or fit.provenance.get("fitted_model_sha256") is not None
            or fit.mean_preservation.get("status") != sm.MEAN_NOT_QUALIFIED):
        raise ValueError(f"{NO_KERNEL_REASON}: but this DEV fit carries S0, a fitted-model digest or a mean-"
                         "preservation status other than NOT_QUALIFIED; it is not a fit_dev_v4 step-3 fit")


def mu_hat_used_of_fit(fit: Any) -> list[float | None]:
    """The ``mu_hat_used`` values the freeze writes into the v4 block (one per c = 1..K, null where not used)."""
    estimate = fit.mu_hat.get("estimate") if isinstance(fit.mu_hat, Mapping) else None
    levels = estimate.get("levels") if isinstance(estimate, Mapping) else None
    return [None] * MU_HAT_K if not levels else [None if lv.get("used") is None else float(lv["used"]) for lv in levels]


def _mu_hat_status_of_fit(fit: Any) -> Any:
    estimate = fit.mu_hat.get("estimate") if isinstance(fit.mu_hat, Mapping) else None
    return estimate.get("status") if isinstance(estimate, Mapping) else fit.mu_hat.get("status")


def _freeze_fit(
    fit: DevFit, *, contract: Mapping[str, Any], wp5_status: Mapping[str, Any],
    final_schedule_hashes: Mapping[str, str], final_plans: Mapping[str, Any], h1b: Mapping[str, Any] | None,
    train_rho_rows: Sequence[Mapping[str, Any]] | None, rho_fit_rows: str, extra_block: Mapping[str, Any],
) -> Any:
    """The freeze shared by ``freeze_v4`` (7B) and ``freeze_3b_v4`` (3B): length model, kernel and B0
    under a T10 policy with the model's FINAL schedule hashes, its queue contract and the v4 block."""
    from analysis.main import service_model as sm

    hashes = _check_final_schedule_hashes(final_schedule_hashes, final_plans, fit.model_id)
    no_kernel = fit.selection_report is None  # F6: checked by freeze_v4 (_check_no_kernel_fit)
    rho_rows = None if no_kernel else _check_train_rho_rows(fit, train_rho_rows)
    if fit.s0_identity is None and not no_kernel:
        raise ValueError(f"freeze: the DEV fit has no S0 identity ({fit.s0_status})")
    if h1b is not None and (not isinstance(h1b, Mapping) or not h1b):
        raise ValueError("h1b must be the pre-FINAL gate's H1b mapping or None")
    block = _jsonable({
        "mu_hat_used": mu_hat_used_of_fit(fit),
        "mu_hat_status": _mu_hat_status_of_fit(fit),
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
    if no_kernel:
        ctx = sm.FreezeContext(
            feature_policy=sm.build_default_feature_policy(fit.baseline.contract, fit.length_model.contract),
            selection_provenance=dict(fit.provenance),
            source_file_digests=src_digests,
            dependency_lock_sha256=lock_sha,
            evaluation_policy=policy,
            s0_identity={"status": sm.NO_KERNEL_S0_STATUS, "reason": fit.s0_status},
            crps_policy=sm.CrpsPolicy(),  # select_service_family_v4's default; no report carries one
        )
        manifest = sm.freeze_models_no_kernel(fit.length_model, fit.baseline, freeze_context=ctx)
        v4_block(manifest)
        return manifest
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
    no_kernel = getattr(manifest, "service_model", None) is None  # F6 / F7: no kernel, no M3
    carried = (getattr(report, "scoring_mode", None) == sm.CARRIED_SCORING_MODE  # the 3B freeze (Plan D Task 6)
               or (no_kernel and (getattr(ctx, "selection_provenance", None) or {}).get("evidence_kind")
                   == sm.CARRIED_EVIDENCE_KIND))
    keys = _V4_BLOCK_KEYS | {REFIT_3B_BLOCK_KEY, G3_SUPPORT_3B_KEY} if carried else _V4_BLOCK_KEYS
    if no_kernel:
        keys = keys | {M3_STATUS_KEY}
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
        if not no_kernel and refit["family"] != manifest.winning_family:
            raise ValueError(f"v4 block refit_3b family {refit['family']!r} is not the frozen family")
    if no_kernel:
        m3 = b[M3_STATUS_KEY]
        if carried:
            ok = (isinstance(m3, Mapping) and m3.get("status") == M3_3B_RHO_NOM_RANGE
                  and isinstance(m3.get("reason"), str) and bool(m3["reason"]))
        else:
            ok = (isinstance(m3, Mapping) and m3.get("status") == M3_NO_ELIGIBLE_KERNEL
                  and _jsonable(m3.get("not_evaluated")) == _jsonable(NO_KERNEL_NOT_EVALUATED))
        if not ok:
            raise ValueError(f"v4 block {M3_STATUS_KEY} of a freeze with no kernel must be {M3_NO_ELIGIBLE_KERNEL} "
                             "(7B, with the NOT_EVALUATED reasons of H2, RQ3, e_spec/e_cond, G5 and H3) or "
                             f"{M3_3B_RHO_NOM_RANGE} (3B, with its reason)")
        if b["wp5_status"].get("status") != "UNSUPPORTED":
            raise ValueError("v4 block of a freeze with no kernel: wp5_status must be UNSUPPORTED")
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
    emp_pmf_dev: DevRows | None = None,
) -> dict[str, Any]:
    """Write ``manifest.json`` and the v2 ``freeze-receipt.json`` of a v4 freeze (Q7 order: after G5).

    ``emp_pmf_dev`` (the 7B freeze with a kernel; reviewer ruling 2026-12-08 Q32 d): the DEV rows of the
    frozen fit. M3-empPMF is fitted once from them and ``EMP_PMF_RECORD_FILE`` (``emp_pmf_sha256`` and
    ``n_rows_by_l_bin``, or NOT_EVALUATED with the fit error) is written beside the two files, outside the
    manifest and the receipt (their bytes do not change). The fit runs before anything is written.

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
    emp_record = None
    if emp_pmf_dev is not None:
        if refit is not None or manifest.service_model is None:
            raise ValueError("emp_pmf_dev is given only at the 7B freeze with a kernel (M3-empPMF, Q32 d)")
        emp_record = _emp_pmf_freeze_record(manifest, emp_pmf_dev)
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
        info = sm.write_frozen_model_bundle(manifest, Path(out_dir),
                                            sealed_final_inventory_sha256=sealed_final_inventory_sha256,
                                            g5_diagnostic=g5_diagnostic, parent_manifest_sha256=parent_manifest_sha256)
    except sm.ManifestIntegrityError as exc:
        raise ValueError(str(exc)) from exc
    if emp_record is not None:
        import hashlib

        data = sm._canonical_json_bytes(emp_record)
        path = Path(out_dir) / EMP_PMF_RECORD_FILE
        with path.open("xb") as handle:
            handle.write(data)
        info = {**info, "emp_pmf_record_path": path, "emp_pmf_record": emp_record,
                "emp_pmf_record_file_sha256": hashlib.sha256(data).hexdigest()}
    return info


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
# Reviewer ruling 2026-12-08 (third) Q31 (a): 3B's max_supported_c_adm is WP5 F3 support on 3B's own fit
# rows, computed exactly as the gate computes g3_support for external3b (wp5_gates.g3_support on
# coverage_gates_v4.coverage_rows); below 1 the 3B M3 is UNSUPPORTED with a reason.
G3_SUPPORT_3B_KEY: Final = "g3_support_3b"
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
    if parent.service_model is None:
        raise ValueError(f"the parent 7B freeze has no eligible kernel ({M3_NO_ELIGIBLE_KERNEL}): no 7B family to "
                         "carry to 3B (DR-2 R4.6)")
    if parent.selection_report.scoring_mode == sm.CARRIED_SCORING_MODE or (
            parent.freeze_context.selection_provenance.get("evidence_kind") != DEV_FIT_EVIDENCE_KIND):
        raise ValueError("the parent must be the 7B v4 freeze (a DEV fit with SELECTION), not a carried manifest")
    block = v4_block(parent)
    if block["rho_fit_rows"] != V4_RHO_FIT_ROWS:
        raise ValueError("the parent's v4 block is not a 7B block")
    return block


def g3_support_3b(campaign_dir: Path, asset_root: Path, winning_family: str, *,
                  topup_campaign_dir: Path | None = None) -> dict[str, Any]:
    """WP5 F3 support of 3B on the rows that fit the 3B kernel: the gate's own computation
    (``wp5_gates.dev_wp5_inputs`` -> ``g3_support_external3b``), TRAIN rows only; with ``topup_campaign_dir`` the
    COMPLETE 3B top-up TRAIN runs count too, as in the fit (reviewer ruling 2026-12-09 Q41 points 2 and 5)."""
    from analysis.preregistered.campaign_rows import load_rows
    from analysis.preregistered.wp5_gates import K_CONFIGURED, g3_support_pooled

    loaded = load_rows(Path(campaign_dir), Path(asset_root), splits=["TRAIN"])
    support = g3_support_pooled(loaded, Path(asset_root), k=K_CONFIGURED, winning_family=winning_family,
                                model_id=EXTERNAL_MODEL_ID, topup_campaign_dir=topup_campaign_dir)
    return json.loads(json.dumps(support))  # JSON form (the per-level counts keyed by str), as stored


def _contract_3b(parent_q1: Mapping[str, Any], support: Mapping[str, Any]) -> dict[str, Any]:
    """Q31 (a): the parent's FROZEN_WP5 contract (K rule, state_subset; DR-2 R4.6) with 3B's own
    max_supported_c_adm (at most K) and a recomputed contract_sha256; UNSUPPORTED with a reason when the
    3B support region fails (support below 1, the G3 FAIL rule)."""
    from analysis.preregistered.wp5_contract import compute_contract_sha256

    own = support.get("max_supported_c_adm")
    if isinstance(own, bool) or not isinstance(own, int) or own < 0:
        raise ValueError(f"freeze_3b_v4: {G3_SUPPORT_3B_KEY}.max_supported_c_adm must be an int >= 0, got {own!r}")
    if own < 1:
        return {"status": "UNSUPPORTED",
                "reason": (f"3B support region fails: max_supported_c_adm {own} on 3B's own fit rows (WP5 F3, "
                           "g3_support for external3b); reviewer ruling 2026-12-08 Q31 (a)")}
    body = {k: v for k, v in dict(parent_q1).items() if k != "contract_sha256"}
    body["max_supported_c_adm"] = min(own, int(body["K"]))
    body["contract_sha256"] = compute_contract_sha256(body)
    return body


def fit_3b_v4(campaign_dir: Path, asset_root: Path, campaign_config: Path, *, parent: Any,
              topup_campaign_dir: Path | None = None, topup_campaign_config: Path | None = None) -> DevFit:
    """The DEV-3B fit (Plan D Task 6) from a collected v4 DEV-3B tree, TRAIN rows only, and the verified
    parent 7B manifest: the 7B family refitted on 3B TRAIN (``refit_3b_kernel``; a ``*_rho`` family on
    OPEN-DEV-3B TRAIN only; the Duan factor re-estimated on 3B TRAIN when the 7B winner was smeared),
    the length hazard, B0, S0 (the 7B base family), mu-hat_3B and the 3B deadline grid. The selection
    report is the 7B one carried (``carried_selection_report``). H3, the Q_adm diagnostic and the R3.7
    side check need SELECTION and are NOT_EVALUATED. With ``topup_campaign_dir`` (and its config) the COMPLETE 3B
    top-up TRAIN runs join every TRAIN step and the 3B G3 support (reviewer ruling 2026-12-09 Q41 point 5)."""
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
    if (topup_campaign_dir is None) != (topup_campaign_config is None):
        raise ValueError("fit_3b_v4: topup_campaign_dir and topup_campaign_config go together")
    topup_block = None
    if topup_campaign_dir is not None:
        top_rows, topup_block = topup_rows_v4(Path(topup_campaign_dir), Path(topup_campaign_config), model_id)
        rows = [*rows, *top_rows]
    dev = dev_row_sets(rows, model_id=model_id, require_selection=False)
    length_model = fit_length(list(dev.train_length), cfg)
    parent_status = parent_block["mean_preservation"].get("status")
    smeared = parent_status == sm.MEAN_ELIGIBLE_AFTER_SMEARING
    refit_model, refit = refit_3b_kernel(dev, family=parent.winning_family, smeared=smeared)
    exclusion, range_check = (sm.rho_nom_range_exclusion(dev.train_rho, model_id)
                              if sm.family_parts(parent.winning_family)[1] else (None, None))
    baseline = sm.fit_service(list(dev.train_kernel), B0_FAMILY, cfg)
    if exclusion is not None:  # F7 (Q31): no 3B kernel, so no carried report and no S0
        report, s0_fit = None, None
    else:
        report = carried_selection_report(parent.selection_report, refit_model)
        s0_fit = sm.fit_s0(list(dev.s0_rows), winning_family=report.winning_family, contract=cfg,
                           length_model=length_model)
    mu_hat = _mu_hat_of_model(campaign_dir, asset_root, model_id, **_topup_kw(topup_campaign_dir))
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
        "fitted_model_sha256": None if report is None else compute_fitted_model_sha256(report, length_model, s0_fit),
        "parent_manifest_sha256": parent.manifest_sha256,
        "parent_selection_report_sha256": sm.carried_selection_report_sha256(parent.selection_report),
    }
    if topup_block is not None:
        provenance[TOPUP_KEY] = topup_block  # reviewer ruling 2026-12-09 Q41; absent without a top-up campaign
    mean_preservation = {"status": NOT_CHECKED_NO_3B_SELECTION, "parent_status": parent_status,
                         REFIT_3B_BLOCK_KEY: refit,
                         G3_SUPPORT_3B_KEY: g3_support_3b(campaign_dir, asset_root, parent.winning_family,
                                                          topup_campaign_dir=topup_campaign_dir)}
    if exclusion is not None:
        mean_preservation.update({M3_EXCLUDED_KEY: exclusion, "rho_nom_range_check": range_check})
    return DevFit(
        model_id=model_id, length_model=length_model, selection_report=report,
        mean_preservation=_jsonable(mean_preservation), baseline=baseline,
        s0_identity=None if s0_fit is None else _jsonable(sm.s0_identity_payload(s0_fit)),
        s0_status=f"NOT_FITTED: {M3_3B_RHO_NOM_RANGE} (no 3B kernel)" if s0_fit is None else s0_fit.status,
        mu_hat=_jsonable(mu_hat),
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
    g1_3b: Mapping[str, Any] | None = None,
) -> Any:
    """Freeze the 3B v4 manifest (Plan D Task 6) from ``fit_3b_v4``'s DEV-3B fit and its parent 7B
    manifest. ``g1_3b`` (gate readings note 2026-12-11 §1 point 2): the attested G1-3B file (``wp5_attest``); an
    outcome other than PASS makes the 3B M3 UNSUPPORTED with the reason (``G1_3B_NOT_PASSED``); the 7B gate is not
    affected. Without it the freeze is unchanged. ``final_schedule_hashes`` are exactly the E5 runs of ``final_plans``. The queue contract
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
    if fit3b.selection_report is None:
        return _freeze_3b_no_kernel(fit3b, parent=parent, q1_state_contract=q1_state_contract,
                                    final_schedule_hashes=final_schedule_hashes, final_plans=final_plans,
                                    train_rho_rows=train_rho_rows, h1b=h1b)
    report = fit3b.selection_report
    if (report is None or report.scoring_mode != sm.CARRIED_SCORING_MODE
            or sm.carried_selection_report_sha256(report) != sm.carried_selection_report_sha256(parent.selection_report)):
        raise ValueError("freeze_3b_v4: the DEV-3B fit does not carry the parent's selection report")
    status = q1_state_contract.get("status") if isinstance(q1_state_contract, Mapping) else None
    parent_q1 = parent.freeze_context.evaluation_policy["queue_policy"]["q1_state_contract"]
    support = _support_3b_of(fit3b, parent)
    if status == "FROZEN_WP5":
        if _jsonable(dict(q1_state_contract)) != _jsonable(dict(parent_q1)):
            raise ValueError("freeze_3b_v4: a FROZEN_WP5 q1_state_contract must be the parent's frozen contract "
                             "(DR-2 R4.6: the K rule frozen on 7B is kept)")
        own = _contract_3b(parent_q1, support)  # Q31 (a): 3B's own max_supported_c_adm
        if g1_3b is not None and g1_3b.get("outcome") != "PASS":
            # gate readings note 2026-12-11 §1 point 2 (same principle as Q31 (a)): 3B telemetry not qualified
            own = {"status": "UNSUPPORTED", "reason": g1_3b_reason(g1_3b)}
        if own["status"] == "UNSUPPORTED":
            contract, wp5_status = own, dict(own)
        else:
            contract = validate_frozen_wp5_contract(own, kernel_uses_q_adm=bool(report.winning_model.uses_q_adm))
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
                       rho_fit_rows=V4_RHO_FIT_ROWS_3B,
                       extra_block={REFIT_3B_BLOCK_KEY: dict(refit), G3_SUPPORT_3B_KEY: dict(support)})


G1_3B_NOT_PASSED: Final = "G1_3B_NOT_PASSED"
G1_3B_RECORD: Final = "gate readings note 2026-12-11 §1 point 2; reviewer ruling 2026-12-08 Q31 (a)"


def g1_3b_reason(g1_3b: Mapping[str, Any]) -> str:
    """The UNSUPPORTED reason of a 3B M3 whose G1-3B file did not pass."""
    return (f"{G1_3B_NOT_PASSED}: the G1 telemetry checks on the COMPLETE external3b runs gave "
            f"{g1_3b.get('outcome')!r} (file SHA-256 {g1_3b.get('sha256')}); {G1_3B_RECORD}")


def read_g1_3b(path: Path, expected_sha256: str) -> dict[str, Any]:
    """The attested G1-3B file (``wp5_attest --gate G1-3B``) bound by its SHA-256."""
    from analysis.preregistered.wp5_gates import attested_gate

    body = attested_gate("G1-3B", Path(path))
    if body["sha256"] != expected_sha256:
        raise ValueError(f"{G1_3B_NOT_PASSED}: {path} SHA-256 {body['sha256']} is not the expected {expected_sha256}")
    return body


def _support_3b_of(fit3b: DevFit, parent: Any) -> dict[str, Any]:
    support = (fit3b.mean_preservation or {}).get(G3_SUPPORT_3B_KEY)
    if (not isinstance(support, Mapping) or support.get("model_id") != EXTERNAL_MODEL_ID
            or support.get("winning_family") != parent.winning_family):
        raise ValueError(f"freeze_3b_v4: the DEV-3B fit carries no {G3_SUPPORT_3B_KEY} of the parent's family "
                         "(reviewer ruling 2026-12-08 Q31 (a))")
    return dict(support)


def _freeze_3b_no_kernel(
    fit3b: DevFit, *, parent: Any, q1_state_contract: Mapping[str, Any], final_schedule_hashes: Mapping[str, str],
    final_plans: Mapping[str, Any], train_rho_rows: Sequence[Mapping[str, Any]] | None, h1b: Mapping[str, Any] | None,
) -> Any:
    """F7 (reviewer ruling 2026-12-08 Q31): the 3B freeze when the carried *_rho family was excluded (its
    OPEN-DEV-3B TRAIN rows do not span the signed interval): no 3B kernel; 3B M3 UNSUPPORTED with the reason;
    the 3B length model, B0 and L1 / L1-const inputs frozen; the parent binding kept."""
    from analysis.main import service_model as sm

    mp = fit3b.mean_preservation or {}
    reason = mp.get(M3_EXCLUDED_KEY)
    if (not isinstance(reason, str) or not reason or fit3b.s0_identity is not None
            or fit3b.provenance.get("fitted_model_sha256") is not None or REFIT_3B_BLOCK_KEY not in mp):
        raise ValueError("freeze_3b_v4: a DEV-3B fit without a carried report must be fit_3b_v4's *_rho range "
                         "exclusion (no S0, no fitted-model digest, a refit_3b record and the reason)")
    if fit3b.provenance.get("parent_selection_report_sha256") != sm.carried_selection_report_sha256(
            parent.selection_report):
        raise ValueError("freeze_3b_v4: the DEV-3B fit does not name the parent's selection report")
    status = q1_state_contract.get("status") if isinstance(q1_state_contract, Mapping) else None
    parent_q1 = parent.freeze_context.evaluation_policy["queue_policy"]["q1_state_contract"]
    if status == "FROZEN_WP5":
        if _jsonable(dict(q1_state_contract)) != _jsonable(dict(parent_q1)):
            raise ValueError("freeze_3b_v4: a FROZEN_WP5 q1_state_contract must be the parent's frozen contract")
    elif status == "UNSUPPORTED":
        _unsupported_q1(q1_state_contract)
    else:
        raise ValueError(f"q1_state_contract must be the parent's FROZEN_WP5 contract or UNSUPPORTED with a reason, "
                         f"got status {status!r}")
    if train_rho_rows is not None:
        raise ValueError("freeze_3b_v4: the excluded *_rho refit is not frozen, so no train_rho_rows are taken")
    contract = {"status": "UNSUPPORTED", "reason": f"{M3_3B_RHO_NOM_RANGE}: {reason}"}
    m3 = {"status": M3_3B_RHO_NOM_RANGE, "reason": reason,
          "not_evaluated": {"E5_M3_CALIBRATED": f"{M3_3B_RHO_NOM_RANGE}: no 3B kernel; {reason}",
                            "G5": G5_NOT_EVALUATED_3B}}
    return _freeze_fit(fit3b, contract=contract, wp5_status=dict(contract), final_schedule_hashes=final_schedule_hashes,
                       final_plans=final_plans, h1b=h1b, train_rho_rows=None, rho_fit_rows=V4_RHO_FIT_ROWS_3B,
                       extra_block={REFIT_3B_BLOCK_KEY: dict(mp[REFIT_3B_BLOCK_KEY]), M3_STATUS_KEY: m3,
                                    G3_SUPPORT_3B_KEY: _support_3b_of(fit3b, parent)})


def verify_carried_manifest(manifest3b: Any, *, parent: Any) -> None:
    """Bind a verified 3B manifest to its verified parent 7B manifest: the recorded parent digest, the
    carried report fields (digest), the 7B SELECTION provenance and the family. ``ValueError`` if not."""
    from analysis.main import service_model as sm

    _verified_7b_parent(parent)
    sm.verify_model_manifest(manifest3b, manifest3b.manifest_sha256)
    no_kernel = manifest3b.service_model is None  # F7: the carried *_rho family excluded on 3B rows
    if no_kernel:
        if manifest3b.freeze_context.selection_provenance.get("evidence_kind") != sm.CARRIED_EVIDENCE_KIND:
            raise ValueError("verify_carried_manifest: not a CARRIED_FROM_7B manifest")
    elif manifest3b.selection_report.scoring_mode != sm.CARRIED_SCORING_MODE:
        raise ValueError("verify_carried_manifest: not a CARRIED_FROM_7B manifest")
    sp, psp = manifest3b.freeze_context.selection_provenance, parent.freeze_context.selection_provenance
    if sp["parent_manifest_sha256"] != parent.manifest_sha256:
        raise ValueError("verify_carried_manifest: the 3B manifest names another parent manifest")
    if sp["parent_selection_report_sha256"] != sm.carried_selection_report_sha256(parent.selection_report):
        raise ValueError("verify_carried_manifest: the carried report is not the parent's selection report")
    for key in ("selection_split_sha256", "selection_run_ids"):
        if _jsonable(sp[key]) != _jsonable(psp[key]):
            raise ValueError(f"verify_carried_manifest: selection_provenance.{key} is not the parent's")
    family = v4_block(manifest3b)[REFIT_3B_BLOCK_KEY]["family"] if no_kernel else manifest3b.winning_family
    if family != parent.winning_family:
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


class EmpPmfUnsupportedError(ValueError):
    """Reviewer ruling 2026-12-08 (fourth) Q32 (b) point 1: the three M3-empPMF cases with no signed
    fallback (M above the TRAIN cap, an L_bin without TRAIN rows, an attempt outside every signed bin).
    Only this type becomes M3-empPMF NOT_EVALUATED at FINAL scoring; no generic ValueError is caught."""


class EmpPmfFitError(ValueError):
    """Q32 (d): a data condition that stops the M3-empPMF fit (no rows, a row that is not NATURAL_EOS, a
    row outside every L_bin, mixed caps, N outside 1..M). At the 7B freeze it makes M3-empPMF
    NOT_EVALUATED with a reason and the freeze continues; split-isolation errors are not of this type."""


EMP_PMF_LIMIT_KINDS: Final = ("M_ABOVE_TRAIN_CAP", "L_BIN_WITHOUT_TRAIN_ROWS", "OUTSIDE_EVERY_L_BIN")


def l_bin_of(input_tokens: Any) -> int:
    """The L_bin of a request from its served input length (the bins do not overlap). Outside every bin:
    ``EmpPmfUnsupportedError`` (Q32 b)."""
    if isinstance(input_tokens, bool) or not isinstance(input_tokens, int):
        raise TypeError(f"L_bin: input_tokens must be an int, got {input_tokens!r}")
    for target, (lo, hi) in L_BIN_RANGES_V4.items():
        if lo <= input_tokens <= hi:
            return target
    raise EmpPmfUnsupportedError(
        f"L_bin: input_tokens={input_tokens} is outside every signed L_bin {L_BIN_RANGES_V4}")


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
        raise EmpPmfFitError("fit_emp_pmf_v4: no TRAIN rows")
    require_split(rows, "TRAIN", caller="fit_emp_pmf_v4")
    caps: set[int] = set()
    by_bin: dict[int, list[int]] = {}
    for row in rows:
        if row.get("generation_mode") != "NATURAL_EOS":
            raise EmpPmfFitError(
                f"fit_emp_pmf_v4: row {row.get('request_id')!r} is not NATURAL_EOS (the length-fit rows)")
        caps.add(validate_output_token_count(row["output_max_tokens"], cap=True))
        try:
            b = l_bin_of(row["input_tokens"])
        except EmpPmfUnsupportedError as exc:
            raise EmpPmfFitError(f"fit_emp_pmf_v4: row {row.get('request_id')!r}: {exc}") from exc
        by_bin.setdefault(b, []).append(validate_output_token_count(row["output_tokens"]))
    if len(caps) != 1:
        raise EmpPmfFitError(f"fit_emp_pmf_v4: the rows mix output caps M {sorted(caps)}; one cap is required")
    cap_m = caps.pop()
    pmf_by_bin: dict[int, tuple[float, ...]] = {}
    for b, ns in sorted(by_bin.items()):
        if any(n < 1 or n > cap_m for n in ns):
            raise EmpPmfFitError(f"fit_emp_pmf_v4: L_bin {b}: N outside 1..{cap_m} (cap M)")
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


# Reviewer ruling 2026-12-08 (fourth) Q32 (d): at the 7B freeze, before FINAL opens, the empPMF is fitted
# once and its digest and row counts are written beside the bundle (outside DevFit, the manifest and the
# receipt, so no digest changes); at FINAL the refit must give that digest.
EMP_PMF_RECORD_FILE: Final = "emp-pmf-v4.json"
EMP_PMF_RECORD_SCHEMA: Final = "paper1-m3-emppmf-freeze-record-v1"
_EMP_RECORD_FITTED_KEYS: Final = frozenset({"schema_version", "status", "emp_pmf_sha256", "n_rows_by_l_bin",
                                            "train_split_sha256", "cap_m", "record"})
_EMP_RECORD_NOT_EVALUATED_KEYS: Final = frozenset({"schema_version", "status", "reason", "record"})
EMP_PMF_RECORD_RULE: Final = "reviewer ruling 2026-12-08 Q32 (d): fitted once at the 7B freeze, checked at FINAL"


def emp_pmf_record_of(emp: EmpiricalLengthPmf) -> dict[str, Any]:
    """The freeze-time record of a fitted M3-empPMF: its SHA-256 and n_rows_by_l_bin (Q32 d)."""
    p = emp.to_payload()
    return {"schema_version": EMP_PMF_RECORD_SCHEMA, "status": "FITTED", "emp_pmf_sha256": emp.sha256,
            "n_rows_by_l_bin": p["n_rows_by_l_bin"], "train_split_sha256": emp.train_split_sha256,
            "cap_m": emp.cap_m, "record": EMP_PMF_RECORD_RULE}


def _validate_emp_pmf_record(rec: Any) -> dict[str, Any]:
    if not isinstance(rec, Mapping) or rec.get("schema_version") != EMP_PMF_RECORD_SCHEMA:
        raise ValueError(f"not an M3-empPMF freeze record ({EMP_PMF_RECORD_SCHEMA})")
    keys = set(rec)
    if rec.get("status") == "FITTED":
        if keys != _EMP_RECORD_FITTED_KEYS or not _is_hex64_str(rec["emp_pmf_sha256"]):
            raise ValueError(f"M3-empPMF freeze record: keys {sorted(keys)} / digest are not a FITTED record")
    elif rec.get("status") == NOT_EVALUATED:
        if keys != _EMP_RECORD_NOT_EVALUATED_KEYS or not isinstance(rec["reason"], str) or not rec["reason"]:
            raise ValueError(f"M3-empPMF freeze record: keys {sorted(keys)} are not a NOT_EVALUATED record")
    else:
        raise ValueError(f"M3-empPMF freeze record: unknown status {rec.get('status')!r}")
    return _jsonable(dict(rec))


def read_emp_pmf_record(bundle_dir: Path) -> dict[str, Any]:
    """Read the freeze bundle's M3-empPMF side file (``EMP_PMF_RECORD_FILE``), validated."""
    from analysis.main.service_model import _strict_json_loads

    path = Path(bundle_dir) / EMP_PMF_RECORD_FILE
    return _validate_emp_pmf_record(_strict_json_loads(path.read_text(encoding="utf-8"), context=str(path)))


def _emp_pmf_freeze_record(manifest: Any, dev: DevRows) -> dict[str, Any]:
    """Fit the empPMF once from the DEV rows of the frozen 7B fit; a fit error (EmpPmfFitError) is recorded
    as NOT_EVALUATED with its reason. Rows of another fit (a different TRAIN digest) are refused."""
    from analysis.adapter.model_rows import split_sha256

    if not isinstance(dev, DevRows) or dev.model_id != H3_MODEL_ID:
        raise ValueError(f"emp_pmf_dev must be the {H3_MODEL_ID} DevRows of the frozen fit")
    frozen_train = manifest.freeze_context.selection_provenance.get("train_split_sha256")
    if split_sha256(dev.train_kernel) != frozen_train:
        raise ValueError("emp_pmf_dev: these DEV rows are not the TRAIN rows of the frozen manifest")
    try:
        emp = fit_emp_pmf_from_dev(dev)
    except EmpPmfFitError as exc:
        return {"schema_version": EMP_PMF_RECORD_SCHEMA, "status": NOT_EVALUATED,
                "reason": f"M3-empPMF fit failed at the 7B freeze: {exc}", "record": EMP_PMF_RECORD_RULE}
    if emp.train_split_sha256 != frozen_train:
        raise ValueError("emp_pmf_dev: the length-fit rows are not the frozen manifest's TRAIN rows")
    return emp_pmf_record_of(emp)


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
        raise EmpPmfUnsupportedError(f"M3-empPMF: attempt cap M={m_cap} exceeds the TRAIN cap {emp.cap_m}")
    b = l_bin_of(int(att.input_tokens))
    dist = emp.pmf_by_l_bin.get(b)
    if dist is None:
        raise EmpPmfUnsupportedError(f"M3-empPMF: no TRAIN rows in L_bin {b} (attempt {att.request_id!r})")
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
    speed_factor: float = 1.0,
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
        if speed_factor != 1.0:  # S7 (sample-size record §5): every mu_hat(c) times f
            mu = s7_capacity_sensitivity.perturbed_rates(mu, speed_factor)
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
    if speed_factor != 1.0:  # S7: every drawn duration divided by f, same rng stream
        kernel = s7_capacity_sensitivity.perturbed_kernel(kernel, speed_factor)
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
    timeout_s: float = REQUEST_TIMEOUT_S, emp_pmf: EmpiricalLengthPmf | None = None, speed_factor: float = 1.0,
) -> Any:
    """Finite-window prediction of one FINAL run (Plan D Task 9) under the manifest's frozen queue policy.

    L1 / L1-const: ``simulate_scenario_lps`` with ``mu``. M3-online / M3-oracle / M3-empPMF: the frozen
    kernel through ``simulate_scenario_state`` (seed label ``"Q1-state"`` for all three: common random
    numbers); a ``*_rho`` kernel at the run's ``rho_target`` (per-model clamp stored on the kernel).
    M3-oracle reads ``att.oracle_output_tokens`` (``oracle_scenario``); M3-empPMF draws N from
    ``emp_pmf`` (record 2 §4.2). Without FROZEN_WP5 an M3 model returns ``UNSUPPORTED_STATE_CONTRACT``.
    ``speed_factor`` is S7's uniform speed factor (1.0 = the primary prediction, unchanged).
    """
    return _predict(scenario, manifest, _queue_policy_of(manifest), model=model, mu=mu, deadlines_s=deadlines_s,
                    timeout_s=timeout_s, emp_pmf=emp_pmf, speed_factor=speed_factor)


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


# ------------------------------------------------------------------------------------------------
# Plan D Task 10: ``evaluate_final_v4`` and ``evaluate_e5_v4``; batch plan A5, the rest (record 2 of
# 2026-12-07 §4: the decomposition per FINAL run and the registered secondary comparison e_cond > 0).
# Signed rules: DR-5 §3-§7 (per-seed t interval; verdicts; bootstrap reported only; R5.7; R5.8; E6
# descriptive); DR-1 H1, H1b, H2, H4, RQ3; record 1 of 2026-12-07 §5b, §5e, §6.2; record 2 §1.1-§1.4;
# sample-size record §5 (S7, declarations); DR-2 R4.6 (E5); reviewer ruling 2026-12-08 Q7/Q26 (second
# ruling Q25, Q27). Nothing here opens a file: the caller passes the FINAL bundles it read after the
# freeze receipt was verified, and the verified receipt.

E3_LOADS_V4: Final = (0.20, 0.40, 0.60, 0.75, 0.85, 0.92)
H1_H4_CELLS: Final = ("E3:0.20", "E3:0.40", "E3:0.60", "E3:0.75")  # DR-1 H1 E[T] loads and H4 loads
H1_P99_CELL: Final = "E3:0.92"
E6_CELL: Final = "E6:0.75"
E6_METRICS: Final = ("mean", "p95", "deadline")  # DR-5 §7: E6 descriptive, the 0.99 quantile not reported
L1_MODELS: Final = ("L1-const", "L1")
M3_MODELS: Final = ("M3-online", "M3-oracle")
LADDER_OUT_OF_SUPPORT: Final = "UNSUPPORTED_STATE_OUT_OF_SUPPORT"  # evaluate.py's ladder name
NOT_EVALUATED_NO_MU_HAT: Final = "NOT_EVALUATED_NO_MU_HAT"
SENSITIVITY_METHOD: Final = "HIERARCHICAL_BOOTSTRAP_T10"
SENSITIVITY_ESTIMAND: Final = (
    "ratio of pooled metrics over the drawn runs (DR-5 §5); reported beside every FINAL verdict, never used for it"
)
HOLDS: Final = "HOLDS"
REJECTED: Final = "REJECTED"
UNDECIDED: Final = "UNDECIDED"
NOT_TESTED: Final = "NOT_TESTED"
NOT_EVALUATED: Final = "NOT_EVALUATED"
# record 1 of 2026-12-07 §5e: FINAL loads that coincide with TRAIN loads (manuscript note)
TRAIN_LOADS_BY_MODEL: Final = {"main7b": (0.20, 0.40, 0.75, 0.92), "external3b": (0.40, 0.85)}
H2_085_PLANNING_HALF_WIDTH: Final = 0.044  # sample-size record §5, declaration 3
DECLARATIONS_RECORD: Final = "sample-size record 2026-12-04 §5, declarations before FINAL"
DECLARATIONS_V4: Final = (
    ("TAU_UNSTABLE_AT_TOP_LOAD", "the pilot tau-hat at 0.92 is unstable in both pilots"),
    ("P99_AT_TOP_LOAD_MAY_BE_INCONCLUSIVE",
     "p99 at 0.92 may come out INCONCLUSIVE; the planning half-width of L1 e_p99 there is 0.195 with eight seeds"),
    ("H2_AT_085_MAY_BE_REJECTED_FOR_PRECISION",
     ("the planning half-width of the H2 contrast at 0.85 with eight seeds is 0.044; if the interval of Delta at "
      "0.85 contains 0, the paper reports the interval and this planning half-width; no design change")),
    ("WINDOWED_WAIT_FIGURE_AT_092",
     ("one descriptive figure at 0.92: windowed mean waiting time against time, measured and each model on the "
      "same schedule (reproducibility package unless A-1 is amended)")),
)
LAMBDA_MAX_P_STARS: Final = (0.80, 0.90)  # DR-5 R5.8, signed: d = d0, P* = 0.80 and 0.90
STATIONARY_D_LABELS: Final = ("q0.50", "q0.90", "q0.95")  # A-1 Fig. 3, signed
STATIONARY_RHO_GRID: Final = tuple(round(0.05 * i, 2) for i in range(1, 20))
E5_REPORT_SCHEMA: Final = "paper1-e5-evaluation-v4"
E5_LOADS: Final = (0.40, 0.85)
E5_MODELS: Final = ("L1", "M3-online")  # A-1 Table 4
H2_RULE: Final = (
    "DR-5 R5.7 / DR-1 H2 (unchanged, record 2 of 2026-12-07 §1.5): Delta_r = |e_p99,r(M3-online)| - "
    "|e_p99,r(M3-oracle)| at 0.85 and 0.92; HOLDS when both intervals lie above 0; REJECTED when either contains "
    "0 or lies below 0; NOT_TESTED only when WP5 is not frozen on technical & support validity (record 2 §1.1)"
)
CLAIM_RULE: Final = (
    "record 2 of 2026-12-07 §1.3: 'M3 is adequate in region R' only if G5 = PASS and the FINAL verdicts pass in R; "
    "otherwise the M3 FINAL numbers are reported with the G5 label"
)
SECONDARY_ROLE: Final = (
    "registered secondary comparison (record 2 of 2026-12-07 §4.5): e_cond > 0 with the DR-5 §3 interval on the "
    "per-run values; reported, never a verdict; it does not change H2 or any scenario"
)


# Q32 (c) point 3 (what simulate_state does, read at this commit): every attempt is admitted in arrival
# order (FCFS) and the kernel is called once per attempt per replication in both variants; there is no
# simulated timeout or abandonment (R6.4's 300 s is applied to the simulated T afterwards). The exception
# is the Q1-state support stop: a post-decision C_adm above max_supported_c_adm raises in the variant
# that reaches it, so its later attempts get no kernel call and the run has no number in that variant
# (UNSUPPORTED_STATE_OUT_OF_SUPPORT). This needs max_supported_c_adm < K (C_adm <= K always).
ORACLE_ALIGNMENT_LIMITATION: Final = (
    "M3-online and M3-oracle call the kernel for the same attempts in the same (FCFS) order, once per attempt "
    "per replication: the simulation has no timeout or abandonment (the 300 s limit of R6.4 is applied to the "
    "simulated T afterwards). One case breaks this: when the frozen max_supported_c_adm is below K, the "
    "different S draws of the two variants can take one variant, and not the other, to a post-decision C_adm "
    "above max_supported_c_adm; that variant stops (no kernel call for the later attempts) and the run has no "
    "number for it (UNSUPPORTED_STATE_OUT_OF_SUPPORT), so H2 has no Delta for that run. Recorded as a "
    "limitation (reviewer ruling 2026-12-08 Q32 c point 3); no fix."
)

_RUN_FIELD: Final = {"mean": "mean_total_s", "p95": "p95_total_s", "p99": "p99_total_s"}


def ladder_status_v4(status: str) -> str:
    """The v4 report's M3 status name: Task 9's ``OUT_OF_SUPPORT_STATE`` is printed with evaluate.py's
    ladder name ``UNSUPPORTED_STATE_OUT_OF_SUPPORT`` (v2/v3 statuses are not renamed)."""
    return LADDER_OUT_OF_SUPPORT if status == OUT_OF_SUPPORT_STATE else str(status)


def _seed_of_run(run_id: str) -> int:
    import re

    m = re.search(r"-seed(\d+)$", str(run_id))
    if m is None:
        raise ValueError(f"run id {run_id!r} does not end with -seed<N> (campaign v4 run ids)")
    return int(m.group(1))


def _cell_key_of(bundle: Mapping[str, Any]) -> str:
    stage = str(bundle.get("stage"))
    rho = bundle.get("rho_target")
    if isinstance(rho, bool) or not isinstance(rho, (int, float)):
        raise ValueError(f"FINAL bundle {bundle.get('run_id')!r} has no rho_target")  # noqa: TRY004 (data error)
    loads = {"E3": E3_LOADS_V4, "E6": (0.75,), "E5": E5_LOADS}.get(stage)
    if loads is None:
        raise ValueError(f"FINAL bundle {bundle.get('run_id')!r}: stage {stage!r} is not E3, E5 or E6")
    for load in loads:
        if abs(float(rho) - load) <= 1e-9:
            return f"{stage}:{load:.2f}"
    raise ValueError(f"FINAL bundle {bundle.get('run_id')!r}: rho_target {rho} is not a {stage} load {loads}")


def _run_t10(bundle: Mapping[str, Any], cell_key: str, d0_s: float, policy: UncertaintyPolicy,
             timeout_s: float) -> tuple[Any, Any]:
    """Request blocks of one run for the bootstrap (DR-5 §5): attempts in arrival order, an attempt
    completed iff its record is completed with T <= timeout (R6.4: an unresolved attempt is a miss)."""
    from analysis.main.evaluate import _RunT10Data
    from analysis.main.uncertainty import build_run_blocks

    run_id = str(bundle["run_id"])
    sched = sorted((s for s in bundle["planned_schedule"] if str(s.get("phase", "MEASUREMENT")) == "MEASUREMENT"),
                   key=lambda s: (float(s["planned_offset_s"]), str(s["request_id"]), int(s["attempt_index"])))
    recs = {str(r["request_id"]): r for r in bundle.get("records", ())}
    flags: list[bool] = []
    t_obs: list[float] = []
    w_obs: list[float] = []
    s_obs: list[float] = []
    on_time: list[float] = []
    for att in sched:
        rec = recs.get(str(att["request_id"]))
        done = bool(rec is not None and rec.get("completed") is True and float(rec["total_s"]) <= timeout_s)
        flags.append(done)
        t_obs.append(float(rec["total_s"]) if done else 0.0)  # type: ignore[index]
        w_obs.append(float(rec["wait_s"]) if done else 0.0)  # type: ignore[index]
        s_obs.append(float(rec["service_s"]) if done else 0.0)  # type: ignore[index]
        on_time.append(1.0 if done and t_obs[-1] <= d0_s else 0.0)
    n = len(sched)
    dk = f"{d0_s:.6f}"
    data = _RunT10Data(run_id=run_id, completed_flags=flags, s_obs_by_idx=s_obs, onl_mean_by_idx=[0.0] * n,
                       cov80_by_idx=[0.0] * n, cov90_by_idx=[0.0] * n, w_obs_by_idx=w_obs, t_obs_by_idx=t_obs,
                       dl_lo_by_idx={dk: on_time}, dl_hi_by_idx={dk: list(on_time)}, group_keys=None)
    blocks = build_run_blocks(run_id, (cell_key,), range(n), block_size=policy.primary_block_size)
    return data, blocks


def sensitivity_block(
    bundles_by_run: Mapping[str, Mapping[str, Any]],
    predicted_by_run: Mapping[str, Mapping[str, Any]],
    metric: str,
    *,
    cell_key: str,
    d0_s: float,
    policy: UncertaintyPolicy,
    timeout_s: float = REQUEST_TIMEOUT_S,
) -> dict[str, Any]:
    """The bootstrap sensitivity analysis of one FINAL verdict (DR-5 §5; Plan D Task 10 Q3): the existing
    two-stage hierarchical bootstrap (whole runs, then 100-request blocks; blocks 50 and 200), observed side
    = request blocks per run, predicted side = equal-run mean of the per-run predictions of the drawn runs.
    Floors (record 1 §6.2): ordinary floor for mean / p95 / on-time probability, p99 floor for p99; only
    ``v4_is_tail_cell`` cells are tail cells. Reported, never used for the verdict."""
    from analysis.main.evaluate import _evaluate_deadline_metric, _serialize_metric_eval_dict
    from analysis.main.evaluation_v4 import METRICS
    from analysis.main.uncertainty import (
        _make_equal_run_mean_callable,
        derive_bootstrap_seed,
        evaluate_near_zero_or_relative_metric,
        evaluate_tail_p99_metric,
        v4_is_tail_cell,
        v4_ordinary_completion_floor,
        v4_p99_completion_floor,
    )

    if metric not in METRICS:
        raise ValueError(f"sensitivity_block: unknown metric {metric!r}")
    if set(bundles_by_run) != set(predicted_by_run) or not bundles_by_run:
        raise ValueError("sensitivity_block: bundles and predictions must cover the same non-empty set of runs")
    data: dict[str, Any] = {}
    blocks = []
    for rid in sorted(bundles_by_run):
        data[rid], run_blocks = _run_t10(bundles_by_run[rid], cell_key, d0_s, policy, timeout_s)
        blocks.append(run_blocks)
    comp = {r: d.completed_attempts for r, d in data.items()}
    unres = {r: d.unresolved_attempts for r, d in data.items()}
    cid = f"v4|{cell_key}"  # one seed per cell: every model sees the same resamples
    seed = derive_bootstrap_seed(policy.base_seed, cid, f"b={policy.primary_block_size}")
    dk = f"{d0_s:.6f}"

    def pred(field: str) -> Callable[[Sequence[tuple[str, tuple[int, ...]]]], float | None]:
        return _make_equal_run_mean_callable(
            {r: [float(predicted_by_run[r][field])] * d.total_attempts for r, d in data.items()})

    def observed(kind: str, arg: Any = None) -> Callable[[Sequence[tuple[str, tuple[int, ...]]]], float | None]:
        def fn(draws: Sequence[tuple[str, tuple[int, ...]]]) -> float | None:
            if not draws:
                return None
            vals = []
            for run_id, idxs in draws:
                if kind == "mean":
                    v = data[run_id].draw_mean(idxs, "t")
                elif kind == "q":
                    v = data[run_id].draw_quantiles(idxs, "t")[arg]
                else:
                    v = data[run_id].draw_deadline_bound(idxs, dk, arg)
                if v is None:
                    return None
                vals.append(v)
            return sum(vals) / len(vals)

        return fn

    common = {"completions_by_run": comp, "policy": policy, "seed": seed, "cell_id": cid}
    if metric in ("mean", "p95"):
        floor = v4_ordinary_completion_floor(cell_key)
        res = evaluate_near_zero_or_relative_metric(
            blocks, observed_fn=observed("mean") if metric == "mean" else observed("q", 1),
            predicted_fn=pred(_RUN_FIELD[metric]), metric_kind=metric, unresolved_by_run=unres,
            run_sensitivity=True, completion_floor=floor, **common)
    elif metric == "p99":
        floor = v4_p99_completion_floor(cell_key)
        res = evaluate_tail_p99_metric(
            blocks, observed_p99_fn=observed("q", 2), predicted_p99_fn=pred("p99_total_s"),
            is_tail_cell=v4_is_tail_cell(cell_key), unresolved_by_run=unres, run_sensitivity=True,
            completion_floor=floor, **common)
    else:
        floor = v4_ordinary_completion_floor(cell_key)
        res = _evaluate_deadline_metric(
            blocks, obs_lo_fn=observed("dl", "lower"), obs_hi_fn=observed("dl", "upper"),
            pred_met_fn=pred("deadline_prob"), deadline_key=dk, completion_floor=floor, **common)
    ser = _serialize_metric_eval_dict(res)
    out = {"method": SENSITIVITY_METHOD, "estimand": SENSITIVITY_ESTIMAND, "bootstrap_verdict": ser["label"],
           "interval": ser.get("interval"), "flags": list(ser.get("reasons") or []),
           "sensitivity_labels": ser.get("sensitivity_labels"), "sensitivity_intervals": ser.get("sensitivity_intervals"),
           "completion_floor": floor,
           # reviewer ruling 2026-12-08 Q33 (b): printed beside the block; DR-5 §1 / R6.4, a miss
           "not_completed_attempts": {"total": sum(unres.values()), "by_run": dict(sorted(unres.items())),
                                      "timeout_s": float(timeout_s),
                                      "rule": "attempt not completed within timeout_s = miss (DR-5 §1, R6.4)"}}
    if "upper_bound_error_interval" in ser:
        out["upper_bound_error_interval"] = ser["upper_bound_error_interval"]
    return _jsonable(out)



def score_cell_v4(
    cell_key: str,
    bundles_by_run: Mapping[str, Mapping[str, Any]],
    measured_by_run: Mapping[str, Mapping[str, Any]],
    predicted_by_model: Mapping[str, Mapping[str, Mapping[str, Any]]],
    *,
    d0_s: float,
    policy: UncertaintyPolicy,
    unavailable: Mapping[str, Mapping[str, Any]] | None = None,
    descriptive: bool = False,
    timeout_s: float = REQUEST_TIMEOUT_S,
) -> dict[str, Any]:
    """One cell: per model, the four verdicts of DR-5 §3-§4 (``evaluate_cell``, p99 floor of record 1
    §6.2) each with its bootstrap ``sensitivity_block``; ``descriptive`` (E6, DR-5 §7): errors and the §3
    interval of mean, p95 and the on-time probability, no verdict. ``predicted_by_model`` holds the models
    with a prediction on every run (``prediction_summary``); ``unavailable`` the others with their status."""
    from analysis.main.evaluation_v4 import (
        PRIMARY_INTERVAL,
        cell_errors,
        evaluate_cell,
        p99_completion_floor,
    )
    from analysis.main.uncertainty import V4_CAMPAIGN_CONTRACT, per_seed_t_interval

    out: dict[str, Any] = {}
    for model, pred in predicted_by_model.items():
        if descriptive:
            rows = {}
            for met in E6_METRICS:
                err = cell_errors(measured_by_run, pred, met)
                summ = per_seed_t_interval(err["errors_by_run"], policy=policy, final_cell=True)
                rows[met] = {**err, "primary_interval": PRIMARY_INTERVAL, "mean_error": summ.point,
                             "ci95": None if summ.lower is None else [summ.lower, summ.upper],
                             "n_runs": summ.n_clusters, "flags": list(summ.flags), "verdict": None,
                             "descriptive": True}
            out[model] = {"status": "SIMULATED", "metrics": rows, "adequate": None}
            continue
        sens = {met: sensitivity_block(bundles_by_run, pred, met, cell_key=cell_key, d0_s=d0_s, policy=policy,
                                       timeout_s=timeout_s) for met in ("mean", "p95", "p99", "deadline")}
        cell = evaluate_cell(measured_by_run, {model: pred}, policy=policy, final_cell=True,
                             p99_min_completions=p99_completion_floor(cell_key, policy,
                                                                      campaign_contract=V4_CAMPAIGN_CONTRACT),
                             sensitivity_by_model={model: sens})
        out[model] = {"status": "SIMULATED", **cell[model]}
    for model, body in (unavailable or {}).items():
        out[model] = {"status": body["status"], "reason": body.get("reason"),
                      "runs_without_prediction": dict(body.get("runs_without_prediction") or {}),
                      "metrics": None, "adequate": None}
    return _jsonable(out)


def _difference(diff: Mapping[str, float], policy: UncertaintyPolicy | None) -> dict[str, Any]:
    """DR-5 R5.7 on given per-run differences: exactly ``paired_difference`` (absolute=False against 0,
    which returns the same differences), so the interval, direction and sign-flip p are its own."""
    from analysis.main.evaluation_v4 import paired_difference

    return paired_difference(dict(diff), dict.fromkeys(diff, 0.0), absolute=False, policy=policy)


def _abs_diff(a: Mapping[str, float], b: Mapping[str, float]) -> dict[str, float]:
    if set(a) != set(b):
        raise ValueError("paired runs must be the same set")
    return {r: abs(a[r]) - abs(b[r]) for r in sorted(a)}


def _simulated(cells: Mapping[str, Any], cell: str, model: str) -> bool:
    return cell in cells and (cells[cell].get(model) or {}).get("status") == "SIMULATED"


def _errors(cells: Mapping[str, Any], cell: str, model: str, metric: str) -> dict[str, float]:
    return dict(cells[cell][model]["metrics"][metric]["errors_by_run"])


def h1_v4(cells: Mapping[str, Any]) -> dict[str, Any]:
    """DR-1 H1: L1 PASS on E[T] at every load <= 0.75 and not PASS on p99 at 0.92. REJECTED if L1 is PASS
    on p99 at 0.92 or FAIL on E[T] at a load <= 0.75; INCONCLUSIVE leaves H1 UNDECIDED."""
    rule = "DR-1 H1 (p99 only at 0.92; P(T <= d0) at 0.92 descriptive)"
    needed = (*H1_H4_CELLS, H1_P99_CELL)
    missing = [c for c in needed if not _simulated(cells, c, "L1")]
    if missing:
        return {"status": NOT_EVALUATED, "reason": f"L1 has no verdicts at {missing}", "rule": rule}
    mean = {c: cells[c]["L1"]["metrics"]["mean"]["verdict"] for c in H1_H4_CELLS}
    p99 = cells[H1_P99_CELL]["L1"]["metrics"]["p99"]["verdict"]
    if p99 == "PASS" or "FAIL" in mean.values():
        status = REJECTED
    elif p99 == "FAIL" and all(v == "PASS" for v in mean.values()):
        status = HOLDS
    else:
        status = UNDECIDED
    return {"status": status, "rule": rule, "mean_verdicts": mean, "p99_verdict_at_092": p99}


def h4_v4(diffs_by_cell: Mapping[str, Mapping[str, float]], *, policy: UncertaintyPolicy | None = None) -> dict[str, Any]:
    """DR-1 H4 / DR-5 R5.7: Delta_r = |e_ET,r(L1)| - |e_ET,r(L1-const)| at 0.20, 0.40, 0.60, 0.75; HOLDS when at
    least 3 of the 4 intervals lie entirely below 0. Reviewer ruling 2026-12-08 Q33 (h), the principle of H2
    (DR-5 R5.4, DR-1 H2): fewer than 3 below 0 but below-0 intervals + loads without an interval (fewer than 3
    runs) >= 3 is UNDECIDED; REJECTED otherwise."""
    rule = ("DR-1 H4: interval of Delta_r entirely below 0 at >= 3 of the 4 loads 0.20, 0.40, 0.60, 0.75; "
            "UNDECIDED while loads without an interval could still reach 3 (reviewer ruling 2026-12-08 Q33 h)")
    missing = [c for c in H1_H4_CELLS if c not in diffs_by_cell]
    if missing:
        return {"status": NOT_EVALUATED, "reason": f"no L1 / L1-const errors at {missing}", "rule": rule}
    by_load = {c: _difference(diffs_by_cell[c], policy) for c in H1_H4_CELLS}
    n = sum(1 for b in by_load.values() if b["ci95"] is not None and b["direction"] == "A_SMALLER")
    no_interval = sum(1 for b in by_load.values() if b["ci95"] is None)
    status = HOLDS if n >= 3 else UNDECIDED if n + no_interval >= 3 else REJECTED
    return {"status": status, "rule": rule, "loads_a_smaller": n, "loads_without_interval": no_interval,
            "by_load": by_load}


def h2_v4(
    diffs_by_cell: Mapping[str, Mapping[str, float]], *, wp5_status: str, g5: Mapping[str, Any],
    policy: UncertaintyPolicy | None = None, missing_reason: str | None = None,
) -> dict[str, Any]:
    """DR-1 H2 with record 2 of 2026-12-07 §1.1: tested whenever WP5 is frozen on TSV; a G5 FAIL or
    INCONCLUSIVE does not make it NOT_TESTED. The block carries the G5 label and the verdict text says
    "within M3 as specified" (record 2 §1, counter-argument 2)."""
    base = {"rule": H2_RULE, "g5_label": g5.get("table3_g5_status"), "g5_outcome": g5.get("outcome")}
    if wp5_status != "FROZEN_WP5":
        return {**base, "status": NOT_TESTED, "reason": "WP5 is not frozen on technical & support validity "
                f"(wp5_status {wp5_status!r}; record 2 of 2026-12-07 §1.1)", "verdict_text": None}
    missing = [c for c in DECOMPOSITION_CELLS if c not in diffs_by_cell]
    if missing:
        return {**base, "status": NOT_TESTED, "verdict_text": None,
                "reason": missing_reason or f"M3-online / M3-oracle have no FINAL prediction at {missing}"}
    by_load: dict[str, Any] = {}
    for c in DECOMPOSITION_CELLS:
        body = _difference(diffs_by_cell[c], policy)
        if c == "E3:0.85" and body["direction"] != "A_LARGER":
            body["planning_half_width"] = H2_085_PLANNING_HALF_WIDTH
            body["declaration"] = "H2_AT_085_MAY_BE_REJECTED_FOR_PRECISION"
        by_load[c] = body
    if any(b["ci95"] is not None and b["direction"] != "A_LARGER" for b in by_load.values()):
        status = REJECTED
    elif any(b["ci95"] is None for b in by_load.values()):
        status = UNDECIDED
    else:
        status = HOLDS
    text = (f"H2 {status} within M3 as specified (record 2 of 2026-12-07 §1, counter-argument 2); "
            f"{base['g5_label']}")
    return {**base, "status": status, "verdict_text": text, "by_load": by_load}


def h1b_check_v4(cells: Mapping[str, Any], h1b: Mapping[str, Any]) -> dict[str, Any]:
    """DR-1 H1b / DR-5 R5.7: the sign of e-bar_p99(L1) at 0.92 against the direction written into the
    freeze before FINAL (``v4_block['h1b']``). REJECTED when the interval lies entirely on the opposite
    side; HOLDS when it lies entirely on the predicted side; UNDECIDED otherwise."""
    from analysis.preregistered.h1b_scv1 import NOT_APPLICABLE, OVER, UNDER

    direction = h1b.get("direction")
    base = {"rule": "DR-1 H1b (secondary, direction)", "predicted_direction": direction,
            "recorded": dict(h1b)}
    if h1b.get("status") == NOT_EVALUATED:  # reviewer round-19 ruling item 66: a K01 run lost before FINAL
        return {**base, "status": NOT_EVALUATED, "reason": f"H1b not evaluated before FINAL: {h1b.get('reason')}"}
    if direction not in (OVER, UNDER, NOT_APPLICABLE):
        return {**base, "status": NOT_EVALUATED, "reason": "no H1b direction recorded in the freeze"}
    if direction == NOT_APPLICABLE:
        return {**base, "status": "NOT_APPLICABLE"}
    if not _simulated(cells, H1_P99_CELL, "L1"):
        return {**base, "status": NOT_EVALUATED, "reason": "L1 has no p99 verdict at 0.92"}
    e = cells[H1_P99_CELL]["L1"]["metrics"]["p99"]
    ci = e["ci95"]
    out = {**base, "mean_error": e["mean_error"], "ci95": ci}
    if ci is None:
        return {**out, "status": UNDECIDED}
    lo, hi = ci
    want_positive = direction == OVER
    if (want_positive and hi < 0.0) or (not want_positive and lo > 0.0):
        return {**out, "status": REJECTED}
    if (want_positive and lo > 0.0) or (not want_positive and hi < 0.0):
        return {**out, "status": HOLDS}
    return {**out, "status": UNDECIDED}


def rq3_v4(cells: Mapping[str, Any], *, wp5_status: str, policy: UncertaintyPolicy | None) -> dict[str, Any]:
    """DR-5 R5.7 RQ3 at 0.85 and 0.92: e_len,r = |e_r(M3-online)| - |e_r(M3-oracle)| and e_abs,r =
    e_r(M3-oracle), per metric, with the §3 interval. Descriptive (no hypothesis)."""
    from analysis.main.uncertainty import per_seed_t_interval

    if wp5_status != "FROZEN_WP5":
        return {"status": NOT_TESTED, "reason": "M3 not scored: WP5 not frozen on TSV (record 2 §1.1)"}
    missing = [c for c in DECOMPOSITION_CELLS if not (_simulated(cells, c, "M3-online") and _simulated(cells, c, "M3-oracle"))]
    if missing:
        return {"status": NOT_TESTED, "reason": f"M3 has no FINAL prediction at {missing}"}
    by_load: dict[str, Any] = {}
    for c in DECOMPOSITION_CELLS:
        by_load[c] = {}
        for met in ("mean", "p95", "p99", "deadline"):
            on, orc = _errors(cells, c, "M3-online", met), _errors(cells, c, "M3-oracle", met)
            summ = per_seed_t_interval(orc, policy=policy, final_cell=True)
            by_load[c][met] = {
                "e_len": _difference(_abs_diff(on, orc), policy),
                "e_abs": {"by_run": orc, "mean": summ.point, "flags": list(summ.flags),
                          "ci95": None if summ.lower is None else [summ.lower, summ.upper]},
            }
    return {"status": "REPORTED", "descriptive": True, "rule": "DR-5 R5.7 RQ3", "by_load": by_load}


def emp_pmf_support(emp: EmpiricalLengthPmf, scenario: Any) -> dict[str, Any] | None:
    """The pre-check of a run's attempt list before any simulation (record 2 §4.2; Q32 b points 1-2: no
    fallback is signed): None when M3-empPMF can draw N for every simulated attempt, else the first
    reason, the number of attempts it cannot draw for and their count per case (``EMP_PMF_LIMIT_KINDS``)."""
    atts = (*scenario.measurement_attempts,
            *(scenario.warmup_attempts if scenario.initial_condition == "FROZEN_WARMUP_PREFIX_MIN" else ()))
    first: str | None = None
    kinds: dict[str, int] = {}
    for att in atts:
        if str(att.generation_mode) == "FIXED_LENGTH":
            continue
        kind = why = None
        if int(att.output_max_tokens) > emp.cap_m:
            kind, why = "M_ABOVE_TRAIN_CAP", f"cap M={att.output_max_tokens} exceeds the TRAIN cap {emp.cap_m}"
        else:
            try:
                b = l_bin_of(int(att.input_tokens))
            except EmpPmfUnsupportedError as exc:
                kind, why = "OUTSIDE_EVERY_L_BIN", str(exc)
            else:
                if b not in emp.pmf_by_l_bin:
                    kind, why = "L_BIN_WITHOUT_TRAIN_ROWS", f"no TRAIN rows in L_bin {b}"
        if kind is not None:
            kinds[kind] = kinds.get(kind, 0) + 1
            first = first or f"attempt {att.request_id}: {why}"
    if first is None:
        return None
    return {"reason": first, "n_attempts": sum(kinds.values()), "reasons_by_kind": dict(sorted(kinds.items()))}


def fallback_rows_block(selection: Mapping[str, int], final: Mapping[str, int]) -> dict[str, Any]:
    """b4 record §8 point 4: rows that fell back from b4, SELECTION (frozen) and FINAL; flagged if any."""
    sel = {str(k): int(v) for k, v in selection.items()}
    fin = {str(k): int(v) for k, v in final.items()}
    return {"selection": sel, "final": fin, "flagged": any(sel.values()) or any(fin.values()),
            "record": "b4 record 2026-12-04 §8 point 4"}


def crps_block_v4(manifest: Any, bundles: Sequence[Mapping[str, Any]], cell_of: Mapping[str, str]) -> dict[str, Any]:
    """Fig. 5a (A-1; DR-1 RQ1): CRPS of S on FINAL admission records for the winner online, the winner
    oracle and B0 online. Online scores use the b3 subsample (<= 500 hash-ranked rows per run); the oracle
    uses every completed row (b3 §5). Routine and fallback counts per b4 §8.4."""
    from analysis.main.probability_scores import (
        CRPS_ROUTINE_FALLBACK,
        crps_subsample_block,
        crps_subsample_request_ids,
    )
    from analysis.main.service_model import score_service_observation

    win, b0, lm = manifest.service_model, manifest.baseline_service_model, manifest.length_model
    policy = manifest.freeze_context.crps_policy
    impl = manifest.selection_report.crps_implementation_version
    vals: dict[str, dict[str, list[float]]] = {"winner_online": {}, "winner_oracle": {}, "b0_online": {}}
    elig_online: dict[str, int] = {}
    elig_oracle: dict[str, int] = {}
    routines: dict[str, dict[str, int]] = {"winner": {}, "b0": {}}
    for bundle in sorted(bundles, key=lambda b: str(b["run_id"])):
        rid = str(bundle["run_id"])
        rows = []
        for rec in bundle.get("records", ()):
            if rec.get("completed") is not True or rec.get("c_adm") is None or rec.get("service_s") is None:
                continue
            if not float(rec["service_s"]) > 0.0:
                continue
            rows.append({"input_tokens": rec["input_tokens"], "task_class": rec.get("task_class", "SYNTHETIC_RETRIEVAL"),
                         "generation_mode": rec.get("generation_mode", "NATURAL_EOS"), "c_adm": rec["c_adm"],
                         "q_adm": rec.get("q_adm") or 0, "output_tokens": rec.get("output_tokens"),
                         "output_max_tokens": rec["output_max_tokens"], "service_s": rec["service_s"],
                         "rho_target": bundle.get("rho_target"), "request_id": rec["request_id"]})
        keep = crps_subsample_request_ids(rid, [r["request_id"] for r in rows])
        online = [r for r in rows if keep is None or r["request_id"] in keep]
        oracle = [r for r in rows if r["output_tokens"] is not None]
        elig_online[rid], elig_oracle[rid] = len(rows), len(oracle)
        vals["winner_oracle"][rid] = [score_service_observation(win, r, length_model=None, policy=policy).value_s
                                      for r in oracle]
        for role, model, key in (("winner_online", win, "winner"), ("b0_online", b0, "b0")):
            if model is None:
                continue
            out = []
            for r in online:
                res = score_service_observation(model, r, length_model=lm, policy=policy, crps_implementation=impl)
                out.append(res.value_s)
                routines[key][res.routine_id] = routines[key].get(res.routine_id, 0) + 1
            vals[role][rid] = out

    def block(role: str, runs: Sequence[str], label: str) -> dict[str, Any] | None:
        by_run = {r: vals[role][r] for r in runs if vals[role].get(r)}
        if not by_run:
            return None
        elig = elig_oracle if role == "winner_oracle" else elig_online
        return crps_subsample_block(by_run, {r: elig[r] for r in by_run}, {r: elig[r] for r in by_run}, label=label)

    runs = sorted(elig_online)
    by_cell: dict[str, Any] = {}
    for cell in sorted(set(cell_of.values())):
        cr = [r for r in runs if cell_of[r] == cell]
        by_cell[cell] = {role: block(role, cr, f"final-v4|{cell}|{role}") for role in vals}
    return _jsonable({
        "descriptive": True,
        "winner_family": manifest.winning_family,
        "b0_family": None if b0 is None else b0.family,
        "crps_implementation": impl,
        # reviewer ruling 2026-12-08 Q33 (e): E6 is descriptive (DR-5 §7) and reuses E3's requests (DR-4 note
        # 2026-11-15), so the pooled figure pools E3 runs only; E6 is reported per cell only
        "pooled_scope": "E3",
        "pooled": {role: block(role, [r for r in runs if cell_of[r].startswith("E3:")], f"final-v4|E3|{role}")
                   for role in vals},
        "by_cell": by_cell,
        "routine_counts": routines,
        "final_fallback_rows": {
            manifest.winning_family: routines["winner"].get(CRPS_ROUTINE_FALLBACK, 0),
            **({} if b0 is None else {b0.family: routines["b0"].get(CRPS_ROUTINE_FALLBACK, 0)}),
        },
    })


def _mu_of_block(block: Mapping[str, Any]) -> tuple[float, ...] | None:
    used = block["mu_hat_used"]
    return None if any(u is None for u in used) else tuple(float(u) for u in used)


def _rates(model: str, mu: Sequence[float]) -> tuple[float, ...]:
    from analysis.main.queue_models import l1_const_rates

    return tuple(mu) if model == "L1" else l1_const_rates(float(mu[-1]), len(mu))


def stationary_curves_v4(mu: Sequence[float] | None, lambda_cap_rps: float | None,
                         quantiles_ms: Mapping[str, float]) -> dict[str, Any]:
    """A-1 Fig. 3 (descriptive): stationary P(T <= d) of L1 and L1-const against lambda = rho_nom *
    lambda_cap, for d at the DEADLINE-CAL q0.50, q0.90, q0.95 (signed). Verdicts come from the
    finite-window predictions (``rq2_cells``), drawn as markers."""
    from analysis.main.queue_models import lps_sojourn_cdf

    d_s = {label: float(quantiles_ms[label]) / 1000.0 for label in STATIONARY_D_LABELS}
    if mu is None or lambda_cap_rps is None:
        return {"status": "NOT_COMPUTED", "descriptive": True, "d_s": d_s,
                "reason": "mu_hat(c) or lambda_cap not estimated for every c"}
    curves: dict[str, list[dict[str, Any]]] = {}
    for model in ("L1", "L1-const"):
        rates = _rates(model, mu)
        pts = []
        for rho in STATIONARY_RHO_GRID:
            lam = rho * float(lambda_cap_rps)
            if lam >= rates[-1]:
                continue
            cdf = lps_sojourn_cdf(tuple(d_s.values()), lam, rates).cdf
            pts.append({"rho_nom": rho, "lambda_rps": lam, "p_on_time": dict(zip(d_s, cdf, strict=True))})
        curves[model] = pts
    return _jsonable({"status": "COMPUTED", "descriptive": True, "d_s": d_s, "lambda_cap_rps": lambda_cap_rps,
                      "curves": curves})


def lambda_max_v4(cells: Mapping[str, Any], mu: Sequence[float] | None, rate_by_cell: Mapping[str, float],
                  d0_s: float) -> dict[str, Any]:
    """DR-5 R5.8 (descriptive): lambda_max(d0, P*) for P* = 0.80 and 0.90 by bisection on the stationary
    model of L1 / L1-const, inside the range of loads where that model's P(T <= d0) verdict is PASS: the
    contiguous E3 loads from the lowest PASS load (lambda = the cell's planned rate)."""
    from analysis.main.evaluation_v4 import lambda_max
    from analysis.main.queue_models import lps_sojourn_cdf

    out: dict[str, Any] = {}
    for model in ("L1", "L1-const"):
        keys = [f"{p:.2f}" for p in LAMBDA_MAX_P_STARS]
        if mu is None:
            out[model] = {k: {"status": NOT_EVALUATED, "lambda_max_rps": None, "reason": "no mu_hat"} for k in keys}
            continue
        e3 = [f"E3:{x:.2f}" for x in E3_LOADS_V4]
        passing = [c for c in e3 if _simulated(cells, c, model)
                   and cells[c][model]["metrics"]["deadline"]["verdict"] == "PASS"]
        if not passing:
            out[model] = {k: {"status": "NO_PASS_LOAD", "lambda_max_rps": None} for k in keys}
            continue
        start = e3.index(passing[0])
        span = []
        for c in e3[start:]:
            if c not in passing:
                break
            span.append(c)
        lo, hi = rate_by_cell[span[0]], rate_by_cell[span[-1]]
        rates = _rates(model, mu)
        out[model] = {}
        for p_star, key in zip(LAMBDA_MAX_P_STARS, keys, strict=True):
            base = {"pass_loads": span, "range_rps": [lo, hi]}
            if hi >= rates[-1]:
                out[model][key] = {**base, "status": "NO_STATIONARY_SOLUTION", "lambda_max_rps": None}
            elif lo == hi:
                p = lps_sojourn_cdf((d0_s,), lo, rates).cdf[0]
                ok = p >= p_star
                out[model][key] = {**base, "d0_s": d0_s, "p_star": p_star, "descriptive": True,
                                   "status": "AT_UPPER_END_OF_RANGE" if ok else "TARGET_NOT_MET_IN_RANGE",
                                   "lambda_max_rps": lo if ok else None}
            else:
                out[model][key] = {**base, **lambda_max(d0_s, p_star, rates, lam_low=lo, lam_high=hi)}
    return _jsonable(out)


def final_lambda_cap_v4(bundles_by_run: Mapping[str, Mapping[str, Any]], *,
                        dev_lambda_cap_rps: float | None) -> dict[str, Any]:
    """Reviewer ruling 2026-12-08 Q33 (d): the lambda-hat_cap of the Fig. 3 axis is exactly the one the FINAL
    runs' ``planned_rate_rps`` used. A FINAL open-loop run's rate is ``rho_nominal * capacities_rps[model]`` of
    the FINAL scenario freeze (``freeze_rates_and_deadlines``; adapter C5), whose capacity file is copied from
    DEV (I5 ``copy-calibration``); the v4 block's ``lambda_cap_rps`` is DEV's ``capacity-<model>.json`` read
    at the DEV fit. When every run's rate is exactly ``rho * dev`` the DEV value is the FINAL one; otherwise
    the axis takes the FINAL value recovered as rate / rho, which must be one value for every run."""
    rows = [(rid, float(b["rho_target"]), float(b["planned_rate_rps"])) for rid, b in sorted(bundles_by_run.items())
            if b.get("rho_target") is not None and b.get("planned_rate_rps") is not None]
    if not rows:
        raise ValueError("no FINAL run carries rho_target and planned_rate_rps: lambda-hat_cap of FINAL unknown")
    ratios = [rate / rho for _, rho, rate in rows]
    if max(ratios) - min(ratios) > 1e-9 * max(ratios):
        raise ValueError("the FINAL runs do not share one lambda-hat_cap (planned_rate_rps / rho_target differ: "
                         f"{min(ratios)!r} .. {max(ratios)!r})")
    equal = dev_lambda_cap_rps is not None and all(rho * float(dev_lambda_cap_rps) == rate for _, rho, rate in rows)
    return {"lambda_cap_rps": float(dev_lambda_cap_rps) if equal else math.fsum(ratios) / len(ratios),
            "dev_lambda_cap_rps": None if dev_lambda_cap_rps is None else float(dev_lambda_cap_rps),
            "equal_to_dev": bool(equal), "n_runs": len(rows),
            "source": "FINAL planned_rate_rps / rho_target (scenario freeze capacities_rps of the FINAL campaign)",
            "record": "reviewer ruling 2026-12-08 Q33 (d)"}


class FinalRunCompletenessError(ValueError):
    """The FINAL-opening tool refuses to score (reviewer ruling 2026-12-08 Q33 g)."""


def final_schedule_runs_v4(manifest: Any) -> dict[str, str]:
    """The frozen FINAL schedule of a v4 manifest: run id -> schedule SHA-256 (``freeze_v4``)."""
    from analysis.main import service_model as sm

    pol = manifest.freeze_context.evaluation_policy
    return dict(sm.QueuePolicy.from_payload(pol["queue_policy"]).final_schedule_sha256_by_run)


LEDGER_COMPLETE: Final = "COMPLETE"  # RunStatus.COMPLETE of the campaign ledger (the ruling's "COMPLETED")


def final_run_completeness_v4(
    manifest: Any, bundles: Sequence[Mapping[str, Any]], *, campaign_dir: Path, expected_ledger_sha256: str,
) -> dict[str, Any]:
    """Reviewer ruling 2026-12-08 Q33 (g), at the FINAL-opening tool, before scoring:

    1. ``frozen_final_runs_not_given`` (frozen FINAL schedule minus the given bundles) must equal exactly the
       frozen runs the exported campaign ledger (``manifest/campaign-ledger.json``, the file whose SHA-256 the
       sealed gate and ``final_bundles`` recorded, ``expected_ledger_sha256``) records as not COMPLETE; the
       ledger must hold every frozen run and no other FINAL run of the model; the result gives each missing
       run's ledger status and loss reason;
    2. a bundle outside the frozen FINAL schedule (run id not frozen, or schedule SHA-256 not the frozen one)
       is refused.
    Reads the ledger only (run statuses), never a FINAL bundle file."""
    import hashlib

    from analysis.main.evaluate import canonical_schedule_rows_sha256

    frozen = final_schedule_runs_v4(manifest)
    model_id = str(manifest.freeze_context.evaluation_policy["deadline_source"]["model_id"])
    given: set[str] = set()
    for b in bundles:
        rid = str(b.get("run_id"))
        if rid not in frozen:
            raise FinalRunCompletenessError(f"FINAL bundle {rid!r} is not in the frozen FINAL schedule")
        sched = b.get("planned_schedule")
        if not isinstance(sched, (list, tuple)) or canonical_schedule_rows_sha256(sched) != frozen[rid]:
            raise FinalRunCompletenessError(f"FINAL bundle {rid!r}: planned schedule differs from the frozen schedule")
        given.add(rid)
    path = Path(campaign_dir) / "manifest" / "campaign-ledger.json"
    raw = path.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    if sha != expected_ledger_sha256:
        raise FinalRunCompletenessError(f"campaign ledger SHA-256 {sha} is not the opened one ({expected_ledger_sha256})")
    runs = json.loads(raw).get("runs")
    if not isinstance(runs, Mapping):
        raise FinalRunCompletenessError("campaign ledger has no runs mapping")
    absent = sorted(set(frozen) - set(runs))
    if absent:
        raise FinalRunCompletenessError(f"the campaign ledger does not hold frozen FINAL runs {absent[:5]}")
    foreign = sorted(rid for rid, e in runs.items() if isinstance(e, Mapping) and str(e.get("split")) == "FINAL"
                     and str(e.get("model_id")) == model_id and rid not in frozen)
    if foreign:
        raise FinalRunCompletenessError(f"the campaign ledger holds FINAL runs of {model_id} outside the frozen "
                                        f"schedule: {foreign[:5]}")
    not_complete = {rid for rid in frozen if runs[rid].get("status") != LEDGER_COMPLETE}
    not_given = set(frozen) - given
    if not_given != not_complete:
        raise FinalRunCompletenessError(
            "frozen_final_runs_not_given differs from the ledger's non-COMPLETE runs: not given but COMPLETE "
            f"{sorted(not_given - not_complete)[:5]}, given but not COMPLETE {sorted(not_complete - not_given)[:5]}")
    return _jsonable({
        "status": "CONSISTENT", "ledger_sha256": sha, "rule": "reviewer ruling 2026-12-08 Q33 (g)",
        "runs_not_given": {rid: {"ledger_status": runs[rid].get("status"), "loss_reason": runs[rid].get("reason")}
                           for rid in sorted(not_given)},
    })


def score_final_v4(
    manifest: Any, bundles: Sequence[Mapping[str, Any]], *, campaign_dir: Path, expected_ledger_sha256: str,
    **evaluate_kwargs: Any,
) -> dict[str, Any]:
    """The scoring step of the FINAL-opening tool (Plan D Task 11's ``evaluate`` calls this, not
    ``evaluate_final_v4`` directly): ``final_run_completeness_v4`` first, refusing before any scoring, then
    ``evaluate_final_v4``; the report carries the completeness block (reviewer ruling 2026-12-08 Q33 g)."""
    completeness = final_run_completeness_v4(manifest, bundles, campaign_dir=campaign_dir,
                                              expected_ledger_sha256=expected_ledger_sha256)
    rep = evaluate_final_v4(manifest, bundles, **evaluate_kwargs)
    if list(rep["frozen_final_runs_not_given"]) != sorted(completeness["runs_not_given"]):
        raise FinalRunCompletenessError("the report's frozen_final_runs_not_given differs from the checked set")
    rep["final_run_completeness"] = completeness
    return rep


def _g5_of_receipt(receipt: Mapping[str, Any], manifest: Any) -> dict[str, Any]:
    from analysis.main.service_model import MODEL_FREEZE_RECEIPT_SCHEMA_V2

    if not isinstance(receipt, Mapping) or receipt.get("manifest_payload_sha256") != manifest.manifest_sha256:
        raise ValueError("freeze_receipt is not the verified receipt of this manifest (manifest_payload_sha256)")
    if receipt.get("schema_version") != MODEL_FREEZE_RECEIPT_SCHEMA_V2 or not isinstance(
            receipt.get("g5_diagnostic"), Mapping):
        raise ValueError("freeze_receipt must be a v2 receipt with its g5_diagnostic block (Q7, Q26 (a))")
    return dict(receipt["g5_diagnostic"])


def _check_deadlines(bundle: Mapping[str, Any], deadlines: tuple[float, ...]) -> None:
    raw = bundle.get("Deadlines", bundle.get("deadlines"))
    if not isinstance(raw, (list, tuple)) or tuple(float(d) for d in raw) != deadlines:
        raise ValueError(f"FINAL bundle {bundle.get('run_id')!r}: Deadlines {raw!r} are not the frozen "
                         f"deadlines_s {list(deadlines)}")


def _predictions_of_run(
    scenario: Any, manifest: Any, policy: Any, *, models: Sequence[str], mu: Sequence[float] | None,
    deadlines_s: Sequence[float], d0_s: float, timeout_s: float, emp_pmf: EmpiricalLengthPmf | None,
    emp_pmf_reason: str | None = None,
) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for model in models:
        if model not in L1_MODELS and manifest.service_model is None:  # F6 / F7: no kernel, no M3
            m3 = v4_block(manifest)[M3_STATUS_KEY]
            out[model] = {"status": m3["status"], "reason": m3["reason"]}
            continue
        if model in L1_MODELS and mu is None:
            out[model] = {"status": NOT_EVALUATED_NO_MU_HAT,
                          "reason": "mu_hat(c) is not estimated for every c (v4 block mu_hat_used has nulls)"}
            continue
        if model == "M3-empPMF":
            if emp_pmf is None:
                out[model] = {"status": NOT_EVALUATED, "reason": emp_pmf_reason or "no emp_pmf given"}
                continue
            limits = emp_pmf_support(emp_pmf, scenario)  # Q32 (b) point 2: before simulating
            if limits is not None:
                out[model] = {"status": NOT_EVALUATED, "reason": limits["reason"],
                              "n_attempts_without_prediction": limits["n_attempts"],
                              "reasons_by_kind": limits["reasons_by_kind"]}
                continue
            try:
                p = _predict(scenario, manifest, policy, model=model, mu=mu, deadlines_s=deadlines_s,
                             timeout_s=timeout_s, emp_pmf=emp_pmf)
            except EmpPmfUnsupportedError as exc:  # Q32 (b) point 1: this type only
                out[model] = {"status": NOT_EVALUATED, "reason": f"raised while simulating: {exc}"}
                continue
        else:
            p = _predict(scenario, manifest, policy, model=model, mu=mu, deadlines_s=deadlines_s, timeout_s=timeout_s,
                         emp_pmf=emp_pmf)
        if p.status == "SIMULATED":
            from analysis.main.evaluation_v4 import prediction_summary

            out[model] = {"status": "SIMULATED", "summary": prediction_summary(p, d0_s),
                          "replications": int(p.replications)}
            if model == "M3-oracle":  # Q32 (c) point 2
                out[model]["oracle_fallback_attempts"] = int(p.diagnostics["oracle_fallback_attempts"])
        else:
            out[model] = {"status": ladder_status_v4(p.status), "reason": p.reason}
    return out


def _split_available(per_run: Mapping[str, Any], runs: Sequence[str], models: Sequence[str]
                     ) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    available: dict[str, dict[str, Any]] = {}
    unavailable: dict[str, dict[str, Any]] = {}
    for model in models:
        bad = {r: per_run[r]["predicted"][model] for r in runs if per_run[r]["predicted"][model]["status"] != "SIMULATED"}
        if bad:
            first = bad[min(bad)]
            unavailable[model] = {"status": first["status"], "reason": first.get("reason"),
                                  "runs_without_prediction": {r: b["status"] for r, b in sorted(bad.items())}}
        else:
            available[model] = {r: per_run[r]["predicted"][model]["summary"] for r in runs}
    return available, unavailable


def _e6_contrast_v4(bundle_by_run: Mapping[str, Mapping[str, Any]], cell_of: Mapping[str, str],
                    deadlines: Sequence[float], d0_s: float, timeout_s: float,
                    policy: UncertaintyPolicy) -> dict[str, Any]:
    """DR-4 R4.9b (descriptive): E6 against the same seed's E3 run at 0.75 cut to its first 2 000
    requests by arrival index."""
    from analysis.main.evaluation_v4 import e6_contrast, first_n_by_arrival_index, measured_summary

    e6 = {_seed_of_run(r): r for r, c in cell_of.items() if c == E6_CELL}
    e3 = {_seed_of_run(r): r for r, c in cell_of.items() if c == "E3:0.75"}
    seeds = sorted(set(e6) & set(e3))
    if not seeds:
        return {"status": NOT_EVALUATED, "reason": "no E6 run with an E3:0.75 run of the same seed"}

    def cut(bundle: Mapping[str, Any]) -> dict[str, Any]:
        meas = [s for s in bundle["planned_schedule"] if str(s.get("phase", "MEASUREMENT")) == "MEASUREMENT"]
        first = first_n_by_arrival_index(meas, 2000)
        ids = {str(s["request_id"]) for s in first}
        return {**bundle, "planned_schedule": list(first),
                "records": [r for r in bundle.get("records", ()) if str(r["request_id"]) in ids]}

    def summ(b: Mapping[str, Any]) -> dict[str, object]:
        return measured_summary(measured_run(b, deadlines_s=deadlines, timeout_s=timeout_s), d0_s)

    out = e6_contrast({str(s): summ(bundle_by_run[e6[s]]) for s in seeds},
                      {str(s): summ(cut(bundle_by_run[e3[s]])) for s in seeds}, policy=policy)
    out["seeds"] = seeds
    out["unpaired_runs"] = sorted([e6[s] for s in set(e6) - set(seeds)] + [e3[s] for s in set(e3) - set(seeds)])
    return _jsonable({"status": "EVALUATED", **out})


def evaluate_final_v4(
    manifest: Any,
    bundles: Sequence[Mapping[str, Any]],
    *,
    expected_manifest_sha256: str,
    freeze_receipt: Mapping[str, Any],
    emp_pmf: EmpiricalLengthPmf | None = None,
    s7_inputs: Mapping[str, Any] | None = None,
    m8_inputs: Mapping[str, Any] | None = None,
    timeout_s: float = REQUEST_TIMEOUT_S,
    emp_pmf_record: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """The 7B FINAL evaluation of campaign v4 (Plan D Task 10): ``paper1-final-evaluation-report-v4``.

    Reviewer ruling 2026-12-08 Q32: ``emp_pmf_record`` is the freeze bundle's M3-empPMF side file
    (``read_emp_pmf_record``); M3-empPMF is evaluated only when the refitted ``emp_pmf`` has exactly its
    ``emp_pmf_sha256`` (d). The pre-check per run (b2), the dedicated exception (b1), the secondary
    comparison on exactly H2's runs (b3), ``oracle_fallback_attempts`` per run beside H2 (c2) and the
    kernel-call alignment limitation (c3) are in the report.

    Verifies the manifest against ``expected_manifest_sha256`` and its v4 block, takes the G5 status from
    the verified v2 ``freeze_receipt`` of that manifest, builds the cells ``E3:<rho>`` (Table 3) and
    ``E6:0.75`` (descriptive) from the E3 / E6 FINAL ``bundles`` and scores L1-const, L1, M3-online and
    M3-oracle per run (``predict_run``, the frozen queue policy; a ``*_rho`` kernel at each run's
    rho_target with the stored clamp). Every E3 verdict carries its bootstrap sensitivity block.
    Comparisons: H1, H1b, H2 (with the G5 label), H4, RQ3; the record 2 §4 decomposition with
    M3-empPMF (``emp_pmf`` from ``fit_emp_pmf_from_dev``, bound by ``train_split_sha256``) and its
    secondary comparison; CRPS (Fig. 5a), b4 fallback rows, stationary curves (Fig. 3), lambda_max, E6
    contrast, declarations, load notes, claims, S7 (``s7_inputs``: ``wald``, ``s6_ratio``,
    ``host_changed_run_ids``, ``batch_means``) and M8 (``m8_inputs``: ``inventory_by_request``,
    ``repeat_subset``), both reported only.
    """
    from analysis.main import service_model as sm
    from analysis.main.evaluate import build_queue_scenario
    from analysis.main.evaluation_v4 import build_report, measured_summary

    if not isinstance(manifest, sm.ModelManifest) or not manifest.frozen:
        raise sm.ManifestIntegrityError("evaluate_final_v4 requires a frozen ModelManifest")
    sm.verify_model_manifest(manifest, expected_manifest_sha256)
    block = v4_block(manifest)
    if REFIT_3B_BLOCK_KEY in block:
        raise ValueError("evaluate_final_v4 evaluates the 7B manifest; the 3B (E5) manifest goes to evaluate_e5_v4")
    g5 = _g5_of_receipt(freeze_receipt, manifest)
    pol = manifest.freeze_context.evaluation_policy
    qp = sm.QueuePolicy.from_payload(pol["queue_policy"])
    upol = UncertaintyPolicy.from_payload(pol["uncertainty_policy"])
    deadlines = tuple(float(d) for d in pol["deadlines_s"])
    d0 = float(block["d0_s"])
    model_id = str(pol["deadline_source"]["model_id"])
    mu = _mu_of_block(block)
    wp5 = str(block["wp5_status"]["status"])
    no_kernel = manifest.service_model is None  # F6 (reviewer ruling 2026-12-08 Q30): no M3 frozen
    nk_reasons = block.get(M3_STATUS_KEY, {}).get("not_evaluated", {})
    # Q32 (d): the refitted empPMF must have the digest written at the 7B freeze
    emp_check: str
    if emp_pmf is None:
        emp_check = "no emp_pmf given (fit_emp_pmf_from_dev)"
    elif emp_pmf_record is None:
        emp_check = "no M3-empPMF freeze record (emp-pmf-v4.json written at the 7B freeze; Q32 d)"
    else:
        rec = _validate_emp_pmf_record(emp_pmf_record)
        if rec["status"] != "FITTED":
            emp_check = rec["reason"]
        elif rec["emp_pmf_sha256"] != emp_pmf.sha256:
            emp_check = (f"the empPMF refitted at FINAL (SHA-256 {emp_pmf.sha256}) differs from the one fitted at "
                         f"the 7B freeze ({rec['emp_pmf_sha256']}); Q32 (d)")
        else:
            emp_check = "MATCHED"
    emp_used = emp_pmf if emp_check == "MATCHED" else None

    bundle_by_run: dict[str, Mapping[str, Any]] = {}
    cell_of: dict[str, str] = {}
    for b in bundles:
        rid = str(b.get("run_id"))
        if rid in bundle_by_run:
            raise ValueError(f"Duplicate run_id {rid!r} in FINAL bundles")
        if b.get("split") != "FINAL" or str(b.get("model_id")) != model_id:
            raise ValueError(f"FINAL bundle {rid!r}: split {b.get('split')!r} / model {b.get('model_id')!r} is not "
                             f"FINAL / {model_id}")
        if str(b.get("stage")) not in ("E3", "E6"):
            raise ValueError(f"FINAL bundle {rid!r}: stage {b.get('stage')!r}; E5 is evaluated by evaluate_e5_v4")
        if b.get("transfer_mode") not in (None, "NOT_APPLICABLE"):
            raise ValueError(f"FINAL bundle {rid!r}: transfer_mode {b.get('transfer_mode')!r} on a 7B run")
        _check_deadlines(b, deadlines)
        cell_of[rid] = _cell_key_of(b)
        bundle_by_run[rid] = b

    per_run: dict[str, Any] = {}
    scen: dict[str, Any] = {}
    for rid in sorted(bundle_by_run):
        b, cell = bundle_by_run[rid], cell_of[rid]
        sc = oracle_scenario(build_queue_scenario(b, queue_policy=qp), b)
        scen[rid] = sc
        meas = measured_run(b, deadlines_s=deadlines, timeout_s=timeout_s)
        models = (*MODELS_V4, *(DIAGNOSTIC_MODELS_V4 if cell in DECOMPOSITION_CELLS else ()))
        per_run[rid] = {"cell": cell, "seed": _seed_of_run(rid), "measured": meas,
                        "measured_summary": measured_summary(meas, d0),
                        "predicted": _predictions_of_run(sc, manifest, qp, models=models, mu=mu, deadlines_s=deadlines,
                                                         d0_s=d0, timeout_s=timeout_s, emp_pmf=emp_used,
                                                         emp_pmf_reason=None if emp_used is not None else emp_check)}

    runs_by_cell: dict[str, list[str]] = {}
    for rid, cell in sorted(cell_of.items()):
        runs_by_cell.setdefault(cell, []).append(rid)
    cells: dict[str, Any] = {}
    for cell in sorted(runs_by_cell, key=lambda c: (c.split(":")[0], float(c.split(":")[1]))):
        runs = runs_by_cell[cell]
        available, unavailable = _split_available(per_run, runs, MODELS_V4)
        scored = score_cell_v4(cell, {r: bundle_by_run[r] for r in runs},
                               {r: per_run[r]["measured_summary"] for r in runs}, available, d0_s=d0, policy=upol,
                               unavailable=unavailable, descriptive=cell == E6_CELL, timeout_s=timeout_s)
        ordered = {m: scored[m] for m in MODELS_V4}
        for m in M3_MODELS:  # record 2 §1.4: the G5 status beside every M3 row
            ordered[m]["g5_label"] = g5.get("table3_g5_status")
        cells[cell] = ordered

    e3_cells = {c: v for c, v in cells.items() if c.startswith("E3:")}
    h4_diffs = {c: _abs_diff(_errors(cells, c, "L1", "mean"), _errors(cells, c, "L1-const", "mean"))
                for c in H1_H4_CELLS if _simulated(cells, c, "L1") and _simulated(cells, c, "L1-const")}
    h4 = h4_v4(h4_diffs, policy=upol)
    h4["deadline_descriptive"] = {
        c: _difference(_abs_diff(_errors(cells, c, "L1", "deadline"), _errors(cells, c, "L1-const", "deadline")), upol)
        for c in e3_cells if _simulated(cells, c, "L1") and _simulated(cells, c, "L1-const")}
    h2_diffs = {c: _abs_diff(_errors(cells, c, "M3-online", "p99"), _errors(cells, c, "M3-oracle", "p99"))
                for c in DECOMPOSITION_CELLS if _simulated(cells, c, "M3-online") and _simulated(cells, c, "M3-oracle")}
    fallback_by_run = {r: body["predicted"]["M3-oracle"].get("oracle_fallback_attempts")
                       for r, body in sorted(per_run.items())}
    comparisons = {
        "H1": h1_v4(cells),
        "H1b": h1b_check_v4(cells, block["h1b"]),
        "H2": ({"rule": H2_RULE, "status": NOT_EVALUATED, "reason": nk_reasons["H2"], "verdict_text": None,
                "g5_label": g5.get("table3_g5_status"), "g5_outcome": g5.get("outcome")} if no_kernel
               else h2_v4(h2_diffs, wp5_status=wp5, g5=g5, policy=upol)),
        "H4": h4,
        "RQ3": ({"status": NOT_EVALUATED, "reason": nk_reasons["RQ3"]} if no_kernel
                else rq3_v4(cells, wp5_status=wp5, policy=upol)),
    }
    # Q32 (c) point 2: M3-oracle attempts drawn as M3-online (no realised N), beside H2 when non-zero
    h2_fallback = {c: {r: fallback_by_run[r] for r in runs_by_cell.get(c, ()) if fallback_by_run.get(r)}
                   for c in DECOMPOSITION_CELLS}
    h2_fallback = {c: v for c, v in h2_fallback.items() if v}
    comparisons["H2"]["oracle_fallback_note"] = None if not h2_fallback else {
        "runs": {r: n for v in h2_fallback.values() for r, n in sorted(v.items())},
        "text": "M3-oracle drew N as M3-online for attempts without a realised N (DR-2 R4.5) in "
                + "; ".join(f"{c}: {sum(v.values())} attempt(s) in {len(v)} run(s)" for c, v in sorted(h2_fallback.items()))}

    # record 2 §4: the decomposition per FINAL run at 0.85 / 0.92 and the secondary comparison
    decomposition: dict[str, Any] = {"role": "record 2 of 2026-12-07 §4: diagnostic; M3-empPMF has no verdict "
                                             "and no Table 3 column", "by_load": {}, "secondary_e_cond": {}}
    decomposition["emp_pmf"] = {
        "record_check": emp_check,
        "emp_pmf_sha256": None if emp_pmf is None else emp_pmf.sha256,
        "n_rows_by_l_bin": None if emp_pmf is None else {str(b): n for b, n in sorted(emp_pmf.n_rows_by_l_bin.items())},
        "record": "reviewer ruling 2026-12-08 Q32 (b), (d): no new threshold"}
    if no_kernel:
        decomposition.update(status=NOT_EVALUATED, reason=nk_reasons["e_spec_e_cond"])
    elif wp5 != "FROZEN_WP5" or emp_used is None:
        decomposition.update(status=NOT_EVALUATED, reason="WP5 not frozen on TSV" if wp5 != "FROZEN_WP5"
                             else emp_check)
    else:
        from analysis.main.evaluation_v4 import paired_difference

        statuses = []
        for cell in DECOMPOSITION_CELLS:
            runs = runs_by_cell.get(cell)
            if not runs:
                continue
            available, unavailable = _split_available(per_run, runs, DECOMPOSITION_MODELS)
            h2_runs = sorted(h2_diffs.get(cell) or ())
            if unavailable:
                missing = {r: per_run[r]["predicted"][m].get("reason") or per_run[r]["predicted"][m]["status"]
                           for m in unavailable for r in unavailable[m]["runs_without_prediction"]}
                decomposition["by_load"][cell] = {"status": NOT_EVALUATED, "runs_not_evaluated": missing}
                # Q32 (b) point 3: exactly H2's runs at this load, never a subset
                decomposition["secondary_e_cond"][cell] = {
                    "status": NOT_EVALUATED, "run_set": h2_runs, "verdict": None, "role": SECONDARY_ROLE,
                    "reason": (f"runs of H2's set at {cell} without a prediction: {sorted(missing)}; the comparison "
                               "uses exactly H2's runs, never a subset (reviewer ruling 2026-12-08 Q32 b)")}
                statuses.append(NOT_EVALUATED)
                continue
            if sorted(runs) != h2_runs:
                raise ValueError(f"the decomposition at {cell} is not on H2's run set")
            measured = {r: per_run[r]["measured_summary"] for r in runs}
            body = h2_decomposition_v4(cell, measured, available)
            decomposition["by_load"][cell] = {"status": "EVALUATED", **body}
            from analysis.main.evaluation_v4 import cell_errors

            emp_e = cell_errors(measured, available["M3-empPMF"], "p99")["errors_by_run"]
            orc_e = cell_errors(measured, available["M3-oracle"], "p99")["errors_by_run"]
            sec = paired_difference(emp_e, orc_e, absolute=True, policy=upol)
            decomposition["secondary_e_cond"][cell] = {
                **sec, "status": "EVALUATED", "run_set": h2_runs, "verdict": None, "role": SECONDARY_ROLE,
                "e_cond_positive": None if sec["ci95"] is None else sec["direction"] == "A_LARGER"}
            statuses.append("EVALUATED")
        decomposition["status"] = ("EVALUATED" if statuses and all(s == "EVALUATED" for s in statuses)
                                   else NOT_EVALUATED if not statuses or all(s == NOT_EVALUATED for s in statuses)
                                   else "PARTIAL")

    g5_pass = g5.get("outcome") == "PASS"
    claims = {"rule": CLAIM_RULE, "g5_outcome": g5.get("outcome"),
              "m3_adequate_regions": [c for c in e3_cells if g5_pass and _simulated(cells, c, "M3-online")
                                      and cells[c]["M3-online"]["adequate"] is True],
              "label": None if g5_pass else g5.get("table3_g5_status")}

    if no_kernel:  # Fig. 5a compares the winner (online, oracle) with B0; there is no winner
        crps = {"status": NOT_EVALUATED, "descriptive": True, "final_fallback_rows": {},
                "reason": f"{M3_NO_ELIGIBLE_KERNEL}: Fig. 5a scores the winning kernel against B0; {NO_KERNEL_REASON}"}
    else:
        crps = crps_block_v4(manifest, [bundle_by_run[r] for r in sorted(bundle_by_run)], cell_of)
    rate_by_cell = {c: math.fsum(float(bundle_by_run[r]["planned_rate_rps"]) for r in rs) / len(rs)
                    for c, rs in runs_by_cell.items()}
    quantiles = pol["deadline_source"]["deadline_quantiles_ms"]
    cap_final = final_lambda_cap_v4(bundle_by_run, dev_lambda_cap_rps=block["lambda_cap_rps"])  # Q33 (d)
    model_train_loads = TRAIN_LOADS_BY_MODEL.get(model_id, ())
    clamp = None if no_kernel else manifest.service_model.rho_nom_clamp
    load_notes = {c: {"coincides_with_train_load": any(abs(float(c.split(":")[1]) - x) <= 1e-9 for x in model_train_loads),
                      "rho_nom_clamp": None if clamp is None else list(clamp),
                      "note": "record 1 of 2026-12-07 §5b, §5e: inside the model's TRAIN load range; the manuscript "
                              f"states the FINAL loads that coincide with TRAIN loads ({model_id}: "
                              f"{', '.join(f'{x:.2f}' for x in model_train_loads)})"}
                  for c in e3_cells}

    if s7_inputs is None:
        s7_block: dict[str, Any] = {"status": "NOT_COMPUTED", "reason": "no S7 inputs given (Wald interval of "
                                    "mu_hat(16), S6 ratio; sample-size record §5 S7)"}
    elif any(c not in cells for c in DECOMPOSITION_CELLS):
        s7_block = {"status": "NOT_COMPUTED", "reason": f"S7 cells {list(DECOMPOSITION_CELLS)} are not all evaluated"}
    else:
        s7_models = [m for m in MODELS_V4 if all(_simulated(cells, c, m) for c in DECOMPOSITION_CELLS)]
        s7_measured = {c: {r: per_run[r]["measured_summary"] for r in runs_by_cell[c]} for c in DECOMPOSITION_CELLS}
        primary = {c: {m: {met: cells[c][m]["metrics"][met]["verdict"] for met in ("mean", "p95", "p99", "deadline")}
                       for m in s7_models} for c in DECOMPOSITION_CELLS}

        def s7_predict(f: float) -> dict[str, Any]:
            from analysis.main.evaluation_v4 import prediction_summary

            out: dict[str, Any] = {}
            for c in DECOMPOSITION_CELLS:
                out[c] = {}
                for m in s7_models:
                    if f == 1.0:
                        out[c][m] = {r: per_run[r]["predicted"][m]["summary"] for r in runs_by_cell[c]}
                        continue
                    out[c][m] = {}
                    for r in runs_by_cell[c]:
                        p = _predict(scen[r], manifest, qp, model=m, mu=mu, deadlines_s=deadlines,
                                     timeout_s=timeout_s, emp_pmf=None, speed_factor=f)
                        out[c][m][r] = prediction_summary(p, d0)
            return out

        s7_block = s7_block_v4(measured=s7_measured, predict=s7_predict, primary_verdicts=primary,
                               wald=s7_inputs["wald"], s6_ratio=s7_inputs.get("s6_ratio"),
                               host_changed_run_ids=s7_inputs.get("host_changed_run_ids", ()),
                               batch_means=s7_inputs.get("batch_means"), policy=upol)
    if m8_inputs is None:
        m8_block: dict[str, Any] = {"status": "NOT_COMPUTED", "reason": "no M8 inputs given (measurement inventory, "
                                    "FINAL repeat subset; DR-4 §4 M8)"}
    else:
        m8_block = m8_final_v4({r: list(b.get("records", ())) for r, b in sorted(bundle_by_run.items())},
                               inventory_by_request=m8_inputs["inventory_by_request"],
                               repeat_subset=m8_inputs["repeat_subset"],
                               load_by_run={r: float(bundle_by_run[r]["rho_target"]) for r, c in cell_of.items()
                                            if c.startswith("E3:")})

    rep = build_report(cells, d0_s=d0, d0_definition=str(block["d0_definition"]), comparisons=comparisons)
    rep.update({
        "manifest_sha256": manifest.manifest_sha256,
        "model_id": model_id,
        "wp5_status": dict(block["wp5_status"]),
        "g5": g5,
        "deadlines_s": list(deadlines),
        "runs_evaluated": sorted(bundle_by_run),
        "frozen_final_runs_not_given": sorted(set(qp.final_schedule_sha256_by_run) - set(bundle_by_run)),
        "per_run": per_run,
        "h2_decomposition": decomposition,
        "claims": claims,
        "crps": crps,
        "b4_fallback_rows_by_family": fallback_rows_block(block["b4_fallback_rows_by_family"],
                                                          crps["final_fallback_rows"]),
        "stationary_curves": {**stationary_curves_v4(mu, cap_final["lambda_cap_rps"], quantiles),
                              "lambda_cap_source": cap_final},
        "lambda_max": lambda_max_v4(cells, mu, rate_by_cell, d0),
        "e6_contrast": _e6_contrast_v4(bundle_by_run, cell_of, deadlines, d0, timeout_s, upol),
        "declarations": [{"id": i, "text": t, "record": DECLARATIONS_RECORD} for i, t in DECLARATIONS_V4],
        "load_notes": load_notes,
        "s7": s7_block,
        "m8_final": m8_block,
        "m3_status": (dict(block[M3_STATUS_KEY]) if no_kernel
                      else {"status": "FROZEN", "winning_family": manifest.winning_family}),
        "oracle_fallback_attempts_by_run": fallback_by_run,
        "limitations": {"M3_ORACLE_KERNEL_CALL_ALIGNMENT": ORACLE_ALIGNMENT_LIMITATION},
    })
    return _jsonable(rep)


def evaluate_e5_v4(
    manifest_7b: Any,
    manifest_3b: Any | None,
    bundles_e5: Sequence[Mapping[str, Any]],
    *,
    expected_sha256_7b: str,
    expected_sha256_3b: str | None,
    timeout_s: float = REQUEST_TIMEOUT_S,
) -> dict[str, Any]:
    """RQ4 / A-1 Table 4 (DR-2 R4.6): E5 FINAL-3B at 0.40 and 0.85, models L1 and M3-online.
    CALIBRATED (primary) uses the 3B models and mu-hat_3B; ZERO_SHOT the 7B models and mu-hat_7B; both
    the 3B deadline grid and d0 of ``manifest_3b``. The CALIBRATED provenance check of evaluate.py's v3
    path is, in v4, ``verify_carried_manifest``: the 3B manifest is the CARRIED_FROM_7B manifest of this
    7B parent; every E5 bundle is CALIBRATED (adapter v4). ``manifest_3b is None``: not evaluated (§6A.5)."""
    from analysis.main import service_model as sm
    from analysis.main.evaluate import build_queue_scenario
    from analysis.main.evaluation_v4 import measured_summary

    if manifest_3b is None:
        return {"status": "NOT_EVALUATED", "reason": "3B MF not frozen"}
    sm.verify_model_manifest(manifest_7b, expected_sha256_7b)
    sm.verify_model_manifest(manifest_3b, str(expected_sha256_3b))
    verify_carried_manifest(manifest_3b, parent=manifest_7b)
    b3, b7 = v4_block(manifest_3b), v4_block(manifest_7b)
    pol3 = manifest_3b.freeze_context.evaluation_policy
    qp3 = sm.QueuePolicy.from_payload(pol3["queue_policy"])
    upol = UncertaintyPolicy.from_payload(pol3["uncertainty_policy"])
    deadlines = tuple(float(d) for d in pol3["deadlines_s"])
    d0 = float(b3["d0_s"])
    bundle_by_run: dict[str, Mapping[str, Any]] = {}
    cell_of: dict[str, str] = {}
    for b in bundles_e5:
        rid = str(b.get("run_id"))
        if str(b.get("stage")) != "E5":
            raise ValueError(f"E5 evaluation takes E5 bundles only, got stage {b.get('stage')!r} ({rid})")
        if rid in bundle_by_run:
            raise ValueError(f"Duplicate run_id {rid!r} in E5 bundles")
        if b.get("split") != "FINAL" or str(b.get("model_id")) != EXTERNAL_MODEL_ID:
            raise ValueError(f"E5 bundle {rid!r} is not a FINAL {EXTERNAL_MODEL_ID} run")
        if b.get("transfer_mode") != "CALIBRATED":
            raise ValueError(f"E5 bundle {rid!r}: transfer_mode {b.get('transfer_mode')!r}; the v4 E5 bundles are "
                             "CALIBRATED (DR-2 R4.6); ZERO_SHOT is computed here from the same bundles")
        _check_deadlines(b, deadlines)
        cell_of[rid] = _cell_key_of(b)
        bundle_by_run[rid] = b
    scen = {rid: oracle_scenario(build_queue_scenario(b, queue_policy=qp3), b) for rid, b in sorted(bundle_by_run.items())}
    measured = {rid: measured_summary(measured_run(b, deadlines_s=deadlines, timeout_s=timeout_s), d0)
                for rid, b in sorted(bundle_by_run.items())}
    runs_by_cell: dict[str, list[str]] = {}
    for rid, cell in sorted(cell_of.items()):
        runs_by_cell.setdefault(cell, []).append(rid)
    modes: dict[str, Any] = {}
    for mode, man, blk in (("CALIBRATED", manifest_3b, b3), ("ZERO_SHOT", manifest_7b, b7)):
        mu = _mu_of_block(blk)
        qp = _queue_policy_of(man)
        per_run = {rid: {"predicted": _predictions_of_run(sc, man, qp, models=E5_MODELS, mu=mu, deadlines_s=deadlines,
                                                          d0_s=d0, timeout_s=timeout_s, emp_pmf=None)}
                   for rid, sc in scen.items()}
        cells = {}
        for cell in sorted(runs_by_cell):
            runs = runs_by_cell[cell]
            available, unavailable = _split_available(per_run, runs, E5_MODELS)
            cells[cell] = score_cell_v4(cell, {r: bundle_by_run[r] for r in runs}, {r: measured[r] for r in runs},
                                        available, d0_s=d0, policy=upol, unavailable=unavailable, timeout_s=timeout_s)
        modes[mode] = {
            "models_from": "external3b (3B refit)" if mode == "CALIBRATED" else "main7b",
            "manifest_sha256": man.manifest_sha256,
            "mu_hat_used": list(blk["mu_hat_used"]),
            "wp5_status": dict(blk["wp5_status"]),
            "cells": cells,
            "per_run": {rid: {m: ({**p["summary"], "status": "SIMULATED"} if p["status"] == "SIMULATED" else dict(p))
                              for m, p in body["predicted"].items()} for rid, body in per_run.items()},
        }
    return _jsonable({
        "schema_version": E5_REPORT_SCHEMA,
        "status": "EVALUATED",
        "rule": "DR-2 R4.6; A-1 Table 4: recalibrated (CALIBRATED) is the primary 3B result, zero-shot beside it",
        "primary_transfer_mode": "CALIBRATED",
        "d0_s": d0,
        "d0_definition": b3["d0_definition"],
        "deadlines_s": list(deadlines),
        "parent_manifest_sha256": manifest_7b.manifest_sha256,
        "measured": measured,
        "transfer_modes": modes,
        "load_notes": {c: {"coincides_with_train_load": any(abs(float(c.split(':')[1]) - x) <= 1e-9
                                                            for x in TRAIN_LOADS_BY_MODEL[EXTERNAL_MODEL_ID])}
                       for c in runs_by_cell},
    })


def score_e5_v4(
    manifest_7b: Any, manifest_3b: Any | None, bundles_e5: Sequence[Mapping[str, Any]], *, campaign_dir: Path,
    expected_ledger_sha256: str, expected_sha256_7b: str, expected_sha256_3b: str | None, **evaluate_kwargs: Any,
) -> dict[str, Any]:
    """The E5 scoring step of the FINAL-opening tool (Plan D Task 11's ``evaluate`` calls this, not
    ``evaluate_e5_v4`` directly). The F9 gap (batch plan, answers to Q33): ``final_run_completeness_v4`` on the
    frozen 3B / E5 schedule, refusing before any E5 scoring (reviewer ruling 2026-12-08 Q33 g): a bundle outside
    the frozen 3B FINAL schedule (run id or schedule SHA-256), a ledger that is not the opened one, and
    ``frozen_final_runs_not_given`` other than the ledger's non-COMPLETE E5 runs; the report carries the check
    (with each missing run's loss reason) and ``frozen_final_runs_not_given``. The 3B manifest is verified
    against ``expected_sha256_3b`` before its schedule is trusted. Without a 3B freeze, E5 is not opened
    (sample-size record §6A.5): no E5 bundle may be given, and the report is NOT_EVALUATED."""
    from analysis.main import service_model as sm

    if manifest_3b is None:
        if bundles_e5:
            raise FinalRunCompletenessError(f"{len(bundles_e5)} E5 bundles given without a verified 3B freeze; E5 is "
                                            "not opened without one (sample-size record §6A.5)")
        return evaluate_e5_v4(manifest_7b, None, [], expected_sha256_7b=expected_sha256_7b, expected_sha256_3b=None,
                              **evaluate_kwargs)
    sm.verify_model_manifest(manifest_3b, str(expected_sha256_3b))
    completeness = final_run_completeness_v4(manifest_3b, bundles_e5, campaign_dir=campaign_dir,
                                              expected_ledger_sha256=expected_ledger_sha256)
    rep = evaluate_e5_v4(manifest_7b, manifest_3b, bundles_e5, expected_sha256_7b=expected_sha256_7b,
                         expected_sha256_3b=expected_sha256_3b, **evaluate_kwargs)
    given = sorted(str(b.get("run_id")) for b in bundles_e5)
    if sorted(rep.get("measured", {})) != given:
        raise FinalRunCompletenessError("the E5 report's measured runs differ from the checked E5 bundles")
    return {**rep, "final_run_completeness": completeness,
            "frozen_final_runs_not_given": sorted(completeness["runs_not_given"])}


# ------------------------------------------------------------------------------------------------
# The WP5 contract writer (reviewer ruling 2026-12-09 WP5 contract writer; Category A: implements the signed WP5
# record docs/decisions/2026-11-11-paper1-wp5-q1-state-contract.md, decision table row "G1–G7 all pass": "Fill
# F2–F5, F11, F15, F16; compute F17; set status = FROZEN_WP5; re-sign this record with the values and the code
# commit"). ``wp5-contract`` writes the FROZEN_WP5 contract that ``freeze --wp5-contract`` takes, from four inputs
# only: the WP5 decision report (``analysis.preregistered.wp5_gates`` output), the DEV fit, the DEV campaign
# directory (plus the replacement campaign, whose runs are SELECTION runs of the fit) and the re-sign record.
# Value -> source (each read by ``wp5_contract_values``):
#   F2  K                          <- decision report gates.G2.K (wp5_gates.g2_k_semantics; G2 (b) rule)
#   F3  max_supported_c_adm        <- decision report gates.G3.support.max_supported_c_adm (wp5_gates.g3_support on
#                                     the winning kernel's fit rows, support_basis WINNING_KERNEL_FIT_ROWS)
#   F4  max_supported_q_adm        <- DEV fit winner.uses_q_adm == False -> null (record 2 of 2026-12-07 §2.3)
#   F5  state_subset               <- DEV fit winner.uses_q_adm == False -> ["c_adm"] (wp5_contract.STATE_SUBSET_V4)
#   F11 initial_condition          <- service_model.QueuePolicy().initial_condition, the queue policy the freeze builds
#                                     (Gap 8B record, option 8B-1, commit ced2b22)
#   F15 train_split_sha256, selection_split_sha256, selection_run_ids, fitted_model_sha256 <- DEV fit provenance
#       capacity_workload_sha256   <- DEV campaign qualification/scenario-freeze.json raw_file_inventory
#                                     ["qualification/capacity-workload-main7b.json"] (= SHA-256 of that file)
#       admission_receipt_schema   <- schema_version of the admission-receipt.json sidecar of every run of the fit
#       release_json_sha256        <- SHA-256 of the DEV campaign's manifest/release.json (preflight's canonical copy)
#       decision_record_sha256     <- SHA-256 of the re-sign record file
#   F16 k_origin                   <- decision report gates.G2.k_origin; k_sensitivity <- wp5_contract.K_SENSITIVITY
#   F17 contract_sha256            <- wp5_contract.compute_contract_sha256
# ``freeze`` compares the contract's release_json_sha256 and capacity_workload_sha256 with the DEV campaign's
# records (``wp5_contract_dev_check``); a mismatch refuses.

WP5_DECISION_SCHEMA: Final = "paper1-wp5-gates-v1"  # = wp5_gates.main's report schema
WP5_CONTRACT_FILE: Final = "wp5-contract.json"
RELEASE_COPY_FILE: Final = "manifest/release.json"  # preflight's copy of the release descriptor (nvidia_commands)
# = nvidia_commands.CAPACITY_WORKLOAD_INVENTORY_KEY (not imported: nvidia_commands is outside the analysis code hash)
CAPACITY_WORKLOAD_KEY: Final = "qualification/capacity-workload-{model_id}.json"
ADMISSION_RECEIPT_SIDECAR: Final = "admission-receipt.json"  # = nvidia_campaign's sidecar name
WP5_GATE_OUTCOME_KEYS: Final = tuple(f"outcome.{g}" for g in ("G1", "G2", "G3", "G4", "G5", "G6", "G7"))
# The rows of the re-sign record, in template order: (field id, key). wp5_contract.RESIGN_NOT_IN_RECORD are printed
# after the contract is written, never read from the record. ``code_commit`` is filled by the operator (format only).
WP5_RESIGN_ROWS: Final = (
    ("F2", "K"), ("F3", "max_supported_c_adm"), ("F4", "max_supported_q_adm"), ("F5", "state_subset"),
    ("F11", "initial_condition"),
    *(("F15", f"calibration_provenance.{k}") for k in (
        "train_split_sha256", "selection_split_sha256", "selection_run_ids", "fitted_model_sha256",
        "capacity_workload_sha256", "admission_receipt_schema", "release_json_sha256", "decision_record_sha256")),
    ("F16", "k_origin"), ("F16", "k_sensitivity"), ("F17", "contract_sha256"),
    *((g.split(".")[1], g) for g in WP5_GATE_OUTCOME_KEYS),
    ("code", "analysis_code_hash"), ("code", "code_commit"),
)
_HEX40 = re.compile(r"^[0-9a-f]{40}$")


def _sha256_bytes(data: bytes) -> str:
    import hashlib

    return hashlib.sha256(data).hexdigest()


def _bound_json(path: Path, expected_sha256: str, what: str) -> dict[str, Any]:
    data = Path(path).read_bytes()
    if _sha256_bytes(data) != expected_sha256:
        raise ValueError(f"WP5_DECISION_NOT_BOUND: {what} {path} SHA-256 {_sha256_bytes(data)} is not the expected "
                         f"{expected_sha256}")
    body = json.loads(data)
    if not isinstance(body, dict):
        raise ValueError(f"WP5_DECISION_NOT_BOUND: {what} {path} is not a JSON object")  # noqa: TRY004
    return body


def release_json_sha256_of_campaign(campaign_dir: Path) -> str:
    """F15 release_json_sha256 as the DEV campaign recorded it: the SHA-256 of ``manifest/release.json``, the copy
    preflight writes (``json.dumps(indent=2, sort_keys=True) + "\\n"``, the same form as
    ``environment/nvidia/release.json``, so the digests agree). A missing or non-canonical copy refuses."""
    path = Path(campaign_dir) / RELEASE_COPY_FILE
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"WP5_RELEASE_NOT_RECORDED: the DEV campaign has no {RELEASE_COPY_FILE} (written by preflight)")
    data = path.read_bytes()
    try:
        canonical = (json.dumps(json.loads(data), indent=2, sort_keys=True) + "\n").encode("utf-8")
    except ValueError as exc:
        raise ValueError(f"WP5_RELEASE_NOT_RECORDED: {path} is not JSON") from exc
    if canonical != data:
        raise ValueError(f"WP5_RELEASE_COPY_NOT_CANONICAL: {path} is not preflight's canonical copy")
    return _sha256_bytes(data)


def capacity_workload_sha256_of_campaign(campaign_dir: Path, model_id: str = H3_MODEL_ID) -> str:
    """F15 capacity_workload_sha256 as the DEV campaign recorded it: its scenario freeze's raw_file_inventory entry
    for ``qualification/capacity-workload-<model>.json`` (CAP-CAL decision C7), which must equal that file's SHA-256."""
    from analysis.adapter.common import load_scenario_freeze

    key = CAPACITY_WORKLOAD_KEY.format(model_id=model_id)
    inventory = dict(getattr(load_scenario_freeze(Path(campaign_dir)), "raw_file_inventory", None) or {})
    recorded = inventory.get(key)
    if not _is_hex64_str(recorded):
        raise ValueError(f"WP5_CAPACITY_WORKLOAD_NOT_RECORDED: the DEV scenario freeze's raw_file_inventory has no {key}")
    path = Path(campaign_dir) / key
    if path.is_symlink() or not path.is_file() or _sha256_bytes(path.read_bytes()) != recorded:
        raise ValueError(f"WP5_CAPACITY_WORKLOAD_NOT_RECORDED: {key} is missing or differs from the scenario freeze's "
                         "raw_file_inventory")
    return str(recorded)


def _ledger_runs(campaign_dir: Path) -> dict[str, Any]:
    from analysis.preregistered.campaign_rows import LEDGER

    body = json.loads((Path(campaign_dir) / LEDGER).read_text(encoding="utf-8"))
    runs = body.get("runs") if isinstance(body, dict) else None
    if not isinstance(runs, dict):
        raise ValueError(f"WP5_ADMISSION_RECEIPT_MISSING: {Path(campaign_dir) / LEDGER} has no runs")  # noqa: TRY004
    return runs


def admission_receipt_schema_of_runs(run_ids: Collection[str], campaigns: Sequence[Path]) -> str:
    """F15 admission_receipt_schema: the one ``schema_version`` of the admission receipts (``admission-receipt.json``
    sidecar, bound by its SHA-256 in the bundle, the bundle by the ledger) of every given run. Only ``raw/`` is read
    (``sealed-final/`` never). A run without a receipt, or two schemas, refuses."""
    from analysis.preregistered.campaign_rows import RAW_DIR, refuse_rehearsal_bundle
    from paper1.vllm_admission import RECEIPT_SCHEMA_VERSION

    ledgers = [(Path(c), _ledger_runs(Path(c))) for c in campaigns]
    schemas: dict[str, list[str]] = {}
    for run_id in sorted(run_ids):
        where = next(((c, runs[run_id]) for c, runs in ledgers if run_id in runs), None)
        if where is None:
            raise ValueError(f"WP5_ADMISSION_RECEIPT_MISSING: {run_id} is in no given campaign ledger")
        camp, entry = where
        run_dir = camp / RAW_DIR / run_id
        data = (run_dir / "bundle.json").read_bytes()
        if _sha256_bytes(data) != entry.get("bundle_sha256"):
            raise ValueError(f"WP5_ADMISSION_RECEIPT_MISSING: {run_id}: bundle.json SHA-256 does not match the ledger")
        bundle = json.loads(data)
        refuse_rehearsal_bundle(bundle, run_id)
        raw = (bundle.get("outcome") or {}).get("raw_evidence") or {}
        sidecar = (raw.get("sidecars") or {}).get(ADMISSION_RECEIPT_SIDECAR) if isinstance(raw, Mapping) else None
        path = run_dir / "evidence" / ADMISSION_RECEIPT_SIDECAR
        if not isinstance(sidecar, Mapping) or path.is_symlink() or not path.is_file():
            raise ValueError(f"WP5_ADMISSION_RECEIPT_MISSING: {run_id} has no {ADMISSION_RECEIPT_SIDECAR} sidecar")
        receipt = path.read_bytes()
        if _sha256_bytes(receipt) != sidecar.get("sha256"):
            raise ValueError(f"WP5_ADMISSION_RECEIPT_MISSING: {run_id}: the receipt does not match its bundle SHA-256")
        schema = json.loads(receipt).get("schema_version")
        schemas.setdefault(str(schema), []).append(run_id)
    if len(schemas) != 1 or next(iter(schemas)) != RECEIPT_SCHEMA_VERSION:
        raise ValueError(f"WP5_ADMISSION_RECEIPT_SCHEMA: the runs' receipts carry {sorted(schemas)}, expected only "
                         f"{RECEIPT_SCHEMA_VERSION!r} (WP5 record F15, G1)")
    return RECEIPT_SCHEMA_VERSION


def _flat(contract: Mapping[str, Any]) -> dict[str, Any]:
    out = {k: v for k, v in contract.items() if k != "calibration_provenance"}
    out.update({f"calibration_provenance.{k}": v for k, v in contract["calibration_provenance"].items()})
    return out


def wp5_contract_values(
    decision_path: Path, decision_sha256: str, dev_fit_path: Path, dev_fit_sha256: str, campaign_dir: Path, *,
    replacement_campaign_dir: Path | None = None, topup_campaign_dir: Path | None = None, rehearsal: bool = False,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """(the contract without decision_record_sha256 and contract_sha256, the G1-G7 outcomes); every value read from
    the inputs (sources: the table above this section). Refuses (ValueError with a WP5_* name) when the decision is
    not ELIGIBLE, the inputs are not bound to one another, or a value is missing."""
    from analysis.main import service_model as sm
    from analysis.preregistered import wp5_contract as wc
    from analysis.preregistered import wp5_gates as wg
    from analysis.preregistered.campaign_rows import LEDGER

    report = _bound_json(decision_path, decision_sha256, "WP5 decision report")
    if report.get("schema_version") != WP5_DECISION_SCHEMA:
        raise ValueError(f"WP5_DECISION_NOT_BOUND: {decision_path} is not a {WP5_DECISION_SCHEMA} report (wp5_gates)")
    if bool(report.get("rehearsal")) != bool(rehearsal):
        raise ValueError("WP5_DECISION_NOT_BOUND: the decision report's rehearsal flag is not this command's")
    decision = (report.get("decision") or {}).get("decision")
    if decision != wg.ELIGIBLE:
        raise ValueError(f"WP5_DECISION_NOT_ELIGIBLE: the WP5 decision is {decision!r}, not {wg.ELIGIBLE!r}; "
                         "no FROZEN_WP5 contract (WP5 record §4)")
    fit = load_dev_fit(Path(dev_fit_path), expected_sha256=dev_fit_sha256)
    if fit.model_id != H3_MODEL_ID or fit.selection_report is None:
        raise ValueError("WP5_DECISION_NOT_BOUND: the DEV fit is not a main7b fit with an eligible kernel")
    winner = fit.selection_report.winning_model
    kernel = report.get("eligible_kernel") or {}
    if (kernel.get("dev_fit_sha256") != dev_fit_sha256 or kernel.get("eligible") is not True
            or kernel.get("winning_family") != fit.selection_report.winning_family):
        raise ValueError("WP5_DECISION_NOT_BOUND: the decision report's eligible kernel is not this DEV fit's")
    ledger_sha = _sha256_bytes((Path(campaign_dir) / LEDGER).read_bytes())
    if not (report.get("ledger_sha256") == fit.provenance.get("ledger_sha256") == ledger_sha):
        raise ValueError("WP5_DECISION_NOT_BOUND: the decision report, the DEV fit and the DEV campaign ledger differ")
    gates = report.get("gates") or {}
    g2 = gates.get("G2") or {}
    support = (gates.get("G3") or {}).get("support") or {}
    if (support.get("support_basis") != wg.G3_WINNER_BASIS or support.get("provisional") is not False
            or support.get("winning_family") != fit.selection_report.winning_family
            or support.get("model_id") != H3_MODEL_ID):
        raise ValueError("WP5_SUPPORT_PROVISIONAL: G3 support is not counted on the winning kernel's fit rows "
                         "(run wp5_gates with --winning-family; WP5 F3)")
    # reviewer ruling 2026-12-09 Q41 point 2: F3 is counted on the rows the kernel was fitted on, so the decision's G3
    # support and the DEV fit pooled the same top-up runs (or neither read a top-up campaign)
    fit_topup, support_topup = topup_identity(fit.provenance.get(TOPUP_KEY)), topup_identity(support.get(TOPUP_KEY))
    if fit_topup != support_topup:
        raise ValueError("WP5_SUPPORT_NOT_FIT_ROWS: the G3 support and the DEV fit pooled different top-up runs "
                         f"(support {support_topup}, fit {fit_topup}); run wp5_gates and fit-dev with the same "
                         "--topup-campaign-dir (reviewer ruling 2026-12-09 Q41)")
    if (topup_campaign_dir is None) != (fit_topup is None):
        raise ValueError("WP5_DECISION_NOT_BOUND: give --topup-campaign-dir exactly when the DEV fit read a top-up "
                         "campaign (reviewer ruling 2026-12-09 Q41)")
    if topup_campaign_dir is not None and _sha256_bytes(
            (Path(topup_campaign_dir) / LEDGER).read_bytes()) != (fit_topup or {}).get("ledger_sha256"):
        raise ValueError("WP5_DECISION_NOT_BOUND: the top-up campaign ledger is not the one the DEV fit read")
    if bool(winner.uses_q_adm):
        raise ValueError("WP5_KERNEL_USES_Q_ADM: the winner uses q_adm; F4 is permanently null and F5 is ['c_adm'] "
                         "(record 2 of 2026-12-07 §2.3)")
    prov = fit.provenance
    campaigns = [Path(campaign_dir), *([Path(replacement_campaign_dir)] if replacement_campaign_dir else []),
                 *([Path(topup_campaign_dir)] if topup_campaign_dir else [])]
    fit_runs = {*prov.get("train_run_ids", ()), *prov.get("train_rho_run_ids", ()), *prov.get("selection_run_ids", ())}
    contract: dict[str, Any] = {
        "status": "FROZEN_WP5",
        "K": g2.get("K"),  # F2
        "max_supported_c_adm": support.get("max_supported_c_adm"),  # F3
        "max_supported_q_adm": None,  # F4 (winner without q_adm)
        "state_subset": list(wc.STATE_SUBSET_V4),  # F5 (winner without q_adm)
        "initial_condition": sm.QueuePolicy().initial_condition,  # F11
        "k_origin": g2.get("k_origin"),  # F16
        "k_sensitivity": list(wc.K_SENSITIVITY),  # F16
        "calibration_provenance": {  # F15
            "train_split_sha256": prov.get("train_split_sha256"),
            "selection_split_sha256": prov.get("selection_split_sha256"),
            "selection_run_ids": list(prov.get("selection_run_ids") or []),
            "fitted_model_sha256": prov.get("fitted_model_sha256"),
            "capacity_workload_sha256": capacity_workload_sha256_of_campaign(campaign_dir),
            "admission_receipt_schema": admission_receipt_schema_of_runs(fit_runs, campaigns),
            "release_json_sha256": release_json_sha256_of_campaign(campaign_dir),
        },
    }
    if rehearsal:
        contract[wc.REHEARSAL_KEY] = True
    missing = [k for k, v in _flat(contract).items() if (v is None and k != "max_supported_q_adm") or v == []]
    if g2.get("outcome") != wg.PASS:
        missing.append("G2 outcome PASS")
    if missing:
        raise ValueError(f"WP5_VALUE_MISSING: {sorted(missing)} (WP5 record §4: fill F2-F5, F11, F15, F16)")
    outcomes = {f"outcome.{g}": (report.get("outcomes") or {}).get(g) for g in wg.GATES}
    return contract, outcomes


def wp5_resign_rows(values: Mapping[str, Any]) -> list[str]:
    """The re-sign record's value rows, filled (the dry run prints them; the template has them empty)."""
    from analysis.preregistered import wp5_contract as wc

    rows = []
    for field_id, key in WP5_RESIGN_ROWS:
        if key in wc.RESIGN_NOT_IN_RECORD:
            cell = wc.RESIGN_NOT_IN_RECORD_TEXT
        elif key == "code_commit":
            cell = ""
        else:
            cell = f"`{json.dumps(values[key], ensure_ascii=False, separators=(', ', ': '))}`"
        rows.append(f"| {field_id} | `{key}` | {cell} |")
    return rows


def check_resign_record(text: str, values: Mapping[str, Any], *, rehearsal: bool = False) -> dict[str, Any]:
    """The re-sign record is signed (``wp5_contract.resign_signoff``) and its value rows equal the computed values;
    ``code_commit`` must be a 40-hex commit. WP5_RESIGN_NOT_SIGNED / WP5_RESIGN_VALUE_MISSING / WP5_RESIGN_VALUES_DIFFER."""
    from analysis.preregistered import wp5_contract as wc

    signoff = wc.resign_signoff(text, rehearsal=rehearsal)
    keys = [k for _f, k in WP5_RESIGN_ROWS]
    filled = wc.resign_value_rows(text, keys)
    if not (isinstance(filled.get("code_commit"), str) and _HEX40.fullmatch(filled["code_commit"])):
        raise ValueError("WP5_RESIGN_VALUE_MISSING: code_commit must be a JSON string of a 40-hex commit")
    differ = sorted(k for k in keys if k in values and k in filled and filled[k] != values[k])
    if differ:
        raise ValueError(f"WP5_RESIGN_VALUES_DIFFER: the re-sign record's {differ} differ from the values computed now "
                         "(re-run the dry run; never edit a value by hand)")
    return {**signoff, "code_commit": filled["code_commit"]}


def wp5_contract_dev_check(contract: Mapping[str, Any], campaign_dir: Path, *, rehearsal: bool) -> dict[str, Any]:
    """``freeze``: the contract's release_json_sha256 and capacity_workload_sha256 against the DEV campaign's records
    (reviewer ruling 2026-12-09 WP5 contract writer, rule 2). UNSUPPORTED: nothing to compare. A synthetic (S11) or
    rehearsal contract is refused without --rehearsal; a synthetic one is not compared (it has no source)."""
    from analysis.preregistered import wp5_contract as wc

    if not isinstance(contract, Mapping) or contract.get("status") != "FROZEN_WP5":
        return {"status": "NOT_APPLICABLE", "reason": "not a FROZEN_WP5 contract"}
    labels = [k for k in (wc.SYNTHETIC_KEY, wc.REHEARSAL_KEY) if contract.get(k)]
    if labels and not rehearsal:
        raise ValueError(f"WP5_CONTRACT_NOT_PRODUCTION: the contract is labelled {labels}; only a rehearsal freeze "
                         "takes it")
    if contract.get(wc.SYNTHETIC_KEY):
        return {"status": "NOT_COMPARED_SYNTHETIC", "reason": "S11 synthetic contract: no DEV record to compare"}
    prov = contract.get("calibration_provenance") or {}
    recorded = {"release_json_sha256": release_json_sha256_of_campaign(campaign_dir),
                "capacity_workload_sha256": capacity_workload_sha256_of_campaign(campaign_dir)}
    for key, code in (("release_json_sha256", "WP5_CONTRACT_RELEASE_MISMATCH"),
                      ("capacity_workload_sha256", "WP5_CONTRACT_CAPACITY_WORKLOAD_MISMATCH")):
        if prov.get(key) != recorded[key]:
            raise ValueError(f"{code}: the contract's calibration_provenance.{key} {prov.get(key)!r} is not the DEV "
                             f"campaign's {recorded[key]}")
    return {"status": "MATCH", **recorded}


def release_json_check(campaign_dir: Path) -> dict[str, Any]:
    """Reviewer ruling 2026-12-10 Q45 (b), report only (never refuses): does the DEV campaign's preflight copy of the
    release descriptor (``release_json_sha256_of_campaign``) equal the running checkout's
    ``environment/nvidia/release.json``? The checkout is found by nvidia_release's release-root finder, through
    ``nvidia_replacement._repo_root`` (the call F13 already makes, reviewer ruling 2026-12-10 Q44)."""
    from paper1.nvidia_replacement import RELEASE_DESCRIPTOR_RELPATH, _repo_root

    out: dict[str, Any] = {"rule": "reviewer ruling 2026-12-10 Q45 (b): reported, never refused",
                           "campaign_copy_sha256": None, "checkout_path": None, "checkout_sha256": None}
    try:
        out["campaign_copy_sha256"] = release_json_sha256_of_campaign(campaign_dir)
        path = Path(_repo_root()) / RELEASE_DESCRIPTOR_RELPATH
        out["checkout_path"] = str(path)
        out["checkout_sha256"] = _sha256_bytes(path.read_bytes())
    except (ValueError, OSError) as exc:
        return {**out, "status": "NOT_COMPARED", "reason": str(exc)}
    out["status"] = "MATCH" if out["campaign_copy_sha256"] == out["checkout_sha256"] else "DIFFERS"
    return out


def _report_release_check(check: Mapping[str, Any]) -> None:
    import sys

    print(f"release_json_check: {json.dumps(check, sort_keys=True)}", file=sys.stderr)


# Reviewer ruling 2026-12-10 Q47 (1): the UNSUPPORTED contract is written by ``wp5-contract --unsupported`` from the WP5
# decision report, never by hand. The signed WP5 record keeps status UNSUPPORTED on every row but "G1–G7 all pass"
# (§4 :124-125; header :9-10) and re-signs only that row (§4 :123), so no re-sign record is read here. The contract is
# exactly {"status", "reason"} (``_unsupported_q1``, the check freeze / freeze-3b apply), so the bindings (the decision
# report's SHA-256, and the DEV fit / DEV ledger / release copy / capacity workload digests the FROZEN path binds,
# where the campaign records them) are written into the reason text and into the run record.
WP5_UNSUPPORTED_DECISIONS: Final = (
    "UNSUPPORTED_SUPPORT_OR_TELEMETRY", "UNSUPPORTED_NO_ELIGIBLE_KERNEL", "NOT_FROZEN_G6", "NOT_FROZEN_G4_OR_G7",
    "NOT_FROZEN_GATE_INCONCLUSIVE",
)  # = wp5_gates' decisions other than ELIGIBLE and INCOMPLETE
WP5_NOT_RECORDED: Final = "NOT_RECORDED"
WP5_REHEARSAL_REASON_PREFIX: Final = "REHEARSAL_NOT_EVIDENCE"


def wp5_unsupported_contract(
    decision_path: Path, decision_sha256: str, dev_fit_path: Path, dev_fit_sha256: str, campaign_dir: Path, *,
    rehearsal: bool = False,
) -> tuple[dict[str, Any], dict[str, Any], str]:
    """(the UNSUPPORTED contract, its bindings, the decision code). Refuses (ValueError with a WP5_* name) a missing or
    unreadable report (WP5_DECISION_UNREADABLE), an ELIGIBLE decision (WP5_DECISION_ELIGIBLE: use the FROZEN path),
    an INCOMPLETE one (WP5_DECISION_INCOMPLETE: no decision yet), and inputs not bound to one another
    (WP5_DECISION_NOT_BOUND)."""
    from analysis.preregistered import wp5_gates as wg
    from analysis.preregistered.campaign_rows import LEDGER

    try:
        data = Path(decision_path).read_bytes()
        report = json.loads(data)
    except (OSError, ValueError) as exc:
        raise ValueError(f"WP5_DECISION_UNREADABLE: the WP5 decision report {decision_path} cannot be read: {exc}") from None
    if _sha256_bytes(data) != decision_sha256:
        raise ValueError(f"WP5_DECISION_NOT_BOUND: WP5 decision report {decision_path} SHA-256 {_sha256_bytes(data)} "
                         f"is not the expected {decision_sha256}")
    if not isinstance(report, dict) or report.get("schema_version") != WP5_DECISION_SCHEMA:
        raise ValueError(f"WP5_DECISION_UNREADABLE: {decision_path} is not a {WP5_DECISION_SCHEMA} report (wp5_gates)")
    if bool(report.get("rehearsal")) != bool(rehearsal):
        raise ValueError("WP5_DECISION_NOT_BOUND: the decision report's rehearsal flag is not this command's")
    decision = report.get("decision") if isinstance(report.get("decision"), dict) else {}
    code, action = decision.get("decision"), decision.get("action")
    if code == wg.ELIGIBLE:
        raise ValueError(f"WP5_DECISION_ELIGIBLE: the WP5 decision is {code}; write the FROZEN_WP5 contract "
                         "(wp5-contract without --unsupported, after the re-sign)")
    if code == wg.INCOMPLETE:
        raise ValueError("WP5_DECISION_INCOMPLETE: the WP5 decision is INCOMPLETE (a TSV gate or the eligible-kernel "
                         "step has no outcome); evaluate it first, there is no decision to write")
    if code not in WP5_UNSUPPORTED_DECISIONS or not isinstance(action, str) or not action.strip():
        raise ValueError(f"WP5_DECISION_UNREADABLE: decision {code!r} with action {action!r} is not a wp5_gates "
                         "decision that keeps the status UNSUPPORTED")
    fit = load_dev_fit(Path(dev_fit_path), expected_sha256=dev_fit_sha256)
    kernel = report.get("eligible_kernel") if isinstance(report.get("eligible_kernel"), dict) else {}
    if (fit.model_id != H3_MODEL_ID or kernel.get("dev_fit_sha256") != dev_fit_sha256
            or kernel.get("eligible") is not (fit.selection_report is not None)):
        raise ValueError("WP5_DECISION_NOT_BOUND: the decision report's eligible-kernel step is not this main7b DEV fit")
    ledger_sha = _sha256_bytes((Path(campaign_dir) / LEDGER).read_bytes())
    if not (report.get("ledger_sha256") == fit.provenance.get("ledger_sha256") == ledger_sha):
        raise ValueError("WP5_DECISION_NOT_BOUND: the decision report, the DEV fit and the DEV campaign ledger differ")
    bindings: dict[str, Any] = {"wp5_decision_sha256": decision_sha256, "dev_fit_sha256": dev_fit_sha256,
                                "ledger_sha256": ledger_sha}
    for key, reader in (("release_json_sha256", release_json_sha256_of_campaign),
                        ("capacity_workload_sha256", capacity_workload_sha256_of_campaign)):
        try:
            bindings[key] = reader(Path(campaign_dir))
        except ValueError:
            bindings[key] = WP5_NOT_RECORDED  # where the campaign records them (Q47 (1)); never invented
    bound = ", ".join(f"{k}={v}" for k, v in bindings.items())
    reason = f"{code}: {action.strip()} [bound: {bound}]"
    if rehearsal:
        reason = f"{WP5_REHEARSAL_REASON_PREFIX}: {reason}"
    contract = {"status": "UNSUPPORTED", "reason": reason}
    _unsupported_q1(contract)
    return contract, bindings, str(code)


# ------------------------------------------------------------------------------------------------
# Plan D Task 11: ``python -m analysis.main.pipeline_v4`` (fit-dev, freeze, freeze-3b, evaluate). Batch plan
# A5; record 2 of 2026-12-07 §4; reviewer ruling 2026-12-08 Q7/Q26 (rulings Q27, Q33). Every subcommand
# refuses an existing ``--out``; ``--rehearsal`` follows ``diagnostics_v4.main`` (``analysis_guard``'s rules on
# every campaign read, without parsing ``sealed-final/``; ``allow_rehearsal_data`` around the work). ``freeze`` runs the Q7 order: freeze_v4 ->
# G5 on the frozen contract (FROZEN_WP5 only) -> G5 status into the v2 receipt (write_v4_freeze_bundle,
# Q26 a). ``evaluate`` does every check that needs no FINAL file first, then opens FINAL only through Plan C's
# sealed gate (``campaign_rows.open_sealed_final_gate``), converts with ``final_bundles`` and scores through
# ``score_final_v4`` (7B) and ``score_e5_v4`` (E5). FINAL values go to files, never to stdout.

CLI_RUN_FILE: Final = "pipeline-v4-run.json"
FINAL_REPORT_FILE: Final = "final-evaluation-v4.json"
E5_REPORT_FILE: Final = "e5-evaluation-v4.json"
MODEL_FREEZE_DIR: Final = "model-freeze"
G5_DIR: Final = "g5"
H1B_REPORT_SCHEMA: Final = "paper1-h1b-scv1-v1"
MU_HAT_USED_HAS_NULL: Final = "MU_HAT_USED_HAS_NULL"
MU_HAT_CHECK_RULE: Final = (
    "reviewer ruling 2026-12-08 Q33 (f): a null in mu_hat_used is a stop-and-ask point before the FINAL block "
    "(P1); L1 / L1-const become NOT_EVALUATED_NO_MU_HAT and H1 / H4 NOT_EVALUATED. Reported, not refused: the "
    "decision is the researcher's"
)


def mu_hat_check_v4(block: Mapping[str, Any]) -> dict[str, Any]:
    """Q33 (f): the c levels (1-based) whose frozen ``mu_hat_used`` is null, as a status for the freeze output."""
    nulls = [c for c, v in enumerate(block["mu_hat_used"], start=1) if v is None]
    return {"status": MU_HAT_USED_HAS_NULL if nulls else "COMPLETE", "null_levels_c": nulls,
            "mu_hat_status": block.get("mu_hat_status"), "rule": MU_HAT_CHECK_RULE}


def mu_hat_check_of_fit(fit: Any) -> dict[str, Any]:
    """Q33 (f) at ``fit-dev`` (batch plan (iii)): the same check as ``mu_hat_check_v4`` on the values the freeze will
    freeze, known before FINAL collect (the freeze needs the sealed-FINAL inventory digest, so it comes after)."""
    return mu_hat_check_v4({"mu_hat_used": mu_hat_used_of_fit(fit), "mu_hat_status": _mu_hat_status_of_fit(fit)})


def _read_json_file(path: Path, what: str) -> tuple[Any, str]:
    import hashlib

    data = Path(path).read_bytes()
    try:
        return json.loads(data), hashlib.sha256(data).hexdigest()
    except json.JSONDecodeError as exc:
        raise ValueError(f"{what} {path} is not JSON: {exc}") from exc


def _write_new(path: Path, body: Any) -> str:
    import hashlib

    from analysis.main.service_model import _canonical_json_bytes

    data = _canonical_json_bytes(body)
    with Path(path).open("xb") as handle:
        handle.write(data)
    return hashlib.sha256(data).hexdigest()


def _model_final_hashes(path: Path, final_plans: Mapping[str, Any], model_id: str) -> tuple[dict[str, str], str]:
    """The model's runs of ``final-schedule-hashes.json`` (``python -m analysis.adapter schedule-hashes``,
    FINAL design data; the sealed gate re-derives them at opening, ``final_bundles._bind_gate``)."""
    from analysis.adapter.common import plan_field

    body, sha = _read_json_file(path, "final schedule hashes")
    hashes = body.get("final_schedule_sha256_by_run") if isinstance(body, dict) else None
    if not isinstance(hashes, dict) or body.get("splits") != ["FINAL"]:
        raise ValueError(f"{path} is not a FINAL final-schedule-hashes.json (python -m analysis.adapter schedule-hashes)")
    own = {rid for rid, p in final_plans.items() if plan_field(p, "model_id") == model_id}
    return {str(k): str(v) for k, v in hashes.items() if k in own}, sha


def _h1b_of(path: Path | None, fit: DevFit) -> tuple[dict[str, Any] | None, str | None]:
    """The H1b record copied into the freeze (Plan D Task 5): the pre-FINAL H1b report of ``h1b_scv1``, bound
    to the DEV campaign of the fit (same ledger SHA-256)."""
    if path is None:
        return None, None
    body, sha = _read_json_file(path, "pre-FINAL gate H1b report")
    if not isinstance(body, dict) or body.get("schema_version") != H1B_REPORT_SCHEMA:
        raise ValueError(f"--pre-final-gate {path} is not a {H1B_REPORT_SCHEMA} report (h1b_scv1)")
    if body.get("ledger_sha256") != fit.provenance.get("ledger_sha256"):
        raise ValueError("--pre-final-gate: the H1b report's ledger_sha256 is not the DEV fit's ledger")
    from analysis.preregistered.h1b_scv1 import NOT_EVALUATED as H1B_NOT_EVALUATED

    if "status" in body:
        # reviewer round-19 ruling item 66: a lost K01 run; the report names it and carries no prediction
        lost = body.get("lost_runs")
        if (body["status"] != H1B_NOT_EVALUATED or not isinstance(body.get("reason"), str) or not body["reason"]
                or not isinstance(lost, list) or not lost or "direction" in body or "ci95" in body):
            raise ValueError(f"--pre-final-gate {path}: an H1b report with a status must be NOT_EVALUATED with a "
                             "reason and its lost runs, and no direction (h1b_scv1)")
        return {**body, "source_file_sha256": sha}, sha
    return {**body, "status": "RECORDED", "source_file_sha256": sha}, sha


def _verified_bundle(manifest_path: Path, receipt_path: Path, receipt_sha256: str) -> tuple[Any, dict[str, Any]]:
    from analysis.main import service_model as sm

    man, _sha = sm.load_frozen_model_bundle(Path(manifest_path), Path(receipt_path),
                                            expected_receipt_sha256=receipt_sha256)
    return man, sm.read_verified_freeze_receipt(Path(receipt_path), expected_receipt_sha256=receipt_sha256)


def _replacement_args(args: Any) -> dict[str, Any]:
    d, c = getattr(args, "replacement_campaign_dir", None), getattr(args, "replacement_config", None)
    if (d is None) != (c is None):
        raise ValueError("--replacement-campaign-dir and --replacement-config go together")
    return {"replacement_campaign_dir": d, "replacement_campaign_config": c}


def _topup_args(args: Any) -> dict[str, Any]:
    """``--topup-campaign-dir`` / ``--topup-config`` (reviewer ruling 2026-12-09 Q41); they go together."""
    d, c = getattr(args, "topup_campaign_dir", None), getattr(args, "topup_config", None)
    if (d is None) != (c is None):
        raise ValueError("--topup-campaign-dir and --topup-config go together")
    return {"topup_campaign_dir": d, "topup_campaign_config": c}


def _freeze_info(info: Mapping[str, Any]) -> dict[str, Any]:
    return {"manifest_path": str(info["manifest_path"]), "receipt_path": str(info["receipt_path"]),
            "receipt_sha256": str(info["receipt_sha256"]), "manifest_sha256": str(info["manifest_sha256"])}


def _warn_mu_hat(check: Mapping[str, Any], model_id: str) -> None:
    import sys

    if check["status"] != "COMPLETE":
        print(f"WARNING: {MU_HAT_USED_HAS_NULL}: {model_id} mu_hat_used is null at c = {check['null_levels_c']} "
              f"(mu_hat_status {check['mu_hat_status']}); {MU_HAT_CHECK_RULE}", file=sys.stderr)


def _cmd_fit_dev(args: Any) -> dict[str, Any]:
    from analysis.preregistered.campaign_rows import check_asset_root

    rep = _replacement_args(args)
    top = _topup_args(args)
    check_asset_root(args.campaign_dir, args.asset_root)
    parent_args = (args.parent_manifest, args.parent_receipt, args.parent_receipt_sha256)
    if args.model_id == H3_MODEL_ID:
        if any(a is not None for a in parent_args):
            raise ValueError("--parent-* are given for the 3B fit only")
        fit = fit_dev_v4(args.campaign_dir, args.asset_root, args.config, model_id=args.model_id, **rep, **top)
        parent_sha = None
    else:
        if not all(a is not None for a in parent_args):
            raise ValueError("the 3B fit needs --parent-manifest, --parent-receipt and --parent-receipt-sha256")
        if rep["replacement_campaign_dir"] is not None:
            raise ValueError("replacement runs are SELECTION runs of main7b; the 3B fit takes none")
        parent, _ = _verified_bundle(*parent_args)
        fit = fit_3b_v4(args.campaign_dir, args.asset_root, args.config, parent=parent, **top)
        parent_sha = parent.manifest_sha256
    info = write_dev_fit(fit, args.out)
    check = mu_hat_check_of_fit(fit)
    _warn_mu_hat(check, fit.model_id)
    run = {"argv": args.argv, "rehearsal": bool(args.rehearsal), "model_id": fit.model_id,
           "dev_fit_path": info["path"], "dev_fit_sha256": info["sha256"], "parent_manifest_sha256": parent_sha,
           "mu_hat_check": check}
    _write_new(Path(args.out) / CLI_RUN_FILE, run)
    return {"out": str(args.out), "dev_fit_sha256": info["sha256"], "mu_hat_check": check["status"]}


def _cmd_freeze(args: Any) -> dict[str, Any]:
    """7B freeze, Q7 order: freeze_v4 -> G5 on the frozen contract -> G5 status into the v2 receipt."""
    from analysis.adapter.common import run_plans
    from analysis.main import service_model as sm
    from analysis.preregistered.campaign_rows import check_asset_root

    rep = {**_replacement_args(args), **_topup_args(args)}
    check_asset_root(args.campaign_dir, args.asset_root)
    fit = load_dev_fit(args.dev_fit, expected_sha256=args.dev_fit_sha256)
    if fit.model_id != H3_MODEL_ID:
        raise ValueError(f"freeze freezes {H3_MODEL_ID}; the 3B DEV fit goes to freeze-3b")
    q1, contract_sha = _read_json_file(args.wp5_contract, "WP5 contract")
    # reviewer ruling 2026-12-09 WP5 contract writer, rule 2: release_json_sha256 and capacity_workload_sha256 of a
    # FROZEN_WP5 contract are the DEV campaign's recorded values; a mismatch refuses before anything is frozen
    dev_check = wp5_contract_dev_check(q1, args.campaign_dir, rehearsal=bool(args.rehearsal))
    h1b, h1b_sha = _h1b_of(args.pre_final_gate, fit)
    final_plans = run_plans(args.final_config)
    hashes, hashes_sha = _model_final_hashes(args.final_schedule_hashes, final_plans, fit.model_id)
    kernel = fit.selection_report is not None
    dev = None
    if kernel:  # the *_rho clamp rows and the M3-empPMF rows: the DEV fit's own row sets, re-read and checked
        dev, _ = _dev_rows_of_provenance(fit.provenance, fit.model_id, args.campaign_dir, args.asset_root,
                                         args.config, label="freeze", **rep)
    rho = kernel and sm.family_parts(fit.selection_report.winning_family)[1]
    manifest = freeze_v4(fit, q1_state_contract=q1, final_schedule_hashes=hashes, final_plans=final_plans, h1b=h1b,
                         train_rho_rows=list(dev.train_rho) if rho else None)
    block = v4_block(manifest)
    out = Path(args.out)
    out.mkdir(parents=True)
    g5_report = None
    if block["wp5_status"]["status"] == "FROZEN_WP5":
        g5_report = g5_report_from_campaign_v4(args.campaign_dir, args.asset_root, args.config, dev_fit_path=args.dev_fit,
                                               expected_dev_fit_sha256=args.dev_fit_sha256, q1_state_contract=q1,
                                               out_dir=out / G5_DIR, **rep)
        g5 = g5_status(json.loads(Path(g5_report["path"]).read_bytes()), report_sha256=g5_report["sha256"])
    elif not kernel:
        g5 = g5_not_evaluated_status(NO_KERNEL_NOT_EVALUATED["G5"])
    else:
        g5 = g5_not_evaluated_status(f"WP5 not frozen: {block['wp5_status'].get('reason')}")
    info = write_v4_freeze_bundle(manifest, out / MODEL_FREEZE_DIR,
                                  sealed_final_inventory_sha256=args.sealed_final_inventory_sha256, g5_diagnostic=g5,
                                  emp_pmf_dev=dev)
    check = mu_hat_check_v4(block)
    _warn_mu_hat(check, fit.model_id)
    run = {"argv": args.argv, "rehearsal": bool(args.rehearsal), "model_id": fit.model_id,
           "dev_fit_sha256": args.dev_fit_sha256, "wp5_contract_file_sha256": contract_sha,
           "wp5_contract_dev_check": dev_check, "h1b_report_file_sha256": h1b_sha, "final_schedule_hashes_file_sha256": hashes_sha,
           "g5_report": g5_report, "g5_outcome": g5["outcome"], "model_freeze": _freeze_info(info),
           "mu_hat_check": check}
    _write_new(out / CLI_RUN_FILE, run)
    return {"out": str(out), "receipt_sha256": info["receipt_sha256"], "mu_hat_check": check["status"]}


def _cmd_wp5_contract(args: Any) -> dict[str, Any]:
    """``wp5-contract`` (reviewer ruling 2026-12-09 WP5 contract writer): ``--dry-run`` prints the values as the
    re-sign record's rows and writes nothing; otherwise the signed re-sign record is checked and the FROZEN_WP5
    contract is written once to ``<out>/wp5-contract.json`` (with the run record); only paths and SHA-256 are printed."""
    from analysis.preregistered import wp5_contract as wc

    if args.unsupported:
        return _cmd_wp5_unsupported(args)
    rep = _replacement_args(args)
    contract, outcomes = wp5_contract_values(
        args.wp5_decision, args.wp5_decision_sha256, args.dev_fit, args.dev_fit_sha256, args.campaign_dir,
        replacement_campaign_dir=rep["replacement_campaign_dir"],
        topup_campaign_dir=getattr(args, "topup_campaign_dir", None), rehearsal=bool(args.rehearsal))
    values = {**_flat(contract), **outcomes, "analysis_code_hash": analysis_code_hash()}
    release_check = release_json_check(args.campaign_dir)  # reviewer ruling 2026-12-10 Q45 (b): report only
    _report_release_check(release_check)
    if args.dry_run:
        if args.resign_record is not None:
            raise ValueError("--dry-run takes no --resign-record (the record is signed after the dry run)")
        print("\n".join(wp5_resign_rows(values)))
        return {"dry_run": True, "written": None}
    if args.resign_record is None:
        raise ValueError("WP5_RESIGN_NOT_SIGNED: wp5-contract needs --resign-record (or --dry-run)")
    record = Path(args.resign_record).read_bytes()
    signoff = check_resign_record(record.decode("utf-8"), values, rehearsal=bool(args.rehearsal))
    contract["calibration_provenance"]["decision_record_sha256"] = _sha256_bytes(record)
    contract["contract_sha256"] = wc.compute_contract_sha256(contract)
    wc.validate_frozen_wp5_contract(contract, kernel_uses_q_adm=False)
    out = Path(args.out)
    out.mkdir(parents=True)
    contract_sha = _write_new(out / WP5_CONTRACT_FILE, contract)
    run = {"argv": args.argv, "rehearsal": bool(args.rehearsal), "wp5_decision_sha256": args.wp5_decision_sha256,
           "dev_fit_sha256": args.dev_fit_sha256, "resign_record": str(args.resign_record),
           "resign_signoff": signoff, "wp5_contract_path": str(out / WP5_CONTRACT_FILE),
           "wp5_contract_file_sha256": contract_sha, "contract_sha256": contract["contract_sha256"],
           "decision_record_sha256": contract["calibration_provenance"]["decision_record_sha256"],
           "release_json_check": release_check}
    _write_new(out / CLI_RUN_FILE, run)
    return {"wp5_contract": str(out / WP5_CONTRACT_FILE), "wp5_contract_file_sha256": contract_sha,
            "contract_sha256": contract["contract_sha256"],
            "decision_record_sha256": contract["calibration_provenance"]["decision_record_sha256"]}


def _cmd_wp5_unsupported(args: Any) -> dict[str, Any]:
    """``wp5-contract --unsupported`` (reviewer ruling 2026-12-10 Q47 (1)): the UNSUPPORTED contract from the WP5
    decision report (``wp5_unsupported_contract``), written once to ``<out>/wp5-contract.json`` with the run record;
    ``--dry-run`` prints it and writes nothing."""
    if args.resign_record is not None:
        raise ValueError("--unsupported takes no --resign-record (the WP5 record is re-signed only for FROZEN_WP5, "
                         "§4 :123)")
    contract, bindings, code = wp5_unsupported_contract(
        args.wp5_decision, args.wp5_decision_sha256, args.dev_fit, args.dev_fit_sha256, args.campaign_dir,
        rehearsal=bool(args.rehearsal))
    release_check = release_json_check(args.campaign_dir)  # reviewer ruling 2026-12-10 Q45 (b): report only
    _report_release_check(release_check)
    if args.dry_run:
        print(json.dumps(contract, sort_keys=True))
        return {"dry_run": True, "written": None}
    out = Path(args.out)
    out.mkdir(parents=True)
    contract_sha = _write_new(out / WP5_CONTRACT_FILE, contract)
    run = {"argv": args.argv, "rehearsal": bool(args.rehearsal), "unsupported": True, "decision": code,
           "wp5_decision_sha256": args.wp5_decision_sha256, "dev_fit_sha256": args.dev_fit_sha256,
           "bindings": bindings, "wp5_contract_path": str(out / WP5_CONTRACT_FILE),
           "wp5_contract_file_sha256": contract_sha, "release_json_check": release_check}
    _write_new(out / CLI_RUN_FILE, run)
    return {"wp5_contract": str(out / WP5_CONTRACT_FILE), "wp5_contract_file_sha256": contract_sha,
            "status": "UNSUPPORTED", "decision": code}


def _cmd_freeze_3b(args: Any) -> dict[str, Any]:
    from analysis.adapter.common import run_plans
    from analysis.main import service_model as sm
    from analysis.preregistered.campaign_rows import check_asset_root

    check_asset_root(args.campaign_dir, args.asset_root)
    fit3 = load_dev_fit(args.dev_fit, expected_sha256=args.dev_fit_sha256)
    if fit3.model_id != EXTERNAL_MODEL_ID:
        raise ValueError(f"freeze-3b freezes {EXTERNAL_MODEL_ID}; the 7B DEV fit goes to freeze")
    parent, _ = _verified_bundle(args.parent_manifest, args.parent_receipt, args.parent_receipt_sha256)
    q1, contract_sha = _read_json_file(args.wp5_contract, "WP5 contract")
    final_plans = run_plans(args.final_config)
    hashes, hashes_sha = _model_final_hashes(args.final_schedule_hashes, final_plans, fit3.model_id)
    rows = None
    if fit3.selection_report is not None and sm.family_parts(fit3.selection_report.winning_family)[1]:
        dev3, _ = _dev_rows_of_provenance(fit3.provenance, fit3.model_id, args.campaign_dir, args.asset_root,
                                          args.config, label="freeze-3b", **_topup_args(args))
        rows = list(dev3.train_rho)
    if (args.g1_3b is None) != (args.g1_3b_sha256 is None):
        raise ValueError("freeze-3b: --g1-3b and --g1-3b-sha256 go together")
    g1_3b = None if args.g1_3b is None else read_g1_3b(args.g1_3b, args.g1_3b_sha256)
    manifest = freeze_3b_v4(fit3, parent=parent, q1_state_contract=q1, final_schedule_hashes=hashes,
                            final_plans=final_plans, train_rho_rows=rows, g1_3b=g1_3b)
    out = Path(args.out)
    out.mkdir(parents=True)
    info = write_v4_freeze_bundle(manifest, out / MODEL_FREEZE_DIR,
                                  sealed_final_inventory_sha256=args.sealed_final_inventory_sha256,
                                  g5_diagnostic=g5_not_evaluated_status(G5_NOT_EVALUATED_3B),
                                  parent_manifest_sha256=parent.manifest_sha256)
    check = mu_hat_check_v4(v4_block(manifest))
    _warn_mu_hat(check, fit3.model_id)
    run = {"argv": args.argv, "rehearsal": bool(args.rehearsal), "model_id": fit3.model_id,
           "dev_fit_sha256": args.dev_fit_sha256, "parent_manifest_sha256": parent.manifest_sha256,
           "wp5_contract_file_sha256": contract_sha, "final_schedule_hashes_file_sha256": hashes_sha,
           "model_freeze": _freeze_info(info), "mu_hat_check": check}
    if g1_3b is not None:  # gate readings note 2026-12-11 §1 point 2
        run["g1_3b"] = {"path": g1_3b["path"], "sha256": g1_3b["sha256"], "outcome": g1_3b["outcome"]}
    _write_new(out / CLI_RUN_FILE, run)
    return {"out": str(out), "receipt_sha256": info["receipt_sha256"], "mu_hat_check": check["status"]}


def _cmd_evaluate(args: Any) -> dict[str, Any]:
    """FINAL scoring. Every check that needs no FINAL file runs before the sealed gate logs its opening."""
    import analysis.adapter.final_bundles as fb
    from analysis.adapter.common import load_scenario_freeze, run_plans
    from analysis.preregistered import campaign_rows as cr

    three = (args.manifest_3b, args.receipt_3b, args.receipt_3b_sha256)
    if any(a is not None for a in three) and not all(a is not None for a in three):
        raise ValueError("--manifest-3b, --receipt-3b and --receipt-3b-sha256 go together")
    if all(a is not None for a in three) == bool(args.external3b_not_frozen):
        raise ValueError("give either the 3B freeze (--manifest-3b ...) or --external3b-not-frozen, not both or neither")
    cr.check_asset_root(args.campaign_dir, args.asset_root)
    man7, receipt7 = _verified_bundle(args.manifest, args.receipt, args.receipt_sha256)
    if REFIT_3B_BLOCK_KEY in v4_block(man7):
        raise ValueError("--manifest must be the 7B freeze; the 3B freeze goes to --manifest-3b")
    man3 = None
    if three[0] is not None:
        man3, _ = _verified_bundle(*three)
        verify_carried_manifest(man3, parent=man7)
    emp_record, emp = None, None
    bundle_dir = Path(args.manifest).parent
    if (bundle_dir / EMP_PMF_RECORD_FILE).exists():
        emp_record = read_emp_pmf_record(bundle_dir)
        if emp_record["status"] == "FITTED":  # Q32 (d): refit from the DEV TRAIN rows, checked by digest at scoring
            dev_args = (args.dev_campaign_dir, args.dev_asset_root, args.dev_config)
            if not all(a is not None for a in dev_args):
                raise ValueError("M3-empPMF is refitted from DEV TRAIN rows at FINAL scoring (Q32 d): give "
                                 "--dev-campaign-dir, --dev-config and --dev-asset-root")
            cr.check_asset_root(args.dev_campaign_dir, args.dev_asset_root)
            dev, _ = _dev_rows_of_provenance(man7.freeze_context.selection_provenance, H3_MODEL_ID, *dev_args,
                                             label="evaluate", **_replacement_args(args), **_topup_args(args))
            emp = fit_emp_pmf_from_dev(dev)
    s7_inputs = None if args.s7_inputs is None else _read_json_file(args.s7_inputs, "S7 inputs")[0]
    m8_inputs = None if args.m8_inputs is None else _read_json_file(args.m8_inputs, "M8 inputs")[0]
    freeze = load_scenario_freeze(args.campaign_dir)
    plans = run_plans(args.final_config)
    _evaluate_pre_opening_checks(man7, receipt7, man3, plans=plans, freeze=freeze, asset_root=args.asset_root,
                                 out=Path(args.out), s7_inputs=s7_inputs, m8_inputs=m8_inputs)
    # the sealed gate binds each FINAL run to its own model's frozen schedule and checks the ledger before it
    # logs the opening (F10, reviewer ruling 2026-12-09 Q37)
    gate = cr.open_sealed_final_gate(
        args.campaign_dir, copy_receipt=args.copy_receipt, freeze=freeze,
        main7b=cr.FrozenBinding(Path(args.manifest), Path(args.receipt), args.receipt_sha256),
        external3b=None if man3 is None else cr.FrozenBinding(Path(three[0]), Path(three[1]), str(three[2])),
        external3b_not_frozen=bool(args.external3b_not_frozen), opening_log=args.opening_log,
        reopen_reason=args.reopen_reason, final_plans=plans, asset_root=Path(args.asset_root),
        expected_main7b_manifest_sha256=man7.manifest_sha256)
    if gate.manifest_sha256 != man7.manifest_sha256:  # checked by the gate before the opening; kept as a repeat
        raise ValueError("the sealed gate opened another 7B manifest than the one verified here")
    # excluded runs are not refused here: score_final_v4 / score_e5_v4 tie them to the ledger (Q33 g)
    bundles, adapter_report = fb.final_bundles(args.campaign_dir, args.asset_root, gate=gate,
                                               plans=plans, freeze=freeze, allow_excluded_runs=True)
    by_model: dict[str, list[dict[str, Any]]] = {H3_MODEL_ID: [], EXTERNAL_MODEL_ID: []}
    for b in bundles:
        if b.get("model_id") not in by_model:
            raise ValueError(f"FINAL bundle {b.get('run_id')!r} of unknown model {b.get('model_id')!r}")
        by_model[str(b["model_id"])].append(b)
    ledger_sha = gate.sealed.source_ledger_sha256
    rep7 = score_final_v4(man7, by_model[H3_MODEL_ID], campaign_dir=args.campaign_dir,
                          expected_ledger_sha256=ledger_sha, expected_manifest_sha256=man7.manifest_sha256,
                          freeze_receipt=receipt7, emp_pmf=emp, emp_pmf_record=emp_record, s7_inputs=s7_inputs,
                          m8_inputs=m8_inputs)
    rep5 = score_e5_v4(man7, man3, by_model[EXTERNAL_MODEL_ID], campaign_dir=args.campaign_dir,
                       expected_ledger_sha256=ledger_sha, expected_sha256_7b=man7.manifest_sha256,
                       expected_sha256_3b=None if man3 is None else man3.manifest_sha256)
    out = Path(args.out)
    out.mkdir(parents=True)
    final_sha = _write_new(out / FINAL_REPORT_FILE, rep7)
    e5_sha = _write_new(out / E5_REPORT_FILE, rep5)
    opening = {"event": gate.opening_event, "time_utc": gate.opening_time_utc,
               "line_sha256": gate.opening_line_sha256}
    run = {"argv": args.argv, "rehearsal": bool(args.rehearsal), "manifest_sha256": man7.manifest_sha256,
           "receipt_sha256": args.receipt_sha256,
           "manifest_3b_sha256": None if man3 is None else man3.manifest_sha256, "opening": opening,
           "ledger_sha256": ledger_sha, "adapter_report": _jsonable(adapter_report),
           "outputs": {FINAL_REPORT_FILE: final_sha, E5_REPORT_FILE: e5_sha}}
    _write_new(out / CLI_RUN_FILE, run)
    return {"out": str(out), "outputs": run["outputs"]}  # digests only: FINAL values are never printed


def _evaluate_pre_opening_checks(
    man7: Any, receipt7: Mapping[str, Any], man3: Any | None, *, plans: Mapping[str, Any], freeze: Any, asset_root: Path, out: Path,
    s7_inputs: Any, m8_inputs: Any,
) -> None:
    """Refusals of ``evaluate`` that need no FINAL content, run before the sealed gate logs its opening (F10,
    reviewer ruling 2026-12-09 Q37). Each repeats, before the opening, a refusal that otherwise fires after it:

    - the 7B freeze receipt is the v2 receipt of this manifest with its G5 block (``_g5_of_receipt``, otherwise
      in ``evaluate_final_v4``);
    - the 3B frozen ``deadlines_s`` are the scenario freeze's external3b grid in seconds (an E5 bundle's
      ``Deadlines``, ``final_bundles``; otherwise ``_check_deadlines`` in ``evaluate_e5_v4``);
    - the 7B FINAL open-loop runs share one lambda-hat_cap in the scenario freeze (``final_lambda_cap_v4`` on
      every planned run: a subset of runs then shares it too);
    - the S7 / M8 inputs have the keys ``evaluate_final_v4`` reads (``wald``; ``inventory_by_request``,
      ``repeat_subset``), and the M8 inventory holds every scheduled 7B FINAL request (``_m8_rows``);
    - ``--out`` can be created (its nearest existing ancestor is a writable directory).
    The per-model schedule binding and the ledger checks run inside ``open_sealed_final_gate``."""
    import os

    from analysis.adapter.common import OPEN_LOOP_MODES, plan_field

    _g5_of_receipt(receipt7, man7)
    if man3 is not None:
        from analysis.adapter.common import frozen_deadlines_s

        frozen3 = tuple(float(d) for d in man3.freeze_context.evaluation_policy["deadlines_s"])
        grid3 = frozen_deadlines_s(freeze, EXTERNAL_MODEL_ID)
        if frozen3 != grid3:
            raise ValueError(f"the 3B frozen deadlines_s {list(frozen3)} are not the scenario freeze's {EXTERNAL_MODEL_ID} "
                             f"grid in seconds {list(grid3)} (E5 bundles carry that grid; O2)")
    final7 = {rid: p for rid, p in sorted(plans.items())
              if plan_field(p, "split") == "FINAL" and str(plan_field(p, "model_id")) == H3_MODEL_ID}
    rates = {}
    for rid, p in final7.items():
        sched = freeze.concrete_schedules.get(rid)
        if str(plan_field(p, "arrival_mode")) in OPEN_LOOP_MODES and sched is not None:
            rates[rid] = {"rho_target": plan_field(p, "rho_nominal"), "planned_rate_rps": float(sched.actual_lambda)}
    if rates:
        final_lambda_cap_v4(rates, dev_lambda_cap_rps=None)
    if s7_inputs is not None and not (isinstance(s7_inputs, Mapping) and "wald" in s7_inputs):
        raise ValueError("--s7-inputs must be a JSON object with 'wald' (S7 inputs of evaluate_final_v4)")
    if m8_inputs is not None:
        if not (isinstance(m8_inputs, Mapping) and isinstance(m8_inputs.get("inventory_by_request"), Mapping)
                and isinstance(m8_inputs.get("repeat_subset"), Mapping)):
            raise ValueError("--m8-inputs must be a JSON object with 'inventory_by_request' and 'repeat_subset' "
                             "objects (M8 inputs of evaluate_final_v4)")
        from analysis.preregistered.campaign_rows import inventory_rows

        by_run, _ = inventory_rows(Path(asset_root), sorted(final7))
        absent = sorted(str(r["request_id"]) for rows in by_run.values() for r in rows
                        if str(r["request_id"]) not in m8_inputs["inventory_by_request"])
        if absent:
            raise ValueError(f"M8: scheduled 7B FINAL requests are not in the M8 inventory: {absent[:5]}")
    anc = Path(out).absolute().parent
    while not anc.exists():
        anc = anc.parent
    if not anc.is_dir() or not os.access(anc, os.W_OK | os.X_OK):
        raise ValueError(f"--out {out} cannot be created: {anc} is not a writable directory")


def _rehearsal_guard(campaign_dir: Path, *, rehearsal_flag: bool, out: Path) -> None:
    """``nvidia_rehearsal.analysis_guard`` (``--rehearsal`` exactly when the data is a rehearsal; a rehearsal
    output only under ``~/paper1-results/rehearsal/``). One shared guard (F12, reviewer ruling 2026-12-09 Q36):
    its scan never lists or opens ``sealed-final/``. After the sealed gate opens, ``load_rows`` refuses a
    rehearsal FINAL bundle unless ``allow_rehearsal_data`` is open (``refuse_rehearsal_bundle``)."""
    from paper1 import nvidia_rehearsal

    nvidia_rehearsal.analysis_guard(campaign_dir, rehearsal_flag=rehearsal_flag, out=out)


def _campaigns_read(args: Any) -> list[Path]:
    cmd = args.cmd
    if cmd == "evaluate":
        dirs = [args.campaign_dir, args.dev_campaign_dir]
    else:
        dirs = [args.campaign_dir]
    dirs.append(getattr(args, "replacement_campaign_dir", None))
    dirs.append(getattr(args, "topup_campaign_dir", None))
    return [Path(d) for d in dirs if d is not None]


def _parser() -> Any:
    import argparse

    parser = argparse.ArgumentParser(prog="python -m analysis.main.pipeline_v4",
                                     description="The campaign v4 analysis chain (Plan D Task 11).")
    sub = parser.add_subparsers(dest="cmd", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--out", type=Path, required=True)
    common.add_argument("--rehearsal", action="store_true",
                        help="read a rehearsal campaign (output must be under ~/paper1-results/rehearsal/)")
    dev = argparse.ArgumentParser(add_help=False)
    for flag in ("--campaign-dir", "--asset-root", "--config"):
        dev.add_argument(flag, type=Path, required=True)
    repl = argparse.ArgumentParser(add_help=False)
    repl.add_argument("--replacement-campaign-dir", type=Path)
    repl.add_argument("--replacement-config", type=Path)
    # reviewer ruling 2026-12-09 Q41: the DR-4 §5 top-up campaign (seed 113 TRAIN) and its config
    topa = argparse.ArgumentParser(add_help=False)
    topa.add_argument("--topup-campaign-dir", type=Path)
    topa.add_argument("--topup-config", type=Path)
    frz = argparse.ArgumentParser(add_help=False)
    frz.add_argument("--dev-fit", type=Path, required=True)
    frz.add_argument("--dev-fit-sha256", required=True)
    frz.add_argument("--wp5-contract", type=Path, required=True)
    frz.add_argument("--final-config", type=Path, required=True)
    frz.add_argument("--final-schedule-hashes", type=Path, required=True)
    frz.add_argument("--sealed-final-inventory-sha256", required=True)
    parent = argparse.ArgumentParser(add_help=False)
    for flag in ("--parent-manifest", "--parent-receipt"):
        parent.add_argument(flag, type=Path)
    parent.add_argument("--parent-receipt-sha256")
    f = sub.add_parser("fit-dev", parents=[common, dev, repl, topa, parent])
    f.add_argument("--model-id", choices=[H3_MODEL_ID, EXTERNAL_MODEL_ID], required=True)
    z = sub.add_parser("freeze", parents=[common, dev, repl, topa, frz])
    z.add_argument("--pre-final-gate", type=Path)
    z3 = sub.add_parser("freeze-3b", parents=[common, dev, topa, frz, parent])
    # gate readings note 2026-12-11 §1 point 2: the attested G1-3B file (wp5_attest --gate G1-3B)
    z3.add_argument("--g1-3b", type=Path)
    z3.add_argument("--g1-3b-sha256")
    w = sub.add_parser("wp5-contract", parents=[common, repl])
    w.add_argument("--campaign-dir", type=Path, required=True)
    w.add_argument("--wp5-decision", type=Path, required=True)
    w.add_argument("--wp5-decision-sha256", required=True)
    w.add_argument("--dev-fit", type=Path, required=True)
    w.add_argument("--dev-fit-sha256", required=True)
    w.add_argument("--resign-record", type=Path)
    w.add_argument("--dry-run", action="store_true")
    # reviewer ruling 2026-12-10 Q47 (1): the UNSUPPORTED contract from a decision that is not eligible
    w.add_argument("--unsupported", action="store_true")
    w.add_argument("--topup-campaign-dir", type=Path)
    e = sub.add_parser("evaluate", parents=[common, repl, topa])
    for flag in ("--manifest", "--receipt", "--campaign-dir", "--copy-receipt", "--asset-root", "--final-config",
                 "--opening-log"):
        e.add_argument(flag, type=Path, required=True)
    e.add_argument("--receipt-sha256", required=True)
    for flag in ("--manifest-3b", "--receipt-3b", "--dev-campaign-dir", "--dev-config", "--dev-asset-root",
                 "--s7-inputs", "--m8-inputs"):
        e.add_argument(flag, type=Path)
    e.add_argument("--receipt-3b-sha256")
    e.add_argument("--external3b-not-frozen", action="store_true")
    e.add_argument("--reopen-reason")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """``python -m analysis.main.pipeline_v4 {fit-dev,freeze,freeze-3b,wp5-contract,evaluate}``; 0 on success, 2 refused."""
    import sys
    from contextlib import nullcontext

    argv = list(sys.argv[1:] if argv is None else argv)
    args = _parser().parse_args(argv)
    args.argv = argv
    if args.cmd == "freeze-3b" and None in (args.parent_manifest, args.parent_receipt, args.parent_receipt_sha256):
        print("refused: freeze-3b needs --parent-manifest, --parent-receipt and --parent-receipt-sha256",
              file=sys.stderr)
        return 2
    if args.out.exists() or args.out.is_symlink():
        print(f"refusing to overwrite {args.out}", file=sys.stderr)
        return 2
    from analysis.main.service_model import ManifestIntegrityError
    from analysis.preregistered.campaign_rows import allow_rehearsal_data

    handler = {"fit-dev": _cmd_fit_dev, "freeze": _cmd_freeze, "freeze-3b": _cmd_freeze_3b,
               "wp5-contract": _cmd_wp5_contract, "evaluate": _cmd_evaluate}[args.cmd]
    try:
        for campaign in _campaigns_read(args):
            _rehearsal_guard(campaign, rehearsal_flag=args.rehearsal, out=args.out)
        with allow_rehearsal_data() if args.rehearsal else nullcontext():
            summary = handler(args)
    except (ValueError, ManifestIntegrityError, OSError, KeyError, TypeError) as exc:
        print(f"refused: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(summary, sort_keys=True))
    return 0


__all__ = [
    "B0_FAMILY",
    "DECOMPOSITION_CELLS",
    "DECOMPOSITION_MODELS",
    "DEV_FIT_SCHEMA",
    "DIAGNOSTIC_MODELS_V4",
    "E3_LOADS_V4",
    "EMP_PMF_RECORD_FILE",
    "FAMILIES_V4",
    "G5_NOT_EVALUATED_3B",
    "H3_MODEL_ID",
    "L_BIN_RANGES_V4",
    "M3_3B_RHO_NOM_RANGE",
    "M3_NO_ELIGIBLE_KERNEL",
    "M8_FINAL_SCHEMA",
    "MODELS_V4",
    "OPEN_DEV_SELECTION_LOADS",
    "OPEN_DEV_SELECTION_SEEDS",
    "ORACLE_ALIGNMENT_LIMITATION",
    "V4_BLOCK_KEY",
    "V4_RHO_FIT_ROWS_3B",
    "DevFit",
    "DevRows",
    "EmpPmfFitError",
    "EmpPmfUnsupportedError",
    "EmpiricalLengthPmf",
    "b4_fallback_rows",
    "carried_selection_report",
    "cdf_grid_run",
    "crps_block_v4",
    "deadline_source_v4",
    "dev_row_sets",
    "emp_pmf_record_of",
    "emp_pmf_support",
    "evaluate_e5_v4",
    "evaluate_final_v4",
    "fallback_rows_block",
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
    "h1_v4",
    "h1b_check_v4",
    "h2_decomposition_v4",
    "h2_v4",
    "h3_dev_v4",
    "h4_v4",
    "l_bin_of",
    "ladder_status_v4",
    "lambda_max_v4",
    "load_dev_fit",
    "m8_final_v4",
    "main",
    "measured_run",
    "mu_hat_check_of_fit",
    "mu_hat_check_v4",
    "mu_hat_used_of_fit",
    "oracle_scenario",
    "predict_run",
    "q_adm_residual_diagnostic",
    "read_emp_pmf_record",
    "refit_3b_kernel",
    "release_json_check",
    "rq3_v4",
    "s7_block_v4",
    "score_cell_v4",
    "score_e5_v4",
    "sensitivity_block",
    "stationary_curves_v4",
    "v4_block",
    "verify_carried_manifest",
    "verify_g5_selection_report_v4",
    "wp5_contract_dev_check",
    "wp5_contract_values",
    "wp5_resign_rows",
    "wp5_unsupported_contract",
    "write_dev_fit",
    "write_v4_freeze_bundle",
]


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
