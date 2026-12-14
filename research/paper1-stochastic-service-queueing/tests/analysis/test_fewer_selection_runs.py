"""F13: SELECTION analyses when a lost run has no completed replacement (signed FEWER_SELECTION_RUNS record of
2026-12-09, Category B; batch plan A5; record 2 of 2026-12-07 §4; reviewer ruling 2026-12-08 Q7/Q26, 2026-12-09
Q35).

§1: an OPEN-DEV SELECTION run of main7b still lost after the replacement rule (the replacement lost, the seeds
127/131/137 used up, or the replacement's 5 % start stop) is accepted only while each load keeps >= 2 runs and
each seed keeps >= 2 loads; otherwise selection refuses (naming the record). §2: family-selection CRPS and mean
preservation on the q runs present (unchanged formulas), G5 as signed on the runs present, H3's R-bar_s of the
short seed = mean over its remaining loads (interval over three seeds unchanged) plus a reference-only result
with that seed dropped. §3: every output carries FEWER_SELECTION_RUNS with the lost run ids and reasons.
Synthetic rows and trees only; no FINAL data."""

from __future__ import annotations

import json
import math
import random
from pathlib import Path
from types import SimpleNamespace

import pytest

import analysis.main.service_model as sm
from analysis.main import evaluation_v4 as ev
from analysis.main import pipeline_v4 as pv4
from analysis.main.length_model import v4_contract
from analysis.main.uncertainty import per_seed_t_interval
from tests.analysis.test_pipeline_v4_fit_dev import LAM_CAP, _run_rows
from tests.analysis.test_v4_evaluation import _h3_runs, _h3_series, _pairs_with_rho
from tests.analysis.v4_fewer_runs_tree_fixture import (
    build_replacement_lost,
    build_start_stop,
    ledger_only_world,
    lost_id,
    repl_id,
)

FLAG = "FEWER_SELECTION_RUNS"
KEY = "fewer_selection_runs"
CT = ("PARTIAL", "CLIENT_TIMEOUT_CONFIRMED_STOP")


# ---- §1 / §3: the lost-run chain (DEV ledger + replacement selection, ledger, start check, F11 order) -------


def test_chain_a_lost_replacement_is_flagged_with_its_reason(tmp_path: Path):
    lost = lost_id("RHO075", 61)
    dev, rep = ledger_only_world(tmp_path, lost={lost: CT}, selection=[(lost, 127)],
                                 replacement_status={repl_id("RHO075", 127): CT})
    block = pv4.fewer_selection_runs_v4(dev, rep)
    assert block["flag"] == FLAG and "2026-12-09-paper1-fewer-selection-runs-record.md" in block["record"]
    (entry,) = block["lost_runs"]
    assert entry["lost_run_id"] == lost and entry["reason"] == "REPLACEMENT_LOST_ACCEPTED_FEWER_RUNS"
    assert entry["seed"] == 61 and entry["rho_nom"] == 0.75
    assert entry["replacement_run_id"] == repl_id("RHO075", 127) and entry["replacement_status"] == "PARTIAL"
    assert entry["dev_status"] == "PARTIAL" and entry["dev_reason"] == "CLIENT_TIMEOUT_CONFIRMED_STOP"
    assert block["n_runs_present"] == 8 and block["n_runs_planned"] == 9


def test_chain_the_start_stop_is_flagged_with_its_reason(tmp_path: Path):
    lost = lost_id("RHO040", 47)
    dev, rep = ledger_only_world(tmp_path, lost={lost: CT}, selection=[(lost, 127)], replacement_ledger=False,
                                 start_may=False)
    (entry,) = pv4.fewer_selection_runs_v4(dev, rep)["lost_runs"]
    assert entry["reason"] == "REPLACEMENT_START_NOT_COLLECTED" and entry["replacement_status"] is None


def test_chain_seeds_used_up_flags_the_fourth_lost_run(tmp_path: Path):
    from paper1.nvidia_commands import lost_runs_in_dev_table_order

    four = [lost_id("RHO040", 47), lost_id("RHO075", 61), lost_id("RHO092", 79), lost_id("RHO075", 47)]
    runs = {rid: {"status": CT[0], "reason": CT[1], "attempts": [{}]} for rid in four}
    ordered = lost_runs_in_dev_table_order(runs)
    first, fourth = ordered[:3], ordered[3]
    seeds = (127, 131, 137)
    status = {}
    for k, rid in enumerate(first):
        cell = rid.split("-OPEN-DEV-")[1].split("-")[0]
        status[repl_id(cell, seeds[k])] = ("COMPLETE", None)
    dev, rep = ledger_only_world(tmp_path, lost=dict.fromkeys(four, CT),
                                 selection=list(zip(first, seeds, strict=True)), replacement_status=status)
    (entry,) = pv4.fewer_selection_runs_v4(dev, rep)["lost_runs"]
    assert entry["lost_run_id"] == fourth and entry["reason"] == "MORE_LOST_RUNS_THAN_REPLACEMENT_SEEDS"
    assert entry["replacement_run_id"] is None


def test_chain_nothing_lost_or_every_lost_run_replaced_gives_no_flag(tmp_path: Path):
    dev, rep = ledger_only_world(tmp_path / "a", lost={}, selection=[])
    assert pv4.fewer_selection_runs_v4(dev, rep) is None
    lost = lost_id("RHO075", 61)
    dev, rep = ledger_only_world(tmp_path / "b", lost={lost: CT}, selection=[(lost, 127)],
                                 replacement_status={repl_id("RHO075", 127): ("COMPLETE", None)})
    assert pv4.fewer_selection_runs_v4(dev, rep) is None


@pytest.mark.parametrize(("pair", "what"), [
    ((("RHO040", 47), ("RHO040", 61)), "load 0.40 keeps 1 run"),
    ((("RHO040", 47), ("RHO075", 47)), "seed 47 keeps 1 load"),
])
def test_chain_out_of_scope_refuses_naming_the_record(tmp_path: Path, pair, what):
    a, b = (lost_id(*p) for p in pair)
    status = {repl_id(pair[0][0], 127): CT, repl_id(pair[1][0], 131): CT}
    dev, rep = ledger_only_world(tmp_path, lost={a: CT, b: CT}, selection=[(a, 127), (b, 131)],
                                 replacement_status=status)
    with pytest.raises(ValueError, match="FEWER_SELECTION_RUNS_OUT_OF_SCOPE") as exc:
        pv4.fewer_selection_runs_v4(dev, rep)
    assert what in str(exc.value) and "2026-12-09-paper1-fewer-selection-runs-record.md" in str(exc.value)
    assert "9 OPEN-DEV SELECTION runs" in str(exc.value)


# "other_loss" (PARTIAL INSUFFICIENT_COMPLETIONS, not replaceable, no L5 rerun due) left this list: the signed second
# addendum of 2026-12-14 §1.1 accepts it (tests/analysis/test_fewer_selection_runs_addendum2.py).
@pytest.mark.parametrize("case", ["not_yet_run", "start_passed_not_run", "not_named"])
def test_chain_losses_the_record_does_not_list_refuse(tmp_path: Path, case):
    lost = lost_id("RHO075", 61)
    if case == "not_yet_run":
        dev, rep = ledger_only_world(tmp_path, lost={lost: CT}, selection=[(lost, 127)], replacement_status={})
    elif case == "start_passed_not_run":
        dev, rep = ledger_only_world(tmp_path, lost={lost: CT}, selection=[(lost, 127)], replacement_ledger=False,
                                     start_may=True)
    else:
        dev, rep = ledger_only_world(tmp_path, lost={lost: CT}, selection=[])
    with pytest.raises(ValueError, match="FEWER_SELECTION_RUNS_OUT_OF_SCOPE"):
        pv4.fewer_selection_runs_v4(dev, rep)


# ---- §2 on DEV rows: the family check, selection CRPS and mean preservation on the q runs present ---------


def _block(*slots, reason="REPLACEMENT_LOST_ACCEPTED_FEWER_RUNS"):
    lost = []
    for seed, rho in slots:
        cell = f"RHO{round(rho * 100):03d}"
        lost.append({"lost_run_id": lost_id(cell, seed), "seed": seed, "rho_nom": rho, "reason": reason,
                     "dev_status": "PARTIAL", "dev_reason": "CLIENT_TIMEOUT_CONFIRMED_STOP",
                     "replacement_run_id": repl_id(cell, 127), "replacement_status": "PARTIAL",
                     "replacement_reason": "CLIENT_TIMEOUT_CONFIRMED_STOP"})
    return {"flag": FLAG, "record": pv4.FEWER_SELECTION_RUNS_RECORD, "n_runs_planned": 9,
            "n_runs_present": 9 - len(lost), "lost_runs": sorted(lost, key=lambda e: e["lost_run_id"])}


def _dev_rows_missing(missing=((61, 0.75),)):
    rng = random.Random(11)
    rows, adm = [], {}
    specs = [("E1", "P02", "TRAIN", 11, None, "FIXED_LENGTH"), ("CL-MIX1", "K01", "TRAIN", 11, None, "NATURAL_EOS")]
    specs += [("OPEN-DEV", f"RHO{int(r * 100):03d}", "TRAIN", s, r, "NATURAL_EOS") for s in (11, 29)
              for r in (0.20, 0.40, 0.75, 0.92)]
    specs += [("OPEN-DEV", f"RHO{int(r * 100):03d}", "SELECTION", s, r, "NATURAL_EOS") for s in (47, 61, 79)
              for r in (0.40, 0.75, 0.92) if (s, r) not in missing]
    for stage, cell, split, seed, rho, mode in specs:
        r, a = _run_rows(stage, cell, split, seed, rho, 80, rng, rho_effect=0.4, mode=mode)
        rows += r
        adm.update(a)
    return rows, adm


def test_dev_row_sets_accepts_the_flagged_lost_run_and_refuses_without_the_flag():
    rows, _adm = _dev_rows_missing()
    with pytest.raises(ValueError, match="9 OPEN-DEV SELECTION runs") as exc:
        pv4.dev_row_sets(rows, model_id="main7b")
    assert "2026-12-09-paper1-fewer-selection-runs-record.md" in str(exc.value)
    block = _block((61, 0.75))
    dr = pv4.dev_row_sets(rows, model_id="main7b", fewer_selection_runs=block)
    assert len({r["run_id"] for r in dr.selection_family}) == 8
    assert dr.fewer_selection_runs == block


def test_dev_row_sets_refuses_a_flag_that_does_not_match_the_missing_runs():
    rows, _adm = _dev_rows_missing()
    with pytest.raises(ValueError, match="9 OPEN-DEV SELECTION runs"):
        pv4.dev_row_sets(rows, model_id="main7b", fewer_selection_runs=_block((47, 0.40)))
    rows, _adm = _dev_rows_missing(missing=((61, 0.75), (47, 0.75)))
    with pytest.raises(ValueError, match="FEWER_SELECTION_RUNS_OUT_OF_SCOPE"):
        pv4.dev_row_sets(rows, model_id="main7b", fewer_selection_runs=_block((61, 0.75), (47, 0.75)))


def test_selection_and_mean_preservation_score_the_eight_runs_present_with_equal_weights():
    rows, _adm = _dev_rows_missing()
    dev = pv4.dev_row_sets(rows, model_id="main7b", fewer_selection_runs=_block((61, 0.75)))
    report, mean_record = sm.select_service_family_v4(
        list(dev.train_kernel), list(dev.selection_family), families=("lognormal", "gamma"),
        contract=v4_contract(), train_rho=list(dev.train_rho))
    if report is not None:
        for fam, per_run in report.per_run_crps_by_family.items():
            assert len(per_run) == 8
            assert report.mean_crps_by_family[fam] == pytest.approx(math.fsum(per_run.values()) / 8)
    model = sm.fit_service(list(dev.train_kernel), "lognormal", v4_contract())
    check = sm.mean_preservation_check(model, list(dev.selection_family))
    assert check["n_runs"] == 8
    direct = per_seed_t_interval(check["ratio_by_run"])
    assert check["ci95"] == [direct.lower, direct.upper] and check["band"] == [0.97, 1.03]
    assert mean_record["band"] == [0.97, 1.03]


# ---- §2 H3: R-bar_s over the remaining loads, interval over three seeds, seed-dropped reference -----------


def test_h3_short_seed_r_bar_is_the_mean_of_its_remaining_loads():
    runs = _h3_runs({47: 0.0, 61: (0.1, 0.8, 0.0), 79: -0.1})
    del runs["s61-rho0.75"]
    block = _block((61, 0.75))
    out = ev.h3_admission_independence(runs, kernel_family="lognormal", kernel_dispersion=0.077,
                                       fewer_selection_runs=block)
    assert out["R_bar_by_seed"]["61"] == pytest.approx((0.1 + 0.0) / 2)
    assert out["R_bar_by_seed"]["47"] == pytest.approx(0.0) and out["R_bar_by_seed"]["79"] == pytest.approx(-0.1)
    full = per_seed_t_interval(out["R_bar_by_seed"])
    assert out["ci95"] == [full.lower, full.upper] and out["degrees_of_freedom"] == 2
    assert "0.75" not in out["R_by_seed_and_load"]["61"]
    assert out["R_bar_n_loads_by_seed"] == {"47": 3, "61": 2, "79": 3}
    assert out[KEY] == block
    ref = out["seed_dropped_reference"]
    assert ref["decides_h3"] is False and ref["seeds_dropped"] == [61]
    assert set(ref["R_bar_by_seed"]) == {"47", "79"}
    dropped = per_seed_t_interval({"47": 0.0, "79": -0.1})
    assert ref["mean_R_bar"] == pytest.approx(dropped.point) and ref["degrees_of_freedom"] == 1
    assert out["diagnostics"]["per_load"]["0.75"]["R_by_seed"].keys() == {"47", "79"}
    # the decision is the three-seed rule; the reference never replaces it
    assert out["status"] in (ev.H3_HOLDS, ev.H3_REJECTED, ev.H3_UNDECIDED)


def test_h3_without_the_flag_still_needs_nine_runs_and_refuses_an_out_of_scope_flag():
    runs = _h3_runs({47: 0.0, 61: 0.1, 79: -0.1})
    del runs["s61-rho0.75"]
    with pytest.raises(ValueError, match="H3 needs one run per seed"):
        ev.h3_admission_independence(runs, kernel_family="lognormal", kernel_dispersion=0.077)
    del runs["s47-rho0.75"]
    with pytest.raises(ValueError, match="FEWER_SELECTION_RUNS_OUT_OF_SCOPE"):
        ev.h3_admission_independence(runs, kernel_family="lognormal", kernel_dispersion=0.077,
                                     fewer_selection_runs=_block((61, 0.75), (47, 0.75)))


def test_h3_with_a_replacement_and_a_lost_run_together():
    runs = _h3_runs({47: 0.0, 61: 0.1, 79: -0.1})
    del runs["s61-rho0.75"]
    del runs["s79-rho0.40"]
    runs["r127"] = {"seed": 127, "rho_nom": 0.75, "series": _h3_series(_pairs_with_rho(0.8)),
                    "replacement_of": lost_id("RHO075", 61), "replaces_seed": 61}
    out = ev.h3_admission_independence(runs, kernel_family="lognormal", kernel_dispersion=0.077,
                                       fewer_selection_runs=_block((79, 0.40)))
    assert out["R_bar_by_seed"]["61"] == pytest.approx((0.1 + 0.8 + 0.1) / 3)
    assert out["R_bar_by_seed"]["79"] == pytest.approx(-0.1)
    assert "replacements" in out and out["seed_dropped_reference"]["seeds_dropped"] == [79]


def test_h3_dev_v4_carries_the_flag():
    rows, adm = _dev_rows_missing()
    dev = pv4.dev_row_sets(rows, model_id="main7b", fewer_selection_runs=_block((61, 0.75)))
    model = sm.fit_service(list(dev.train_kernel), "lognormal", v4_contract())
    out = pv4.h3_dev_v4(dev, adm, selection_report=SimpleNamespace(winning_model=model, winning_family="lognormal"),
                        lambda_cap_rps=LAM_CAP)
    assert out[KEY]["lost_runs"][0]["lost_run_id"] == lost_id("RHO075", 61)
    assert out["R_bar_n_loads_by_seed"]["61"] == 2


# ---- the campaign readers: DevFit, G5, WP5 inputs ------------------------------------------------------


def _fit(world):
    return pv4.fit_dev_v4(world.tree.campaign, world.tree.assets, world.tree.config,
                          replacement_campaign_dir=world.replacement, replacement_campaign_config=world.config)


def test_fit_dev_with_a_lost_replacement_flags_every_output(tmp_path: Path):
    from analysis.preregistered.wp5_gates import eligible_kernel_from_dev_fit

    world = build_replacement_lost(tmp_path)
    fit = _fit(world)
    prov = fit.provenance
    assert len(prov["selection_run_ids"]) == 8
    assert world.lost_run not in prov["selection_run_ids"] and world.replacement_run not in prov["selection_run_ids"]
    (entry,) = prov[KEY]["lost_runs"]
    assert entry["lost_run_id"] == world.lost_run and entry["reason"] == "REPLACEMENT_LOST_ACCEPTED_FEWER_RUNS"
    assert fit.mean_preservation[KEY] == prov[KEY]
    assert fit.h3[KEY] == prov[KEY]
    if fit.selection_report is not None:
        for per_run in fit.selection_report.per_run_crps_by_family.values():
            assert len(per_run) == 8
        assert fit.h3["R_bar_n_loads_by_seed"]["61"] == 2
    info = pv4.write_dev_fit(fit, tmp_path / "fit")
    assert pv4.load_dev_fit(Path(info["path"]), expected_sha256=info["sha256"]) == fit
    kernel = eligible_kernel_from_dev_fit(Path(info["path"]), info["sha256"])
    assert kernel[KEY] == prov[KEY]


def test_fit_dev_with_the_start_stop_flags_the_reason(tmp_path: Path):
    world = build_start_stop(tmp_path)
    fit = _fit(world)
    (entry,) = fit.provenance[KEY]["lost_runs"]
    assert entry["reason"] == "REPLACEMENT_START_NOT_COLLECTED"
    assert len(fit.provenance["selection_run_ids"]) == 8


def test_fit_dev_without_a_loss_carries_no_flag(tmp_path: Path):
    from tests.analysis.v4_replacement_tree_fixture import build_dev_tree_with_replacement

    world = build_dev_tree_with_replacement(tmp_path)
    fit = _fit(world)
    info = pv4.write_dev_fit(fit, tmp_path / "fit")
    assert FLAG.encode() not in Path(info["path"]).read_bytes()
    assert KEY not in fit.provenance and KEY not in fit.mean_preservation and KEY not in fit.h3
    assert "seed_dropped_reference" not in fit.h3 and "R_bar_n_loads_by_seed" not in fit.h3


def test_g5_report_on_the_runs_present_carries_the_flag(tmp_path: Path):
    from analysis.preregistered.wp5_gates import g5_from_selection_report
    from tests.analysis.test_pipeline_v4_g5 import NON_RHO, _add_selection_schedules, _contract

    world = build_replacement_lost(tmp_path)
    _add_selection_schedules(world.tree)
    mp = pytest.MonkeyPatch()
    mp.setattr(pv4, "FAMILIES_V4", NON_RHO)
    real_check = sm.mean_preservation_check
    mp.setattr(sm, "mean_preservation_check", lambda m, s: {**real_check(m, s), "eligible": True})
    try:
        fit = _fit(world)
    finally:
        mp.undo()
    info = pv4.write_dev_fit(fit, tmp_path / "fit")
    kw = {"dev_fit_path": Path(info["path"]), "expected_dev_fit_sha256": info["sha256"],
          "q1_state_contract": _contract(fit)}
    repl = {"replacement_campaign_dir": world.replacement, "replacement_campaign_config": world.config}
    out = pv4.g5_report_from_campaign_v4(world.tree.campaign, world.tree.assets, world.tree.config,
                                         out_dir=tmp_path / "g5", **kw, **repl)
    rep = json.loads(Path(out["path"]).read_text())
    assert len(rep["selection_run_ids"]) == 8 and world.lost_run not in rep["selection_run_ids"]
    assert rep[KEY] == fit.provenance[KEY]
    # the signed procedure on the 2 runs left at 0.75: fewer runs than the decision minimum (3) -> no interval
    dl = rep["cells"]["OPEN-DEV:RHO075"]["pipeline_targets"]["deadline_completion_probability"]
    assert dl["status"] == "INCONCLUSIVE"
    assert pv4.verify_g5_selection_report_v4(Path(out["path"]), out["sha256"], world.tree.campaign,
                                             world.tree.assets, world.tree.config, **kw, **repl)["sha256"] == out["sha256"]
    assert g5_from_selection_report(Path(out["path"]), out["sha256"])[KEY] == fit.provenance[KEY]
