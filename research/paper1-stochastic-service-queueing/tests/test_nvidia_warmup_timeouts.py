"""Run-limits record L2, option T-b (signed 2026-11-25): the per-run warm-up timeout is computed
at ``freeze`` from a timing prior and frozen into the scenario freeze.

``timeout_s = max(nominal, ceil(2 * expected_warmup_s))``, with ``expected_warmup_s`` from the first
source that exists: the same cell of the prior on the same GPU, the open-loop arrival schedule, or
the slowest per-completion time of the same stage of the prior on the same GPU.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

from paper1 import nvidia_commands as cmds
from paper1.nvidia_calibration import (
    ConcreteSchedule,
    ScenarioFreeze,
    scenario_freeze_from_dict,
    scenario_freeze_to_dict,
)
from paper1.nvidia_contract import expand_runs, load_campaign
from paper1.nvidia_evidence import canonical_sha256, scenario_freeze_payload
from paper1.nvidia_feasibility import compute_warmup_timeouts
from tests.operator_workflow_fixtures import REPO_ROOT
from tests.test_nvidia_v4_freeze_estimate_e2e import DEV, SKEL_7B, _Seeded

GPU = "NVIDIA A100-SXM4-80GB"
CAPS = {"main7b": 3.0, "external3b": 6.0}
PILOT = expand_runs(load_campaign(REPO_ROOT / "configs" / "nvidia-campaign-v4-pilot.toml"))
MAIN = expand_runs(load_campaign(REPO_ROOT / "configs" / "nvidia-campaign-v4-main.toml"))


def _runs(plans, model: str, stage: str, cell: str):
    found = [r for r in plans if (r.model_id, r.stage, r.cell_id) == (model, stage, cell)]
    assert found, (model, stage, cell)
    return found


def _prior(cells: dict[str, tuple[float, int]], *, gpu: str = GPU) -> dict:
    return {
        "schema_version": "paper1-nvidia-timing-prior-v1",
        "source_archive_sha256": "f" * 64,
        "campaign_id": "nvidia-campaign-v4-pilot",
        "gpu_name": gpu,
        "cells": {
            key: {"median_latency_s": t, "n_requests": 100, "n_runs": 1, "concurrency": c,
                  "source": "WARMUP_DISPATCH"}
            for key, (t, c) in cells.items()
        },
    }


def _timeouts(runs, prior, *, gpu: str = GPU):
    return compute_warmup_timeouts(runs, timing_prior=prior, lambda_cap_by_model=CAPS, gpu_name=gpu)


def test_p05_main_timeout_from_pilot_prior() -> None:
    runs = _runs(MAIN, "main7b", "E1", "P05")
    out = _timeouts(runs, _prior({"main7b/E1/P05": (6.394, 1)}))
    assert set(out) == {r.run_id for r in runs}
    for run in runs:
        assert run.warmup_min == 200 and run.warmup_timeout_s == 1800
        entry = out[run.run_id]
        assert entry["expected_warmup_s"] == pytest.approx(1278.8)  # by the signed run-limits record L2 (2026-11-25)
        assert entry["timeout_s"] == 2558  # by the signed run-limits record L2 (2026-11-25)
        assert entry["source"] == "PRIOR_SAME_CELL"
        assert entry["t_hat_s"] == pytest.approx(6.394)
        assert entry["expected_drain_s"] == pytest.approx(6.394)


def test_p05_pilot_timeout_from_prior() -> None:
    runs = _runs(PILOT, "main7b", "E1", "P05")
    out = _timeouts(runs, _prior({"main7b/E1/P05": (6.394, 1)}))
    for run in runs:
        assert run.warmup_min == 100 and run.warmup_timeout_s == 600
        assert out[run.run_id]["expected_warmup_s"] == pytest.approx(639.4)  # by the signed run-limits record L2 (2026-11-25)
        assert out[run.run_id]["timeout_s"] == 1279  # by the signed run-limits record L2 (2026-11-25)


def test_short_cell_keeps_nominal() -> None:
    prior = _prior({"main7b/E1/P02": (0.4, 1)})
    for plans, nominal in ((PILOT, 600), (MAIN, 1800)):
        runs = _runs(plans, "main7b", "E1", "P02")
        out = _timeouts(runs, prior)
        for run in runs:
            assert out[run.run_id]["timeout_s"] == nominal
            assert out[run.run_id]["expected_warmup_s"] == pytest.approx(run.warmup_min * 0.4)


def test_closed_loop_same_cell_divides_by_concurrency() -> None:
    runs = _runs(MAIN, "main7b", "CL-MIX1", "K16")
    out = _timeouts(runs, _prior({"main7b/CL-MIX1/K16": (160.0, 16)}))
    for run in runs:
        entry = out[run.run_id]
        assert entry["expected_warmup_s"] == pytest.approx(200 * 160.0 / 16)
        assert entry["timeout_s"] == 4000
        assert entry["t_hat_s"] == pytest.approx(160.0)
        assert entry["expected_drain_s"] == pytest.approx(160.0)


def test_open_loop_cell_uses_schedule() -> None:
    runs = (
        _runs(PILOT, "main7b", "OPEN-DEV", "RHO040")
        + _runs(PILOT, "main7b", "PILOT-E6", "BURST075")
        + _runs(PILOT, "external3b", "OPEN-DEV-3B", "RHO075")
    )
    # A prior is not needed for open-loop cells, and a prior entry for one is not used.
    for prior in (None, _prior({"main7b/OPEN-DEV/RHO040": (9.0, 0)})):
        out = _timeouts(runs, prior)
        for run in runs:
            rate = float(run.rho_nominal) * CAPS[run.model_id]
            entry = out[run.run_id]
            assert entry["source"] == "OPEN_LOOP_SCHEDULE"
            assert entry["expected_warmup_s"] == pytest.approx(run.warmup_min / rate)
            assert entry["expected_drain_s"] == pytest.approx(1.0 / rate)
            assert entry["t_hat_s"] is None
            assert entry["timeout_s"] == 600


def test_e4_open_loop_warms_up_at_point_six_lambda_cap() -> None:
    # No v4 config has an E4 cell; an open-loop run relabelled E4 takes plan_cell_warmup's E4 path.
    runs = [replace(r, stage="E4") for r in _runs(MAIN, "main7b", "OPEN-DEV", "RHO040")]
    out = _timeouts(runs, None)
    for run in runs:
        rate = 0.6 * CAPS[run.model_id]
        assert out[run.run_id]["expected_warmup_s"] == pytest.approx(run.warmup_min / rate)


def test_unpiloted_closed_loop_cell_uses_stage_bound() -> None:
    runs = _runs(MAIN, "main7b", "CL-MIX1", "K08")
    prior = _prior({
        "main7b/CL-MIX1/K01": (6.0, 1),   # 6.0 s per completion: the slowest
        "main7b/CL-MIX1/K04": (12.0, 4),  # 3.0 s per completion
        "main7b/CL-MIX1/K16": (32.0, 16),  # 2.0 s per completion
        "main7b/E1/P05": (60.0, 1),  # another stage: never part of the CL-MIX1 bound
        "external3b/CL-MIX1-3B/K04": (99.0, 4),  # another model: never part of the bound
    })
    out = _timeouts(runs, prior)
    for run in runs:
        entry = out[run.run_id]
        assert entry["source"] == "PRIOR_STAGE_BOUND"
        assert entry["expected_warmup_s"] == pytest.approx(200 * 6.0)  # by the signed run-limits record L2 (2026-11-25)
        assert entry["timeout_s"] == 2400  # by the signed run-limits record L2 (2026-11-25)
        assert entry["t_hat_s"] == pytest.approx(6.0 * 8)
        assert entry["expected_drain_s"] == pytest.approx(6.0 * 8)
    # The piloted cell of the same stage keeps its own prior.
    k01 = _runs(MAIN, "main7b", "CL-MIX1", "K01")
    assert {e["source"] for e in _timeouts(k01, prior).values()} == {"PRIOR_SAME_CELL"}


def test_gpu_mismatch_drops_prior_sources() -> None:
    prior = _prior({"main7b/E1/P05": (6.394, 1), "main7b/CL-MIX1/K01": (6.0, 1)}, gpu="NVIDIA H100 80GB HBM3")
    for runs in (_runs(MAIN, "main7b", "E1", "P05"), _runs(MAIN, "main7b", "CL-MIX1", "K08")):
        with pytest.raises(ValueError, match="FEASIBILITY_NO_TIMING_SOURCE"):
            _timeouts(runs, prior)
    # Open-loop cells do not need the prior.
    open_runs = _runs(MAIN, "main7b", "OPEN-DEV", "RHO040")
    assert {e["source"] for e in _timeouts(open_runs, prior).values()} == {"OPEN_LOOP_SCHEDULE"}


def test_no_source_refuses() -> None:
    run = _runs(MAIN, "main7b", "CL-MIX1", "K08")[0]
    with pytest.raises(ValueError, match=f"FEASIBILITY_NO_TIMING_SOURCE: {run.run_id}"):
        _timeouts([run], None)
    with pytest.raises(ValueError, match=f"FEASIBILITY_NO_TIMING_SOURCE: {run.run_id}"):
        _timeouts([run], _prior({"main7b/E1/P05": (6.394, 1)}))
    open_run = _runs(MAIN, "external3b", "CL-MIX1-3B", "K08")[0]
    with pytest.raises(ValueError, match="FEASIBILITY_NO_TIMING_SOURCE"):
        compute_warmup_timeouts([open_run], timing_prior=None, lambda_cap_by_model={}, gpu_name=GPU)


def test_timing_prior_schema_is_checked() -> None:
    run = _runs(MAIN, "main7b", "E1", "P05")[0]
    bad = _prior({"main7b/E1/P05": (6.394, 1)})
    bad["schema_version"] = "paper1-nvidia-timing-prior-v0"
    with pytest.raises(ValueError, match="TIMING_PRIOR_SCHEMA"):
        _timeouts([run], bad)
    bad = _prior({"main7b/E1/P05": (-1.0, 1)})
    with pytest.raises(ValueError, match="TIMING_PRIOR"):
        _timeouts([run], bad)


# --- the scenario freeze ---------------------------------------------------------------------------

# Digests computed with the code before this change (commit 9af02fc): an old-shape payload keeps them.
OLD_DIGEST_NO_QUANTILES = "27a73d0a433a81365980a53d07ad0da6dbb18a18985957e4a62ae7754aefa2f8"
OLD_DIGEST_WITH_QUANTILES = "39db34917920e183fb82bf6e1dcb6eedf9e778f34c106946c445d46676b8677f"


def _old_shape_freeze(*, quantiles: bool, warmup_timeouts=None) -> ScenarioFreeze:
    sched = ConcreteSchedule(
        run_id="r-open", model_id="main7b", stage="OPEN-DEV", rho_nominal=0.4, actual_lambda=1.2,
        arrival_offsets_s=(0.5, 1.5, 3.0), schedule_sha256="c" * 64, skeleton_sha256="a" * 64,
    )
    return ScenarioFreeze(
        capacities={"main7b": 3.0}, deadline_grids={"main7b": (100.0, 200.0, 300.0, 400.0)},
        concrete_schedules={"r-open": sched}, freeze_sha256="",
        capacity_evidence_sha256={"main7b": "d" * 64}, deadline_source_sha256={"main7b": "e" * 64},
        source_sha256="1" * 64, config_sha256="2" * 64, runtime_sha256="3" * 64, raw_file_inventory=None,
        deadline_quantiles_ms=(
            {"main7b": {"q0.50": 100.0, "q0.90": 200.0, "q0.95": 300.0, "2xq0.95": 400.0}} if quantiles else None
        ),
        warmup_timeouts=warmup_timeouts,
    )


def test_freeze_payload_digest_unchanged_without_timeouts() -> None:
    for quantiles, digest in ((False, OLD_DIGEST_NO_QUANTILES), (True, OLD_DIGEST_WITH_QUANTILES)):
        payload = scenario_freeze_payload(_old_shape_freeze(quantiles=quantiles))
        assert "warmup_timeouts" not in payload
        assert canonical_sha256(payload) == digest


def test_freeze_payload_carries_timeouts_and_round_trips() -> None:
    entry = {"expected_warmup_s": 639.4, "timeout_s": 1279, "source": "PRIOR_SAME_CELL", "t_hat_s": 6.394,
             "expected_drain_s": 6.394}
    provisional = _old_shape_freeze(quantiles=True, warmup_timeouts={"r-p05": entry})
    payload = scenario_freeze_payload(provisional)
    assert payload["warmup_timeouts"] == {"r-p05": entry}
    digest = canonical_sha256(payload)
    assert digest != OLD_DIGEST_WITH_QUANTILES
    frozen = _old_shape_freeze(quantiles=True, warmup_timeouts={"r-p05": entry})
    object.__setattr__(frozen, "freeze_sha256", digest)
    loaded = scenario_freeze_from_dict(scenario_freeze_to_dict(frozen))
    assert loaded.warmup_timeouts == {"r-p05": entry}
    # A changed timeout no longer matches the digest.
    tampered = scenario_freeze_to_dict(frozen)
    tampered["warmup_timeouts"]["r-p05"]["timeout_s"] = 600
    with pytest.raises(ValueError, match="digest mismatch"):
        scenario_freeze_from_dict(tampered)


def test_campaign_frozen_without_timeouts_resumes_with_config_timeout() -> None:
    """Review Focus 1: a campaign frozen before this change (the rental-1 pilot shape) loads with
    no ``warmup_timeouts``, its digest still verifies, and its runs keep the LimitsConfig timeout."""
    frozen = _old_shape_freeze(quantiles=True)
    object.__setattr__(frozen, "freeze_sha256", OLD_DIGEST_WITH_QUANTILES)
    as_written = scenario_freeze_to_dict(frozen)
    assert "warmup_timeouts" not in as_written
    loaded = scenario_freeze_from_dict(json.loads(json.dumps(as_written)))
    assert loaded.warmup_timeouts is None
    assert loaded.freeze_sha256 == OLD_DIGEST_WITH_QUANTILES
    assert {r.warmup_timeout_s for r in PILOT} == {600}
    assert {r.warmup_timeout_s for r in MAIN} == {1800}


# --- freeze, driven through the command ---------------------------------------------------------------


def _dev_prior(toml: Path, *, gpu: str = GPU) -> dict:
    cells: dict[str, tuple[float, int]] = {}
    for run in expand_runs(load_campaign(toml)):
        if run.arrival_mode.value in {"SEQUENTIAL", "CLOSED_LOOP"}:
            t_hat = 6.394 if run.cell_id == "P05" else 0.5
            cells[f"{run.model_id}/{run.stage}/{run.cell_id}"] = (t_hat, int(run.client_concurrency or 1))
    return _prior(cells, gpu=gpu)


def _freeze_cmd(seeded: _Seeded, campaign_dir: Path, toml: Path, manifest_sha256: str, tag: str,
                prior_path: Path | None) -> int:
    approvals = seeded.tmp / f"approvals-{tag}.json"
    approvals.write_text(json.dumps({
        "schema_version": "paper1-nvidia-approvals-v2", "campaign_id": campaign_dir.name,
        "manifest_sha256": manifest_sha256, "operator_cost_approved": True,
        "researcher_approval": "sig-r", "supervisor_approval": "sig-s",
        "max_seconds": 3600.0, "max_usd": 25.0, "hourly_rate_usd": 1.99,
    }), encoding="utf-8")
    argv = ["freeze", "--campaign", campaign_dir.name, "--root", str(seeded.root), "--approvals", str(approvals)]
    if prior_path is not None:
        argv += ["--timing-prior", str(prior_path)]
    return cmds.campaign_main(argv, runtime_hooks={"campaign_config_path": str(toml), "skeletons": SKEL_7B})


def _candidate(campaign_dir: Path, toml: Path, prior: dict | None) -> dict:
    manifest, _freeze, _ = cmds.prepare_candidate_main_manifest(
        campaign_dir, campaign_id=campaign_dir.name, max_seconds=3600.0, max_usd=25.0,
        runtime_hooks={"campaign_config_path": str(toml), "skeletons": SKEL_7B}, persist_schedules=False,
        hourly_rate_usd=1.99, timing_prior=prior,
    )
    return manifest


@pytest.fixture
def seeded(tmp_path: Path) -> _Seeded:
    return _Seeded(tmp_path)


def test_freeze_without_timing_prior_is_unchanged(seeded: _Seeded, capsys) -> None:
    d, toml = seeded.seat(DEV, drop_3b=True)
    manifest = _candidate(d, toml, None)
    assert "warmup_timeouts" not in manifest["scenario_freeze"]
    assert _freeze_cmd(seeded, d, toml, str(manifest["manifest_sha256"]), "a", None) == 0
    assert "NO_TIMING_PRIOR" in capsys.readouterr().err
    scenario = json.loads((d / "qualification" / "scenario-freeze.json").read_text(encoding="utf-8"))
    assert "warmup_timeouts" not in scenario


def test_freeze_with_timing_prior_freezes_every_run(seeded: _Seeded, capsys) -> None:
    d, toml = seeded.seat(DEV, drop_3b=True)
    prior = _dev_prior(toml)
    prior_path = seeded.tmp / "timing-prior.json"
    prior_path.write_text(json.dumps(prior), encoding="utf-8")
    manifest = _candidate(d, toml, prior)
    assert manifest["manifest_sha256"] != _candidate(d, toml, None)["manifest_sha256"]
    assert _freeze_cmd(seeded, d, toml, str(manifest["manifest_sha256"]), "b", prior_path) == 0
    assert "NO_TIMING_PRIOR" not in capsys.readouterr().err
    scenario = json.loads((d / "qualification" / "scenario-freeze.json").read_text(encoding="utf-8"))
    loaded = scenario_freeze_from_dict(scenario)
    runs = expand_runs(load_campaign(toml))
    assert set(loaded.warmup_timeouts) == {r.run_id for r in runs}
    for run in runs:
        entry = loaded.warmup_timeouts[run.run_id]
        assert entry["timeout_s"] >= run.warmup_timeout_s
        if run.cell_id == "P05":
            expected = {100: 1279, 200: 2558}[run.warmup_min]  # by the signed run-limits record L2 (2026-11-25)
            assert entry["timeout_s"] == max(run.warmup_timeout_s, expected)
            assert entry["source"] == "PRIOR_SAME_CELL"
    main = json.loads((d / "manifest" / "main-manifest.json").read_text(encoding="utf-8"))
    assert main["scenario_freeze"]["warmup_timeouts"] == scenario["warmup_timeouts"]


def test_freeze_refuses_a_bad_or_foreign_timing_prior(seeded: _Seeded, capsys) -> None:
    d, toml = seeded.seat(DEV, drop_3b=True)
    good = _candidate(d, toml, _dev_prior(toml))
    bad = _dev_prior(toml)
    bad["schema_version"] = "something-else"
    bad_path = seeded.tmp / "bad-prior.json"
    bad_path.write_text(json.dumps(bad), encoding="utf-8")
    assert _freeze_cmd(seeded, d, toml, str(good["manifest_sha256"]), "c", bad_path) == 2
    assert "TIMING_PRIOR_SCHEMA" in capsys.readouterr().err
    foreign_path = seeded.tmp / "h100-prior.json"
    foreign_path.write_text(json.dumps(_dev_prior(toml, gpu="NVIDIA H100 80GB HBM3")), encoding="utf-8")
    assert _freeze_cmd(seeded, d, toml, str(good["manifest_sha256"]), "d", foreign_path) == 2
    assert "FEASIBILITY_NO_TIMING_SOURCE" in capsys.readouterr().err
    assert not (d / "qualification" / "scenario-freeze.json").exists()
