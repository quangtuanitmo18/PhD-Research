"""F9: reviewer ruling 2026-12-08 on Q33 (batch plan "Round-4 answers"; Plan D Task 10; batch plan A5;
record 2 of 2026-12-07 §4; reviewer ruling 2026-12-08 Q7/Q26).

(b) the not-completed attempt count per cell beside the sensitivity block (DR-5 §1, R6.4: an attempt not
completed within 300 s is a miss); (d) the Fig. 3 axis uses exactly the lambda-hat_cap the FINAL runs'
``planned_rate_rps`` used; (e) the pooled CRPS pools E3 runs only, E6 is per cell only (DR-5 §7, DR-4
note 2026-11-15); (g) at the FINAL-opening tool: ``frozen_final_runs_not_given`` must equal the exported
ledger's non-COMPLETE set (else refused; the loss reason of each run reported) and a bundle outside the
frozen FINAL schedule is refused; (h) H4 is UNDECIDED when fewer than 3 intervals lie below 0 but
below-0 intervals + loads without an interval reach 3 (same principle as H2, DR-5 R5.4, DR-1 H2).

Synthetic DEV trees and FINAL fixture bundles only (the ``world`` fixture of
``test_pipeline_v4_evaluate``); no FINAL or sealed-final data. Ledgers are fixture files.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from analysis.main import pipeline_v4 as pv4
from analysis.main.evaluate import canonical_schedule_rows_sha256
from tests.analysis.test_pipeline_v4_evaluate import LAMBDA_CAP, rep, world  # noqa: F401 (fixtures)

H4_CELLS = ("E3:0.20", "E3:0.40", "E3:0.60", "E3:0.75")


# --------------------------------------------------------------------------- (h) H4 UNDECIDED


def _d(sign: float, n: int = 3) -> dict[str, float]:
    return {f"r{i}": sign * (0.1 + 0.01 * i) for i in range(n)}


def test_h4_undecided_when_loads_without_interval_could_still_reach_three():
    # two intervals below 0, two loads with fewer than 3 runs (no interval): 2 + 2 >= 3 -> UNDECIDED
    diffs = dict(zip(H4_CELLS, [_d(-1), _d(-1), _d(-1, 2), _d(-1, 2)], strict=True))
    out = pv4.h4_v4(diffs)
    assert out["by_load"]["E3:0.60"]["ci95"] is None and out["by_load"]["E3:0.75"]["ci95"] is None
    assert out["status"] == "UNDECIDED"
    assert out["loads_a_smaller"] == 2 and out["loads_without_interval"] == 2


def test_h4_rejected_when_three_cannot_be_reached_and_holds_rule_kept():
    one_missing = dict(zip(H4_CELLS, [_d(-1), _d(-1), _d(1), _d(-1, 2)], strict=True))
    out = pv4.h4_v4(one_missing)  # 2 below 0 + 1 without interval = 3 -> UNDECIDED
    assert out["status"] == "UNDECIDED"
    rejected = dict(zip(H4_CELLS, [_d(-1), _d(1), _d(1), _d(-1, 2)], strict=True))
    assert pv4.h4_v4(rejected)["status"] == "REJECTED"  # 1 + 1 < 3
    holds = dict(zip(H4_CELLS, [_d(-1), _d(-1), _d(-1), _d(-1, 2)], strict=True))
    assert pv4.h4_v4(holds)["status"] == "HOLDS"  # 3 below 0 is enough whatever the fourth load


def test_h2_undecided_rule_unchanged():
    g5 = {"table3_g5_status": "G5_PASS", "outcome": "PASS"}
    few = {"E3:0.85": _d(1), "E3:0.92": _d(1, 2)}
    assert pv4.h2_v4(few, wp5_status="FROZEN_WP5", g5=g5)["status"] == "UNDECIDED"
    rejects = {"E3:0.85": _d(-1), "E3:0.92": _d(1, 2)}
    assert pv4.h2_v4(rejects, wp5_status="FROZEN_WP5", g5=g5)["status"] == "REJECTED"


# --------------------------------------------------------------------------- (b) not-completed attempts


def test_sensitivity_block_reports_not_completed_attempts_per_cell(rep, world):  # noqa: F811
    for cell in (f"E3:{x:.2f}" for x in (0.20, 0.40, 0.60, 0.75, 0.85, 0.92)):
        runs = sorted(r for r, body in rep["per_run"].items() if body["cell"] == cell)
        for m in ("L1-const", "L1", "M3-online"):
            for met in ("mean", "p95", "p99", "deadline"):
                nc = rep["rq2_cells"][cell][m]["metrics"][met]["sensitivity"]["not_completed_attempts"]
                assert set(nc["by_run"]) == set(runs)
                assert nc["total"] == sum(nc["by_run"].values()) == 0  # fixture records all complete in time
                assert nc["timeout_s"] == 300.0


def test_not_completed_attempts_count_late_and_unresolved(world):  # noqa: F811
    b = world["bundles"][0]
    recs = [dict(r) for r in b["records"]]
    recs[0]["total_s"] = 301.0  # completed after 300 s: a miss (R6.4)
    recs[1]["completed"] = False
    late = {**b, "records": recs}
    pred = {"mean_total_s": 1.0, "p95_total_s": 2.0, "p99_total_s": 3.0, "deadline_prob": 0.5}
    out = pv4.sensitivity_block({b["run_id"]: late}, {b["run_id"]: pred}, "mean", cell_key="E3:0.40",
                                d0_s=1.5, policy=pv4.UncertaintyPolicy())
    assert out["not_completed_attempts"]["by_run"] == {b["run_id"]: 2}
    assert out["not_completed_attempts"]["total"] == 2


# --------------------------------------------------------------------------- (e) pooled CRPS = E3 only


def test_pooled_crps_pools_e3_runs_only_and_e6_per_cell(rep, world):  # noqa: F811
    crps = rep["crps"]
    e3_runs = sorted(r for r, body in rep["per_run"].items() if body["cell"].startswith("E3:"))
    e6_runs = sorted(r for r, body in rep["per_run"].items() if body["cell"] == "E6:0.75")
    assert e6_runs
    assert crps["pooled_scope"] == "E3"
    for role in ("winner_online", "winner_oracle", "b0_online"):
        assert sorted(crps["pooled"][role]["rows_scored_by_run"]) == e3_runs
        assert sorted(crps["by_cell"]["E6:0.75"][role]["rows_scored_by_run"]) == e6_runs


# --------------------------------------------------------------------------- (d) Fig. 3 axis lambda-hat_cap


def test_fig3_axis_uses_the_final_lambda_cap_matched_to_dev(rep, world):  # noqa: F811
    src = rep["stationary_curves"]["lambda_cap_source"]
    assert src["equal_to_dev"] is True
    assert src["lambda_cap_rps"] == src["dev_lambda_cap_rps"] == pv4.v4_block(world["man"])["lambda_cap_rps"]
    assert rep["stationary_curves"]["lambda_cap_rps"] == src["lambda_cap_rps"]


def test_final_lambda_cap_differs_from_dev_axis_takes_final():
    bundles = {f"r{i}": {"stage": "E3", "rho_target": rho, "planned_rate_rps": rho * 7.25}
               for i, rho in enumerate((0.20, 0.40, 0.75, 0.92))}
    out = pv4.final_lambda_cap_v4(bundles, dev_lambda_cap_rps=LAMBDA_CAP)
    assert out["equal_to_dev"] is False and out["dev_lambda_cap_rps"] == LAMBDA_CAP
    assert out["lambda_cap_rps"] == pytest.approx(7.25, rel=1e-12)
    curves = pv4.stationary_curves_v4(tuple(4.0 * c ** 0.8 for c in range(1, 17)), out["lambda_cap_rps"],
                                      {"q0.50": 900.0, "q0.90": 1500.0, "q0.95": 2200.0})
    assert curves["curves"]["L1"][0]["lambda_rps"] == pytest.approx(0.05 * 7.25)
    same = {"r": {"stage": "E3", "rho_target": 0.4, "planned_rate_rps": 0.4 * LAMBDA_CAP}}
    matched = pv4.final_lambda_cap_v4(same, dev_lambda_cap_rps=LAMBDA_CAP)
    assert matched["lambda_cap_rps"] == LAMBDA_CAP and matched["equal_to_dev"] is True


def test_final_lambda_cap_refuses_runs_with_different_capacities():
    bundles = {"a": {"stage": "E3", "rho_target": 0.2, "planned_rate_rps": 0.2 * 6.0},
               "b": {"stage": "E3", "rho_target": 0.4, "planned_rate_rps": 0.4 * 6.5}}
    with pytest.raises(ValueError, match="lambda"):
        pv4.final_lambda_cap_v4(bundles, dev_lambda_cap_rps=6.0)


# --------------------------------------------------------------------------- (g) FINAL run completeness


def _ledger(tmp_path: Path, world, *, not_complete: dict[str, str], drop: tuple[str, ...] = (),  # noqa: F811
            extra: dict[str, dict] | None = None) -> tuple[Path, str]:
    frozen = sorted(pv4.final_schedule_runs_v4(world["man"]))
    runs = {}
    for rid in frozen:
        if rid in drop:
            continue
        status, reason = ("COMPLETE", None) if rid not in not_complete else ("FAILED", not_complete[rid])
        runs[rid] = {"run_id": rid, "model_id": "main7b", "split": "FINAL", "status": status, "reason": reason}
    runs.update(extra or {})
    camp = tmp_path / "campaign"
    (camp / "manifest").mkdir(parents=True)
    path = camp / "manifest" / "campaign-ledger.json"
    path.write_text(json.dumps({"campaign_id": "fixture", "runs": runs}, sort_keys=True), encoding="utf-8")
    return camp, hashlib.sha256(path.read_bytes()).hexdigest()


def _not_given(world) -> list[str]:  # noqa: F811
    given = {b["run_id"] for b in world["bundles"]}
    return sorted(set(pv4.final_schedule_runs_v4(world["man"])) - given)


def test_completeness_consistent_reports_each_loss_reason(world, tmp_path):  # noqa: F811
    missing = _not_given(world)
    assert missing
    reasons = {rid: f"fixture loss {i}" for i, rid in enumerate(missing)}
    camp, sha = _ledger(tmp_path, world, not_complete=reasons)
    out = pv4.final_run_completeness_v4(world["man"], world["bundles"], campaign_dir=camp,
                                        expected_ledger_sha256=sha)
    assert out["status"] == "CONSISTENT" and out["ledger_sha256"] == sha
    assert sorted(out["runs_not_given"]) == missing
    assert {r: v["loss_reason"] for r, v in out["runs_not_given"].items()} == reasons
    assert all(v["ledger_status"] == "FAILED" for v in out["runs_not_given"].values())


def test_completeness_refuses_a_not_given_run_the_ledger_records_complete(world, tmp_path):  # noqa: F811
    missing = _not_given(world)
    camp, sha = _ledger(tmp_path, world, not_complete={rid: "x" for rid in missing[1:]})
    with pytest.raises(pv4.FinalRunCompletenessError, match=missing[0]):
        pv4.final_run_completeness_v4(world["man"], world["bundles"], campaign_dir=camp, expected_ledger_sha256=sha)


def test_completeness_refuses_a_given_run_the_ledger_records_not_complete(world, tmp_path):  # noqa: F811
    missing = _not_given(world)
    given = world["bundles"][0]["run_id"]
    camp, sha = _ledger(tmp_path, world, not_complete={**{r: "x" for r in missing}, given: "y"})
    with pytest.raises(pv4.FinalRunCompletenessError, match=given):
        pv4.final_run_completeness_v4(world["man"], world["bundles"], campaign_dir=camp, expected_ledger_sha256=sha)


def test_completeness_refuses_a_ledger_without_a_frozen_run_or_a_wrong_digest(world, tmp_path):  # noqa: F811
    missing = _not_given(world)
    camp, sha = _ledger(tmp_path, world, not_complete={r: "x" for r in missing[1:]}, drop=(missing[0],))
    with pytest.raises(pv4.FinalRunCompletenessError, match="ledger"):
        pv4.final_run_completeness_v4(world["man"], world["bundles"], campaign_dir=camp, expected_ledger_sha256=sha)
    camp2, _ = _ledger(tmp_path / "b", world, not_complete={r: "x" for r in missing})
    with pytest.raises(pv4.FinalRunCompletenessError, match="SHA-256"):
        pv4.final_run_completeness_v4(world["man"], world["bundles"], campaign_dir=camp2,
                                      expected_ledger_sha256="0" * 64)
    extra = {"foreign-final-run": {"run_id": "foreign-final-run", "model_id": "main7b", "split": "FINAL",
                                   "status": "COMPLETE", "reason": None}}
    camp3, sha3 = _ledger(tmp_path / "c", world, not_complete={r: "x" for r in missing}, extra=extra)
    with pytest.raises(pv4.FinalRunCompletenessError, match="foreign-final-run"):
        pv4.final_run_completeness_v4(world["man"], world["bundles"], campaign_dir=camp3, expected_ledger_sha256=sha3)


def test_completeness_refuses_a_bundle_outside_the_frozen_schedule(world, tmp_path):  # noqa: F811
    missing = _not_given(world)
    camp, sha = _ledger(tmp_path, world, not_complete={r: "x" for r in missing})
    foreign = {**world["bundles"][0], "run_id": "not-a-frozen-run"}
    with pytest.raises(pv4.FinalRunCompletenessError, match="not-a-frozen-run"):
        pv4.final_run_completeness_v4(world["man"], [*world["bundles"], foreign], campaign_dir=camp,
                                      expected_ledger_sha256=sha)
    b0 = world["bundles"][0]
    sched = [dict(s) for s in b0["planned_schedule"]]
    sched[0]["planned_offset_s"] += 0.5
    moved = {**b0, "planned_schedule": sched, "schedule_sha256": canonical_schedule_rows_sha256(sched)}
    with pytest.raises(pv4.FinalRunCompletenessError, match="schedule"):
        pv4.final_run_completeness_v4(world["man"], [moved, *world["bundles"][1:]], campaign_dir=camp,
                                      expected_ledger_sha256=sha)


def test_score_final_v4_runs_the_check_before_scoring_and_carries_it(world, tmp_path, monkeypatch):  # noqa: F811
    missing = _not_given(world)
    camp, sha = _ledger(tmp_path, world, not_complete={rid: "fixture loss" for rid in missing})
    bad_camp, bad_sha = _ledger(tmp_path / "bad", world, not_complete={})
    called = []
    monkeypatch.setattr(pv4, "evaluate_final_v4", lambda *a, **k: called.append(1) or {
        "frozen_final_runs_not_given": missing})
    with pytest.raises(pv4.FinalRunCompletenessError):
        pv4.score_final_v4(world["man"], world["bundles"], campaign_dir=bad_camp, expected_ledger_sha256=bad_sha,
                           expected_manifest_sha256=world["man"].manifest_sha256, freeze_receipt=world["receipt"])
    assert called == []  # refused before any scoring
    out = pv4.score_final_v4(world["man"], world["bundles"], campaign_dir=camp, expected_ledger_sha256=sha,
                             expected_manifest_sha256=world["man"].manifest_sha256, freeze_receipt=world["receipt"])
    assert called == [1] and out["final_run_completeness"]["status"] == "CONSISTENT"
    assert sorted(out["final_run_completeness"]["runs_not_given"]) == missing
