"""v3 -> analysis adapter (D-R4, signed choices C1-C10). Synthetic campaign trees only."""

from __future__ import annotations

import json
import math
import random
from pathlib import Path

import pytest

from analysis.adapter import final_bundles as fb
from analysis.adapter import model_rows as mr
from analysis.adapter import schedule as sc
from analysis.adapter.__main__ import main as cli
from analysis.adapter.common import load_scenario_freeze, run_plans, sha256_file
from analysis.preregistered import campaign_rows as cr
from tests.analysis.campaign_fixture import (
    RunSpec,
    build_campaign,
    rehash_bundle,
    write_receipt,
    write_scenario_freeze,
)

REPO = Path(__file__).resolve().parents[3]
PILOT_CFG = REPO / "configs" / "nvidia-campaign-v3-pilot.toml"
FINAL_CFG = REPO / "configs" / "nvidia-campaign-v3-final.toml"
P = "nvidia-campaign-v3-pilot-main7b-E1-P02"
F = "nvidia-campaign-v3-final-main7b-E3-RHO020-NATURAL_EOS-seed"


def _s_ms(rng, n):
    return 1000.0 * math.exp(-4.6 + 0.06 * math.log1p(64) + 0.85 * math.log1p(n) + rng.gauss(0, 0.12))


def _attempts(seed, n_att, mode):
    rng = random.Random(seed)
    out = []
    for i in range(n_att):
        n = 32 if mode == "FIXED_LENGTH" else min(32, 1 + int(rng.expovariate(1 / 12)))
        out.append((f"p{seed}-{i}", "F1", 64, 32, n, "length" if n == 32 else "stop", _s_ms(rng, n)))
    return out


def _pilot_runs(n_att=40):
    runs = []
    for mode in ("FIXED_LENGTH", "NATURAL_EOS"):
        for seed, split in ((11, "TRAIN"), (47, "SELECTION")):
            runs.append(RunSpec(f"{P}-{mode}-seed{seed}", "P02", split, seed, mode, _attempts(seed + len(mode), n_att, mode)))
    return runs


@pytest.fixture
def pilot(tmp_path):
    campaign, assets = build_campaign(tmp_path / "pilot", _pilot_runs())
    return campaign, assets, run_plans(PILOT_CFG)


# ---------------------------------------------------------------- model rows


def test_model_rows_values_units_and_explicit_fields(pilot):
    campaign, assets, plans = pilot
    rows, report = mr.model_rows(campaign, assets, splits=["TRAIN"], plans=plans)
    assert report["rows_returned"] == 80 and len(rows) == 80
    bundle = json.loads((campaign / "raw" / f"{P}-NATURAL_EOS-seed11" / "bundle.json").read_text())
    first = next(r for r in rows if r["run_id"] == f"{P}-NATURAL_EOS-seed11" and r["request_id"].endswith("00000"))
    assert first["service_s"] == pytest.approx(bundle["outcome"]["request_rows"][0]["S_ms"] / 1000.0)
    assert 0.01 < first["service_s"] < 5.0  # seconds, not ms
    for key in ("model_id", "stage", "arrival_mode", "task_class", "completed", "state_qualified", "q_adm", "c_adm", "split"):
        assert all(key in r and r[key] is not None for r in rows), key
    assert {r["arrival_mode"] for r in rows} == {"SEQUENTIAL"}
    assert {r["task_class"] for r in rows} == {"SYNTHETIC_RETRIEVAL"}


def test_model_rows_drop_rules_and_counts(tmp_path):
    runs = _pilot_runs(10)
    runs[0].request_status = lambda i: "TIMED_OUT" if i == 0 else "COMPLETED"
    runs[0].fixed_length_achieved = lambda i: i != 1
    campaign, assets = build_campaign(tmp_path, runs)
    rows, report = mr.model_rows(campaign, assets, splits=["TRAIN"], plans=run_plans(PILOT_CFG))
    assert report["rows_dropped"] == {
        f"{P}-FIXED_LENGTH-seed11|fixed length not achieved": 1,
        f"{P}-FIXED_LENGTH-seed11|status TIMED_OUT": 1,
    }
    assert len(rows) == 18


def test_model_rows_refuse_final_and_unknown_runs(pilot, tmp_path):
    campaign, assets, plans = pilot
    with pytest.raises(ValueError, match="TRAIN or SELECTION"):
        mr.model_rows(campaign, assets, splits=["FINAL"], plans=plans)
    with pytest.raises(ValueError, match="not in the campaign config"):
        mr.model_rows(campaign, assets, splits=["TRAIN"], plans={})


def test_split_sha256_is_order_free(pilot):
    campaign, assets, plans = pilot
    rows, _ = mr.model_rows(campaign, assets, splits=["TRAIN"], plans=plans)
    assert mr.split_sha256(rows) == mr.split_sha256(list(reversed(rows)))


# ---------------------------------------------------------------- schedule


def _final_runs(n_att=24, unsent=0):
    runs = []
    for seed in (11, 29, 47):
        offs = [round(0.5 * i, 6) for i in range(n_att)]
        rs = RunSpec(f"{F}{seed}", "RHO020", "FINAL", seed, "NATURAL_EOS", _attempts(seed, n_att, "NATURAL_EOS"),
                     stage="E3", arrivals_s=offs, unsent=unsent if seed == 11 else 0)
        runs.append((rs, offs))
    return runs


@pytest.fixture
def final_tree(tmp_path):
    specs = _final_runs(unsent=2)
    campaign, assets = build_campaign(tmp_path / "final", [s for s, _ in specs])
    write_scenario_freeze(campaign, {s.run_id: (offs, 2.0) for s, offs in specs})
    plans = {k: v for k, v in run_plans(FINAL_CFG).items() if k.startswith(F)}
    return campaign, assets, plans, load_scenario_freeze(campaign)


def test_schedule_rows_keys_offsets_and_hash(final_tree):
    _campaign, assets, plans, freeze = final_tree
    by_run, _ = cr.inventory_rows(assets, [f"{F}11"])
    rows = sc.schedule_rows(plans[f"{F}11"], by_run[f"{F}11"], freeze)
    assert all(tuple(sorted(r)) == sc.ROW_KEYS for r in rows)
    assert [r["planned_offset_s"] for r in rows[:3]] == [0.0, 0.5, 1.0]
    h = sc.schedule_sha256(rows)
    rows2 = [dict(r) for r in rows]
    rows2[3]["planned_offset_s"] += 0.001
    assert sc.schedule_sha256(rows2) != h
    with pytest.raises(ValueError, match="no measurement inventory rows"):
        sc.final_schedule_hashes(plans, by_run, freeze)  # seeds 29 and 47 have no rows here
    all_rows, _ = cr.inventory_rows(assets, list(plans))
    hashes = sc.final_schedule_hashes(plans, all_rows, freeze)
    assert set(hashes) == set(plans) and hashes[f"{F}11"] == h


def test_schedule_refuses_offset_count_mismatch(tmp_path):
    specs = _final_runs()
    campaign, assets = build_campaign(tmp_path, [s for s, _ in specs])
    write_scenario_freeze(campaign, {s.run_id: (offs[:-1], 2.0) for s, offs in specs})
    by_run, _ = cr.inventory_rows(assets, [f"{F}11"])
    with pytest.raises(ValueError, match="offsets for"):
        sc.schedule_rows(run_plans(FINAL_CFG)[f"{F}11"], by_run[f"{F}11"], load_scenario_freeze(campaign))


def test_scenario_freeze_tamper_refused(final_tree):
    campaign, *_ = final_tree
    path = campaign / "qualification" / "scenario-freeze.json"
    body = json.loads(path.read_text())
    next(iter(body["schedules"].values()))["actual_lambda_rps"] = 9.0
    path.write_text(json.dumps(body))
    with pytest.raises(ValueError):
        load_scenario_freeze(campaign)


# ---------------------------------------------------------------- FINAL gate and bundles


def test_final_rows_refused_without_gate_and_sealed_final_untouched(final_tree, monkeypatch):
    campaign, assets, _plans, _freeze = final_tree
    opened = []
    real = cr._read_json
    monkeypatch.setattr(cr, "_read_json", lambda p: (opened.append(str(p)), real(p))[1])
    with pytest.raises(cr.ForbiddenSplitError):
        cr.load_rows(campaign, assets, splits=["FINAL"])
    with pytest.raises(cr.ForbiddenSplitError):
        cr.load_rows(campaign, assets, splits=["FINAL"], final_gate=cr.FinalGate("x", "y", object()))
    with pytest.raises(cr.ForbiddenSplitError):
        cr.load_rows(campaign, assets, splits=["TRAIN", "FINAL"])
    assert not any("sealed-final" in p for p in opened)


def _gate_ok(plans, assets, freeze):
    """A gate as open_final_gate would build it for a manifest frozen with this campaign's hashes."""
    by_run, _ = cr.inventory_rows(assets, list(plans))
    return cr.FinalGate("m" * 64, "r" * 64, cr._GATE_TOKEN, sc.final_schedule_hashes(plans, by_run, freeze))


def test_final_bundles_fields_unsent_and_unresolved(final_tree):
    campaign, assets, plans, freeze = final_tree
    bundles, report = fb.final_bundles(campaign, assets, gate=_gate_ok(plans, assets, freeze), plans=plans, freeze=freeze)
    b = next(x for x in bundles if x["run_id"] == f"{F}11")
    for key in ("model_id", "stage", "arrival_mode", "generation_mode", "rho_target", "planned_rate_rps",
                "transfer_mode", "Deadlines", "drain_evidence", "generator_limited", "workload_id"):
        assert b.get(key) is not None, key
    assert b["transfer_mode"] == "NOT_APPLICABLE" and b["workload_id"] == "MIX1"
    assert b["rho_target"] == 0.2 and b["planned_rate_rps"] == 2.0
    assert b["Deadlines"] == [1.0, 2.0, 2.5, 5.0]
    assert b["generator_limited"] is True
    assert len(b["records"]) == 24 and sum(not r["completed"] for r in b["records"]) == 2
    assert report["runs"][f"{F}11"]["unsent"] == 2
    assert all(r["task_class"] == "SYNTHETIC_RETRIEVAL" and "completed" in r for r in b["records"])
    done = next(r for r in b["records"] if r["completed"])
    assert done["service_s"] < 5 and done["total_s"] == pytest.approx(done["wait_s"] + done["service_s"])
    assert report["runs"][f"{F}11"]["max_send_lateness_s"] == pytest.approx(0.0, abs=1e-6)
    assert {r["arrival_source"] for r in b["records"]} == {"PLANNED"}
    assert [r["arrival_s"] for r in b["records"][:3]] == [0.0, 0.5, 1.0]  # not the raw client clock


def test_final_bundle_plan_mismatch_refused(final_tree):
    campaign, assets, plans, freeze = final_tree
    bundle = campaign / "sealed-final" / f"{F}11" / "bundle.json"
    body = json.loads(bundle.read_text())
    body["cell_id"] = "RHO040"
    bundle.write_text(json.dumps(body))
    rehash_bundle(campaign, f"{F}11")
    with pytest.raises(ValueError, match="differs from the campaign plan"):
        fb.final_bundles(campaign, assets, gate=_gate_ok(plans, assets, freeze), plans=plans, freeze=freeze)


def test_gate_for_another_campaign_refused_before_final_read(final_tree, monkeypatch):
    campaign, assets, plans, freeze = final_tree
    opened = []
    real = cr._read_json
    monkeypatch.setattr(cr, "_read_json", lambda p: (opened.append(str(p)), real(p))[1])
    foreign = cr.FinalGate("m" * 64, "r" * 64, cr._GATE_TOKEN, {f"{F}11": "0" * 64})
    with pytest.raises(ValueError, match="not for this campaign"):
        fb.final_bundles(campaign, assets, gate=foreign, plans=plans, freeze=freeze)
    assert not any("sealed-final" in p for p in opened)


def test_excluded_final_run_refused_unless_allowed(tmp_path):
    specs = _final_runs()
    specs[1][0].raw_status = "RAW_CAPTURE_MISSING"
    campaign, assets = build_campaign(tmp_path, [s for s, _ in specs])
    write_scenario_freeze(campaign, {s.run_id: (offs, 2.0) for s, offs in specs})
    plans = {k: v for k, v in run_plans(FINAL_CFG).items() if k.startswith(F)}
    freeze = load_scenario_freeze(campaign)
    gate = _gate_ok(plans, assets, freeze)
    with pytest.raises(ValueError, match="FINAL runs not usable"):
        fb.final_bundles(campaign, assets, gate=gate, plans=plans, freeze=freeze)
    bundles, report = fb.final_bundles(campaign, assets, gate=gate, plans=plans, freeze=freeze, allow_excluded_runs=True)
    assert len(bundles) == 2 and report["runs_excluded"][0]["run_id"] == f"{F}29"


def test_usage_mismatch_counted(tmp_path):
    runs = _pilot_runs(10)
    runs[0].usage_prompt_tokens = lambda i, l_bin: l_bin + 1 if i < 3 else l_bin
    campaign, assets = build_campaign(tmp_path, runs)
    _rows, report = mr.model_rows(campaign, assets, splits=["TRAIN"], plans=run_plans(PILOT_CFG))
    assert report["usage_input_tokens_mismatch"] == 3


def test_selection_schedule_hashes_open_loop_only():
    plans = run_plans(REPO / "configs" / "nvidia-campaign-v3-dev.toml")
    sel_open = [k for k, p in plans.items() if str(getattr(p.split, "value", p.split)) == "SELECTION"
                and str(getattr(p.arrival_mode, "value", p.arrival_mode)) in ("POISSON_RHO", "PERIODIC_POISSON")]
    assert sel_open, "the dev config has open-loop SELECTION runs"
    with pytest.raises(ValueError, match="no measurement inventory rows"):
        sc.final_schedule_hashes(plans, {}, None, splits=("SELECTION",), open_loop_only=True)


# ---------------------------------------------------------------- CLI guards


def _common(campaign, assets, cfg, out, asset_sha=None):
    return ["--campaign", str(campaign), "--asset-root", str(assets), "--campaign-config", str(cfg),
            "--repo-root", str(REPO), "--out", str(out),
            "--expected-asset-manifest-sha256", asset_sha or sha256_file(assets / "manifest.json")]


@pytest.fixture
def clean(monkeypatch):
    import analysis.adapter.__main__ as m

    monkeypatch.setattr(m, "_code_state", lambda _r: {"commit": "c0ffee", "dirty": []})


def test_cli_model_rows_and_guards(pilot, tmp_path, clean):
    campaign, assets, _ = pilot
    rc = write_receipt(tmp_path / "rc.json", campaign, "nvidia-campaign-v3-pilot")
    out = tmp_path / "out"
    assert cli(["model-rows", *_common(campaign, assets, PILOT_CFG, out), "--receipt", str(rc),
                "--splits", "TRAIN", "SELECTION"]) == 0
    man = json.loads((out / "manifest.json").read_text())
    assert set(man["outputs"]) == {"rows-train.jsonl", "rows-selection.jsonl"}
    assert man["reports"]["TRAIN"]["rows_returned"] == 80
    # write-once, wrong asset hash (C10), foreign receipt
    assert cli(["model-rows", *_common(campaign, assets, PILOT_CFG, out), "--receipt", str(rc), "--splits", "TRAIN"]) == 2
    assert cli(["model-rows", *_common(campaign, assets, PILOT_CFG, tmp_path / "o2", "0" * 64), "--receipt", str(rc),
                "--splits", "TRAIN"]) == 2
    bad = write_receipt(tmp_path / "bad.json", campaign, "nvidia-campaign-v3-dev")
    assert cli(["model-rows", *_common(campaign, assets, PILOT_CFG, tmp_path / "o3"), "--receipt", str(bad),
                "--splits", "TRAIN"]) == 2


def test_cli_final_refuses_bad_freeze_receipt(final_tree, tmp_path, clean):
    campaign, assets, _, _ = final_tree
    rc = write_receipt(tmp_path / "rc.json", campaign, "nvidia-campaign-v3-final")
    (tmp_path / "m.json").write_text("{}")
    (tmp_path / "r.json").write_text("{}")
    assert cli(["final-bundles", *_common(campaign, assets, FINAL_CFG, tmp_path / "o"), "--receipt", str(rc),
                "--frozen-manifest", str(tmp_path / "m.json"), "--freeze-receipt", str(tmp_path / "r.json"),
                "--expected-freeze-receipt-sha256", "0" * 64]) == 2
    assert not (tmp_path / "o").exists()


# ---------------------------------------------------------------- end to end into the production chain


def test_round_trip_into_production_chain(pilot, final_tree, tmp_path):
    import analysis.main.service_model as sm
    from analysis.adapter.common import frozen_deadlines_s
    from analysis.main.evaluate import evaluate_final
    from analysis.main.length_model import AnalysisContract, fit_length
    from analysis.main.uncertainty import UncertaintyPolicy

    campaign, assets, plans = pilot
    train, _ = mr.model_rows(campaign, assets, splits=["TRAIN"], plans=plans)
    selection, _ = mr.model_rows(campaign, assets, splits=["SELECTION"], plans=plans)
    c = AnalysisContract()
    lm = fit_length(train, c)
    sel = sm.select_service_family(train, selection, families=("lognormal",), contract=c, length_model=lm)
    s0 = sm.fit_s0(train, winning_family=sel.winning_family, contract=c, length_model=lm,
                   policy=sm.S0Policy(min_rows_per_mode=30))
    f_campaign, f_assets, f_plans, freeze = final_tree
    by_run, _ = cr.inventory_rows(f_assets, list(f_plans))
    hashes = sc.final_schedule_hashes(f_plans, by_run, freeze)
    deadlines = frozen_deadlines_s(freeze, "main7b")
    qp = sm.QueuePolicy(mc_replications=5, final_schedule_sha256_by_run=hashes)
    src, lock = sm.compute_analysis_source_digests()
    ctx = sm.FreezeContext(
        feature_policy=sm.build_default_feature_policy(c, c),
        selection_provenance={"train_split_sha256": mr.split_sha256(train),
                              "selection_split_sha256": mr.split_sha256(selection),
                              "train_run_ids": sorted({r["run_id"] for r in train}),
                              "selection_run_ids": sorted({r["run_id"] for r in selection}),
                              "evidence_kind": "OFFLINE_SYNTHETIC"},
        source_file_digests=src, dependency_lock_sha256=lock,
        evaluation_policy=sm.build_t10_evaluation_policy(deadlines_s=deadlines, queue_policy=qp,
                                                         uncertainty_policy=UncertaintyPolicy()),
        s0_identity=sm.s0_identity_payload(s0), crps_policy=sel.crps_policy,
    )
    manifest = sm.freeze_models({"length": lm, "service": sel.winning_model}, sel, freeze_context=ctx)
    written = sm.write_frozen_model_bundle(manifest, tmp_path / "frozen")
    gate = cr.open_final_gate(Path(written["manifest_path"]), Path(written["receipt_path"]),
                              expected_receipt_sha256=str(written["receipt_sha256"]))
    bundles, _ = fb.final_bundles(f_campaign, f_assets, gate=gate, plans=f_plans, freeze=freeze)
    report = evaluate_final(manifest, bundles, expected_manifest_sha256=str(manifest.manifest_sha256))
    assert report.schema_version == "paper1-final-evaluation-report-v3"
    (stratum,) = report.strata.values()
    assert sorted(stratum["run_ids"]) == sorted(b["run_id"] for b in bundles)
    assert stratum["service_evaluation"]["completed_attempts"] == 3 * 24 - 2


def test_gate_with_merged_selection_anchors_accepted(final_tree):
    """A real frozen map holds FINAL hashes plus DEVELOPMENT open-loop SELECTION anchors."""
    campaign, assets, plans, freeze = final_tree
    gate = _gate_ok(plans, assets, freeze)
    merged = {**gate.schedule_hashes, "nvidia-campaign-v3-dev-main7b-OPEN-DEV-RHO075-NATURAL_EOS-seed47": "a" * 64}
    gate = cr.FinalGate("m" * 64, "r" * 64, cr._GATE_TOKEN, merged)
    bundles, _ = fb.final_bundles(campaign, assets, gate=gate, plans=plans, freeze=freeze)
    assert len(bundles) == 3


def test_planned_final_run_missing_from_ledger_is_accounted(final_tree):
    campaign, assets, plans, freeze = final_tree
    gate = _gate_ok(plans, assets, freeze)
    led = campaign / "manifest" / "campaign-ledger.json"
    body = json.loads(led.read_text())
    del body["runs"][f"{F}47"]
    led.write_text(json.dumps(body))
    with pytest.raises(ValueError, match="absent from the ledger"):
        fb.final_bundles(campaign, assets, gate=gate, plans=plans, freeze=freeze)


# ---------------------------------------------------------------- v4 sealed gate (record §6A.3, §6A.5)

V4_CFG = REPO / "configs" / "nvidia-campaign-v4-final.toml"
V4_CID = "nvidia-campaign-v4-final"
V4_E3 = f"{V4_CID}-main7b-E3-RHO020-NATURAL_EOS-seed11"
V4_E5 = f"{V4_CID}-external3b-E5-MIX040-NATURAL_EOS-seed11"
FIXTURE_DIGEST = "d" * 64


@pytest.fixture
def v4_tree(tmp_path):
    offs = [round(0.5 * i, 6) for i in range(6)]
    runs = [
        RunSpec(V4_E3, "RHO020", "FINAL", 11, "NATURAL_EOS", _attempts(11, 6, "NATURAL_EOS"), stage="E3",
                arrivals_s=offs),
        RunSpec(V4_E5, "MIX040", "FINAL", 11, "NATURAL_EOS", _attempts(12, 6, "NATURAL_EOS"), stage="E5",
                model_id="external3b", arrivals_s=offs),
    ]
    campaign, assets = build_campaign(tmp_path / "v4", runs, campaign_id=V4_CID)
    # a v4 freeze with E5 runs carries the 3B DEADLINE-CAL grid (DR-2 R4.6; Plan D Task 8)
    write_scenario_freeze(campaign, {V4_E3: (offs, 2.0), V4_E5: (offs, 2.0)},
                          external3b_grid_ms=(800.0, 1600.0, 2100.0, 4200.0))
    plans = {k: v for k, v in run_plans(V4_CFG).items() if k in (V4_E3, V4_E5)}
    return campaign, assets, plans, load_scenario_freeze(campaign)


def _v4_gate(campaign, plans, assets, freeze, *, with_3b):
    import hashlib

    by_run, _ = cr.inventory_rows(assets, list(plans))
    sealed = cr.SealedBinding(
        campaign_id=V4_CID,
        source_ledger_sha256=hashlib.sha256((campaign / "manifest" / "campaign-ledger.json").read_bytes()).hexdigest(),
        archive_sha256="a" * 64, export_inventory_sha256="b" * 64, sealed_final_inventory_sha256=FIXTURE_DIGEST,
        main7b_receipt_sha256="1" * 64, main7b_manifest_sha256="2" * 64,
        external3b_receipt_sha256="3" * 64 if with_3b else None,
        external3b_manifest_sha256="4" * 64 if with_3b else None)
    return cr.FinalGate("2" * 64, "1" * 64, cr._GATE_TOKEN, sc.final_schedule_hashes(plans, by_run, freeze),
                        sealed=sealed)


def test_final_bundles_skip_e5_without_3b(v4_tree):
    campaign, assets, plans, freeze = v4_tree
    gate = _v4_gate(campaign, plans, assets, freeze, with_3b=False)
    bundles, report = fb.final_bundles(campaign, assets, gate=gate, plans=plans, freeze=freeze)
    assert [r["run_id"] for r in report["runs_not_opened"]] == [V4_E5]
    assert {b["stage"] for b in bundles} == {"E3"}
    assert report["runs_excluded"] == [] and report["sealed"]["external3b_receipt_sha256"] is None
    assert report["opening"] is None  # a hand-built gate wrote no opening-log line


def test_final_bundles_with_3b_include_e5(v4_tree):
    campaign, assets, plans, freeze = v4_tree
    gate = _v4_gate(campaign, plans, assets, freeze, with_3b=True)
    bundles, report = fb.final_bundles(campaign, assets, gate=gate, plans=plans, freeze=freeze)
    e5 = next(b for b in bundles if b["stage"] == "E5")
    # v4 E5 is CALIBRATED: DR-2 R4.6 (SIGNED 2026-11-14) replaces the D9 deferral for the
    # recalibrated mode; Plan D Task 8. Previously "ZERO_SHOT" (D9, v3 behaviour).
    assert e5["transfer_mode"] == "CALIBRATED" and report["runs_not_opened"] == []
    assert e5["Deadlines"] == [0.8, 1.6, 2.1, 4.2]  # the 3B grid of the run's model, not main7b's
    assert report["sealed"]["sealed_final_inventory_sha256"] == FIXTURE_DIGEST


def test_cli_v4_final_requires_opening_log(v4_tree, tmp_path, clean, capsys):
    campaign, assets, _plans, _freeze = v4_tree
    rc = write_receipt(tmp_path / "rc.json", campaign, V4_CID)
    (tmp_path / "m.json").write_text("{}")
    (tmp_path / "r.json").write_text("{}")
    assert cli(["final-bundles", *_common(campaign, assets, V4_CFG, tmp_path / "o"), "--receipt", str(rc),
                "--frozen-manifest", str(tmp_path / "m.json"), "--freeze-receipt", str(tmp_path / "r.json"),
                "--expected-freeze-receipt-sha256", "0" * 64, "--external3b-not-frozen"]) == 2
    assert not (tmp_path / "o").exists()
    assert "--opening-log" in capsys.readouterr().err


# ---------------------------------------------------------------- v4 end to end through the CLI (final review)


def _v4_frozen(pilot, out, *, hashes, deadlines, digest, mc_replications):
    """A real v2 frozen bundle over the pilot fit, bound to this v4 campaign's FINAL schedules."""
    import analysis.main.service_model as sm
    from analysis.main.length_model import AnalysisContract, fit_length
    from analysis.main.uncertainty import UncertaintyPolicy

    campaign, assets, plans = pilot
    train, _ = mr.model_rows(campaign, assets, splits=["TRAIN"], plans=plans)
    selection, _ = mr.model_rows(campaign, assets, splits=["SELECTION"], plans=plans)
    c = AnalysisContract()
    lm = fit_length(train, c)
    sel = sm.select_service_family(train, selection, families=("lognormal",), contract=c, length_model=lm)
    s0 = sm.fit_s0(train, winning_family=sel.winning_family, contract=c, length_model=lm,
                   policy=sm.S0Policy(min_rows_per_mode=30))
    qp = sm.QueuePolicy(mc_replications=mc_replications, final_schedule_sha256_by_run=hashes)
    src, lock = sm.compute_analysis_source_digests()
    ctx = sm.FreezeContext(
        feature_policy=sm.build_default_feature_policy(c, c),
        selection_provenance={"train_split_sha256": mr.split_sha256(train),
                              "selection_split_sha256": mr.split_sha256(selection),
                              "train_run_ids": sorted({r["run_id"] for r in train}),
                              "selection_run_ids": sorted({r["run_id"] for r in selection}),
                              "evidence_kind": "OFFLINE_SYNTHETIC"},
        source_file_digests=src, dependency_lock_sha256=lock,
        evaluation_policy=sm.build_t10_evaluation_policy(deadlines_s=deadlines, queue_policy=qp,
                                                         uncertainty_policy=UncertaintyPolicy()),
        s0_identity=sm.s0_identity_payload(s0), crps_policy=sel.crps_policy,
    )
    manifest = sm.freeze_models({"length": lm, "service": sel.winning_model}, sel, freeze_context=ctx)
    return sm.write_frozen_model_bundle(manifest, out, sealed_final_inventory_sha256=digest)


@pytest.fixture
def v4_sealed(pilot, v4_tree, tmp_path, monkeypatch, clean):
    """Synthetic v4 campaign: export inventory, copy receipt, v2 receipts over distinct 7B/3B manifests."""
    import hashlib

    import analysis.adapter.__main__ as m
    from analysis.adapter.common import frozen_deadlines_s
    from analysis.preregistered import sealed_final as sf
    from tests.analysis.campaign_fixture import write_export_inventory

    campaign, assets, plans, freeze = v4_tree
    inv_path = write_export_inventory(campaign, V4_CID)
    rc = write_receipt(tmp_path / "copy-receipt.json", campaign, V4_CID,
                       export_inventory_sha256=hashlib.sha256(inv_path.read_bytes()).hexdigest(),
                       archive_sha256="a" * 64)
    digest = sf.sealed_final_inventory_sha256(json.loads(inv_path.read_text()))
    by_run, _ = cr.inventory_rows(assets, list(plans))
    hashes = sc.final_schedule_hashes(plans, by_run, freeze)
    deadlines = frozen_deadlines_s(freeze, "main7b")
    m7 = _v4_frozen(pilot, tmp_path / "frozen-7b", hashes=hashes, deadlines=deadlines, digest=digest,
                    mc_replications=5)
    m3 = _v4_frozen(pilot, tmp_path / "frozen-3b", hashes=hashes, deadlines=deadlines, digest=digest,
                    mc_replications=6)
    assert m3["manifest_sha256"] != m7["manifest_sha256"] and m3["receipt_sha256"] != m7["receipt_sha256"]
    # the real v4 config plans 54 FINAL runs; this synthetic campaign holds two of them
    monkeypatch.setattr(m, "run_plans", lambda _cfg: dict(plans))
    log = sf.opening_log_path(campaign, V4_CID)

    def argv(out, *extra, opening_log=log):
        return ["final-bundles", *_common(campaign, assets, V4_CFG, out), "--receipt", str(rc),
                "--frozen-manifest", str(m7["manifest_path"]), "--freeze-receipt", str(m7["receipt_path"]),
                "--expected-freeze-receipt-sha256", str(m7["receipt_sha256"]),
                "--frozen-manifest-3b", str(m3["manifest_path"]), "--freeze-receipt-3b", str(m3["receipt_path"]),
                "--expected-freeze-receipt-3b-sha256", str(m3["receipt_sha256"]),
                "--opening-log", str(opening_log), *extra]

    return {"argv": argv, "log": log, "digest": digest, "m7": m7, "m3": m3}


def test_cli_v4_final_end_to_end_opens_once(v4_sealed, tmp_path):
    import hashlib

    v = v4_sealed
    out = tmp_path / "out"
    assert cli(v["argv"](out)) == 0
    man = json.loads((out / "manifest.json").read_text())
    report = man["report"]
    assert report["sealed"]["sealed_final_inventory_sha256"] == v["digest"]
    assert report["sealed"]["main7b_receipt_sha256"] == v["m7"]["receipt_sha256"]
    assert report["sealed"]["main7b_manifest_sha256"] == v["m7"]["manifest_sha256"]
    assert report["sealed"]["external3b_receipt_sha256"] == v["m3"]["receipt_sha256"]
    assert report["sealed"]["external3b_manifest_sha256"] == v["m3"]["manifest_sha256"]
    (line,) = [json.loads(x) for x in v["log"].read_text().splitlines()]
    assert line["event"] == "OPENED" and line["external3b_status"] == "BOUND"
    assert report["opening"] == {"event": "OPENED", "time_utc": line["time_utc"],
                                 "line_sha256": hashlib.sha256(v["log"].read_bytes()).hexdigest()}
    assert report["runs_not_opened"] == [] and sorted(report["runs_used"]) == sorted([V4_E3, V4_E5])
    assert set(man["outputs"]) == {"final/e3-final.json", "final/e5-final.json"}
    (e5,) = json.loads((out / "final" / "e5-final.json").read_text())
    # DR-2 R4.6 (SIGNED 2026-11-14), Plan D Task 8; previously "ZERO_SHOT" (D9)
    assert e5["transfer_mode"] == "CALIBRATED"
    # a second run without --reopen-reason is refused and writes nothing
    assert cli(v["argv"](tmp_path / "out2")) == 2
    assert not (tmp_path / "out2").exists()
    assert len(v["log"].read_text().splitlines()) == 1


def test_cli_v4_existing_out_does_not_consume_an_opening(v4_sealed, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    assert cli(v4_sealed["argv"](out)) == 2
    assert not v4_sealed["log"].exists()


def test_cli_v4_opening_log_must_be_the_fixed_path(v4_sealed, tmp_path, capsys):
    other = tmp_path / "elsewhere.jsonl"
    assert cli(v4_sealed["argv"](tmp_path / "out", opening_log=other)) == 2
    assert "--opening-log must be" in capsys.readouterr().err
    assert not other.exists() and not v4_sealed["log"].exists() and not (tmp_path / "out").exists()


# ---------------------------------------------------------------- v4 rho_target (reviewer ruling 2026-12-07 C.2 A4)

V4_DEV_CFG = REPO / "configs" / "nvidia-campaign-v4-dev.toml"
V4_DEV3B_CFG = REPO / "configs" / "nvidia-campaign-v4-dev-3b.toml"


def _v4_dev_rows(tmp_path, cfg, model_id, cells):
    runs = [RunSpec(f"{prefix}-NATURAL_EOS-seed{seed}", cell, split, seed, "NATURAL_EOS",
                    _attempts(seed, 6, "NATURAL_EOS"), stage=stage, model_id=model_id)
            for prefix, stage, cell, split, seed in cells]
    campaign, assets = build_campaign(tmp_path, runs)
    plans = run_plans(cfg)
    train, _ = mr.model_rows(campaign, assets, splits=["TRAIN"], plans=plans)
    return {r["stage"]: {x["rho_target"] for x in train if x["stage"] == r["stage"]} for r in train}


def test_model_rows_v4_rho_target_3b(tmp_path):
    """DR-2 R4.4 point 1: open-loop rows carry the plan's rho_nominal; closed-loop rows carry None."""
    p = "nvidia-campaign-v4-dev-3b-external3b"
    got = _v4_dev_rows(tmp_path, V4_DEV3B_CFG, "external3b", [
        (f"{p}-CL-MIX1-3B-K01", "CL-MIX1-3B", "K01", "TRAIN", 11),
        (f"{p}-OPEN-DEV-3B-RHO075", "OPEN-DEV-3B", "RHO075", "TRAIN", 11),
    ])
    assert got == {"CL-MIX1-3B": {None}, "OPEN-DEV-3B": {0.75}}


def test_model_rows_v4_rho_target_7b(tmp_path):
    p = "nvidia-campaign-v4-dev-main7b"
    got = _v4_dev_rows(tmp_path, V4_DEV_CFG, "main7b", [
        (f"{p}-CL-MIX1-K01", "CL-MIX1", "K01", "TRAIN", 11),
        (f"{p}-OPEN-DEV-RHO040", "OPEN-DEV", "RHO040", "TRAIN", 11),
        (f"{p}-OPEN-DEV-RHO092", "OPEN-DEV", "RHO092", "TRAIN", 29),
    ])
    assert got == {"CL-MIX1": {None}, "OPEN-DEV": {0.40, 0.92}}


def test_model_rows_refuse_missing_q_adm(tmp_path):
    """WP5 F4/F12 (reviewer ruling 2026-12-07 C.3 b): a missing Q_adm is refused, never set to 0."""
    runs = _pilot_runs(4)
    campaign, assets = build_campaign(tmp_path, runs)
    bundle_path = campaign / "raw" / f"{P}-NATURAL_EOS-seed11" / "bundle.json"
    bundle = json.loads(bundle_path.read_text())
    bundle["outcome"]["request_rows"][1]["Q_adm"] = None
    bundle_path.write_text(json.dumps(bundle))
    rehash_bundle(campaign, f"{P}-NATURAL_EOS-seed11")
    with pytest.raises(ValueError, match="lacks Q_adm"):
        mr.model_rows(campaign, assets, splits=["TRAIN"], plans=run_plans(PILOT_CFG))
