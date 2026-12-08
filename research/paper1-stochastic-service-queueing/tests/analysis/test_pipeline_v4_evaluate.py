"""Plan D Task 10: ``evaluate_final_v4`` and ``evaluate_e5_v4``, plus the rest of batch plan A5.

Signed rules exercised: DR-5 §3-§7 (per-seed t interval, verdicts, bootstrap sensitivity reported
only, R5.7 paired comparisons, R5.8 lambda_max, E6 descriptive); DR-1 H1, H1b, H2, H4 and RQ3;
record 1 of 2026-12-07 §5b / §5e (per-model clamp, no "clamped" note, FINAL loads that coincide with
TRAIN loads), §6.2 (two B1 floors); record 2 of 2026-12-07 §1.1-§1.4 (H2 needs TSV = FROZEN_WP5; G5
label on H2 and the M3 rows; claim rule) and §4 (M3-empPMF decomposition; the secondary comparison
e_cond > 0 with the DR-5 §3 interval, reported, never a verdict); sample-size record §5 (S7 and the
declarations before FINAL); DR-2 R4.6 (E5 CALIBRATED with the 3B models, ZERO_SHOT with the 7B models,
3B grid and d0). Reviewer ruling 2026-12-08 Q7/Q26 (second ruling Q27: a ``_rho`` winner from the DEV fit
through ``freeze_v4`` to FINAL scoring, with rho_target and the stored clamp; Q25: L1 and L1-const
computed in full without M3). Synthetic DEV trees and FINAL fixture bundles only; no FINAL or
sealed-final data. The sealed-final digest is a fixture string.
"""

from __future__ import annotations

import dataclasses
import json
import math
import random
from pathlib import Path

import pytest

import analysis.main.service_model as sm
from analysis.adapter.common import plan_field, run_plans, transfer_mode
from analysis.adapter.model_rows import model_rows_v4
from analysis.main import evaluate
from analysis.main import pipeline_v4 as pv4
from analysis.main.evaluate import canonical_schedule_rows_sha256
from analysis.main.evaluation_v4 import cell_errors, measured_summary
from analysis.main.queue_models import simulate_scenario_state
from analysis.main.uncertainty import UncertaintyPolicy
from analysis.preregistered import s7_capacity_sensitivity as s7
from analysis.preregistered.h1b_scv1 import OVER
from tests.analysis.test_pipeline_v4_freeze import _contract
from tests.analysis.test_pipeline_v4_g5 import _add_selection_schedules
from tests.analysis.v4_dev_tree_fixture import LAMBDA_CAP, build_dev_tree

REPO = Path(__file__).resolve().parents[2]
FINAL_CONFIG = REPO / "configs" / "nvidia-campaign-v4-final.toml"
SEALED = "ab" * 32  # fixture digest, not a sealed-final inventory
E3_LOADS = (0.20, 0.40, 0.60, 0.75, 0.85, 0.92)
SEEDS = (11, 29, 47)
N_ATT = 24
BINS = (64, 256, 1024)
MU16 = tuple(4.0 * c ** 0.8 for c in range(1, 17))  # fixture mu-hat(c); the DEV tree's estimate is NOT_QUALIFIED
DRAINED = {"drained": True, "active_after_drain": 0, "waiting_after_drain": 0}


def _with_mu(fit):
    """The fixture tree's mu-hat is NOT_QUALIFIED (too few c = 16 completions); L1 needs every mu-hat(c)."""
    levels = [{"c": c, "used": v} for c, v in enumerate(MU16, start=1)]
    return dataclasses.replace(fit, mu_hat={**fit.mu_hat, "estimate": {"status": "FIXTURE_QUALIFIED",
                                                                       "levels": levels}})


def _final_bundle(rid: str, plan, deadlines, *, n: int = N_ATT) -> dict:
    rng = random.Random(rid)
    rho = float(plan_field(plan, "rho_nominal"))
    lam = rho * LAMBDA_CAP
    sched, recs, t = [], [], 0.0
    for i in range(n):
        t += rng.expovariate(lam)
        lin = rng.choice(BINS)
        sched.append({"attempt_index": i, "request_id": f"{rid}-measurement-{i:05d}", "phase": "MEASUREMENT",
                      "planned_offset_s": round(t, 6), "input_tokens": lin, "output_max_tokens": 48,
                      "generation_mode": "NATURAL_EOS", "task_class": "SYNTHETIC_RETRIEVAL"})
    for s in sched:
        n_tok = rng.randint(1, 48)
        c = rng.randint(1, 4)
        svc = math.exp(-4.0 + 0.08 * math.log1p(s["input_tokens"]) + 0.85 * math.log1p(n_tok)
                       + 0.15 * math.log(c) + 0.25 * math.log(rho) + 0.2 * rng.gauss(0.0, 1.0))
        wait = rng.expovariate(1.0 / (0.05 + 0.4 * rho ** 3))
        recs.append({"request_id": s["request_id"], "attempt_index": s["attempt_index"], "completed": True,
                     "wait_s": wait, "service_s": svc, "total_s": wait + svc, "input_tokens": s["input_tokens"],
                     "output_max_tokens": 48, "output_tokens": n_tok, "c_adm": c, "q_adm": 0,
                     "generation_mode": "NATURAL_EOS", "task_class": "SYNTHETIC_RETRIEVAL"})
    stage = str(plan_field(plan, "stage"))
    return {"run_id": rid, "model_id": str(plan_field(plan, "model_id")), "stage": stage,
            "cell_id": str(plan_field(plan, "cell_id")), "workload_id": plan_field(plan, "workload_id"),
            "split": "FINAL", "arrival_mode": str(getattr(plan.arrival_mode, "value", plan.arrival_mode)),
            "generation_mode": "NATURAL_EOS", "rho_target": rho, "planned_rate_rps": lam,
            "transfer_mode": transfer_mode(stage, campaign_version=4), "Deadlines": list(deadlines),
            "drain_evidence": dict(DRAINED), "schedule_sha256": canonical_schedule_rows_sha256(sched),
            "planned_schedule": sched, "records": recs}


def _fixture_runs(final_plans, model_id: str, stages: tuple[str, ...], loads=None) -> list[str]:
    out = []
    for rid, p in final_plans.items():
        if plan_field(p, "model_id") != model_id or plan_field(p, "stage") not in stages:
            continue
        if not rid.endswith(tuple(f"-seed{s}" for s in SEEDS)):
            continue
        if loads is not None and float(plan_field(p, "rho_nominal")) not in loads:
            continue
        out.append(rid)
    return sorted(out)


def _hashes(final_plans, model_id, bundles):
    own = {b["run_id"]: b["schedule_sha256"] for b in bundles}
    return {rid: own.get(rid, "a" * 64) for rid, p in final_plans.items()
            if plan_field(p, "split") == "FINAL" and plan_field(p, "model_id") == model_id}


def _receipt(man, out_dir: Path, g5, *, emp_pmf_dev=None):
    info = pv4.write_v4_freeze_bundle(man, out_dir, sealed_final_inventory_sha256=SEALED, g5_diagnostic=g5,
                                      emp_pmf_dev=emp_pmf_dev)
    return sm.read_verified_freeze_receipt(info["receipt_path"], expected_receipt_sha256=info["receipt_sha256"])


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    root = tmp_path_factory.mktemp("pd10")
    tree = build_dev_tree(root / "tree")
    _add_selection_schedules(tree)
    fit = _with_mu(pv4.fit_dev_v4(tree.campaign, tree.assets, tree.config))
    info = pv4.write_dev_fit(fit, root / "fit")
    rows, _ = model_rows_v4(tree.campaign, tree.assets, splits=["TRAIN", "SELECTION"], plans=run_plans(tree.config))
    dev = pv4.dev_row_sets(rows, model_id="main7b", require_selection=True)
    final_plans = run_plans(FINAL_CONFIG)
    runs = _fixture_runs(final_plans, "main7b", ("E3", "E6"))
    bundles = [_final_bundle(rid, final_plans[rid], fit.deadlines_s) for rid in runs]
    h1b = {"status": "RECORDED", "direction": OVER, "ci95": [0.4, 0.8]}
    kw = {"final_schedule_hashes": _hashes(final_plans, "main7b", bundles), "final_plans": final_plans,
          "h1b": h1b, "train_rho_rows": list(dev.train_rho)}
    man = pv4.freeze_v4(fit, q1_state_contract=_contract(fit), **kw)
    # Q7 order: freeze FROZEN_WP5 -> G5 on the frozen contract -> G5 status in the v2 receipt
    g5_out = pv4.g5_report_from_campaign_v4(tree.campaign, tree.assets, tree.config, dev_fit_path=Path(info["path"]),
                                            expected_dev_fit_sha256=info["sha256"],
                                            q1_state_contract=_contract(fit), out_dir=root / "g5")
    g5 = pv4.g5_status(json.loads(Path(g5_out["path"]).read_bytes()), report_sha256=g5_out["sha256"])
    # Q32 (d): the empPMF is fitted once at the 7B freeze and its digest written beside the bundle
    receipt = _receipt(man, root / "mf", g5, emp_pmf_dev=dev)
    emp_record = pv4.read_emp_pmf_record(root / "mf")
    man_u = pv4.freeze_v4(fit, q1_state_contract={"status": "UNSUPPORTED", "reason": "G3 FAIL"}, **kw)
    receipt_u = _receipt(man_u, root / "mf-u", pv4.g5_not_evaluated_status("WP5 not frozen: G3 FAIL"))
    emp = pv4.fit_emp_pmf_from_dev(dev)
    return {"tree": tree, "fit": fit, "dev": dev, "plans": final_plans, "bundles": bundles, "man": man,
            "receipt": receipt, "g5": g5, "man_u": man_u, "receipt_u": receipt_u, "emp": emp, "root": root,
            "emp_record": emp_record}


def _eval(w, *, man="man", receipt="receipt", **kw):
    m = w[man]
    kw.setdefault("emp_pmf", w["emp"])
    kw.setdefault("emp_pmf_record", w["emp_record"])
    return pv4.evaluate_final_v4(m, w["bundles"], expected_manifest_sha256=m.manifest_sha256,
                                 freeze_receipt=w[receipt], **kw)


@pytest.fixture(scope="module")
def rep(world):
    return _eval(world)


@pytest.fixture(scope="module")
def rep_unsupported(world):
    return _eval(world, man="man_u", receipt="receipt_u")


# --------------------------------------------------------------------------- cells (Table 3)


def test_every_table3_cell_has_verdict_interval_and_sensitivity(rep, world):
    assert rep["schema_version"] == "paper1-final-evaluation-report-v4"
    assert rep["d0_s"] == pv4.v4_block(world["man"])["d0_s"] == 1.5
    for load in E3_LOADS:
        for m in ("L1-const", "L1", "M3-online"):
            entry = rep["rq2_cells"][f"E3:{load:.2f}"][m]
            assert entry["status"] == "SIMULATED"
            for met in ("mean", "p95", "p99", "deadline"):
                row = entry["metrics"][met]
                assert row["verdict"] in {"PASS", "FAIL", "INCONCLUSIVE"}
                assert row["primary_interval"] == "PER_SEED_T" and "ci95" in row
                sens = row["sensitivity"]
                assert sens["method"] == "HIERARCHICAL_BOOTSTRAP_T10" and "bootstrap_verdict" in sens
                assert "interval" in sens and "flags" in sens
    json.dumps(rep, allow_nan=False)  # the report is canonical JSON


def test_per_run_errors_recompute_from_per_run_metrics(rep):  # spec S10 acceptance
    d0 = rep["d0_s"]
    for cell, models in rep["rq2_cells"].items():
        if not cell.startswith("E3:"):
            continue
        runs = sorted(r for r, pr in rep["per_run"].items() if pr["cell"] == cell)
        assert len(runs) == len(SEEDS)
        measured = {r: measured_summary(rep["per_run"][r]["measured"], d0) for r in runs}
        for m, entry in models.items():
            pred = {r: rep["per_run"][r]["predicted"][m]["summary"] for r in runs}
            for met in ("mean", "p95", "p99", "deadline"):
                want = cell_errors(measured, pred, met)["errors_by_run"]
                assert entry["metrics"][met]["errors_by_run"] == want


def test_rho_winner_is_scored_at_each_run_rho_target_with_the_stored_clamp(world, rep):
    """Q14/Q27: the `_rho` DEV winner, frozen by freeze_v4, predicts each FINAL run at that run's load."""
    man = world["man"]
    assert man.winning_family.endswith("_rho") and man.service_model.rho_nom_clamp == (0.20, 0.92)
    qp = sm.QueuePolicy.from_payload(man.freeze_context.evaluation_policy["queue_policy"])
    by_load = {}
    for b in world["bundles"]:
        if b["stage"] != "E3" or b["rho_target"] not in (0.40, 0.92) or not b["run_id"].endswith("seed11"):
            continue
        sc = evaluate.build_queue_scenario(b, queue_policy=qp)
        smp = evaluate.CachedServiceSampler(man.service_model, man.length_model, rho_target=b["rho_target"])
        want = simulate_scenario_state(sc, lambda a, c, q, r, _s=smp: _s.online(a, c, q, r), policy=qp,
                                       deadlines_s=world["fit"].deadlines_s, timeout_s=300.0)
        got = rep["per_run"][b["run_id"]]["predicted"]["M3-online"]
        assert got["status"] == "SIMULATED" and got["summary"]["mean_total_s"] == want.mean_total_s
        by_load[b["rho_target"]] = got["summary"]["mean_total_s"]
    assert len(by_load) == 2 and by_load[0.40] != by_load[0.92]
    # the G5 report on the frozen contract is present: full status, not pending
    g5 = rep["g5"]
    assert g5["outcome"] in {"PASS", "FAIL", "INCONCLUSIVE"} and g5["report_sha256"] == world["g5"]["report_sha256"]
    assert not hasattr(pv4, "G5_RHO_PENDING")


def test_m3_rows_carry_the_g5_label(rep, world):
    label = world["g5"]["table3_g5_status"]
    for load in E3_LOADS:
        for m in ("M3-online", "M3-oracle"):
            assert rep["rq2_cells"][f"E3:{load:.2f}"][m]["g5_label"] == label
        assert "g5_label" not in rep["rq2_cells"][f"E3:{load:.2f}"]["L1"]


def test_load_notes_no_clamped_note_and_train_loads(rep):
    notes = rep["load_notes"]
    assert all("clamped" not in json.dumps(v).lower() for v in notes.values())
    assert {k for k, v in notes.items() if v["coincides_with_train_load"]} == {
        "E3:0.20", "E3:0.40", "E3:0.75", "E3:0.92"}


def test_labels_grep_no_v3_mapping_in_v4_output(rep):  # spec S10 test
    assert "RQ4a" not in json.dumps(rep["rq_labels"])
    assert set(rep["rq_labels"]) == {"RQ1", "RQ2", "RQ3", "RQ4"}


def test_declarations_copied_as_labels(rep):
    names = [d["id"] for d in rep["declarations"]]
    assert names == ["TAU_UNSTABLE_AT_TOP_LOAD", "P99_AT_TOP_LOAD_MAY_BE_INCONCLUSIVE",
                     "H2_AT_085_MAY_BE_REJECTED_FOR_PRECISION", "WINDOWED_WAIT_FIGURE_AT_092"]


# --------------------------------------------------------------------------- comparisons


def test_h2_tested_with_frozen_wp5_and_carries_g5_label(rep, world):
    h2 = rep["comparisons"]["H2"]
    assert h2["status"] in {"HOLDS", "REJECTED", "UNDECIDED"}
    assert h2["g5_label"] == world["g5"]["table3_g5_status"]
    assert "within M3 as specified" in h2["verdict_text"]
    for cell in ("E3:0.85", "E3:0.92"):
        by_load = h2["by_load"][cell]
        on = rep["rq2_cells"][cell]["M3-online"]["metrics"]["p99"]["errors_by_run"]
        orc = rep["rq2_cells"][cell]["M3-oracle"]["metrics"]["p99"]["errors_by_run"]
        assert by_load["difference_by_run"] == {r: abs(on[r]) - abs(orc[r]) for r in sorted(on)}


def test_h2_not_tested_without_frozen_wp5(rep_unsupported):
    h2 = rep_unsupported["comparisons"]["H2"]
    assert h2["status"] == "NOT_TESTED"
    assert rep_unsupported["comparisons"]["RQ3"]["status"] == "NOT_TESTED"
    assert rep_unsupported["h2_decomposition"]["status"] == "NOT_EVALUATED"
    for load in E3_LOADS:
        assert rep_unsupported["rq2_cells"][f"E3:{load:.2f}"]["M3-online"]["status"] == "UNSUPPORTED_STATE_CONTRACT"


def test_h2_g5_fail_does_not_make_h2_not_tested():
    """Record 2 §1.1: H2 is NOT_TESTED only when WP5 is not frozen on TSV; a G5 FAIL leaves it tested."""
    diffs = {"E3:0.85": {"r1": 0.2, "r2": 0.3, "r3": 0.25}, "E3:0.92": {"r1": 0.4, "r2": 0.35, "r3": 0.5}}
    g5_fail = {"outcome": "FAIL", "table3_g5_status": "G5 FAIL (x)"}
    out = pv4.h2_v4(diffs, wp5_status="FROZEN_WP5", g5=g5_fail)
    assert out["status"] == "HOLDS" and out["g5_label"] == "G5 FAIL (x)"
    assert pv4.h2_v4(diffs, wp5_status="UNSUPPORTED", g5=g5_fail)["status"] == "NOT_TESTED"
    low = {**diffs, "E3:0.85": {"r1": 0.2, "r2": -0.3, "r3": 0.1}}
    rej = pv4.h2_v4(low, wp5_status="FROZEN_WP5", g5=g5_fail)
    assert rej["status"] == "REJECTED"
    # declaration 3: the 0.85 interval contains 0 -> the planning half-width is printed beside it
    assert rej["by_load"]["E3:0.85"]["planning_half_width"] == 0.044


def test_h4_needs_three_of_four():
    def cells(directions):
        return dict(zip(("E3:0.20", "E3:0.40", "E3:0.60", "E3:0.75"), directions, strict=True))

    def d(sign):
        return {"r1": sign * 0.1, "r2": sign * 0.12, "r3": sign * 0.11}

    three = cells([d(-1), d(-1), d(-1), d(1)])
    assert pv4.h4_v4(three)["status"] == "HOLDS" and pv4.h4_v4(three)["loads_a_smaller"] == 3
    two = cells([d(-1), d(-1), d(1), d(1)])
    assert pv4.h4_v4(two)["status"] == "REJECTED"
    assert pv4.h4_v4({k: v for k, v in three.items() if k != "E3:0.75"})["status"] == "NOT_EVALUATED"


def test_h4_and_h1_on_the_report(rep):
    h4 = rep["comparisons"]["H4"]
    assert h4["status"] in {"HOLDS", "REJECTED"}
    for cell in ("E3:0.20", "E3:0.40", "E3:0.60", "E3:0.75"):
        a = rep["rq2_cells"][cell]["L1"]["metrics"]["mean"]["errors_by_run"]
        b = rep["rq2_cells"][cell]["L1-const"]["metrics"]["mean"]["errors_by_run"]
        assert h4["by_load"][cell]["difference_by_run"] == {r: abs(a[r]) - abs(b[r]) for r in sorted(a)}
        assert "sign_flip_p_value" in h4["by_load"][cell]
    assert set(h4["deadline_descriptive"]) == {f"E3:{x:.2f}" for x in E3_LOADS}
    assert rep["comparisons"]["H1"]["status"] in {"HOLDS", "REJECTED", "UNDECIDED"}


def test_h1_rule():
    def cells(mean, p99):
        out = {f"E3:{x:.2f}": {"L1": {"status": "SIMULATED", "metrics": {
            "mean": {"verdict": mean.get(x, "PASS")}, "p99": {"verdict": p99 if x == 0.92 else "PASS"}}}}
            for x in E3_LOADS}
        return out

    assert pv4.h1_v4(cells({}, "FAIL"))["status"] == "HOLDS"
    assert pv4.h1_v4(cells({}, "PASS"))["status"] == "REJECTED"
    assert pv4.h1_v4(cells({0.40: "FAIL"}, "FAIL"))["status"] == "REJECTED"
    assert pv4.h1_v4(cells({}, "INCONCLUSIVE"))["status"] == "UNDECIDED"
    assert pv4.h1_v4(cells({0.60: "INCONCLUSIVE"}, "FAIL"))["status"] == "UNDECIDED"


def test_h1b_check_against_the_frozen_prediction(rep):
    h1b = rep["comparisons"]["H1b"]
    assert h1b["predicted_direction"] == OVER
    e = rep["rq2_cells"]["E3:0.92"]["L1"]["metrics"]["p99"]
    assert h1b["mean_error"] == e["mean_error"] and h1b["ci95"] == e["ci95"]
    lo, hi = e["ci95"]
    want = "REJECTED" if hi < 0 else ("HOLDS" if lo > 0 else "UNDECIDED")
    assert h1b["status"] == want


def test_rq3_and_decomposition_with_secondary_e_cond(rep):
    rq3 = rep["comparisons"]["RQ3"]
    assert rq3["status"] == "REPORTED"
    dec = rep["h2_decomposition"]
    assert dec["status"] == "EVALUATED"
    for cell in ("E3:0.85", "E3:0.92"):
        body = dec["by_load"][cell]
        assert body["max_identity_residual"] <= 1e-12
        h2 = rep["comparisons"]["H2"]["by_load"][cell]["difference_by_run"]
        for r, row in body["by_run"].items():
            assert row["delta"] == h2[r]
            assert abs(row["e_spec"] + row["e_cond"] - row["delta"]) <= 1e-12
        sec = dec["secondary_e_cond"][cell]
        assert sec["verdict"] is None and sec["role"].startswith("registered secondary")
        assert sec["difference_by_run"] == {r: row["e_cond"] for r, row in body["by_run"].items()}
        assert "ci95" in sec and "e_cond_positive" in sec
    assert "M3-empPMF" not in rep["rq2_cells"]["E3:0.92"]  # diagnostic: no Table 3 column


def test_emppmf_out_of_support_is_not_evaluated_and_final_scoring_continues(world):
    """Q32 (b): a run M3-empPMF cannot predict (L_bin without TRAIN rows) is NOT_EVALUATED in the
    decomposition; the FINAL verdicts are computed as without it."""
    emp = world["emp"]
    no_1024 = dataclasses.replace(emp, pmf_by_l_bin={b: p for b, p in emp.pmf_by_l_bin.items() if b != 1024})
    r = _eval(world, emp_pmf=no_1024, emp_pmf_record=pv4.emp_pmf_record_of(no_1024))
    dec = r["h2_decomposition"]
    assert dec["by_load"]["E3:0.92"]["status"] == "NOT_EVALUATED"
    assert "L_bin" in json.dumps(dec["by_load"]["E3:0.92"]["runs_not_evaluated"])
    assert r["rq2_cells"]["E3:0.92"]["M3-online"]["metrics"]["p99"]["verdict"] in {"PASS", "FAIL", "INCONCLUSIVE"}
    assert r["comparisons"]["H2"]["status"] in {"HOLDS", "REJECTED", "UNDECIDED"}


def test_m3_out_of_support_uses_the_ladder_status_name():
    assert pv4.ladder_status_v4("OUT_OF_SUPPORT_STATE") == "UNSUPPORTED_STATE_OUT_OF_SUPPORT"
    assert pv4.ladder_status_v4("UNSUPPORTED_STATE_CONTRACT") == "UNSUPPORTED_STATE_CONTRACT"


def test_claims_rule(rep, world):
    claims = rep["claims"]
    if world["g5"]["outcome"] != "PASS":
        assert claims["m3_adequate_regions"] == [] and claims["label"] == world["g5"]["table3_g5_status"]
    assert claims["rule"].startswith("record 2 of 2026-12-07 §1.3")


# --------------------------------------------------------------------------- descriptive blocks


def test_crps_block_and_fallback_rows(rep, world):
    crps = rep["crps"]
    assert crps["winner_family"] == world["man"].winning_family and crps["b0_family"] == "token_linear"
    for role in ("winner_online", "winner_oracle", "b0_online"):
        block = crps["pooled"][role]
        assert block["interval"]["point_s"] > 0
        # reviewer ruling 2026-12-08 Q33 (e): the pooled figure pools E3 runs only (E6 per cell, DR-5 §7)
        assert sum(block["rows_scored_by_run"].values()) == sum(b["stage"] == "E3" for b in world["bundles"]) * N_ATT
    fb = rep["b4_fallback_rows_by_family"]
    assert fb["selection"] == pv4.v4_block(world["man"])["b4_fallback_rows_by_family"]
    assert set(fb["final"]) == {world["man"].winning_family, "token_linear"}
    assert fb["flagged"] == (any(fb["selection"].values()) or any(fb["final"].values()))


def test_fallback_rows_flagged():
    assert pv4.fallback_rows_block({"a": 0}, {"a": 0, "token_linear": 0})["flagged"] is False
    assert pv4.fallback_rows_block({"a": 0}, {"a": 2, "token_linear": 0})["flagged"] is True
    assert pv4.fallback_rows_block({"a": 1}, {"a": 0, "token_linear": 0})["flagged"] is True


def test_stationary_curves_and_lambda_max(rep, world):
    curves = rep["stationary_curves"]
    assert curves["d_s"] == {"q0.50": 0.9, "q0.90": 1.5, "q0.95": 2.2} and curves["descriptive"] is True
    for m in ("L1", "L1-const"):
        pts = curves["curves"][m]
        assert pts and all(0.0 <= v <= 1.0 for p in pts for v in p["p_on_time"].values())
    lm = rep["lambda_max"]
    for m in ("L1", "L1-const"):
        for p_star in ("0.80", "0.90"):
            assert lm[m][p_star]["status"] in {"INTERIOR", "AT_UPPER_END_OF_RANGE", "TARGET_NOT_MET_IN_RANGE",
                                               "NO_PASS_LOAD"}


def test_lambda_max_inside_the_pass_range_only():
    """DR-5 R5.8: bisection on the stationary L1 chain, only inside the contiguous PASS loads from the
    lowest PASS load; a single PASS load gives that load's rate or nothing."""
    from analysis.main.evaluation_v4 import lambda_max
    from analysis.main.queue_models import l1_const_rates

    def cells(passing):
        return {f"E3:{x:.2f}": {m: {"status": "SIMULATED", "metrics": {"deadline": {
            "verdict": "PASS" if x in passing else "FAIL"}}} for m in ("L1", "L1-const")} for x in E3_LOADS}

    rate = {f"E3:{x:.2f}": x * 40.0 for x in E3_LOADS}
    d0 = 0.5
    out = pv4.lambda_max_v4(cells({0.20, 0.40, 0.60, 0.85}), MU16, rate, d0)
    want = lambda_max(d0, 0.80, MU16, lam_low=8.0, lam_high=24.0)
    assert out["L1"]["0.80"]["lambda_max_rps"] == want["lambda_max_rps"]
    assert out["L1"]["0.80"]["pass_loads"] == ["E3:0.20", "E3:0.40", "E3:0.60"]  # 0.85 is not contiguous
    const = l1_const_rates(MU16[-1], 16)
    assert out["L1-const"]["0.90"]["lambda_max_rps"] == lambda_max(d0, 0.90, const, lam_low=8.0,
                                                                     lam_high=24.0)["lambda_max_rps"]
    one = pv4.lambda_max_v4(cells({0.40}), MU16, rate, d0)["L1"]["0.80"]
    assert one["range_rps"] == [16.0, 16.0] and one["status"] in {"AT_UPPER_END_OF_RANGE", "TARGET_NOT_MET_IN_RANGE"}
    assert pv4.lambda_max_v4(cells(set()), MU16, rate, d0)["L1"]["0.80"]["status"] == "NO_PASS_LOAD"


def test_e6_descriptive_and_contrast(rep):
    e6 = rep["rq2_cells"]["E6:0.75"]
    for m in ("L1-const", "L1", "M3-online"):
        metrics = e6[m]["metrics"]
        assert set(metrics) == {"mean", "p95", "deadline"}  # DR-5 §7: no 0.99 quantile, no label
        assert all(v["verdict"] is None for v in metrics.values())
    con = rep["e6_contrast"]
    assert con["descriptive"] is True and con["seeds"] == list(SEEDS)


def test_l1_needs_every_mu_hat(world):
    fit = world["fit"]
    bare = dataclasses.replace(fit, mu_hat={**fit.mu_hat, "estimate": {"status": "NOT_QUALIFIED", "levels": [
        {"c": c, "used": None} for c in range(1, 17)]}})
    plans = world["plans"]
    man = pv4.freeze_v4(bare, q1_state_contract={"status": "UNSUPPORTED", "reason": "G3 FAIL"},
                        final_schedule_hashes=_hashes(plans, "main7b", world["bundles"]), final_plans=plans,
                        h1b=None, train_rho_rows=list(world["dev"].train_rho))
    receipt = _receipt(man, world["root"] / "mf-nomu", pv4.g5_not_evaluated_status("WP5 not frozen: G3 FAIL"))
    r = pv4.evaluate_final_v4(man, world["bundles"], expected_manifest_sha256=man.manifest_sha256,
                              freeze_receipt=receipt)
    assert r["rq2_cells"]["E3:0.40"]["L1"]["status"] == "NOT_EVALUATED_NO_MU_HAT"
    assert r["comparisons"]["H4"]["status"] == "NOT_EVALUATED"


def test_f6_no_eligible_kernel_end_to_end_l1_and_l1_const_in_full(rep, world):
    """Reviewer ruling 2026-12-08 (third) Q30 (F6; record 2 of 2026-12-07 §1.1, step 3 = no eligible
    kernel = no M3), replacing the F3 test that stood on the UNSUPPORTED-contract path: a DEV fit with
    no eligible kernel goes through ``freeze_v4`` (no M3 frozen, the freeze not refused), the v2
    receipt and ``evaluate_final_v4``. L1 and L1-const are frozen and scored in full and equal the
    kernel-qualified freeze's; M3 is UNSUPPORTED_NO_ELIGIBLE_KERNEL; H2, RQ3, e_spec/e_cond, G5 and H3
    are NOT_EVALUATED with a reason."""
    tree, plans = world["tree"], world["plans"]
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(sm, "mean_preservation_check", lambda m, s: {"eligible": False, "ratio": 0.5})
        nk = _with_mu(pv4.fit_dev_v4(tree.campaign, tree.assets, tree.config))
    assert nk.selection_report is None and nk.s0_status == pv4.S0_NOT_FITTED_NO_KERNEL
    h1b = {"status": "RECORDED", "direction": OVER, "ci95": [0.4, 0.8]}
    man = pv4.freeze_v4(nk, q1_state_contract={"status": "UNSUPPORTED", "reason": "UNSUPPORTED_NO_ELIGIBLE_KERNEL"},
                        final_schedule_hashes=_hashes(plans, "main7b", world["bundles"]), final_plans=plans, h1b=h1b)
    assert man.service_model is None and man.selection_report is None and man.winning_family is None
    receipt = _receipt(man, world["root"] / "mf-nk", pv4.g5_not_evaluated_status(pv4.M3_NO_ELIGIBLE_KERNEL))
    r = pv4.evaluate_final_v4(man, world["bundles"], expected_manifest_sha256=man.manifest_sha256,
                              freeze_receipt=receipt, emp_pmf=world["emp"])
    assert set(r["rq2_cells"]) == set(rep["rq2_cells"])
    for cell in rep["rq2_cells"]:
        for m in ("L1", "L1-const"):
            assert r["rq2_cells"][cell][m] == rep["rq2_cells"][cell][m]
        for m in ("M3-online", "M3-oracle"):
            assert r["rq2_cells"][cell][m]["status"] == pv4.M3_NO_ELIGIBLE_KERNEL
            assert r["rq2_cells"][cell][m]["metrics"] is None
    for name in ("H1", "H4", "H1b"):
        assert r["comparisons"][name] == rep["comparisons"][name]
        assert r["comparisons"][name]["status"] != "NOT_EVALUATED"
    assert r["lambda_max"] == rep["lambda_max"] and r["stationary_curves"] == rep["stationary_curves"]
    for name in ("H2", "RQ3"):
        assert r["comparisons"][name]["status"] == "NOT_EVALUATED"
        assert pv4.M3_NO_ELIGIBLE_KERNEL in r["comparisons"][name]["reason"]
    assert r["h2_decomposition"]["status"] == "NOT_EVALUATED" and r["h2_decomposition"]["reason"]
    assert r["g5"]["outcome"] == "NOT_EVALUATED"
    m3 = r["m3_status"]
    assert m3["status"] == pv4.M3_NO_ELIGIBLE_KERNEL
    assert set(m3["not_evaluated"]) == {"H2", "RQ3", "e_spec_e_cond", "G5", "H3"}
    assert all(isinstance(v, str) and v for v in m3["not_evaluated"].values())
    assert r["crps"]["status"] == "NOT_EVALUATED"


# --------------------------------------------------------------------------- refusals


def test_refuses_a_wrong_manifest_digest_receipt_or_bundle(world):
    man, b = world["man"], world["bundles"]
    with pytest.raises(sm.ManifestIntegrityError):
        pv4.evaluate_final_v4(man, b, expected_manifest_sha256="0" * 64, freeze_receipt=world["receipt"])
    with pytest.raises(ValueError, match="receipt"):
        pv4.evaluate_final_v4(man, b, expected_manifest_sha256=man.manifest_sha256, freeze_receipt=world["receipt_u"])
    with pytest.raises(ValueError, match="Duplicate|duplicate"):
        pv4.evaluate_final_v4(man, [*b, b[0]], expected_manifest_sha256=man.manifest_sha256,
                              freeze_receipt=world["receipt"])
    bad = {**b[0], "Deadlines": [1.0, 2.0, 3.0, 4.0]}
    with pytest.raises(ValueError, match="Deadlines"):
        pv4.evaluate_final_v4(man, [bad, *b[1:]], expected_manifest_sha256=man.manifest_sha256,
                              freeze_receipt=world["receipt"])


# --------------------------------------------------------------------------- B1 floors


def _big_bundle(rid: str, n: int, rho: float) -> dict:
    rng = random.Random(rid)
    sched = [{"attempt_index": i, "request_id": f"{rid}-m-{i:05d}", "phase": "MEASUREMENT",
              "planned_offset_s": i * 0.1, "input_tokens": 256, "output_max_tokens": 48,
              "generation_mode": "NATURAL_EOS", "task_class": "SYNTHETIC_RETRIEVAL"} for i in range(n)]
    recs = []
    for s in sched:
        t = 0.5 + 0.2 * rng.random()
        recs.append({"request_id": s["request_id"], "attempt_index": s["attempt_index"], "completed": True,
                     "wait_s": 0.1 * t, "service_s": 0.9 * t, "total_s": t})
    return {"run_id": rid, "stage": "E3", "rho_target": rho, "planned_schedule": sched, "records": recs}


@pytest.mark.parametrize(("cell", "n", "p99_insufficient"), [("E3:0.20", 1000, False), ("E3:0.75", 3000, True),
                                                            ("E3:0.92", 9600, True)])
def test_evaluate_final_v4_uses_the_b1_floors(cell, n, p99_insufficient):
    """Record 1 §6.2 (B1): ordinary floor for mean / p95 / on-time probability, p99 floor for p99."""
    rho = float(cell.split(":")[1])
    bundles = {f"{cell}-s{s}": _big_bundle(f"{cell}-s{s}", n, rho) for s in (11, 29, 47)}
    measured = {r: measured_summary(pv4.measured_run(b, deadlines_s=(1.0,)), 1.0) for r, b in bundles.items()}
    pred = {r: {"mean_total_s": 0.6, "p95_total_s": 0.69, "p99_total_s": 0.7, "deadline_prob": 1.0,
                "mc_se": {"mean": None, "p95": None, "p99": None, "deadline": None}} for r in bundles}
    out = pv4.score_cell_v4(cell, bundles, measured, {"L1": pred}, d0_s=1.0, policy=UncertaintyPolicy())
    metrics = out["L1"]["metrics"]
    for met in ("mean", "p95", "deadline"):
        assert "INSUFFICIENT_COMPLETIONS" not in metrics[met]["flags"], met
        assert "INSUFFICIENT_COMPLETIONS" not in metrics[met]["sensitivity"]["flags"], met
    assert ("INSUFFICIENT_COMPLETIONS" in metrics["p99"]["flags"]) is p99_insufficient
    if cell == "E3:0.92":  # the only v4 tail cell here: the bootstrap p99 floor is the p99 floor
        assert "INSUFFICIENT_COMPLETIONS" in metrics["p99"]["sensitivity"]["flags"]


# --------------------------------------------------------------------------- S7 and M8 end to end


def test_evaluate_final_v4_wires_s7_and_m8_end_to_end(world, rep):
    """Plan D Task 10 additions (reviewer ruling 2026-12-07 C.4): S7 at E3 0.85/0.92 and M8 on FINAL,
    reported beside the verdicts; Table 3 is byte-identical with and without them. (The analysis code
    hash's dependence on the S7/M8 module bytes is tested in test_pipeline_v4_s7_m8.py.)"""
    inventory, repeat = {}, {}
    for b in world["bundles"]:
        for i, s in enumerate(b["planned_schedule"]):
            inventory[s["request_id"]] = {"prompt_id": f"p{s['input_tokens']}-{i % 4}", "l_bin": s["input_tokens"]}
    for mark in BINS:
        repeat[mark] = [f"p{mark}-{i}" for i in range(4)]
    s7_inputs = {"wald": s7.mu16_wald_interval(4, MU16[-1]), "s6_ratio": 0.97,
                 "host_changed_run_ids": [world["bundles"][0]["run_id"]]}
    r = _eval(world, s7_inputs=s7_inputs, m8_inputs={"inventory_by_request": inventory, "repeat_subset": repeat})
    assert json.dumps(r["rq2_cells"], sort_keys=True) == json.dumps(rep["rq2_cells"], sort_keys=True)
    block = r["s7"]
    assert block["status"] == "COMPUTED" and block["cells"] == ["E3:0.85", "E3:0.92"]
    for cell in ("E3:0.85", "E3:0.92"):
        for m, metrics in block["primary_verdicts"][cell].items():
            for met, v in metrics.items():
                assert v == rep["rq2_cells"][cell][m]["metrics"][met]["verdict"]
    labels = {v for c in block["labels"].values() for mm in c.values() for v in mm.values()}
    assert labels <= {"ROBUST", "CAPACITY_SENSITIVE"} and "CAPACITY_SENSITIVE" in labels
    m8 = r["m8_final"]
    assert m8["status"] == "REPORTED" and set(m8["by_e3_load"]) == {f"{x:.2f}" for x in E3_LOADS}
    assert rep["s7"]["status"] == "NOT_COMPUTED" and rep["m8_final"]["status"] == "NOT_COMPUTED"


# --------------------------------------------------------------------------- E5 (Table 4)


@pytest.fixture(scope="module")
def e5_world(world, tmp_path_factory):
    from analysis.adapter import model_rows as mr

    # reviewer ruling 2026-12-08 Q31 (a): 3B's own WP5 F3 support reaches K (bursts on OPEN-DEV-3B TRAIN),
    # so the 3B contract is the parent's and CALIBRATED M3-online is scored
    tree3 = build_dev_tree(tmp_path_factory.mktemp("pd10-3b"), "external3b", n_req=208, s0_req=40,
                           burst_open_dev=True)
    rows, _ = mr.model_rows_v4(tree3.campaign, tree3.assets, splits=["TRAIN"], plans=run_plans(tree3.config))
    dev3 = pv4.dev_row_sets(rows, model_id="external3b", require_selection=False)
    man7 = world["man"]
    fit3 = _with_mu(pv4.fit_3b_v4(tree3.campaign, tree3.assets, tree3.config, parent=man7))
    plans = world["plans"]
    runs = _fixture_runs(plans, "external3b", ("E5",))
    bundles = [_final_bundle(rid, plans[rid], fit3.deadlines_s) for rid in runs]
    q1 = dict(man7.freeze_context.evaluation_policy["queue_policy"]["q1_state_contract"])
    man3 = pv4.freeze_3b_v4(fit3, parent=man7, q1_state_contract=q1,
                            final_schedule_hashes=_hashes(plans, "external3b", bundles), final_plans=plans,
                            train_rho_rows=list(dev3.train_rho))
    return {"man3": man3, "bundles": bundles, "fit3": fit3}


def test_e5_two_modes_and_not_evaluated(world, e5_world):
    man7, man3 = world["man"], e5_world["man3"]
    out = pv4.evaluate_e5_v4(man7, man3, e5_world["bundles"], expected_sha256_7b=man7.manifest_sha256,
                             expected_sha256_3b=man3.manifest_sha256)
    assert out["status"] == "EVALUATED" and out["primary_transfer_mode"] == "CALIBRATED"
    assert out["d0_s"] == pv4.v4_block(man3)["d0_s"]
    for mode in ("CALIBRATED", "ZERO_SHOT"):
        cells = out["transfer_modes"][mode]["cells"]
        assert set(cells) == {"E5:0.40", "E5:0.85"}
        for cell in cells.values():
            assert set(cell) == {"L1", "M3-online"}
            for met in ("mean", "p95", "p99", "deadline"):
                assert cell["L1"]["metrics"][met]["verdict"] in {"PASS", "FAIL", "INCONCLUSIVE"}
    cal = out["transfer_modes"]["CALIBRATED"]
    zs = out["transfer_modes"]["ZERO_SHOT"]
    assert cal["manifest_sha256"] == man3.manifest_sha256 and zs["manifest_sha256"] == man7.manifest_sha256
    assert cal["mu_hat_used"] == list(pv4.v4_block(man3)["mu_hat_used"])
    assert zs["mu_hat_used"] == list(pv4.v4_block(man7)["mu_hat_used"])
    # different kernels: the M3-online predictions differ between the two modes on the same run
    rid = e5_world["bundles"][0]["run_id"]
    assert cal["per_run"][rid]["M3-online"]["mean_total_s"] != zs["per_run"][rid]["M3-online"]["mean_total_s"]
    none = pv4.evaluate_e5_v4(man7, None, e5_world["bundles"], expected_sha256_7b=man7.manifest_sha256,
                              expected_sha256_3b=None)
    assert none == {"status": "NOT_EVALUATED", "reason": "3B MF not frozen"}


def test_e5_calibrated_provenance_check(world, e5_world):
    """The v4 analogue of evaluate.py's v3 CALIBRATED check: the 3B manifest must be the carried
    manifest of this 7B parent, and every E5 bundle must say CALIBRATED (DR-2 R4.6)."""
    man7, man3 = world["man"], e5_world["man3"]
    with pytest.raises(ValueError, match="parent|carried"):
        pv4.evaluate_e5_v4(world["man_u"], man3, e5_world["bundles"], expected_sha256_7b=world["man_u"].manifest_sha256,
                           expected_sha256_3b=man3.manifest_sha256)
    zs = [{**b, "transfer_mode": "ZERO_SHOT"} for b in e5_world["bundles"]]
    with pytest.raises(ValueError, match="CALIBRATED"):
        pv4.evaluate_e5_v4(man7, man3, zs, expected_sha256_7b=man7.manifest_sha256,
                           expected_sha256_3b=man3.manifest_sha256)
    with pytest.raises(ValueError, match="E3|E5"):
        pv4.evaluate_e5_v4(man7, man3, world["bundles"][:1], expected_sha256_7b=man7.manifest_sha256,
                           expected_sha256_3b=man3.manifest_sha256)


# --------------------------------------------------------------------------- F8 (reviewer ruling 2026-12-08 Q32)


def test_f8_emppmf_record_written_at_freeze_and_checked_at_final(world, rep, tmp_path):
    """Q32 (d): at the 7B freeze the empPMF is fitted once and ``emp_pmf_sha256`` + ``n_rows_by_l_bin``
    written as a side file of the bundle, outside the manifest and the receipt (no digest changes); at
    FINAL the refit must give that digest, else M3-empPMF is NOT_EVALUATED with a reason."""
    man, dev, g5 = world["man"], world["dev"], world["g5"]
    rec = world["emp_record"]
    assert rec["status"] == "FITTED" and rec["emp_pmf_sha256"] == world["emp"].sha256
    assert rec["n_rows_by_l_bin"] == {str(b): n for b, n in sorted(world["emp"].n_rows_by_l_bin.items())}
    # the side file changes neither the manifest nor the receipt bytes
    with_side = pv4.write_v4_freeze_bundle(man, tmp_path / "a", sealed_final_inventory_sha256=SEALED,
                                           g5_diagnostic=g5, emp_pmf_dev=dev)
    without = pv4.write_v4_freeze_bundle(man, tmp_path / "b", sealed_final_inventory_sha256=SEALED, g5_diagnostic=g5)
    for name in ("manifest.json", "freeze-receipt.json"):
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes()
    assert with_side["receipt_sha256"] == without["receipt_sha256"]
    assert (tmp_path / "a" / pv4.EMP_PMF_RECORD_FILE).exists() and not (tmp_path / "b" / pv4.EMP_PMF_RECORD_FILE).exists()
    # the FINAL report carries n_rows_by_l_bin and the check
    emp_block = rep["h2_decomposition"]["emp_pmf"]
    assert emp_block["record_check"] == "MATCHED" and emp_block["n_rows_by_l_bin"] == rec["n_rows_by_l_bin"]
    # a refit that differs, or no record: NOT_EVALUATED with a reason; the FINAL verdicts are unchanged
    other = dataclasses.replace(world["emp"], n_rows_by_l_bin={**world["emp"].n_rows_by_l_bin, 64: 1})
    for kw, word in (({"emp_pmf": other}, "differs"), ({"emp_pmf_record": None}, "record")):
        r = _eval(world, **kw)
        dec = r["h2_decomposition"]
        assert dec["status"] == "NOT_EVALUATED" and word in dec["reason"]
        assert r["comparisons"]["H2"] == rep["comparisons"]["H2"]
        assert r["rq2_cells"] == rep["rq2_cells"]


def test_f8_emppmf_fit_failure_at_freeze_is_recorded_and_the_freeze_continues(world, tmp_path):
    man, dev, g5 = world["man"], world["dev"], world["g5"]
    bad_rows = (*dev.train_length[:-1], {**dev.train_length[-1], "output_max_tokens": 4096})  # mixed caps
    bad = dataclasses.replace(dev, train_length=bad_rows)
    info = pv4.write_v4_freeze_bundle(man, tmp_path / "f", sealed_final_inventory_sha256=SEALED, g5_diagnostic=g5,
                                      emp_pmf_dev=bad)
    sm.load_frozen_model_bundle(info["manifest_path"], info["receipt_path"],
                                expected_receipt_sha256=info["receipt_sha256"])  # the freeze stands
    rec = pv4.read_emp_pmf_record(tmp_path / "f")
    assert rec["status"] == "NOT_EVALUATED" and "cap" in rec["reason"]
    r = _eval(world, emp_pmf_record=rec)
    assert r["h2_decomposition"]["status"] == "NOT_EVALUATED" and "cap" in r["h2_decomposition"]["reason"]


def test_f8_secondary_e_cond_uses_exactly_h2s_run_set(world, rep):
    """Q32 (b) point 3: the e_cond > 0 comparison at a load uses exactly H2's runs there; with one run
    lacking an M3-empPMF prediction it is NOT_EVALUATED, never computed on a subset. H2 is unchanged."""
    for cell in ("E3:0.85", "E3:0.92"):
        sec = rep["h2_decomposition"]["secondary_e_cond"][cell]
        assert sec["status"] == "EVALUATED"
        assert sorted(sec["run_set"]) == sorted(rep["comparisons"]["H2"]["by_load"][cell]["difference_by_run"])
    target = next(b for b in world["bundles"] if b["stage"] == "E3" and b["rho_target"] == 0.92)
    bins = {s["input_tokens"] for s in target["planned_schedule"]}
    emp = world["emp"]
    lone = 4096  # an L_bin no fixture TRAIN row has; one attempt of one 0.92 run moved into it
    assert lone not in emp.pmf_by_l_bin and lone not in bins
    sched = [dict(s) for s in target["planned_schedule"]]
    sched[0]["input_tokens"] = lone
    recs = [dict(r) for r in target["records"]]
    recs[0]["input_tokens"] = lone
    moved = {**target, "planned_schedule": sched, "records": recs,
             "schedule_sha256": canonical_schedule_rows_sha256(sched)}
    bundles = [moved if b["run_id"] == target["run_id"] else b for b in world["bundles"]]
    plans = world["plans"]
    m = pv4.freeze_v4(world["fit"], q1_state_contract=_contract(world["fit"]),
                      final_schedule_hashes=_hashes(plans, "main7b", bundles), final_plans=plans,
                      h1b={"status": "RECORDED", "direction": OVER, "ci95": [0.4, 0.8]},
                      train_rho_rows=list(world["dev"].train_rho))
    receipt = _receipt(m, world["root"] / "mf-lone", world["g5"])
    r = pv4.evaluate_final_v4(m, bundles, expected_manifest_sha256=m.manifest_sha256, freeze_receipt=receipt,
                              emp_pmf=emp, emp_pmf_record=world["emp_record"])
    sec = r["h2_decomposition"]["secondary_e_cond"]["E3:0.92"]
    assert sec["status"] == "NOT_EVALUATED" and target["run_id"] in sec["reason"]
    assert "difference_by_run" not in sec and sorted(sec["run_set"]) == sorted(
        r["comparisons"]["H2"]["by_load"]["E3:0.92"]["difference_by_run"])
    per = r["per_run"][target["run_id"]]["predicted"]["M3-empPMF"]
    assert per["status"] == "NOT_EVALUATED" and per["n_attempts_without_prediction"] == 1
    assert r["h2_decomposition"]["secondary_e_cond"]["E3:0.85"]["status"] == "EVALUATED"
    assert r["comparisons"]["H2"]["status"] in {"HOLDS", "REJECTED", "UNDECIDED"}


def test_f8_oracle_fallback_attempts_reported_and_noted_beside_h2(world, rep):
    """Q32 (c) points 2-3: ``oracle_fallback_attempts`` per run in the FINAL report, noted beside H2 when
    non-zero at 0.85 / 0.92; the alignment limitation is stated in the report."""
    fb = rep["oracle_fallback_attempts_by_run"]
    assert set(fb) == set(rep["runs_evaluated"]) and all(v == 0 for v in fb.values())
    assert rep["comparisons"]["H2"]["oracle_fallback_note"] is None
    assert rep["limitations"]["M3_ORACLE_KERNEL_CALL_ALIGNMENT"] == pv4.ORACLE_ALIGNMENT_LIMITATION
    target = next(b for b in world["bundles"] if b["stage"] == "E3" and b["rho_target"] == 0.85)
    recs = [dict(r) for r in target["records"]]
    recs[0] = {**recs[0], "completed": False, "total_s": None, "wait_s": None, "service_s": None,
               "output_tokens": None}
    bundles = [{**target, "records": recs} if b["run_id"] == target["run_id"] else b for b in world["bundles"]]
    m = world["man"]
    r = pv4.evaluate_final_v4(m, bundles, expected_manifest_sha256=m.manifest_sha256,
                              freeze_receipt=world["receipt"], emp_pmf=world["emp"],
                              emp_pmf_record=world["emp_record"])
    assert r["oracle_fallback_attempts_by_run"][target["run_id"]] == 1
    assert r["per_run"][target["run_id"]]["predicted"]["M3-oracle"]["oracle_fallback_attempts"] == 1
    note = r["comparisons"]["H2"]["oracle_fallback_note"]
    assert note["runs"] == {target["run_id"]: 1} and "E3:0.85" in note["text"]
