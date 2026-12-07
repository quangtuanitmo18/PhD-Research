"""Pre-DEV note §1 (signed 2026-12-05) in code: WP5 G5 under the v4 contract.

Category A, reviewer ruling 2026-12-07 C.1 (phase-1 audit report §3, defect D1). Under the v4 contract
no OPEN-DEV SELECTION cell is a tail cell, p99 is ``NOT_TAIL_CELL`` at 0.40, 0.75 and 0.92, the "at
least one tail open cell" requirement and the tail completion floor do not apply to G5, and the
declared region RHO040/075/092 is passed explicitly. Earlier campaigns keep today's behaviour.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

import pytest

from analysis.main.evaluate import (
    SELECTION_CONTRACT_V4,
    V4_G5_DECLARED_OPERATING_REGION,
    _is_tail_selection_cell,
    _selection_overall_decision,
    canonical_schedule_rows_sha256,
    compute_fitted_model_sha256,
    evaluate_selection_adequacy,
    verify_selection_adequacy_report,
)
from analysis.main.service_model import (
    QueuePolicy,
    S0Policy,
    fit_s0,
    select_service_family,
)
from analysis.main.uncertainty import UncertaintyPolicy
from tests.analysis.t8_fixtures import make_t8_selection_fixture

_DRAIN_OK: dict[str, Any] = {"drained": True, "active_after_drain": 0, "waiting_after_drain": 0}
_POL = UncertaintyPolicy.default()


@pytest.mark.parametrize("rho", [0.40, 0.75, 0.92])
def test_v4_open_dev_selection_cell_is_never_a_tail_cell(rho: float) -> None:
    kw = {"cell_id": f"OPEN-DEV:RHO{round(rho * 100):03d}", "stage": "OPEN-DEV",
          "arrival_mode": "POISSON_RHO", "rho_val": rho, "uncertainty_policy": _POL}
    assert _is_tail_selection_cell(**kw, selection_contract=SELECTION_CONTRACT_V4) is False


def test_legacy_contract_keeps_open_dev_tail_cells() -> None:
    kw = {"stage": "OPEN-DEV", "arrival_mode": "POISSON_RHO", "uncertainty_policy": _POL}
    assert _is_tail_selection_cell(cell_id="OPEN-DEV:RHO075", rho_val=0.75, **kw) is True
    assert _is_tail_selection_cell(cell_id="OPEN-DEV:RHO092", rho_val=0.92, **kw) is True
    assert _is_tail_selection_cell(cell_id="OPEN-DEV:RHO040", rho_val=0.40, **kw) is False


def test_unknown_selection_contract_refused() -> None:
    with pytest.raises(ValueError, match="selection_contract"):
        _is_tail_selection_cell(cell_id="OPEN-DEV:RHO075", stage="OPEN-DEV", arrival_mode="POISSON_RHO",
                                rho_val=0.75, uncertainty_policy=_POL, selection_contract="nvidia-campaign-v3")


def test_v4_decision_can_be_adequate_without_a_tail_cell() -> None:
    kw = {"is_diagnostic_only": False, "has_uncovered_region": False,
          "open_cids": ["OPEN-DEV:RHO040", "OPEN-DEV:RHO075", "OPEN-DEV:RHO092"], "tail_open_cids": [],
          "cell_decisions": ["ADEQUATE_IN_DECLARED_REGION"] * 3}
    assert _selection_overall_decision(**kw, selection_contract=SELECTION_CONTRACT_V4) == (
        "PREDICTIVE_QUEUE_SIMULATION", "ADEQUATE_IN_DECLARED_REGION")
    # Earlier campaigns: the missing tail open cell still blocks ADEQUATE (unchanged behaviour).
    assert _selection_overall_decision(**kw, selection_contract=None) == (
        "PREDICTIVE_QUEUE_SIMULATION", "INCONCLUSIVE")
    # v4 keeps every other requirement.
    assert _selection_overall_decision(**{**kw, "open_cids": []}, selection_contract=SELECTION_CONTRACT_V4)[1] \
        == "INCONCLUSIVE"
    assert _selection_overall_decision(**{**kw, "has_uncovered_region": True},
                                       selection_contract=SELECTION_CONTRACT_V4)[1] == "INCONCLUSIVE"
    bad = {**kw, "cell_decisions": ["ADEQUATE_IN_DECLARED_REGION", "NOT_ADEQUATE", "INCONCLUSIVE"]}
    assert _selection_overall_decision(**bad, selection_contract=SELECTION_CONTRACT_V4)[1] == "NOT_ADEQUATE"


def test_v4_region_constant_is_the_three_open_dev_loads() -> None:
    assert V4_G5_DECLARED_OPERATING_REGION == (
        "OPEN-DEV:POISSON_RHO:rho=0.40",
        "OPEN-DEV:POISSON_RHO:rho=0.75",
        "OPEN-DEV:POISSON_RHO:rho=0.92",
    )


# ---------------------------------------------------------------- end to end (small fixture)


@pytest.fixture(scope="module")
def fitted() -> tuple[Any, Any, Any]:
    train, selection, lm = make_t8_selection_fixture()
    sel_rep = select_service_family(train, selection, families=("lognormal",), length_model=lm)
    s0_train = [{**r, "completed": True, "state_qualified": True, "arrival_mode": "SEQUENTIAL", "stage": "E1",
                 "c_adm": 1, "q_adm": 0} for r in train]
    s0_fit = fit_s0(s0_train, winning_family=sel_rep.winning_family, length_model=lm,
                    policy=S0Policy(min_rows_per_mode=1))
    return sel_rep, lm, s0_fit


def _open_dev_rows(stage: str, rho: float, cell: str) -> tuple[list[dict[str, Any]], dict[str, str], list[dict]]:
    rows: list[dict[str, Any]] = []
    anchors: dict[str, str] = {}
    bundles: list[dict[str, Any]] = []
    for seed in (47, 61, 79):
        rid = f"v4-{cell}-seed{seed}"
        row = {"attempt_index": 0, "request_id": f"{rid}-measurement-00000", "run_id": rid, "model_id": "main7b",
               "stage": stage, "cell_id": cell, "arrival_mode": "POISSON_RHO", "rho_target": rho,
               "planned_rate_rps": 1.0, "phase": "MEASUREMENT", "planned_offset_s": 0.0, "arrival_s": 0.0,
               "generation_mode": "FIXED_LENGTH", "task_class": "SYNTHETIC_RETRIEVAL", "completed": True,
               "state_qualified": True, "input_tokens": 64, "output_max_tokens": 8, "output_tokens": 8,
               "c_adm": 1, "q_adm": 0, "split": "SELECTION", "wait_s": 0.1, "service_s": 0.2, "total_s": 0.3}
        sched = [{"attempt_index": 0, "request_id": row["request_id"], "phase": "MEASUREMENT",
                  "planned_offset_s": 0.0, "input_tokens": 64, "output_max_tokens": 8,
                  "task_class": "SYNTHETIC_RETRIEVAL", "generation_mode": "FIXED_LENGTH"}]
        anchors[rid] = canonical_schedule_rows_sha256(sched)
        rows.append(row)
        bundles.append({"run_id": rid, "model_id": "main7b", "stage": stage, "arrival_mode": "POISSON_RHO",
                        "workload_id": "MIX1", "rho_target": rho, "planned_rate_rps": 1.0,
                        "schedule_sha256": anchors[rid], "planned_schedule": sched, "records": [row],
                        "drain_evidence": dict(_DRAIN_OK)})
    return rows, anchors, bundles


def _common(fitted: tuple[Any, Any, Any], anchors: dict[str, str]) -> dict[str, Any]:
    sel_rep, lm, s0_fit = fitted
    return {"selection_report": sel_rep, "length_model": lm, "s0_fit": s0_fit,
            "queue_policy": QueuePolicy(arrival_source="FROZEN_CONCRETE_SCHEDULE", mc_replications=2, base_seed=42,
                                        final_schedule_sha256_by_run=anchors),
            "uncertainty_policy": _POL, "deadlines_s": (0.3,), "train_split_sha256": "a" * 64,
            "selection_split_sha256": "b" * 64,
            "fitted_model_sha256": compute_fitted_model_sha256(sel_rep, lm, s0_fit)}


@pytest.mark.parametrize("rho,cell", [(0.75, "RHO075"), (0.92, "RHO092")])
def test_v4_selection_report_marks_p99_not_tail_cell(fitted, rho: float, cell: str) -> None:
    rows, anchors, bundles = _open_dev_rows("OPEN-DEV", rho, cell)
    rep = evaluate_selection_adequacy(rows, selection_bundles=bundles, **_common(fitted, anchors),
                                      declared_operating_region=V4_G5_DECLARED_OPERATING_REGION,
                                      selection_contract=SELECTION_CONTRACT_V4)
    cid = f"OPEN-DEV:{cell}"
    assert rep["selection_contract"] == SELECTION_CONTRACT_V4
    assert rep["cells"][cid]["in_declared_region"] is True
    assert rep["cells"][cid]["pipeline_targets"]["p99_latency"]["status"] == "NOT_TAIL_CELL"
    assert rep["pipeline_targets"]["p99_latency"] == {"status": "NOT_TAIL_CELL", "interval": None}


def test_legacy_selection_report_unchanged_for_open_dev_tail_cell(fitted) -> None:
    rows, anchors, bundles = _open_dev_rows("OPEN-DEV", 0.75, "RHO075")
    rep = evaluate_selection_adequacy(rows, selection_bundles=bundles, **_common(fitted, anchors),
                                      declared_operating_region=("E3:POISSON_RHO:rho=0.40..0.75",))
    assert "selection_contract" not in rep
    assert rep["cells"]["OPEN-DEV:RHO075"]["pipeline_targets"]["p99_latency"]["status"] != "NOT_TAIL_CELL"


def test_v4_selection_refuses_the_code_default_region(fitted) -> None:
    rows, anchors, bundles = _open_dev_rows("OPEN-DEV", 0.75, "RHO075")
    with pytest.raises(ValueError, match="declared region"):
        evaluate_selection_adequacy(rows, selection_bundles=bundles, **_common(fitted, anchors),
                                    selection_contract=SELECTION_CONTRACT_V4)
    with pytest.raises(ValueError, match="declared region"):
        evaluate_selection_adequacy(rows, selection_bundles=bundles, **_common(fitted, anchors),
                                    declared_operating_region=("OPEN-DEV:POISSON_RHO:rho=0.40..0.75",),
                                    selection_contract=SELECTION_CONTRACT_V4)


def test_verifier_refuses_a_contract_mismatch(fitted) -> None:
    rows, anchors, bundles = _open_dev_rows("OPEN-DEV", 0.75, "RHO075")
    common = _common(fitted, anchors)
    rep = evaluate_selection_adequacy(rows, selection_bundles=bundles, **common,
                                      declared_operating_region=V4_G5_DECLARED_OPERATING_REGION,
                                      selection_contract=SELECTION_CONTRACT_V4)
    sha = hashlib.sha256(json.dumps(rep, sort_keys=True).encode()).hexdigest()
    vkw = {"actual_selection_adequacy_sha256": sha, "expected_selection_adequacy_sha256": sha,
           "selection_records": rows, "selection_report": common["selection_report"],
           "length_model": common["length_model"], "s0_fit": common["s0_fit"],
           "queue_policy": common["queue_policy"], "uncertainty_policy": _POL, "deadlines_s": (0.3,),
           "actual_train_split_sha256": "a" * 64, "actual_selection_split_sha256": "b" * 64,
           "selection_bundles": bundles}
    with pytest.raises(RuntimeError, match="selection_contract"):
        verify_selection_adequacy_report(rep, **vkw)  # a v4 report read as an earlier campaign
    legacy = {k: v for k, v in rep.items() if k != "selection_contract"}
    with pytest.raises(RuntimeError, match="selection_contract"):
        verify_selection_adequacy_report(legacy, **vkw, selection_contract=SELECTION_CONTRACT_V4)


# ---------------------------------------------------------------- verifier happy path (round-1 review, FIX 2)


def _calibrated_cycle(win_m: Any, len_m: Any, r_idx: int) -> list[float]:
    """100 service times whose mean and 80/90 % coverage match the online mixture (one per run)."""
    from analysis.main.evaluate import _online_mixture_quantile
    from analysis.main.service_model import online_service_moments

    x_d = {"input_tokens": 128, "task_class": "SYNTHETIC_RETRIEVAL", "generation_mode": "FIXED_LENGTH"}
    z_d = {"c_adm": 1, "q_adm": 0}
    es_v, _ = online_service_moments(win_m, len_m, x_d, z_d, 32)
    q05, q10, q50, q90, q95 = (_online_mixture_quantile(win_m, len_m, x_d, z_d, 32, p)
                               for p in (0.05, 0.10, 0.50, 0.90, 0.95))
    n_out90, n_band = (9, 10, 11)[r_idx], (9, 10, 11)[(r_idx + 1) % 3]
    n_in80 = 100 - n_out90 - n_band
    vals = [max(0.02, q05 * 0.72) if k % 2 == 0 else q95 * 1.28 for k in range(n_out90)]
    vals += [0.5 * (q05 + q10) if k % 2 == 0 else 0.5 * (q90 + q95) for k in range(n_band)]
    rem = (100.0 * es_v * (1.0 + (-0.003, 0.0, 0.003)[r_idx]) - sum(vals)) / n_in80
    lo = max(q10 * 1.03, min(rem * 0.95, q50 * 0.95))
    hi = min(q90 * 0.97, max(rem * 1.05, 2.0 * rem - lo))
    vals += [min(q90 * 0.98, max(q10 * 1.02, lo + (hi - lo) * k / max(1, n_in80 - 1))) for k in range(n_in80)]
    cyc = [0.0] * 100
    for k, v in enumerate(vals):
        cyc[(k % 4) * 25 + (k // 4)] = round(float(v), 6)
    return cyc


def _sched(recs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{"attempt_index": int(r["attempt_index"]), "request_id": r["request_id"], "phase": "MEASUREMENT",
             "planned_offset_s": r["planned_offset_s"], "input_tokens": 128, "output_max_tokens": 32,
             "task_class": "SYNTHETIC_RETRIEVAL", "generation_mode": "FIXED_LENGTH"} for r in recs]


def _shape_latencies(recs, q1_p, r_idx):
    """Observed T per run tuned to the Q1 prediction (mean, p95, p99, deadlines) within tolerance."""
    shift = (-0.008, 0.0, 0.008)[r_idx]
    mean_t, p95_t, p99_t = (float(q1_p[k]) * (1.0 + shift) for k in ("mean_total_s", "p95_total_s", "p99_total_s"))
    dl_p = {float(k): 1.0 - float(v) for k, v in q1_p["miss_prob_by_deadline"].items()}
    t = [0.0] * 100
    if p95_t < 1.0:
        c05 = min(92, max(1, round(dl_p[0.5] * 100.0) + (-1, 0, 1)[r_idx]))
        c10 = min(98, max(96, round(dl_p[1.0] * 100.0) + (-1, 0, 1)[r_idx]))
        for k in range(100):
            if k < c05:
                t[k] = 0.22 + 0.25 * (k / max(1, c05 - 1))
            elif k < 94:
                t[k] = 0.51 + max(0.01, p95_t - 0.52) * ((k - c05) / max(1, 93 - c05))
            elif k in (94, 95):
                t[k] = p95_t
            elif k < c10:
                t[k] = min(0.985, p95_t + 0.02 * (k - 95))
            elif k < 98:
                t[k] = 1.02
            else:
                t[k] = max(1.02, p99_t)
    else:
        c05 = min(93, max(1, round(dl_p[0.5] * 100.0) + (-1, 0, 1)[r_idx]))
        c10 = min(94, max(c05 + 1, round(dl_p[1.0] * 100.0) + (-1, 0, 1)[r_idx]))
        for k in range(100):
            if k < c05:
                t[k] = 0.22 + 0.26 * (k / max(1, c05 - 1))
            elif k < c10:
                t[k] = 0.52 + 0.46 * ((k - c05) / max(1, c10 - c05 - 1))
            elif k < 94:
                t[k] = 1.02 + max(0.02, p95_t - 1.04) * ((k - c10) / max(1, 93 - c10))
            elif k in (94, 95):
                t[k] = p95_t
            elif k in (96, 97):
                t[k] = 0.5 * (p95_t + p99_t)
            else:
                t[k] = p99_t
    d_sum = (mean_t - sum(t) / 100.0) * 100.0
    n_adj = max(1, min(c05, 70))
    for k in range(n_adj):
        t[k] = min(0.485, max(0.15, t[k] + d_sum / n_adj))
    cyc = [0.0] * 100
    for k, tv in enumerate(t):
        cyc[(k % 4) * 25 + (k // 4)] = round(float(tv), 6)
    for idx, rec in enumerate(recs):
        t_v = cyc[idx % 100]
        if dl_p[2.0] > 0.99 and idx < (r_idx + 1) * 5:
            t_v = max(t_v, 2.005)
        rec["total_s"] = round(t_v, 6)
        rec["wait_s"] = round(max(0.0, t_v - float(rec["service_s"])), 6)


@pytest.fixture(scope="module")
def v4_adequate():
    """OPEN-DEV SELECTION at 0.40 / 0.75 / 0.92, three runs × 2 000 each, calibrated to the fit.

    2 000 completions per run: the ordinary floor; under the earlier reading 0.75 and 0.92 are tail
    cells with a 10 000 floor."""
    import random

    from analysis.main.evaluate import build_queue_scenario
    from analysis.main.length_model import fit_length
    from analysis.main.queue_models import simulate_scenario_serial
    from analysis.main.service_model import (
        online_service_moments,
        sample_distribution,
        service_distribution_spec,
    )
    from tests.analysis import t9_fixtures

    ds = t9_fixtures.build_synthetic_t9_dataset(seq_rows_per_mode=200, concurrent_rows_per_mode=20)
    len_m = fit_length(ds.train_rows)
    sel_rep = select_service_family(ds.train_rows, ds.selection_rows, families=("gamma_q",), length_model=len_m)
    s0_fit = fit_s0(ds.train_rows, winning_family=sel_rep.winning_family, length_model=len_m)
    x_s0 = {"input_tokens": 128, "task_class": "SYNTHETIC_RETRIEVAL", "generation_mode": "FIXED_LENGTH"}
    es0, _ = online_service_moments(s0_fit.s0_model, len_m, x_s0, {"c_adm": 1, "q_adm": 0}, 32)
    s0_spec = service_distribution_spec(s0_fit.s0_model, x_s0, {"c_adm": 1, "q_adm": 0}, 32)
    rows: list[dict[str, Any]] = []
    sched: dict[str, str] = {}
    for rho, seed_base in ((0.40, 9100), (0.75, 9200)):
        lam = rho / es0
        for r_idx in range(3):
            rid = f"v4-od-{round(rho * 100):03d}-r{r_idx + 1}"
            rng = random.Random(seed_base + r_idx)
            cyc = _calibrated_cycle(sel_rep.winning_model, len_m, r_idx)
            off, recs = 0.0, []
            for idx in range(2000):
                if idx > 0:
                    off += rng.expovariate(lam)
                sv = cyc[(idx + (idx // 100) * 7) % 100]
                recs.append({"attempt_index": idx, "request_id": f"{rid}-req-{idx:05d}", "run_id": rid,
                             "model_id": "main7b", "stage": "OPEN-DEV", "arrival_mode": "POISSON_RHO",
                             "rho_target": rho, "planned_rate_rps": lam, "split": "SELECTION",
                             "phase": "MEASUREMENT", "planned_offset_s": round(off, 6), "arrival_s": round(off, 6),
                             "drain_evidence": dict(_DRAIN_OK), "generation_mode": "FIXED_LENGTH",
                             "task_class": "SYNTHETIC_RETRIEVAL", "completed": True, "state_qualified": True,
                             "input_tokens": 128, "output_max_tokens": 32, "output_tokens": 32, "c_adm": 1,
                             "q_adm": 0, "wait_s": 0.0, "service_s": sv, "total_s": sv})
            sched[rid] = canonical_schedule_rows_sha256(_sched(recs))
            qp_tmp = QueuePolicy(mc_replications=10, base_seed=20261013, final_schedule_sha256_by_run=sched)
            sc = build_queue_scenario({"run_id": rid, "model_id": "main7b", "stage": "OPEN-DEV",
                                       "arrival_mode": "POISSON_RHO", "rho_target": rho, "planned_rate_rps": lam,
                                       "schedule_sha256": sched[rid], "planned_schedule": _sched(recs),
                                       "records": recs}, queue_policy=qp_tmp)
            q1 = simulate_scenario_serial(sc, lambda _a, r: float(sample_distribution(s0_spec, r)), policy=qp_tmp,
                                          deadlines_s=(0.5, 1.0, 2.0)).to_payload()
            _shape_latencies(recs, q1, r_idx)
            rows.extend(recs)
            if rho == 0.75:
                # The 0.92 cell reuses the 0.75 runs' arrivals and latencies under the 0.92 label (the
                # reviewer's probe design): this test checks the decision and verifier logic, not the
                # queue model at 0.92.
                rid92 = rid.replace("-075-", "-092-")
                recs92 = [{**r, "run_id": rid92, "rho_target": 0.92,
                           "request_id": str(r["request_id"]).replace("-075-", "-092-")} for r in recs]
                sched[rid92] = canonical_schedule_rows_sha256(_sched(recs92))
                rows.extend(recs92)
    qp = QueuePolicy(mc_replications=10, base_seed=20261013, final_schedule_sha256_by_run=sched)
    kw = {"selection_report": sel_rep, "length_model": len_m, "s0_fit": s0_fit, "queue_policy": qp,
          "uncertainty_policy": _POL, "deadlines_s": (0.5, 1.0, 2.0), "train_split_sha256": "a" * 64,
          "selection_split_sha256": "b" * 64}
    return rows, kw, compute_fitted_model_sha256(sel_rep, len_m, s0_fit)


def test_v4_verifier_accepts_an_adequate_v4_report(v4_adequate) -> None:
    rows, kw, fitted_sha = v4_adequate
    rep = evaluate_selection_adequacy(rows, **kw, fitted_model_sha256=fitted_sha,
                                      declared_operating_region=V4_G5_DECLARED_OPERATING_REGION,
                                      selection_contract=SELECTION_CONTRACT_V4)
    assert rep["adequacy_decision"] == "ADEQUATE_IN_DECLARED_REGION"
    assert set(rep["cells"]) == {"OPEN-DEV:POISSON_RHO:rho=0.40", "OPEN-DEV:POISSON_RHO:rho=0.75",
                                 "OPEN-DEV:POISSON_RHO:rho=0.92"}
    assert all(c["pipeline_targets"]["p99_latency"]["status"] == "NOT_TAIL_CELL" for c in rep["cells"].values())
    assert rep["pipeline_targets"]["p99_latency"] == {"status": "NOT_TAIL_CELL", "interval": None}
    sha = hashlib.sha256(json.dumps(rep, sort_keys=True).encode()).hexdigest()
    vkw = {k: v for k, v in kw.items() if k not in ("train_split_sha256", "selection_split_sha256")}
    out = verify_selection_adequacy_report(
        rep, actual_selection_adequacy_sha256=sha, expected_selection_adequacy_sha256=sha, selection_records=rows,
        actual_train_split_sha256="a" * 64, actual_selection_split_sha256="b" * 64,
        expected_fitted_model_sha256=fitted_sha, selection_contract=SELECTION_CONTRACT_V4, **vkw)
    assert out["adequacy_decision"] == "ADEQUATE_IN_DECLARED_REGION"

    # Same rows, earlier-campaign reading: 0.75 and 0.92 are tail cells again, so p99 is judged
    # against the 10 000-completion floor and the decision is not ADEQUATE.
    legacy = evaluate_selection_adequacy(rows, **kw, fitted_model_sha256=fitted_sha,
                                         declared_operating_region=V4_G5_DECLARED_OPERATING_REGION)
    assert "selection_contract" not in legacy
    assert legacy["adequacy_decision"] != "ADEQUATE_IN_DECLARED_REGION"
    assert legacy["cells"]["OPEN-DEV:POISSON_RHO:rho=0.40"]["pipeline_targets"]["p99_latency"]["status"] == "NOT_TAIL_CELL"
    for cid in ("OPEN-DEV:POISSON_RHO:rho=0.75", "OPEN-DEV:POISSON_RHO:rho=0.92"):
        assert legacy["cells"][cid]["pipeline_targets"]["p99_latency"]["status"] != "NOT_TAIL_CELL"


# ---------------------------------------------------------------- campaign gate compatibility (round-1 review, FIX 3)


def test_gate_compatibility_keyed_to_the_v4_contract() -> None:
    from pathlib import Path

    from analysis.main.evaluate import verify_campaign_selection_gate_compatibility
    from paper1.nvidia_contract import load_campaign

    cfg = load_campaign(Path(__file__).resolve().parents[2] / "configs" / "nvidia-campaign-v4-dev.toml")
    legacy = verify_campaign_selection_gate_compatibility(cfg)
    assert "selection_contract" not in legacy
    assert legacy["selection_cells"]["OPEN-DEV:RHO075"]["is_tail_cell"] is True
    assert any(e.startswith("INSUFFICIENT_SELECTION_COMPLETION_TARGET:OPEN-DEV:RHO092") for e in legacy["errors"])

    v4 = verify_campaign_selection_gate_compatibility(cfg, selection_contract=SELECTION_CONTRACT_V4)
    assert v4["selection_contract"] == SELECTION_CONTRACT_V4
    assert v4["declared_operating_region"] == list(V4_G5_DECLARED_OPERATING_REGION)
    for cell in ("OPEN-DEV:RHO040", "OPEN-DEV:RHO075", "OPEN-DEV:RHO092"):
        meta = v4["selection_cells"][cell]
        assert meta["is_tail_cell"] is False and meta["required_completion_target_per_run"] == 2000
        assert meta["gate_role"] == "IN_REGION_GATING"
    assert not any("COMPLETION_TARGET:OPEN-DEV" in e or "UNCOVERED_DECLARED" in e for e in v4["errors"])
    with pytest.raises(ValueError, match="declared region"):
        verify_campaign_selection_gate_compatibility(cfg, selection_contract=SELECTION_CONTRACT_V4,
                                                     declared_operating_region=("OPEN-DEV:POISSON_RHO:rho=0.40",))
