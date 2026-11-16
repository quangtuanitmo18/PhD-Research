"""End-to-end rehearsal on simulated data (spec 2026-11-13 §3). Synthetic data only."""

from __future__ import annotations

import dataclasses
import json
import math
import random
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from analysis.rehearsal import headline
from analysis.rehearsal import pipeline as pl
from analysis.rehearsal import run as rr
from analysis.rehearsal.truth import Truth, fifo, pk_mean_wait

# ---------------------------------------------------------------- truth


def test_length_pmf_sums_to_one_and_matches_sampling():
    t = Truth()
    rng = random.Random(1)
    for fam in ("F1", "F3", "F5"):
        for cap in (32, 512):
            pmf = t.length_pmf(fam, cap)
            assert math.fsum(pmf) == pytest.approx(1.0)
            mean = math.fsum(n * p for n, p in enumerate(pmf))
            draws = [t.sample_length(fam, cap, rng) for _ in range(4000)]
            assert sum(draws) / len(draws) == pytest.approx(mean, rel=0.06)


def test_latent_length_does_not_depend_on_cap():
    t = Truth()
    assert t.hazard("F2", 32) == t.hazard("F2", 512)


def test_fifo_and_pk():
    waits, totals = fifo([0.0, 0.5, 0.6], [1.0, 1.0, 1.0])
    assert waits == [0.0, 0.5, 1.4] and totals == [1.0, 1.5, 2.4]
    assert pk_mean_wait(0.2, 2.0, 6.0) == pytest.approx(1.0)  # MG1 oracle of t9_fixtures


def test_mix_mean_service_matches_simulation():
    t = Truth()
    rng = random.Random(2)
    for wl in ("MIX1", "MIX2"):
        sim = sum(t.draw_request(wl, rng)[4] for _ in range(20000)) / 20000
        assert sim == pytest.approx(t.mix_mean_service(wl), rel=0.05)


# ---------------------------------------------------------------- headline extraction


def _stratum(run_ids, *, q0_mean=0.05):
    iv = lambda p: {"point": p, "lower": p - 0.01, "upper": p + 0.01}
    return {
        "run_ids": run_ids,
        "adequacy": {"Q0": "ADEQUATE_IN_DECLARED_REGION", "Q1-serial": "INCONCLUSIVE", "Q1-state": "UNSUPPORTED_STATE_CONTRACT"},
        "uncertainty": {
            "Q0": {"metrics": {"mean_total_s": {"label": "PASS", "interval": iv(q0_mean)},
                               "p99_total_s": {"label": "NOT_APPLICABLE"}}},
            "Q1-serial": {"metrics": {"p99_total_s": {"label": "PASS", "interval": iv(0.1)},
                                      "deadline_4.104044": {"label": "PASS", "interval": iv(0.01)},
                                      "mean_total_s": {"label": "PASS", "interval": iv(0.02)}}},
        },
        "service_evaluation": {"mean_oracle_crps_s": 0.04, "mean_online_crps_s": 0.5},
    }


def test_table_r_rows_pooled_flag_and_entries():
    strata = {"s1": _stratum(["a1", "a2", "b1"]), "s2": _stratum(["c1"])}
    rows = [("MIX1", 0.4, ["a1", "a2"]), ("MIX2", 0.4, ["b1"]), ("MIX1", 0.6, ["c1"]), ("MIX1", 0.2, ["zz"])]
    recs = headline.table_r(strata, rows, 4.104044)
    assert recs[0]["pooled"] and recs[0]["pooled_with_runs"] == ["b1"]
    assert recs[1]["pooled"] and not recs[2]["pooled"]
    assert recs[3]["status"] == "NO_STRATUM"
    assert recs[2]["Q1_serial_deadline_primary"]["point"] == 0.01
    assert recs[2]["Q1_state"] == "not evaluated: UNSUPPORTED_STATE_CONTRACT"
    md = headline.table_r_markdown(recs)
    assert md.count("\n") == 6 and "no stratum" in md
    assert headline.table_r_csv(recs).count("\n") == 5


def test_evaluated_q1_state_verdict_is_not_called_not_evaluated():
    s = _stratum(["a"])
    s["adequacy"]["Q1-state"] = "NOT_ADEQUATE"
    rec = headline.table_r({"s": s}, [("MIX1", 0.4, ["a"])], 4.104044)[0]
    assert rec["Q1_state"] == "NOT_ADEQUATE"


def test_pooled_rows_are_omitted_from_figure_r1():
    strata = {"s1": _stratum(["a", "b"])}
    recs = headline.table_r(strata, [("MIX1", 0.4, ["a"]), ("MIX2", 0.4, ["b"])], 4.104044)
    svg = headline.figure_r1_svg(recs)
    assert "Omitted (stratum pools MIX1 and MIX2): MIX1 0.40, MIX2 0.40" in svg
    assert "<circle" not in svg


def test_runs_split_across_strata_refused():
    with pytest.raises(ValueError, match="split across strata"):
        headline.stratum_of_runs({"s1": {"run_ids": ["a"]}, "s2": {"run_ids": ["b"]}}, ["a", "b"])


def test_svg_figures_are_well_formed():
    strata = {"s1": _stratum(["a"]), "s2": _stratum(["b"])}
    recs = headline.table_r(strata, [("MIX1", 0.4, ["a"]), ("MIX2", 0.75, ["b"])], 4.104044)
    for svg in (headline.figure_r1_svg(recs), headline.figure_r2_svg(recs)):
        ET.fromstring(svg)
    assert "not in report v3" in headline.figure_r2_svg(recs)


# ---------------------------------------------------------------- end to end (production chain)

E2E_CFG = dataclasses.replace(pl.TINY, rows=(("MIX1", 0.40), ("MIX2", 0.40)), final_records=40)


@pytest.fixture(scope="module")
def e2e(tmp_path_factory):
    out = tmp_path_factory.mktemp("rehearsal") / "out"
    body = rr.run(E2E_CFG, out)
    return out, body, {c["check"]: c for c in body["checks"]}


def test_e2e_outputs_written_and_write_once(e2e):
    out, _body, _checks = e2e
    for name in ("rehearsal-report.json", "table-r.md", "table-r.csv", "figure-r1.svg", "figure-r2.svg"):
        assert (out / name).is_file()
    assert (out / "package").is_dir()
    assert json.loads((out / "rehearsal-report.json").read_text())["evidence_kind"] == "OFFLINE_SYNTHETIC"
    with pytest.raises(FileExistsError):
        rr.run(E2E_CFG, out)


def test_e2e_deadline_grid_is_the_production_grid_in_seconds(e2e):
    _out, body, _checks = e2e
    grid = body["deadlines_s"]
    assert len(grid) == 4 and grid == sorted(grid)
    assert body["primary_deadline_s"] == grid[1]  # the 0.90 quantile is the second entry


def test_e2e_service_model_and_family_recovered(e2e):
    _out, _body, checks = e2e
    assert checks["family_selected_is_truth"]["status"] == "PASS"
    assert checks["service_location_recovered"]["status"] == "PASS"
    assert checks["service_dispersion_recovered"]["status"] == "PASS"
    assert checks["q0_production_formula_unit_check"]["status"] == "PASS"
    assert "length_mean_matches_train_data" in checks


def test_e2e_defect_checks_are_reported(e2e):
    """D-R1..D-R3 reproducers live in test_measurement_integrity_reproducers.py (strict xfail)."""
    _out, _body, checks = e2e
    for name in ("length_model_converged", "length_mean_matches_train_data",
                 "each_table_r_row_has_its_own_stratum", "figure_r2_inputs_in_report"):
        assert checks[name]["status"] in ("PASS", "FAIL")


def test_cli_refuses_existing_out(tmp_path):
    (tmp_path / "x").mkdir()
    with pytest.raises(FileExistsError):
        rr.run(E2E_CFG, tmp_path / "x")


def test_configs_registered():
    assert set(rr.CONFIGS) == {"tiny", "fast", "full"}
    assert Path(rr.__file__).name == "run.py"


# ---------------------------------------------------------------- the chain from the runner's format


def test_rehearsal_through_the_adapter(tmp_path):
    """Simulated runs written as v3 trees, read back only through analysis.adapter (spec §4)."""
    from analysis.rehearsal import via_adapter as va

    # MIX2 exists at 0.75 and 0.92 only in the FINAL config
    cfg = dataclasses.replace(pl.TINY, rows=(("MIX1", 0.75), ("MIX2", 0.75)), final_records=40,
                              final_marks=((64, 32),))
    chain = va.run_chain(cfg, tmp_path)
    assert chain.model_reports["TRAIN"]["rows_returned"] > 0
    assert not chain.model_reports["TRAIN"]["rows_dropped"]
    assert len(chain.bundles) == 6 and not chain.final_report["runs_excluded"]
    assert chain.length_model.converged is True  # D-R1
    workloads = {s["stratum_key"].get("workload_id") for s in chain.report.strata.values()}
    assert workloads == {"MIX1", "MIX2"}  # D-R2: two strata at the same load
    for s in chain.report.strata.values():
        assert s["service_evaluation"]["b0_status"] == "FROZEN"  # D-R3
        assert "Q1-serial-oracle" in s["queue_ladder"]
    assert len(chain.deadlines_s) == 4 and chain.primary_deadline_s == chain.deadlines_s[1]
