"""Replacement runs in the SELECTION analyses (post-signature batch plan I3, analysis side).

Signed clarification note of 2026-12-08 line 1 (record 1 of 2026-12-07 §6.1 a; reviewer ruling 2026-12-08 Q3):
a run taken with a replacement seed (127, 131, 137, in that order) takes the place of the lost run in every
SELECTION analysis: family selection (CRPS), the mean-preservation interval, the G5 diagnostic, and H3, where
the lost run's R_{s,l} is replaced by the replacement's R and the replacement is labelled as such. Rows of a
PARTIAL run are never used. Synthetic rows and trees only."""

from __future__ import annotations

import json
import random
from pathlib import Path
from types import SimpleNamespace

import pytest

import analysis.main.service_model as sm
from analysis.main import evaluation_v4 as ev
from analysis.main import pipeline_v4 as pv4
from analysis.main.length_model import v4_contract
from tests.analysis.test_pipeline_v4_fit_dev import LAM_CAP, _run_rows
from tests.analysis.test_pipeline_v4_rows import _row, synthetic_rows
from tests.analysis.test_v4_evaluation import _h3_runs, _h3_series, _pairs_with_rho

DEV = "nvidia-campaign-v4-dev"
REPL = "nvidia-campaign-v4-dev-replacement"


def _lost_id(cell: str, seed: int) -> str:
    return f"{DEV}-main7b-OPEN-DEV-{cell}-NATURAL_EOS-seed{seed}"


def _repl_id(cell: str, seed: int) -> str:
    return f"{REPL}-main7b-OPEN-DEV-{cell}-NATURAL_EOS-seed{seed}"


# ---- dev_row_sets: the replacement takes the lost run's slot ------------------------------------------


def _rows_with_replacement(*, lost_seed=79, lost_rho=0.75, repl_seed=127, repl_rho=None, keep_lost=False):
    cell = f"RHO{int(lost_rho * 100):03d}"
    rows = [r for r in synthetic_rows()
            if keep_lost or not (r["split"] == "SELECTION" and r["seed"] == lost_seed and r["rho_target"] == lost_rho)]
    rho = lost_rho if repl_rho is None else repl_rho
    repl_cell = f"RHO{int(rho * 100):03d}"
    rid = _repl_id(repl_cell, repl_seed)
    rows += [{**_row("OPEN-DEV", repl_cell, "SELECTION", repl_seed, rho=rho, i=k), "run_id": rid,
              "request_id": f"{rid}-measurement-{k:05d}"} for k in range(2)]
    return rows, {rid: _lost_id(cell, lost_seed)}


def test_dev_row_sets_puts_a_labelled_replacement_in_the_lost_run_s_place():
    rows, labels = _rows_with_replacement()
    dr = pv4.dev_row_sets(rows, model_id="main7b", replacement_of=labels)
    assert len({r["run_id"] for r in dr.selection_family}) == 9
    assert {r["seed"] for r in dr.selection_family} == {47, 61, 79, 127}
    assert dict(dr.replacement_of) == labels


def test_dev_row_sets_refuses_an_unlabelled_replacement_run():
    rows, _labels = _rows_with_replacement()
    with pytest.raises(ValueError, match="REPLACEMENT_RUN_UNLABELLED"):
        pv4.dev_row_sets(rows, model_id="main7b")


def test_dev_row_sets_refuses_a_replacement_in_another_cell():
    rows, labels = _rows_with_replacement(repl_rho=0.92)
    labels = {k: _lost_id("RHO075", 79) for k in labels}
    with pytest.raises(ValueError, match="REPLACEMENT_CELL_MISMATCH"):
        pv4.dev_row_sets(rows, model_id="main7b", replacement_of=labels)


def test_dev_row_sets_never_uses_rows_of_the_lost_run():
    """Note line 1: rows of a PARTIAL run are never used; the lost run's rows next to its replacement refuse."""
    rows, labels = _rows_with_replacement(keep_lost=True)
    lost_rows = [r for r in rows if r["seed"] == 79 and r["rho_target"] == 0.75]
    for r in lost_rows:
        r["run_id"] = _lost_id("RHO075", 79)
    with pytest.raises(ValueError, match="LOST_RUN_ROWS_PRESENT"):
        pv4.dev_row_sets(rows, model_id="main7b", replacement_of=labels)


def test_dev_row_sets_one_replacement_per_lost_run_and_seed_order():
    rows, labels = _rows_with_replacement()
    rid2 = _repl_id("RHO075", 131)
    rows += [{**_row("OPEN-DEV", "RHO075", "SELECTION", 131, rho=0.75, i=k), "run_id": rid2,
              "request_id": f"{rid2}-measurement-{k:05d}"} for k in range(2)]
    with pytest.raises(ValueError, match="MAX_REPLACEMENTS_PER_LOST_RUN"):
        pv4.dev_row_sets(rows, model_id="main7b", replacement_of={**labels, rid2: _lost_id("RHO075", 79)})
    with pytest.raises(ValueError, match="REPLACEMENT_RUN_UNLABELLED|not a replacement"):
        pv4.dev_row_sets(rows[:-2], model_id="main7b", replacement_of={**labels, "x": _lost_id("RHO040", 47)})


def test_dev_row_sets_refuses_a_label_for_a_run_that_is_not_open_dev_selection():
    rows, labels = _rows_with_replacement()
    bad = {k: f"{DEV}-main7b-OPEN-DEV-RHO075-NATURAL_EOS-seed11" for k in labels}  # TRAIN seed
    with pytest.raises(ValueError, match="REPLACEMENT_CELL_MISMATCH|not an OPEN-DEV SELECTION run"):
        pv4.dev_row_sets(rows, model_id="main7b", replacement_of=bad)


def test_a_lost_run_without_a_replacement_still_refuses_the_family():
    """Record 1 §6.1 a accepts a cell with fewer runs; how each SELECTION analysis (H3's R-bar_s in particular)
    reads a missing run is not signed, so the 9-run check stays (reported, batch plan I3)."""
    rows = [r for r in synthetic_rows() if not (r["split"] == "SELECTION" and r["seed"] == 79
                                                and r["rho_target"] == 0.75)]
    with pytest.raises(ValueError, match="9 OPEN-DEV SELECTION runs"):
        pv4.dev_row_sets(rows, model_id="main7b")


# ---- H3: the lost run's R_{s,l} is the replacement's R, labelled ------------------------------------


def test_h3_takes_the_replacement_s_r_in_the_lost_slot_and_labels_it():
    runs = _h3_runs({47: 0.0, 61: (0.1, 0.0, 0.1), 79: -0.1})
    del runs["s61-rho0.75"]
    runs["r127"] = {"seed": 127, "rho_nom": 0.75, "series": _h3_series(_pairs_with_rho(0.8)),
                    "replacement_of": _lost_id("RHO075", 61), "replaces_seed": 61}
    out = ev.h3_admission_independence(runs, kernel_family="lognormal", kernel_dispersion=0.077)
    assert out["R_by_seed_and_load"]["61"]["0.75"] == pytest.approx(0.8)
    assert out["R_bar_by_seed"]["61"] == pytest.approx((0.1 + 0.8 + 0.1) / 3)
    assert out["replacements"] == {"r127": {"replacement_of": _lost_id("RHO075", 61), "replacement_seed": 127,
                                            "slot_seed": 61, "load": "0.75"}}
    per_run = out["diagnostics"]["per_run"]["r127"]
    assert per_run["seed"] == 127 and per_run["replacement_of"] == _lost_id("RHO075", 61)
    assert out["diagnostics"]["per_load"]["0.75"]["R_by_seed"]["61"] == pytest.approx(0.8)


def test_h3_without_replacements_is_unchanged():
    runs = _h3_runs({47: 0.0, 61: 0.1, 79: -0.1})
    out = ev.h3_admission_independence(runs, kernel_family="lognormal", kernel_dispersion=0.077)
    assert "replacements" not in out
    assert all("replacement_of" not in v for v in out["diagnostics"]["per_run"].values())


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        ({}, "REPLACEMENT_RUN_UNLABELLED"),
        ({"replacement_of": "x", "replaces_seed": 13}, "not an OPEN-DEV SELECTION run of H3"),
    ],
)
def test_h3_refuses_an_unlabelled_or_misplaced_replacement(extra, message):
    runs = _h3_runs({47: 0.0, 61: 0.1, 79: -0.1})
    del runs["s61-rho0.75"]
    runs["r127"] = {"seed": 127, "rho_nom": 0.75, "series": _h3_series(_pairs_with_rho(0.1)), **extra}
    with pytest.raises(ValueError, match=message):
        ev.h3_admission_independence(runs, kernel_family="lognormal", kernel_dispersion=0.077)


def test_h3_refuses_the_lost_run_next_to_its_replacement():
    runs = _h3_runs({47: 0.0, 61: 0.1, 79: -0.1})
    runs["r127"] = {"seed": 127, "rho_nom": 0.75, "series": _h3_series(_pairs_with_rho(0.1)),
                    "replacement_of": _lost_id("RHO075", 61), "replaces_seed": 61}
    with pytest.raises(ValueError, match="two runs"):
        ev.h3_admission_independence(runs, kernel_family="lognormal", kernel_dispersion=0.077)


# ---- h3_dev_v4, family selection (CRPS) and mean preservation on DEV rows with a replacement ----------


def _dev_with_replacement(lost_seed=61, lost_rho=0.75):
    rng = random.Random(11)
    rows, adm = [], {}
    specs = [("E1", "P02", "TRAIN", 11, None, "FIXED_LENGTH"), ("CL-MIX1", "K01", "TRAIN", 11, None, "NATURAL_EOS")]
    specs += [("OPEN-DEV", f"RHO{int(r * 100):03d}", "TRAIN", s, r, "NATURAL_EOS") for s in (11, 29)
              for r in (0.20, 0.40, 0.75, 0.92)]
    specs += [("OPEN-DEV", f"RHO{int(r * 100):03d}", "SELECTION", s, r, "NATURAL_EOS") for s in (47, 61, 79)
              for r in (0.40, 0.75, 0.92) if (s, r) != (lost_seed, lost_rho)]
    for stage, cell, split, seed, rho, mode in specs:
        r, a = _run_rows(stage, cell, split, seed, rho, 80, rng, rho_effect=0.4, mode=mode)
        rows += r
        adm.update(a)
    cell = f"RHO{int(lost_rho * 100):03d}"
    r, a = _run_rows("OPEN-DEV", cell, "SELECTION", 127, lost_rho, 80, rng, rho_effect=0.4)
    dev_id = next(iter(a))
    rid = _repl_id(cell, 127)
    for row in r:
        row["run_id"] = rid
        row["request_id"] = row["request_id"].replace(dev_id, rid)
    rows += r
    adm[rid] = a[dev_id]
    labels = {rid: _lost_id(cell, lost_seed)}
    return pv4.dev_row_sets(rows, model_id="main7b", replacement_of=labels), adm, rid


def test_h3_dev_v4_labels_the_replacement_and_fills_the_slot():
    dev, adm, rid = _dev_with_replacement()
    model = sm.fit_service(list(dev.train_kernel), "lognormal", v4_contract())
    out = pv4.h3_dev_v4(dev, adm, selection_report=SimpleNamespace(winning_model=model, winning_family="lognormal"),
                        lambda_cap_rps=LAM_CAP)
    assert set(out["R_bar_by_seed"]) == {"47", "61", "79"}
    assert out["replacements"][rid]["replacement_of"] == _lost_id("RHO075", 61)
    assert out["replacements"][rid]["slot_seed"] == 61
    assert out["R_by_seed_and_load"]["61"]["0.75"] == pytest.approx(out["diagnostics"]["per_run"][rid]["R"])


def test_family_selection_and_mean_preservation_score_the_replacement_not_the_lost_run():
    dev, _adm, rid = _dev_with_replacement()
    lost = _lost_id("RHO075", 61)
    report, mean_record = sm.select_service_family_v4(
        list(dev.train_kernel), list(dev.selection_family), families=("lognormal", "gamma"),
        contract=v4_contract(), train_rho=list(dev.train_rho))
    text = json.dumps(mean_record, default=str)
    assert rid in text and lost not in text
    runs_scored = {r for per_run in (report.per_run_crps_by_family.values() if report else []) for r in per_run}
    if report is not None:
        assert rid in runs_scored and lost not in runs_scored and len(runs_scored) == 9
    direct = sm.mean_preservation_check(sm.fit_service(list(dev.train_kernel), "lognormal", v4_contract()),
                                        list(dev.selection_family))
    assert rid in direct["ratio_by_run"] and lost not in direct["ratio_by_run"] and direct["n_runs"] == 9
    assert rid in direct["ratio_by_load"]["0.75"]


# ---- the campaign readers: fit_dev_v4 and G5 with the replacement campaign ----------------------------


def test_fit_dev_and_g5_read_the_replacement_campaign(tmp_path: Path):
    from tests.analysis.v4_replacement_tree_fixture import build_dev_tree_with_replacement

    world = build_dev_tree_with_replacement(tmp_path)
    fit = pv4.fit_dev_v4(world.tree.campaign, world.tree.assets, world.tree.config,
                         replacement_campaign_dir=world.replacement, replacement_campaign_config=world.config)
    prov = fit.provenance
    assert world.replacement_run in prov["selection_run_ids"] and world.lost_run not in prov["selection_run_ids"]
    assert len(prov["selection_run_ids"]) == 9
    assert prov["replacement"]["replacement_of"] == {world.replacement_run: world.lost_run}
    assert fit.h3["replacements"][world.replacement_run]["replacement_of"] == world.lost_run
    if fit.selection_report is not None:
        for per_run in fit.selection_report.per_run_crps_by_family.values():
            assert world.replacement_run in per_run and world.lost_run not in per_run
    text = json.dumps(fit.mean_preservation, default=str)
    assert world.replacement_run in text and world.lost_run not in text
    # without the replacement campaign, the lost run leaves 8 runs: refused (no unsigned fewer-runs reading)
    with pytest.raises(ValueError, match="9 OPEN-DEV SELECTION runs"):
        pv4.fit_dev_v4(world.tree.campaign, world.tree.assets, world.tree.config)


def test_fit_dev_refuses_a_replacement_of_a_run_not_lost_to_a_client_timeout(tmp_path: Path):
    from tests.analysis.v4_replacement_tree_fixture import build_dev_tree_with_replacement

    world = build_dev_tree_with_replacement(tmp_path, lost_reason="INSUFFICIENT_COMPLETIONS")
    with pytest.raises(ValueError, match="REPLACEMENT_NOT_A_CLIENT_TIMEOUT_LOSS"):
        pv4.fit_dev_v4(world.tree.campaign, world.tree.assets, world.tree.config,
                       replacement_campaign_dir=world.replacement, replacement_campaign_config=world.config)


def test_g5_reads_the_replacement_run_in_the_lost_run_s_place(tmp_path: Path):
    from tests.analysis.test_pipeline_v4_g5 import NON_RHO, _add_selection_schedules, _contract
    from tests.analysis.v4_replacement_tree_fixture import build_dev_tree_with_replacement

    world = build_dev_tree_with_replacement(tmp_path)
    _add_selection_schedules(world.tree)
    _add_selection_schedules(SimpleNamespace(campaign=world.replacement, config=world.config,
                                             run_ids=[world.replacement_run]))
    mp = pytest.MonkeyPatch()
    mp.setattr(pv4, "FAMILIES_V4", NON_RHO)
    real_check = sm.mean_preservation_check
    mp.setattr(sm, "mean_preservation_check", lambda m, s: {**real_check(m, s), "eligible": True})
    try:
        fit = pv4.fit_dev_v4(world.tree.campaign, world.tree.assets, world.tree.config,
                             replacement_campaign_dir=world.replacement, replacement_campaign_config=world.config)
    finally:
        mp.undo()
    info = pv4.write_dev_fit(fit, tmp_path / "fit")
    kw = {"dev_fit_path": Path(info["path"]), "expected_dev_fit_sha256": info["sha256"],
          "q1_state_contract": _contract(fit)}
    repl = {"replacement_campaign_dir": world.replacement, "replacement_campaign_config": world.config}
    out = pv4.g5_report_from_campaign_v4(world.tree.campaign, world.tree.assets, world.tree.config,
                                         out_dir=tmp_path / "g5", **kw, **repl)
    rep = json.loads(Path(out["path"]).read_text())
    assert world.replacement_run in rep["selection_run_ids"] and world.lost_run not in rep["selection_run_ids"]
    assert len(rep["selection_run_ids"]) == 9
    assert pv4.verify_g5_selection_report_v4(Path(out["path"]), out["sha256"], world.tree.campaign,
                                             world.tree.assets, world.tree.config, **kw, **repl)["sha256"] == out["sha256"]
    # the DEV fit read the replacement campaign: G5 without it is refused, never computed on 8 runs
    with pytest.raises(ValueError, match="disagree on the replacement campaign"):
        pv4.g5_report_from_campaign_v4(world.tree.campaign, world.tree.assets, world.tree.config,
                                       out_dir=tmp_path / "g5-b", **kw)
