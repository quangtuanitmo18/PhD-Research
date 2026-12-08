"""Diagnostic part of the campaign v4 analysis chain on a rehearsal tree: mu_hat(c), G, tau_hat
and the measurement checks, each COMPUTED or NOT_COMPUTED with a reason. Fake engine: the
numbers show that the chain runs, not anything about a model."""

from __future__ import annotations

import dataclasses
import json
import math

import pytest

from analysis.main.uncertainty import student_t_quantile
from analysis.preregistered import diagnostics_v4 as diag
from analysis.preregistered.campaign_rows import load_rows
from analysis.preregistered.raw_bundle_fields_v4 import read_raw_fields
from tests.v4_pilot_collect_fixtures import PILOT, collect_selected

P = f"{PILOT}-main7b-"
CL1 = f"{P}CL-MIX1-K01-NATURAL_EOS-seed11"
RHO040 = f"{P}OPEN-DEV-RHO040-NATURAL_EOS-seed11"
LONG_075 = f"{P}OPEN-DEV-LONG-RHO075-NATURAL_EOS-seed11"  # TRAIN
LONG_092 = f"{P}OPEN-DEV-LONG-RHO092-NATURAL_EOS-seed47"  # SELECTION
CL1_SELECTION = f"{P}CL-MIX1-K01-NATURAL_EOS-seed47"
CHOSEN = (CL1, CL1_SELECTION, RHO040, LONG_075, LONG_092)
ATTEMPTS = 120


@pytest.fixture(scope="module")
def tree(tmp_path_factory):
    rehearsal = collect_selected(tmp_path_factory.mktemp("v4-diag"), lambda r: r.run_id in CHOSEN, attempts=ATTEMPTS)
    assert rehearsal.collect_rc == 0
    return rehearsal


@pytest.fixture(scope="module")
def report(tree):
    return diag.build_diagnostics(tree.campaign_dir, tree.asset_root)


def _bundle(tree, run_id: str) -> dict:
    return json.loads((tree.campaign_dir / "raw" / run_id / "bundle.json").read_text("utf-8"))


def test_every_section_is_present_with_a_status_and_a_reason(report) -> None:
    assert report["schema_version"] == "paper1-diagnostics-v4"
    assert report["label"].startswith("PILOT: diagnostic only")
    assert sorted(report["sections"]) == ["batching_gain", "measurement_checks", "mu_hat", "tau_hat"]
    for name, body in report["summary"].items():
        assert body["status"] in ("COMPUTED", "NOT_COMPUTED") and body["reason"], name
    assert sorted(report["runs_used"]) == sorted(CHOSEN)
    assert report["runs_excluded"] == []  # the ledger of this rehearsal holds the five runs only


def test_mu_hat_pools_the_train_runs_of_cl_mix1_and_open_dev_only(tree, report) -> None:
    section = report["sections"]["mu_hat"]
    assert section["status"] == "COMPUTED" and section["stages"] == ["CL-MIX1", "OPEN-DEV"]
    model = section["models"]["main7b"]
    # TRAIN only (the SELECTION runs are not used), and not the long run (another stage)
    assert model["runs"] == [CL1, RHO040] and model["rejected_runs"] == []
    levels = model["estimate"]["levels"]
    assert len(levels) == 16
    # the fake engine runs one request at a time: every completion is at c = 1
    assert levels[0]["completions"] == 2 * ATTEMPTS and sum(lv["completions"] for lv in levels[1:]) == 0
    service = [r["S_ms"] / 1000.0 for run_id in (CL1, RHO040) for r in _bundle(tree, run_id)["outcome"]["request_rows"]]
    assert levels[0]["raw"] == pytest.approx(2 * ATTEMPTS / math.fsum(service), rel=1e-9)  # D_1 / tau_1
    # with 240 completions at one level nothing is qualified, and the report says why
    assert model["estimate"]["status"] == "NOT_QUALIFIED" and "c=K=16" in model["reason"]
    assert model["lambda_cap_hat_rps"] == 10.0


def test_a_run_that_fails_the_reconstruction_gate_is_listed_and_contributes_nothing(tree) -> None:
    loaded = load_rows(tree.campaign_dir, tree.asset_root, splits=("TRAIN", "SELECTION"))
    raws = dict(read_raw_fields(tree.campaign_dir, loaded))
    events = [dict(e) for e in raws[RHO040].trace_events]
    events[1]["running_ids"] = []  # the snapshot no longer matches the replay
    raws[RHO040] = dataclasses.replace(raws[RHO040], trace_events=tuple(events))
    runs = {r: {"split": "TRAIN", "stage": loaded.run_meta[r]["stage"], "cell_id": loaded.run_meta[r]["cell_id"],
                "model_id": "main7b"} for r in (CL1, RHO040)}
    section = diag.mu_hat_section(tree.campaign_dir, runs, raws)
    model = section["models"]["main7b"]
    assert model["runs"] == [CL1]
    assert [r["run_id"] for r in model["rejected_runs"]] == [RHO040]
    assert "reconstruction gate" in model["rejected_runs"][0]["reason"]
    assert model["estimate"]["levels"][0]["completions"] == ATTEMPTS


def test_batching_gain_is_capacity_times_the_equal_weight_mean_over_the_marks(tree, report) -> None:
    section = report["sections"]["batching_gain"]
    model = section["models"]["main7b"]
    assert model["status"] == "COMPUTED" and model["runs"] == [CL1]  # k = 1, TRAIN
    loaded = load_rows(tree.campaign_dir, tree.asset_root, splits=("TRAIN",))
    per_mark: dict[int, list[float]] = {}
    for row in loaded.rows:
        if row.run_id == CL1:
            per_mark.setdefault(row.l_bin, []).append(row.s_ms / 1000.0)
    assert sorted(per_mark) == [64, 256, 1024, 4096]
    e_s0 = sum(sum(v) / len(v) for v in per_mark.values()) / 4.0
    assert model["e_s0_s"] == pytest.approx(e_s0, rel=1e-12)
    assert model["g"] == pytest.approx(10.0 * e_s0, rel=1e-12)
    # two separate components, no standard error invented for lambda_cap (erratum to DR-2 R5.2)
    low, high = model["g_interval_95_s0_variability"]
    assert low < model["g"] < high and model["s0_interval_degrees_of_freedom"] >= 1
    means = {m: sum(v) / len(v) for m, v in per_mark.items()}
    terms = [sum((x - means[m]) ** 2 for x in v) / (len(v) - 1) / len(v) for m, v in per_mark.items()]
    se = math.sqrt(sum(terms)) / 4.0
    half = student_t_quantile(0.975, model["s0_interval_degrees_of_freedom"]) * 10.0 * se
    assert high - model["g"] == pytest.approx(half, rel=1e-9)
    bracket = json.loads((tree.campaign_dir / "qualification" / "capacity-main7b.json").read_text("utf-8"))["bracket_rps"]
    assert model["g_at_capacity_bracket"] == pytest.approx([b * e_s0 for b in bracket], rel=1e-12)
    assert "g_interval_95" not in model and "no standard error" in model["interval_note"]
    assert model["requests_per_mark"] == {str(m): len(per_mark[m]) for m in (64, 256, 1024, 4096)}


def test_tau_hat_is_computed_for_each_long_run_from_its_completion_ordered_series(tree, report) -> None:
    section = report["sections"]["tau_hat"]
    assert section["status"] == "COMPUTED"
    for run_id, split, load in ((LONG_075, "TRAIN", 0.75), (LONG_092, "SELECTION", 0.92)):
        body = section["runs"][run_id]
        assert body["status"] == "COMPUTED" and body["n"] == ATTEMPTS and body["tau"] > 0
        assert body["split"] == split and body["rho_nominal"] == load
        assert body["n_eff"] == pytest.approx(ATTEMPTS / (2.0 * body["tau"]))
    projection = section["sample_size_projection"]
    assert projection["status"] in ("COMPUTED", "NOT_COMPUTED") and projection["reason"]


def test_sections_without_their_runs_say_so(tree, tmp_path) -> None:
    loaded = load_rows(tree.campaign_dir, tree.asset_root, splits=("TRAIN", "SELECTION"))
    raws = read_raw_fields(tree.campaign_dir, loaded)
    selection_only = {LONG_092: {"split": "SELECTION", "stage": "OPEN-DEV-LONG", "cell_id": "RHO092", "model_id": "main7b"}}
    assert "no usable TRAIN run" in diag.mu_hat_section(tree.campaign_dir, selection_only, raws)["reason"]
    assert "no usable TRAIN run of CL-MIX1/K01" in diag.batching_gain_section(tree.campaign_dir, selection_only, {})["reason"]
    assert "has no OPEN-DEV-LONG run" in diag.tau_hat_section({}, {}, raws)["reason"]
    short = {LONG_092: [r for r in loaded.rows if r.run_id == LONG_092][:20]}
    section = diag.tau_hat_section(selection_only, short, raws)
    assert section["status"] == "NOT_COMPUTED" and "at least 100 observations" in section["runs"][LONG_092]["reason"]


def test_the_measurement_checks_are_part_of_the_diagnostics(report) -> None:
    checks = report["sections"]["measurement_checks"]
    assert checks["status"] == "COMPUTED" and checks["report"]["schema_version"] == "paper1-measurement-report-v4"
    assert sorted(checks["report"]["runs"]) == sorted(CHOSEN)
    assert checks["summary"]["rows"] >= len(CHOSEN) * 8


def test_command_writes_the_report_and_never_overwrites(tree, tmp_path, capsys, monkeypatch) -> None:
    # the sample-size bootstrap ran once for the ``report`` fixture (about two minutes) and has
    # its own suite; here it is replaced so that the command test stays short
    monkeypatch.setattr(diag.sizes, "compute", lambda series: {"loads": sorted(series)})
    out = tmp_path / "diagnostics.json"
    argv = ["--campaign-dir", str(tree.campaign_dir), "--asset-root", str(tree.asset_root), "--out", str(out)]
    assert diag.main(argv) == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["mu_hat"] == "COMPUTED" and printed["batching_gain"] == "COMPUTED" and printed["tau_hat"] == "COMPUTED"
    assert json.loads(out.read_text("utf-8"))["campaign_id"] == PILOT
    assert diag.main(argv) == 2 and "refusing to overwrite" in capsys.readouterr().err


def test_mu_hat_pools_every_open_dev_train_load_of_each_model_including_rho020(tmp_path, monkeypatch) -> None:
    # Record 1 of 2026-12-07 §5e / §12 item 2 (reviewer ruling 2026-12-08, task A7): mu_hat(c) pools every
    # OPEN-DEV TRAIN cell of the model at all its loads, including 0.20 and the 3B loads, plus CL-MIX1 TRAIN.
    # Pooling is by stage, never by load or cell; SELECTION, FINAL and other stages never enter.
    def run(stage: str, cell: str, split: str, model: str, seed: int) -> tuple[str, dict]:
        rid = f"{model}-{stage}-{cell}-seed{seed}"
        return rid, {"split": split, "stage": stage, "cell_id": cell, "model_id": model}

    pooled_7b = [run("CL-MIX1", c, "TRAIN", "main7b", s) for c in ("K01", "K16") for s in (11, 29)]
    pooled_7b += [run("OPEN-DEV", c, "TRAIN", "main7b", s)
                  for c in ("RHO020", "RHO040", "RHO075", "RHO092") for s in (11, 29)]
    pooled_3b = [run("CL-MIX1-3B", c, "TRAIN", "external3b", s) for c in ("K01", "K12", "K16") for s in (11, 29)]
    pooled_3b += [run("OPEN-DEV-3B", c, "TRAIN", "external3b", s)
                  for c in ("RHO020", "RHO040", "RHO075", "RHO085") for s in (11, 29)]
    left_out = [
        run("OPEN-DEV", "RHO040", "SELECTION", "main7b", 47),
        run("OPEN-DEV", "RHO092", "SELECTION", "main7b", 61),
        run("CL-MIX1", "K01-S", "SELECTION", "main7b", 47),
        run("OPEN-DEV-LONG", "RHO075", "TRAIN", "main7b", 11),
        run("E3", "RHO020", "FINAL", "main7b", 11),
        run("E5", "RHO040", "FINAL", "external3b", 11),
    ]
    runs = dict(pooled_7b + pooled_3b + left_out)
    # trace replay is stubbed: this test pins which runs are pooled, not the estimator
    monkeypatch.setattr(diag, "run_window", lambda raw: None)
    monkeypatch.setattr(diag, "occupancy_counts", lambda events, window, k, initial_running_ids=None: [0] * k)

    class _Raw:
        trace_events = ()
        initial_running_ids = ()

    raws = {rid: _Raw() for rid in runs}
    pooled_by_call: list[list[str]] = []

    class _Estimate:
        status, reason = "STUB", ""

        def to_payload(self) -> dict:
            return {}

    def fake_estimate(counted, k, lambda_cap_rps=None):
        pooled_by_call.append(sorted(r["run_id"] for r in counted))
        assert all(r["split"] == "TRAIN" for r in counted)
        return _Estimate()

    monkeypatch.setattr(diag, "estimate_mu", fake_estimate)
    section = diag.mu_hat_section(tmp_path, runs, raws)
    assert section["status"] == "COMPUTED" and section["stages"] == ["CL-MIX1", "OPEN-DEV"]
    assert sorted(section["models"]) == ["external3b", "main7b"]
    assert section["models"]["main7b"]["runs"] == sorted(r for r, _ in pooled_7b)
    assert section["models"]["external3b"]["runs"] == sorted(r for r, _ in pooled_3b)
    assert "main7b-OPEN-DEV-RHO020-seed11" in section["models"]["main7b"]["runs"]
    assert "external3b-OPEN-DEV-3B-RHO020-seed29" in section["models"]["external3b"]["runs"]
    # the estimator itself receives exactly these runs, one call per model (sorted: external3b, main7b)
    assert pooled_by_call == [sorted(r for r, _ in pooled_3b), sorted(r for r, _ in pooled_7b)]
