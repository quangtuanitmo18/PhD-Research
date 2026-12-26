"""Run-limits record L2, option T-b (signed 2026-11-25): the per-run warm-up timeout is computed
at ``freeze`` from a timing prior and frozen into the scenario freeze.

``timeout_s = max(nominal, ceil(2 * expected_warmup_s))``, with ``expected_warmup_s`` from the first
source that exists: the same cell of the prior on the same GPU, the open-loop arrival schedule, or
the slowest per-completion time of the same stage of the prior on the same GPU.
"""

from __future__ import annotations

import hashlib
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
from paper1.nvidia_feasibility import compute_warmup_timeouts, effective_output_cap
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


def _cap_of_cell(key: str):
    """The cap the plans give a cell (pilot and main agree). B4 guard (post-pilot amendment draft §B4, 2026-11-25):
    a v2 prior records it per cell, so the test priors are given the cap their cell really has."""
    model, stage, cell = key.split("/")
    for plans in (PILOT, MAIN, *_other_plans()):
        found = [r for r in plans if (r.model_id, r.stage, r.cell_id) == (model, stage, cell)]
        if found:
            cap = effective_output_cap(found[0])
            return list(cap) if isinstance(cap, tuple) else cap
    raise AssertionError(key)


def _other_plans():
    return [expand_runs(load_campaign(REPO_ROOT / "configs" / name))
            for name in ("nvidia-campaign-v1.toml", "nvidia-campaign-v4-dev.toml")]


def _prior(cells: dict[str, tuple[float, int]], *, gpu: str = GPU) -> dict:
    return {
        "schema_version": "paper1-nvidia-timing-prior-v2",
        "source_archive_sha256": "f" * 64,
        "campaign_id": "nvidia-campaign-v4-pilot",
        "gpu_name": gpu,
        "cells": {
            key: {"median_latency_s": t, "n_requests": 100, "n_runs": 1, "concurrency": c,
                  "output_max_tokens": _cap_of_cell(key), "source": "WARMUP_DISPATCH"}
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
        assert run.warmup_min == 200 and run.warmup_timeout_s == 3600  # by the signed uniform-cap amendment B3 (2026-11-25)
        entry = out[run.run_id]
        assert entry["expected_warmup_s"] == pytest.approx(1278.8)  # by the signed run-limits record L2 (2026-11-25)
        # by the signed run-limits record L2 (2026-11-25), floor by the signed uniform-cap amendment B3 (2026-11-25)
        assert entry["timeout_s"] == 3600
        assert entry["source"] == "PRIOR_SAME_CELL"
        assert entry["t_hat_s"] == pytest.approx(6.394)
        assert entry["expected_drain_s"] == pytest.approx(6.394)


def test_p05_pilot_timeout_from_prior() -> None:
    runs = _runs(PILOT, "main7b", "E1", "P05")
    out = _timeouts(runs, _prior({"main7b/E1/P05": (6.394, 1)}))
    for run in runs:
        assert run.warmup_min == 100 and run.warmup_timeout_s == 1800  # by the signed uniform-cap amendment B3 (2026-11-25)
        assert out[run.run_id]["expected_warmup_s"] == pytest.approx(639.4)  # by the signed run-limits record L2 (2026-11-25)
        # by the signed run-limits record L2 (2026-11-25), floor by the signed uniform-cap amendment B3 (2026-11-25)
        assert out[run.run_id]["timeout_s"] == 1800


def test_short_cell_keeps_nominal() -> None:
    prior = _prior({"main7b/E1/P02": (0.4, 1)})
    for plans, nominal in ((PILOT, 1800), (MAIN, 3600)):  # by the signed uniform-cap amendment B3 (2026-11-25)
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
            assert entry["timeout_s"] == 1800  # by the signed uniform-cap amendment B3 (2026-11-25)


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
        "main7b/CL-MIX1/K01": (6.0, 1),   # 6.0 s per completion: the R10 bound max(6.0, 3.0, 4.0)
        "main7b/CL-MIX1/K04": (12.0, 4),  # 3.0 s per completion
        "main7b/CL-MIX1/K16": (32.0, 16),  # 2.0 s per completion; as c_p >= 8: 32/8 = 4.0 (R10)
        "main7b/E1/P05": (60.0, 1),  # another stage: never part of the CL-MIX1 bound
        "external3b/CL-MIX1-3B/K04": (99.0, 4),  # another model: never part of the bound
    })
    out = _timeouts(runs, prior)
    for run in runs:
        entry = out[run.run_id]
        assert entry["source"] == "PRIOR_STAGE_BOUND"
        assert entry["expected_warmup_s"] == pytest.approx(200 * 6.0)  # by the signed run-limits record L2 (2026-11-25)
        # by the signed run-limits record L2 (2026-11-25), floor by the signed uniform-cap amendment B3 (2026-11-25)
        assert entry["timeout_s"] == 3600
        assert entry["t_hat_s"] == pytest.approx(6.0 * 8)
        assert entry["expected_drain_s"] == pytest.approx(6.0 * 8)
    # The piloted cell of the same stage keeps its own prior.
    k01 = _runs(MAIN, "main7b", "CL-MIX1", "K01")
    assert {e["source"] for e in _timeouts(k01, prior).values()} == {"PRIOR_SAME_CELL"}


def test_stage_bound_below_every_prior_concurrency_is_conservative() -> None:
    """Ruling R10: a run below every prior concurrency is bounded by t_hat_p / c, not t_hat_p / c_p."""
    runs = _runs(MAIN, "main7b", "CL-MIX1", "K01")
    prior = _prior({"main7b/CL-MIX1/K04": (4.0, 4), "main7b/CL-MIX1/K16": (9.0, 16)})
    for run in runs:
        assert run.client_concurrency == 1 and run.warmup_min == 200
        entry = _timeouts([run], prior)[run.run_id]
        assert entry["source"] == "PRIOR_STAGE_BOUND"
        assert entry["expected_warmup_s"] == pytest.approx(1800.0)  # by the signed run-limits record L2 (2026-11-25)
        assert entry["timeout_s"] == 3600  # by the signed run-limits record L2 (2026-11-25)
        assert entry["t_hat_s"] == pytest.approx(9.0)
        assert entry["expected_drain_s"] == pytest.approx(9.0)


def test_stage_bound_between_two_prior_concurrencies() -> None:
    """Ruling R10 at c = 8 between K04 and K16: max(40/4, 90/8) = 11.25 s per completion."""
    runs = _runs(MAIN, "main7b", "CL-MIX1", "K08")
    prior = _prior({"main7b/CL-MIX1/K04": (40.0, 4), "main7b/CL-MIX1/K16": (90.0, 16)})
    for run in runs:
        entry = _timeouts([run], prior)[run.run_id]
        assert entry["source"] == "PRIOR_STAGE_BOUND"
        assert entry["expected_warmup_s"] == pytest.approx(200 * 11.25)  # by the signed run-limits record L2 (2026-11-25)
        assert entry["timeout_s"] == 4500  # by the signed run-limits record L2 (2026-11-25)
        assert entry["t_hat_s"] == pytest.approx(11.25 * 8)
        assert entry["expected_drain_s"] == pytest.approx(11.25 * 8)
    # The 3B case of the review: main K01 and K02 against a pilot with only K04 (t_hat 4.0 s).
    prior_3b = _prior({"external3b/CL-MIX1-3B/K04": (4.0, 4)})
    for cell, conc in (("K01", 1), ("K02", 2)):
        for run in _runs(MAIN, "external3b", "CL-MIX1-3B", cell):
            entry = _timeouts([run], prior_3b)[run.run_id]
            assert entry["expected_warmup_s"] == pytest.approx(200 * 4.0 / conc)


def test_same_cell_prior_with_another_concurrency_is_refused() -> None:
    run = _runs(MAIN, "main7b", "CL-MIX1", "K08")[0]
    with pytest.raises(ValueError, match=f"PRIOR_CONCURRENCY_MISMATCH: {run.run_id}"):
        _timeouts([run], _prior({"main7b/CL-MIX1/K08": (6.0, 4)}))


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


def _old_shape_freeze(*, quantiles: bool, warmup_timeouts=None, timing_prior_sha256=None) -> ScenarioFreeze:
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
        timing_prior_sha256=timing_prior_sha256,
    )


def test_freeze_payload_digest_unchanged_without_timeouts() -> None:
    for quantiles, digest in ((False, OLD_DIGEST_NO_QUANTILES), (True, OLD_DIGEST_WITH_QUANTILES)):
        payload = scenario_freeze_payload(_old_shape_freeze(quantiles=quantiles))
        assert "warmup_timeouts" not in payload
        assert canonical_sha256(payload) == digest


def test_freeze_payload_carries_timeouts_and_round_trips() -> None:
    entry = {"expected_warmup_s": 639.4, "timeout_s": 1279, "source": "PRIOR_SAME_CELL", "t_hat_s": 6.394,
             "expected_drain_s": 6.394}
    prior_sha = "9" * 64
    provisional = _old_shape_freeze(quantiles=True, warmup_timeouts={"r-p05": entry}, timing_prior_sha256=prior_sha)
    payload = scenario_freeze_payload(provisional)
    assert payload["warmup_timeouts"] == {"r-p05": entry}
    assert payload["timing_prior_sha256"] == prior_sha
    digest = canonical_sha256(payload)
    assert digest != OLD_DIGEST_WITH_QUANTILES
    frozen = _old_shape_freeze(quantiles=True, warmup_timeouts={"r-p05": entry}, timing_prior_sha256=prior_sha)
    object.__setattr__(frozen, "freeze_sha256", digest)
    loaded = scenario_freeze_from_dict(scenario_freeze_to_dict(frozen))
    assert loaded.warmup_timeouts == {"r-p05": entry}
    assert loaded.timing_prior_sha256 == prior_sha
    # A changed timeout, or another prior digest, no longer matches the freeze digest.
    tampered = scenario_freeze_to_dict(frozen)
    tampered["warmup_timeouts"]["r-p05"]["timeout_s"] = 600
    with pytest.raises(ValueError, match="digest mismatch"):
        scenario_freeze_from_dict(tampered)
    tampered = scenario_freeze_to_dict(frozen)
    tampered["timing_prior_sha256"] = "8" * 64
    with pytest.raises(ValueError, match="digest mismatch"):
        scenario_freeze_from_dict(tampered)


def test_campaign_frozen_without_timeouts_resumes_with_config_timeout() -> None:
    """Review Focus 1: a campaign frozen before this change (the rental-1 pilot shape) loads with
    no ``warmup_timeouts``, its digest still verifies, and its runs keep the LimitsConfig timeout."""
    frozen = _old_shape_freeze(quantiles=True)
    object.__setattr__(frozen, "freeze_sha256", OLD_DIGEST_WITH_QUANTILES)
    as_written = scenario_freeze_to_dict(frozen)
    assert "warmup_timeouts" not in as_written
    assert "timing_prior_sha256" not in as_written
    loaded = scenario_freeze_from_dict(json.loads(json.dumps(as_written)))
    assert loaded.warmup_timeouts is None
    assert loaded.timing_prior_sha256 is None
    assert loaded.freeze_sha256 == OLD_DIGEST_WITH_QUANTILES
    assert {r.warmup_timeout_s for r in PILOT} == {1800}  # by the signed uniform-cap amendment B3 (2026-11-25)
    assert {r.warmup_timeout_s for r in MAIN} == {3600}  # by the signed uniform-cap amendment B3 (2026-11-25)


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
        # 14 400 s: the DEV plan's expected warm-up and drain exceed 70 % of 3 600 s (L6 total check).
        "max_seconds": 14400.0, "max_usd": 25.0, "hourly_rate_usd": 1.99,  # by the signed run-limits record L6 (2026-11-25)
    }), encoding="utf-8")
    argv = ["freeze", "--campaign", campaign_dir.name, "--root", str(seeded.root), "--approvals", str(approvals)]
    if prior_path is not None:
        argv += ["--timing-prior", str(prior_path)]
    return cmds.campaign_main(argv, runtime_hooks={"campaign_config_path": str(toml), "skeletons": SKEL_7B})


def _candidate(campaign_dir: Path, toml: Path, prior_path: Path | None) -> dict:
    manifest, _freeze, _ = cmds.prepare_candidate_main_manifest(
        campaign_dir, campaign_id=campaign_dir.name,
        max_seconds=14400.0,  # by the signed run-limits record L6 (2026-11-25): the same authorization as freeze
        max_usd=25.0,
        runtime_hooks={"campaign_config_path": str(toml), "skeletons": SKEL_7B}, persist_schedules=False,
        hourly_rate_usd=1.99, timing_prior_path=prior_path,
    )
    return manifest


def _write(path: Path, payload: dict) -> Path:
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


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
    assert "timing_prior_sha256" not in scenario


def test_freeze_with_timing_prior_freezes_every_run(seeded: _Seeded, capsys) -> None:
    d, toml = seeded.seat(DEV, drop_3b=True)
    prior_path = _write(seeded.tmp / "timing-prior.json", _dev_prior(toml))
    manifest = _candidate(d, toml, prior_path)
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
    assert scenario["timing_prior_sha256"] == hashlib.sha256(prior_path.read_bytes()).hexdigest()
    main = json.loads((d / "manifest" / "main-manifest.json").read_text(encoding="utf-8"))
    assert main["scenario_freeze"]["warmup_timeouts"] == scenario["warmup_timeouts"]
    assert main["manifest_sha256"] == manifest["manifest_sha256"]


def test_freeze_refuses_a_bad_or_foreign_timing_prior(seeded: _Seeded, capsys) -> None:
    d, toml = seeded.seat(DEV, drop_3b=True)
    good = _candidate(d, toml, _write(seeded.tmp / "good-prior.json", _dev_prior(toml)))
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


# --- the operator flow: candidate-main signs the digest freeze computes (ruling R9) -------------------


def _v1_prior() -> dict:
    cells: dict[str, tuple[float, int]] = {}
    for run in expand_runs(load_campaign(REPO_ROOT / "configs" / "nvidia-campaign-v1.toml")):
        if run.arrival_mode.value in {"SEQUENTIAL", "CLOSED_LOOP"}:
            # 0.05 s: at 6.394 s for every v1 cell the expected warm-up alone is more than 70 % of the
            # fixture's 14 400 s authorization, and L6 refuses the freeze.
            cells[f"{run.model_id}/{run.stage}/{run.cell_id}"] = (0.05, int(run.client_concurrency or 1))  # by the signed run-limits record L6 (2026-11-25)
    prior = _prior(cells)
    # by the signed uniform-cap amendment A4 (2026-11-25): _prior takes a cell's cap from the v4 plans first (P05 is
    # 1024 there); this prior is for the historical v1 plan, whose P05 stays at 512.
    prior["cells"]["main7b/E1/P05"]["output_max_tokens"] = 512
    return prior


def test_candidate_main_with_timing_prior_matches_freeze(tmp_path: Path) -> None:
    from tests.operator_workflow_fixtures import OperatorWorkflowFixture

    fix = OperatorWorkflowFixture(tmp_path)
    fix.seed_qualification_and_calibration()
    # The fixture's campaign id names no config file; point its runtime config at the v1 contract
    # it is qualified for, so freeze can expand the runs a timing prior applies to.
    rt_path = fix.campaign / "manifest" / "runtime-config.json"
    rt_cfg = json.loads(rt_path.read_text(encoding="utf-8"))
    rt_cfg["campaign_config_path"] = str(REPO_ROOT / "configs" / "nvidia-campaign-v1.toml")
    _write(rt_path, rt_cfg)
    prior_path = _write(tmp_path / "timing-prior.json", _v1_prior())

    def candidate_main(*extra: str) -> dict:
        out_dir = tmp_path / f"prepared-{len(extra)}"
        proc = fix.run_input_script_raw(
            "candidate-main", "--campaign", fix.campaign_id, "--root", str(fix.root),
            "--cost-approval", str(fix.write_cost_approval()), "--output-dir", str(out_dir), *extra,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        return json.loads((out_dir / "candidate-main.json").read_text(encoding="utf-8"))

    plain = candidate_main()
    assert "warmup_timeouts" not in plain["scenario_freeze"]
    assert "timing_prior_sha256" not in plain["scenario_freeze"]
    with_prior = candidate_main("--timing-prior", str(prior_path))
    assert with_prior["manifest_sha256"] != plain["manifest_sha256"]
    assert with_prior["scenario_freeze"]["timing_prior_sha256"] == hashlib.sha256(prior_path.read_bytes()).hexdigest()
    assert with_prior["scenario_freeze"]["warmup_timeouts"]

    approvals = _write(tmp_path / "human-approvals.json", {
        "schema_version": "paper1-nvidia-approvals-v2", "evidence_kind": "OFFLINE_FIXTURE",
        "campaign_id": fix.campaign_id, "manifest_sha256": with_prior["manifest_sha256"],
        "max_seconds": 14400.0, "max_usd": 25.0, "operator_cost_approved": True,
        "researcher_approval": "fixture-researcher-approved", "supervisor_approval": "fixture-supervisor-approved",
    })
    rc = cmds.campaign_main(
        ["freeze", "--campaign", fix.campaign_id, "--root", str(fix.root), "--approvals", str(approvals),
         "--timing-prior", str(prior_path)],
        runtime_hooks={"assets_verified": True},
    )
    assert rc == 0
    frozen_main = json.loads((fix.campaign / "manifest" / "main-manifest.json").read_text(encoding="utf-8"))
    assert frozen_main == with_prior


def test_one_gpu_name_lookup_for_producer_and_consumer() -> None:
    """Ruling R11: evidence.gpu_name, else top-level gpu_name, from one helper."""
    from paper1.nvidia_timing_prior import preflight_gpu_name

    assert preflight_gpu_name({"evidence": {"gpu_name": GPU}, "gpu_name": "other"}) == GPU
    assert preflight_gpu_name({"evidence": {"gpu_name": None}, "gpu_name": GPU}) == GPU
    assert preflight_gpu_name({"gpu_name": GPU}) == GPU
    assert preflight_gpu_name({"evidence": {}}) is None
    assert preflight_gpu_name({"gpu_name": ""}) is None


# --- collect applies the frozen timeout; warm-up no longer clamped at 1800 s (L2, task 5) -------------

class _SeqEngine:
    """A sequential engine on the fake clock. Request ``idx`` takes ``service_s(idx)`` seconds of fake time.

    A request that would outlast the client deadline (``spec.deadline_ms``, which the runtime sets to
    what is left of the phase, at most the request timeout, and also enforces with ``asyncio.wait_for``)
    holds until that deadline and then times out, as ``wait_for`` would. ``service_s(idx) is None`` is a
    request that never answers.
    """

    def __init__(self, clock, service_s) -> None:
        self.clock, self.service_s, self.n = clock, service_s, 0

    async def generate(self, spec):
        from paper1.backends.base import BackendResult
        from paper1.records import MetricQualification, RequestStatus

        idx = self.n
        self.n += 1
        dur = self.service_s(idx)
        deadline_s = float(spec.deadline_ms) / 1000.0
        s_ns = int(self.clock() * 1e9)
        if dur is None or dur > deadline_s:
            self.clock.advance(deadline_s)
            raise TimeoutError(f"request {spec.request_id} did not answer within its deadline")
        self.clock.advance(dur)
        n_out = int(spec.output_tokens_max)
        decode_s = 0.6 * dur
        return BackendResult(
            request_id=spec.request_id, content="tok", input_tokens=spec.expected_input_tokens,
            output_tokens_actual=n_out,
            raw_metrics={"queue_time": 0.0, "prefill_time": dur - decode_s, "decode_time": decode_s, "waiting": 0.0},
            client_send_ns=s_ns, client_first_token_ns=s_ns + int((dur - decode_s) * 1e9),
            client_received_ns=s_ns + int(dur * 1e9), finish_reason="length",
            request_status=RequestStatus.COMPLETED, metric_qualification=MetricQualification.UNQUALIFIED_SERVER,
            censored=False, error_type=None,
        )


# The runtime fixture's signed manifest allows at most 3600 s; that is above every frozen timeout used here.
BUDGET_S = 3600.0


def _seq_runtime(tmp_path: Path, label: str, service_s, *, max_seconds: float, run=None):
    """The production ``NvidiaRuntime.run_warmup`` on a fake clock, for a sequential E1/P05 run."""
    from paper1.nvidia_runtime import NvidiaRuntime
    from tests.test_nvidia_runtime import FakeMonotonicClock
    from tests.test_warmup_clock_contract import _make_runtime_context, _make_workload_bundle

    run = run or _runs(PILOT, "main7b", "E1", "P05")[0]
    sub = tmp_path / label
    sub.mkdir(parents=True)
    cid = f"p1-nv-l2-{label}"
    release_path, main_manifest, approvals, auth = _make_runtime_context(sub, cid)
    clock = FakeMonotonicClock(initial=5000.0)
    bundle = _make_workload_bundle(run.run_id, run.cell_id, model_id=run.model_id)
    rt = NvidiaRuntime(
        campaign_id=cid, root_dir=sub / "root", release_manifest=release_path, verified_manifest=main_manifest,
        verified_approvals=approvals, authorization={**auth, "max_seconds": max_seconds},
        clock=clock, stream_backend=_SeqEngine(clock, service_s),
        workload_bundles={run.run_id: bundle, run.cell_id: bundle},
    )
    assert rt.watchdog.remaining_seconds() == pytest.approx(max_seconds)
    return rt, run, clock


def _plan(run, timeout_s: int) -> dict:
    from paper1.nvidia_campaign import plan_cell_warmup

    return plan_cell_warmup(replace(run, warmup_timeout_s=timeout_s), lambda_cap=CAPS[run.model_id])


def test_effective_warmup_timeout_above_1800_when_budget_allows(tmp_path: Path) -> None:
    rt, _run, _clock = _seq_runtime(tmp_path, "eff", lambda _i: 1.0, max_seconds=BUDGET_S)
    wd = rt.watchdog
    assert wd.effective_timeout("warmup", 2558) == 2558  # by the signed run-limits record L2 (2026-11-25)
    assert wd.effective_timeout("warmup") == 3600.0  # no frozen value: the nominal default, by the signed uniform-cap amendment B3 (2026-11-25)
    # Phases other than warm-up keep their clamps.
    assert wd.effective_timeout("drain", 2558) == 600.0
    assert wd.effective_timeout("request", 2558) == 300.0
    assert wd.effective_timeout("startup", 2558) == 600.0
    # Still bounded by the remaining budget.
    small, _run, _clock = _seq_runtime(tmp_path, "eff-300", lambda _i: 1.0, max_seconds=300.0)
    assert small.watchdog.effective_timeout("warmup", 2558) == pytest.approx(300.0)


def test_sequential_p05_warmup_completes_under_frozen_timeout(tmp_path: Path) -> None:
    """Record section 7, item 1: a 6.4 s sequential request and warmup_min 100 pass warm-up under 1279 s."""
    from paper1.nvidia_runtime import WarmupTimeoutError, verify_warmup_result

    rt, run, _clock = _seq_runtime(tmp_path, "p05", lambda _i: 6.4, max_seconds=BUDGET_S)
    assert run.warmup_min == 100 and run.warmup_timeout_s == 1800  # by the signed uniform-cap amendment B3 (2026-11-25)
    plan = _plan(run, 1279)
    res = rt.run_warmup(run.run_id, plan)
    assert res["warmup_completed"] == 100 and res["converged"] is True
    assert res["effective_timeout_s"] == 1279  # by the signed run-limits record L2 (2026-11-25)
    assert res["phase_elapsed_s"] == pytest.approx(640.0)
    assert verify_warmup_result(res, plan, max_elapsed_s=1279)["engine_warmth_gate"] == "PASSED"
    # The rental-1 failure under the TOML value: the same cell times out at 600 s.
    rt600, run, _clock = _seq_runtime(tmp_path, "p05-600", lambda _i: 6.4, max_seconds=BUDGET_S)
    with pytest.raises(WarmupTimeoutError) as info:
        rt600.run_warmup(run.run_id, _plan(run, 600))
    assert info.value.reason_code == "WARMUP_TIMEOUT"


def test_hung_request_still_trips_timeout(tmp_path: Path) -> None:
    """Record section 7, item 1: with the clamp lifted, a request that never answers fails the run
    WARMUP_TIMEOUT at the frozen timeout; it does not wait for the budget."""
    from paper1.nvidia_runtime import LOCAL_RUN_FAILURE_REASONS, WarmupTimeoutError

    run = _runs(MAIN, "main7b", "E1", "P05")[0]
    assert run.warmup_min == 200
    rt, run, _clock = _seq_runtime(
        tmp_path, "hung", lambda i: 290.0 if i < 8 else None, max_seconds=BUDGET_S, run=run
    )
    with pytest.raises(WarmupTimeoutError) as info:
        rt.run_warmup(run.run_id, _plan(run, 2558))
    assert info.value.reason_code == "WARMUP_TIMEOUT" and info.value.reason_code in LOCAL_RUN_FAILURE_REASONS
    ev = info.value.warmup_evidence
    assert ev["effective_timeout_s"] == 2558  # by the signed run-limits record L2 (2026-11-25)
    assert ev["completed_count"] == 8 and ev["timed_out_count"] >= 1
    assert ev["unsent_reason"] == "PHASE_DEADLINE_EXCEEDED"
    assert 2558.0 <= ev["phase_elapsed_s"] < 2559.0  # by the signed run-limits record L2 (2026-11-25)
    assert rt.watchdog.remaining_seconds() > BUDGET_S - 2559.0  # the budget was not waited for


def test_budget_bound_warmup_stop_is_budget_not_timeout(tmp_path: Path) -> None:
    """Review Focus 4: with 300 s of budget left and a frozen timeout of 2558 s, the warm-up stops on the
    budget, with the campaign-stopping reason BUDGET_CEILING_EXCEEDED (not a local WARMUP_TIMEOUT)."""
    from paper1.nvidia_runtime import LOCAL_RUN_FAILURE_REASONS, WarmupTimeoutError

    run = _runs(MAIN, "main7b", "E1", "P05")[0]
    rt, run, _clock = _seq_runtime(tmp_path, "budget", lambda _i: 6.4, max_seconds=300.0, run=run)
    with pytest.raises(WarmupTimeoutError) as info:
        rt.run_warmup(run.run_id, _plan(run, 2558))
    assert info.value.reason_code == "BUDGET_CEILING_EXCEEDED"
    assert info.value.reason_code not in LOCAL_RUN_FAILURE_REASONS
    ev = info.value.warmup_evidence
    assert ev["unsent_reason"] == "CAMPAIGN_BUDGET_EXCEEDED"
    assert ev["effective_timeout_s"] == pytest.approx(300.0)


# --- through collect --------------------------------------------------------------------------------


def _pilot_prior(toml: Path) -> dict:
    # The P05 per-completion time is raised (9.1 s: expected warm-up 910 s over the pilot's 100
    # completions) so that the frozen timeout, 1820 s, stays above the pilot TOML's warm-up floor of 1800 s;
    # with the old 6.394 s both would be 1800 s and the frozen-versus-TOML checks below could not tell them
    # apart.  # by the signed uniform-cap amendment B3 (2026-11-25)
    cells: dict[str, tuple[float, int]] = {}
    for run in expand_runs(load_campaign(toml)):
        if run.arrival_mode.value in {"SEQUENTIAL", "CLOSED_LOOP"}:
            t_hat = 9.1 if run.cell_id == "P05" else 0.5
            cells[f"{run.model_id}/{run.stage}/{run.cell_id}"] = (t_hat, int(run.client_concurrency or 1))
    return _prior(cells)


def _select(campaign_dir: Path, run_ids: list[str]) -> None:
    config_path = campaign_dir / "manifest" / "runtime-config.json"
    cfg = json.loads(config_path.read_text(encoding="utf-8"))
    cfg["run_ids"] = run_ids
    config_path.write_text(json.dumps(cfg, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _spy_warmups(monkeypatch) -> list[dict]:
    """Record each warm-up plan's timeout and the timeout the runtime applied."""
    from paper1.nvidia_runtime import NvidiaRuntime

    seen: list[dict] = []
    original = NvidiaRuntime.run_warmup

    def spy(self, run_id, warmup_plan):
        entry = {"run_id": run_id, "plan_timeout_s": warmup_plan.get("warmup_timeout_s"), "effective_timeout_s": None}
        seen.append(entry)
        try:
            res = original(self, run_id, warmup_plan)
        finally:
            entry["effective_timeout_s"] = (self.last_warmup_result or {}).get("effective_timeout_s")
        return res

    monkeypatch.setattr(NvidiaRuntime, "run_warmup", spy)
    return seen


def _collect(seeded, campaign_dir: Path, runs, hooks, trace_path: Path, *, manifest: Path | None = None,
             drain=None, kv_sampler: bool = True, engine=None) -> int:
    from tests.v4_pilot_collect_fixtures import PILOT, FakeEngine, SamplerLog, collect_hooks

    h = collect_hooks(seeded, campaign_dir, runs, hooks, engine or FakeEngine(trace_path), SamplerLog(),
                      real_warmup=True)
    if drain is not None:
        h["drain_runner"] = drain
    if not kv_sampler:
        h.pop("kv_sampler_url")
    return cmds.campaign_main(["collect", "--campaign", PILOT, "--root", str(seeded.root),
                               "--manifest", str(manifest or campaign_dir / "main.json")], runtime_hooks=h)


def test_unfrozen_timeout_is_refused(tmp_path: Path, capsys) -> None:
    from tests.v4_pilot_collect_fixtures import seat_and_freeze

    toml = REPO_ROOT / "configs" / "nvidia-campaign-v4-pilot.toml"
    seeded, pilot, toml, runs, hooks, trace_path = seat_and_freeze(tmp_path / "pilot", timing_prior=_pilot_prior(toml))
    frozen = json.loads((pilot / "manifest" / "main-manifest.json").read_text())["scenario_freeze"]["warmup_timeouts"]
    p05 = [r for r in runs if r.cell_id == "P05"]
    # by the signed run-limits record L2 (2026-11-25), prior raised by the signed uniform-cap amendment B3 (2026-11-25)
    assert p05 and {frozen[r.run_id]["timeout_s"] for r in p05} == {1820}
    # Runs handed to the runner with the TOML timeout instead of the frozen one are refused before any run.
    capsys.readouterr()
    rc = _collect(seeded, pilot, runs, {**hooks, "runs": list(p05)}, trace_path)
    err = capsys.readouterr().err
    assert rc == 2 and "WARMUP_TIMEOUT_NOT_FROZEN" in err, err
    assert p05[0].run_id in err
    ledger_path = pilot / "manifest" / "campaign-ledger.json"
    if ledger_path.exists():
        assert all(e["status"] == "PLANNED_NOT_STARTED" for e in json.loads(ledger_path.read_text())["runs"].values())
    # One run off by a second is refused too.
    off = [replace(r, warmup_timeout_s=frozen[r.run_id]["timeout_s"]) for r in p05]
    off[-1] = replace(off[-1], warmup_timeout_s=off[-1].warmup_timeout_s - 1)
    rc = _collect(seeded, pilot, runs, {**hooks, "runs": off}, trace_path)
    err = capsys.readouterr().err
    assert rc == 2 and f"WARMUP_TIMEOUT_NOT_FROZEN: {off[-1].run_id}" in err, err


def test_prior_frozen_campaign_runs_warmup_with_frozen_timeout(tmp_path: Path, monkeypatch, capsys) -> None:
    """The converse of the old-shape test: a campaign frozen with a timing prior runs each warm-up with
    its frozen ``timeout_s`` (1820 s for the P05 runs, above the TOML 1800 s)."""
    from tests.v4_pilot_collect_fixtures import seat_and_freeze

    toml = REPO_ROOT / "configs" / "nvidia-campaign-v4-pilot.toml"
    seeded, pilot, toml, runs, hooks, trace_path = seat_and_freeze(tmp_path / "pilot", timing_prior=_pilot_prior(toml))
    frozen = json.loads((pilot / "manifest" / "main-manifest.json").read_text())["scenario_freeze"]["warmup_timeouts"]
    chosen = [r.run_id for r in runs if r.cell_id == "P05"] + [next(r.run_id for r in runs if r.cell_id != "P05")]
    _select(pilot, chosen)
    seen = _spy_warmups(monkeypatch)
    rc = _collect(seeded, pilot, runs, hooks, trace_path)
    assert rc == 0, capsys.readouterr().err
    assert sorted(s["run_id"] for s in seen) == sorted(chosen)
    for s in seen:
        assert s["plan_timeout_s"] == frozen[s["run_id"]]["timeout_s"]
        assert s["effective_timeout_s"] == frozen[s["run_id"]]["timeout_s"]
    # by the signed run-limits record L2 (2026-11-25), prior raised by the signed uniform-cap amendment B3 (2026-11-25)
    assert {s["plan_timeout_s"] for s in seen if "-P05-" in s["run_id"]} == {1820}
    ledger = json.loads((pilot / "manifest" / "campaign-ledger.json").read_text())
    assert all(e["status"] == "COMPLETE" for e in ledger["runs"].values())


def _budget_cut_warmup(monkeypatch, budget_s: float) -> None:
    """Inside the real run_warmup, leave only ``budget_s`` of authorization budget (real clock)."""
    from paper1.nvidia_runtime import NvidiaRuntime

    original = NvidiaRuntime.run_warmup

    def cut(self, run_id, warmup_plan):
        wd = self.watchdog
        wd.sync_clock()
        wd.max_seconds = wd.authorization_elapsed_seconds + budget_s
        return original(self, run_id, warmup_plan)

    monkeypatch.setattr(NvidiaRuntime, "run_warmup", cut)


class _SlowFakeEngine:
    """FakeEngine with a real 10 ms per request, so that a 0.2 s budget ends inside the warm-up."""

    def __new__(cls, trace_path: Path):
        from tests.v4_pilot_collect_fixtures import FakeEngine

        engine = FakeEngine(trace_path)
        inner = engine.generate

        async def generate(spec):
            import asyncio

            await asyncio.sleep(0.01)
            return await inner(spec)

        engine.generate = generate
        return engine


@pytest.mark.parametrize("kv_sampler", [False, True], ids=["runtime-direct", "kv-sampled-production"])
def test_budget_bound_warmup_stop_ends_the_campaign_partial(tmp_path: Path, monkeypatch, capsys, kv_sampler) -> None:
    """Review Focus 4 through collect: the budget-caused warm-up stop marks the run PARTIAL with
    BUDGET_CEILING_EXCEEDED and the campaign stops PARTIAL (it is not a local run failure)."""
    from tests.v4_pilot_collect_fixtures import seat_and_freeze

    toml = REPO_ROOT / "configs" / "nvidia-campaign-v4-pilot.toml"
    seeded, pilot, toml, runs, hooks, trace_path = seat_and_freeze(tmp_path / "pilot", timing_prior=_pilot_prior(toml))
    p05 = [r.run_id for r in runs if r.cell_id == "P05"][:1]
    _select(pilot, p05)
    _budget_cut_warmup(monkeypatch, 0.2)
    rc = _collect(seeded, pilot, runs, hooks, trace_path, kv_sampler=kv_sampler, engine=_SlowFakeEngine(trace_path))
    err = capsys.readouterr().err
    assert rc == 2 and "CAMPAIGN_NOT_COMPLETE" in err, err
    ledger = json.loads((pilot / "manifest" / "campaign-ledger.json").read_text())
    assert ledger["state"] == "PARTIAL"
    assert ledger["stop_reason"] == "BUDGET_CEILING_EXCEEDED"
    entry = ledger["runs"][p05[0]]
    assert (entry["status"], entry["reason"]) == ("PARTIAL", "BUDGET_CEILING_EXCEEDED")


def test_old_shape_campaign_collects_and_resumes_with_config_timeout(tmp_path: Path, monkeypatch, capsys) -> None:
    """Review Focus 1 (carried from the task-4 review): a campaign frozen WITHOUT a timing prior (the
    rental-1 shape) collects, is cut by a fault, resumes, exports and verifies with the TOML timeout on
    every warm-up, and is never refused for a missing frozen timeout."""
    import shutil
    import urllib.error

    from tests.test_resume_after_metrics_fault import _authorization
    from tests.v4_pilot_collect_fixtures import PILOT, _drain_runner, seat_and_freeze

    seeded, pilot, _toml, runs, hooks, trace_path = seat_and_freeze(tmp_path / "pilot")
    main = json.loads((pilot / "manifest" / "main-manifest.json").read_text())
    assert "warmup_timeouts" not in main["scenario_freeze"]
    assert "timing_prior_sha256" not in main["scenario_freeze"]
    chosen = [r.run_id for r in runs][:3]
    _select(pilot, chosen)
    toml_timeout = {r.run_id: r.warmup_timeout_s for r in runs}
    assert set(toml_timeout.values()) == {1800}  # by the signed uniform-cap amendment B3 (2026-11-25)
    seen = _spy_warmups(monkeypatch)

    signed_auth = pilot / "manifest" / "main-authorization.json"
    signed_auth.write_text(json.dumps(_authorization(cmds.verify_manifest_integrity(
        main, campaign_id=PILOT, require_main_schema=True, expected_stage_scope="main"))), encoding="utf-8")
    drained: list[str] = []

    def faulty_drain(run_id: str, timeout: float) -> dict:
        drained.append(run_id)
        if len(drained) == 2:
            raise urllib.error.HTTPError("http://127.0.0.1:8000/metrics", 500, "Internal Server Error", None, None)
        return _drain_runner(run_id, timeout)

    capsys.readouterr()
    assert _collect(seeded, pilot, runs, hooks, trace_path, manifest=signed_auth, drain=faulty_drain) == 2
    err = capsys.readouterr().err
    assert "collect failed: HTTPError" in err, err
    ledger_path = pilot / "manifest" / "campaign-ledger.json"
    cut = drained[1]
    assert json.loads(ledger_path.read_text())["runs"][cut]["status"] == "STARTED"

    # Resume under the same authorization: the cut run becomes PARTIAL, the rest runs.
    rc = _collect(seeded, pilot, runs, hooks, trace_path, manifest=signed_auth)
    err = capsys.readouterr().err
    assert rc == 2 and "CAMPAIGN_NOT_COMPLETE" in err, err
    assert "WARMUP_TIMEOUT_NOT_FROZEN" not in err
    after = json.loads(ledger_path.read_text())
    assert after["runs"][cut]["status"] == "PARTIAL"
    assert all(after["runs"][rid]["status"] == "COMPLETE" for rid in chosen if rid != cut)

    # Every warm-up, before and after the cut, used the TOML timeout.
    assert sorted(s["run_id"] for s in seen) == sorted(chosen)
    for s in seen:
        assert s["plan_timeout_s"] == toml_timeout[s["run_id"]] == 1800  # by the signed uniform-cap amendment B3 (2026-11-25)
        assert s["effective_timeout_s"] == 1800  # by the signed uniform-cap amendment B3 (2026-11-25)

    dest = tmp_path / "export"
    assert cmds.campaign_main(["export", "--campaign", PILOT, "--root", str(seeded.root), "--destination", str(dest)],
                              runtime_hooks={"test_allow_target_overrides": True}) == 0, capsys.readouterr().err
    archive, sums = dest / f"{PILOT}.tar", dest / f"{PILOT}.SHA256SUMS"
    copy_dir = tmp_path / "copy"
    copy_dir.mkdir()
    shutil.copy2(archive, copy_dir / archive.name)
    shutil.copy2(sums, copy_dir / sums.name)
    capsys.readouterr()
    rc = cmds.campaign_main(["verify-copy", "--archive", str(copy_dir / archive.name), "--sums",
                             str(copy_dir / sums.name), "--receipt-out", str(tmp_path / "receipt.json")])
    assert rc == 0, capsys.readouterr()
    assert json.loads((tmp_path / "receipt.json").read_text())["state"] == "COPY_VERIFIED"


# --- B4 guard (post-pilot amendment draft §B4, 2026-11-25): timing prior vs output cap ---------------


def _with_caps(prior: dict, **caps) -> dict:
    out = json.loads(json.dumps(prior))
    for key, cap in caps.items():
        out["cells"][key.replace("__", "/")]["output_max_tokens"] = cap
    return out


def test_b4_matching_cap_is_accepted() -> None:
    runs = _runs(MAIN, "main7b", "E1", "P05")
    assert runs[0].output_max_tokens == 1024  # by the signed uniform-cap amendment A4 (2026-11-25)
    out = _timeouts(runs, _prior({"main7b/E1/P05": (6.394, 1)}))
    assert all(out[r.run_id]["source"] == "PRIOR_SAME_CELL" for r in runs)


def test_b4_cap_change_refuses_same_cell_prior() -> None:
    runs = [replace(r, output_max_tokens=512) for r in _runs(MAIN, "main7b", "E1", "P05")]  # by the signed uniform-cap amendment A4 (2026-11-25)
    with pytest.raises(ValueError, match=f"PRIOR_OUTPUT_CAP_MISMATCH: {runs[0].run_id}"):
        _timeouts(runs, _prior({"main7b/E1/P05": (6.394, 1)}))  # prior at the config cap 1024, run at 512


def test_b4_workload_cell_cap_change_refuses() -> None:
    runs = _runs(MAIN, "main7b", "CL-MIX1", "K16")
    prior = _prior({"main7b/CL-MIX1/K16": (160.0, 16)})
    # by the signed uniform-cap amendment A1 (2026-11-25): the MIX1 cells now run at the uniform cap; a prior measured at
    # the pre-A1 MIX1 caps (as rental 1 was) is refused, one at the cap in force is accepted.
    assert prior["cells"]["main7b/CL-MIX1/K16"]["output_max_tokens"] == [1024]
    assert set(_timeouts(runs, prior)) == {r.run_id for r in runs}
    old = _with_caps(prior, **{"main7b__CL-MIX1__K16": [32, 128, 256, 512]})
    with pytest.raises(ValueError, match="PRIOR_OUTPUT_CAP_MISMATCH"):
        _timeouts(runs, old)


def test_b4_stage_bound_with_one_mismatching_cell_is_refused() -> None:
    # P05 has no prior cell of its own: its bound comes from the other E1 cells, whose caps are 32/128/256 (run cap 1024).
    runs = _runs(MAIN, "main7b", "E1", "P05")
    prior = _prior({"main7b/E1/P02": (0.4, 1), "main7b/E1/P03": (1.0, 1)})
    with pytest.raises(ValueError, match="PRIOR_OUTPUT_CAP_MISMATCH"):
        _timeouts(runs, prior)  # P02 (32) and P03 (128) against the run's 1024
    same = _with_caps(prior, main7b__E1__P02=1024, main7b__E1__P03=1024)  # by the signed uniform-cap amendment A4 (2026-11-25)
    out = _timeouts(runs, same)
    assert all(out[r.run_id]["source"] == "PRIOR_STAGE_BOUND" for r in runs)
    one_off = _with_caps(prior, main7b__E1__P02=1024, main7b__E1__P03=256)  # by the signed uniform-cap amendment A4 (2026-11-25)
    with pytest.raises(ValueError, match="PRIOR_OUTPUT_CAP_MISMATCH"):
        _timeouts(runs, one_off)


def test_b4_open_loop_runs_are_not_affected() -> None:
    runs = [replace(r, output_max_tokens=1024) for r in _runs(PILOT, "main7b", "OPEN-DEV", "RHO040")]
    out = _timeouts(runs, _prior({"main7b/CL-MIX1/K01": (1.6, 1)}))
    assert all(out[r.run_id]["source"] == "OPEN_LOOP_SCHEDULE" for r in runs)


def test_b4_v1_prior_without_caps_is_refused_unless_the_source_caps_are_given() -> None:
    runs = _runs(MAIN, "main7b", "E1", "P05")
    v1 = _prior({"main7b/E1/P05": (6.394, 1)})
    v1["schema_version"] = "paper1-nvidia-timing-prior-v1"
    del v1["cells"]["main7b/E1/P05"]["output_max_tokens"]
    with pytest.raises(ValueError, match=f"PRIOR_OUTPUT_CAP_UNKNOWN: {runs[0].run_id}"):
        _timeouts(runs, v1)
    ok = compute_warmup_timeouts(runs, timing_prior=v1, lambda_cap_by_model=CAPS, gpu_name=GPU,
                                 legacy_prior_output_caps={"main7b/E1/P05": 1024})  # by the signed uniform-cap amendment A4 (2026-11-25)
    assert all(ok[r.run_id]["source"] == "PRIOR_SAME_CELL" for r in runs)
    with pytest.raises(ValueError, match="PRIOR_OUTPUT_CAP_MISMATCH"):
        compute_warmup_timeouts(runs, timing_prior=v1, lambda_cap_by_model=CAPS, gpu_name=GPU,
                                legacy_prior_output_caps={"main7b/E1/P05": 512})  # by the signed uniform-cap amendment A4 (2026-11-25) (the rental-1 cap is refused)
    # the supplied caps do not rescue a prior that is missing the cell they are for
    with pytest.raises(ValueError, match="PRIOR_OUTPUT_CAP_UNKNOWN"):
        compute_warmup_timeouts(runs, timing_prior=v1, lambda_cap_by_model=CAPS, gpu_name=GPU,
                                legacy_prior_output_caps={"main7b/E1/P04": 256})


def test_b4_v2_prior_must_record_a_cap_for_every_cell() -> None:
    from paper1.nvidia_feasibility import validate_timing_prior

    bad = _prior({"main7b/E1/P05": (6.394, 1)})
    del bad["cells"]["main7b/E1/P05"]["output_max_tokens"]
    with pytest.raises(ValueError, match="TIMING_PRIOR_INVALID"):
        validate_timing_prior(bad)


def test_b4_rental1_fixture_carries_the_pilot_config_caps() -> None:
    fixture = json.loads((REPO_ROOT / "tests" / "data" / "rental1-timing-prior.json").read_text("utf-8"))
    assert fixture["schema_version"] == "paper1-nvidia-timing-prior-v2"
    # by the signed uniform-cap amendment A1 (2026-11-25): the fixture keeps the caps rental 1 ran at. E1 cells still match
    # the config; the MIX1 workload cells were measured at the pre-A1 caps, the config now has [1024].
    for key, cell in fixture["cells"].items():
        model, stage, cell_id = key.split("/")
        current = _cap_of_cell(f"{model}/{stage}/{cell_id}")
        if key == "main7b/E1/P05":  # by the signed uniform-cap amendment A4 (2026-11-25)
            assert cell["output_max_tokens"] == 512 and current == 1024, key  # rental 1 ran P05 at 512
        elif isinstance(cell["output_max_tokens"], list):
            assert cell["output_max_tokens"] == [32, 128, 256, 512] and current == [1024], key
        else:
            assert cell["output_max_tokens"] == current, key
    assert {k: c["output_max_tokens"] for k, c in fixture["cells"].items() if "/E1/" in k} == {
        "main7b/E1/P02": 32, "main7b/E1/P03": 128, "main7b/E1/P04": 256, "main7b/E1/P05": 512}
    p05 = _runs(PILOT, "main7b", "E1", "P05")  # by the signed uniform-cap amendment A4 (2026-11-25)
    with pytest.raises(ValueError, match=f"PRIOR_OUTPUT_CAP_MISMATCH: {p05[0].run_id}"):
        _timeouts(p05, fixture)  # the unmodified rental-1 prior (P05 at 512) is refused for P05 at 1024
    # by the signed uniform-cap amendment A1 (2026-11-25) (ruling P5): the unmodified rental-1 prior is refused for a MIX1
    # closed-loop cell; pilot 2 has no M* prior and runs on the nominal floor.
    k16 = _runs(PILOT, "main7b", "CL-MIX1", "K16")
    with pytest.raises(ValueError, match=f"PRIOR_OUTPUT_CAP_MISMATCH: {k16[0].run_id}"):
        _timeouts(k16, fixture)
