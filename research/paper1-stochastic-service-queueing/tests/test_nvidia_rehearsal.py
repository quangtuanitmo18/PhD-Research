"""Rehearsal campaigns (docs/decisions/2026-11-20-paper1-v4-rehearsal-mode-note.md, §9)."""

from __future__ import annotations

import hashlib
import itertools
import json
import math
import os
from dataclasses import dataclass
from pathlib import Path

import pytest

from paper1 import nvidia_rehearsal as rh


# pass 2e T1: init-campaign v4 derives source manifests (note D5)
@pytest.fixture(autouse=True)
def _pinned_installed_vllm(monkeypatch):
    from tests.v4_installed_vllm_fixture import install_pinned_vllm_probe

    install_pinned_vllm_probe(monkeypatch)



def _tree_hashes(root: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for dirpath, _d, files in os.walk(root):
        for name in files:
            p = Path(dirpath) / name
            out[str(p.relative_to(root))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def _frozen_pilot(tmp_path: Path) -> Path:
    pilot = tmp_path / "campaigns" / "nvidia-campaign-v4-pilot"
    (pilot / "manifest").mkdir(parents=True)
    (pilot / "workload").mkdir()
    (pilot / "raw" / "run-1").mkdir(parents=True)
    (pilot / "logs" / "admission").mkdir(parents=True)
    (pilot / "manifest" / "main-manifest.json").write_text('{"frozen": true}\n')
    (pilot / "workload" / "manifest.json").write_text("{}\n")
    (pilot / "raw" / "run-1" / "bundle.json").write_text("{}\n")
    (pilot / "manifest" / "runtime-config.json").write_text(json.dumps({
        "campaign_id": "nvidia-campaign-v4-pilot",
        "workload_dir": str(pilot / "workload"),
        "admission_log_dir": str(pilot / "logs" / "admission"),
        "startup_timeout_s": 600.0,
    }))
    return pilot


def test_rehearsal_target_formula() -> None:
    assert rh.rehearsal_target(200) == 20
    assert rh.rehearsal_target(1000) == 50
    assert rh.rehearsal_target(10) == 10  # never above the signed target


def test_init_from_frozen_copies_marks_and_never_touches_the_pilot(tmp_path: Path) -> None:
    pilot = _frozen_pilot(tmp_path)
    before = _tree_hashes(pilot)
    reh = rh.init_rehearsal_from_frozen(pilot, rehearsal_root=tmp_path / "rehearsal")
    # The rehearsal writes into its own copy (as collect would), never into the pilot.
    (reh / "raw").mkdir()
    (reh / "raw" / "x.json").write_text("{}")
    assert _tree_hashes(pilot) == before
    assert (reh / rh.REHEARSAL_MARKER).is_file()
    cfg = json.loads((reh / "manifest" / "runtime-config.json").read_text())
    assert cfg["rehearsal"] is True
    assert cfg["workload_dir"] == str(reh / "workload")
    assert cfg["admission_log_dir"] == str(reh / "logs" / "admission")
    assert not any(str(v).startswith(str(pilot)) for k, v in cfg.items() if k != "rehearsal_source_campaign_dir")
    assert not (reh / "raw" / "run-1").exists()  # measurement outputs are not copied
    assert rh.rehearsal_state(reh, cfg, rehearsal_root=tmp_path / "rehearsal") is True


def test_init_refuses_an_unfrozen_or_rehearsal_source_and_an_existing_target(tmp_path: Path) -> None:
    pilot = _frozen_pilot(tmp_path)
    (pilot / "manifest" / "main-manifest.json").unlink()
    with pytest.raises(rh.RehearsalError, match="NOT_FROZEN"):
        rh.init_rehearsal_from_frozen(pilot, rehearsal_root=tmp_path / "rehearsal")
    (pilot / "manifest" / "main-manifest.json").write_text("{}")
    reh = rh.init_rehearsal_from_frozen(pilot, rehearsal_root=tmp_path / "rehearsal")
    with pytest.raises(rh.RehearsalError, match="TARGET_EXISTS"):
        rh.init_rehearsal_from_frozen(pilot, rehearsal_root=tmp_path / "rehearsal")
    with pytest.raises(rh.RehearsalError, match="SOURCE_IS_A_REHEARSAL"):
        rh.init_rehearsal_from_frozen(reh, rehearsal_root=tmp_path / "rehearsal")


def test_state_mismatch_and_outside_root_are_refused(tmp_path: Path) -> None:
    d = tmp_path / "c"
    d.mkdir()
    with pytest.raises(rh.RehearsalError, match="STATE_MISMATCH"):
        rh.rehearsal_state(d, {"rehearsal": True}, rehearsal_root=tmp_path)
    (d / rh.REHEARSAL_MARKER).write_text("x")
    with pytest.raises(rh.RehearsalError, match="STATE_MISMATCH"):
        rh.rehearsal_state(d, {}, rehearsal_root=tmp_path)
    with pytest.raises(rh.RehearsalError, match="OUTSIDE_ROOT"):
        rh.rehearsal_state(d, {"rehearsal": True}, rehearsal_root=tmp_path / "rehearsal")


@pytest.mark.parametrize("key", rh.TARGET_OVERRIDE_KEYS)
def test_target_overrides_are_refused_in_a_real_v4_campaign(tmp_path: Path, key: str) -> None:
    real = tmp_path / "nvidia-campaign-v4-pilot"
    real.mkdir()
    with pytest.raises(rh.RehearsalError, match="TARGET_OVERRIDE_IN_REAL_CAMPAIGN"):
        rh.rehearsal_state(real, {key: 20}, rehearsal_root=tmp_path / "rehearsal")
    # in-process test hooks only (the CLI never passes this)
    assert rh.rehearsal_state(real, {key: 20}, rehearsal_root=tmp_path / "rehearsal", allow_test_overrides=True) is False


def test_target_overrides_are_allowed_in_a_rehearsal(tmp_path: Path) -> None:
    d = tmp_path / "rehearsal" / "c"
    d.mkdir(parents=True)
    (d / rh.REHEARSAL_MARKER).write_text("x")
    cfg = {"rehearsal": True, "completion_target_override": 20, "attempt_budget_override": 22}
    assert rh.rehearsal_state(d, cfg, rehearsal_root=tmp_path / "rehearsal") is True


def test_a_rehearsal_bundle_in_a_real_campaign_is_refused(tmp_path: Path) -> None:
    real = tmp_path / "campaigns" / "c"
    (real / "raw" / "run-9").mkdir(parents=True)
    (real / "raw" / "run-9" / "bundle.json").write_text(json.dumps({"rehearsal": True}))
    with pytest.raises(rh.RehearsalError, match="REHEARSAL_DOCUMENT_IN_REAL_CAMPAIGN"):
        rh.require_real_campaign(real, {})


def test_require_real_campaign_refuses_marker_or_flag(tmp_path: Path) -> None:
    with pytest.raises(rh.RehearsalError, match="REHEARSAL_CAMPAIGN_REFUSED"):
        rh.require_real_campaign(tmp_path, {"rehearsal": True})


@dataclass(frozen=True)
class _Run:
    stage: str
    cell_id: str
    completion_target: int
    attempt_budget: int
    run_id: str = ""


def test_select_rehearsal_runs_takes_one_run_per_cell_with_reduced_targets() -> None:
    runs = [_Run(s, c, 200, 220, f"{s}-{c}-{i}") for s, c in rh.REHEARSAL_CELLS for i in range(3)]
    chosen = rh.select_rehearsal_runs(runs)
    assert [(r.stage, r.cell_id) for r in chosen] == list(rh.REHEARSAL_CELLS)
    assert all(r.run_id.endswith("-0") for r in chosen)
    assert all(r.completion_target == 20 and r.attempt_budget == 22 for r in chosen)


def test_select_rehearsal_runs_refuses_a_missing_cell() -> None:
    with pytest.raises(rh.RehearsalError, match="REHEARSAL_CELL_MISSING"):
        rh.select_rehearsal_runs([_Run("CL-MIX1", "K04", 200, 220)])


def test_results_destination_and_export_name(tmp_path: Path) -> None:
    assert rh.results_destination_ok(tmp_path / "paper1-results" / "rehearsal" / "x", home=tmp_path)
    assert not rh.results_destination_ok(tmp_path / "paper1-results" / "nvidia-campaign-v4-pilot", home=tmp_path)
    assert rh.rehearsal_export_name("nvidia-campaign-v4-pilot.tar.zst") == "nvidia-campaign-v4-pilot-REHEARSAL.tar.zst"


def _prep_module():
    import importlib.util

    path = Path(__file__).resolve().parents[1] / "environment" / "nvidia" / "prepare-operator-inputs.py"
    spec = importlib.util.spec_from_file_location("prep_for_rehearsal_tests", path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def test_cli_init_campaign_rehearsal_from_frozen(tmp_path: Path, capsys) -> None:
    prep = _prep_module()
    pilot = _frozen_pilot(tmp_path)
    before = _tree_hashes(pilot)
    rc = prep.main(["init-campaign", "--campaign", "nvidia-campaign-v4-pilot", "--root", str(tmp_path / "rehearsal"),
                    "--rehearsal", "--from-frozen", str(pilot)])
    assert rc == 0
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert out["rehearsal"] is True
    assert (tmp_path / "rehearsal" / "nvidia-campaign-v4-pilot" / rh.REHEARSAL_MARKER).is_file()
    assert _tree_hashes(pilot) == before


def test_cli_rehearsal_flag_needs_from_frozen_and_stage_refuses_a_rehearsal(tmp_path: Path, capsys) -> None:
    prep = _prep_module()
    assert prep.main(["init-campaign", "--campaign", "nvidia-campaign-v4-pilot", "--root", str(tmp_path),
                      "--rehearsal"]) == 2
    pilot = _frozen_pilot(tmp_path)
    assert prep.main(["init-campaign", "--campaign", "nvidia-campaign-v4-pilot", "--root", str(tmp_path / "rehearsal"),
                      "--rehearsal", "--from-frozen", str(pilot)]) == 0
    capsys.readouterr()
    rc = prep.main(["stage", "--campaign", "nvidia-campaign-v4-pilot", "--root", str(tmp_path / "rehearsal"),
                    "--scope", "qualify", "--release", str(tmp_path / "release.json"),
                    "--max-seconds", "60", "--max-usd", "1", "--output-dir", str(tmp_path / "out")])
    assert rc == 2
    assert "REHEARSAL_STAGE_REFUSED" in capsys.readouterr().out


def test_override_ban_is_decided_by_the_marker_and_flag_for_the_same_pilot_id(tmp_path: Path) -> None:
    """The rehearsal keeps the pilot id, so the exemption cannot depend on the id: same id, same
    overrides; the rehearsal copy (marker + flag) is allowed, the real pilot is refused."""
    cfg = {"completion_target_override": 20, "attempt_budget_override": 22}
    real = tmp_path / "campaigns" / "nvidia-campaign-v4-pilot"
    real.mkdir(parents=True)
    with pytest.raises(rh.RehearsalError, match="TARGET_OVERRIDE_IN_REAL_CAMPAIGN"):
        rh.rehearsal_state(real, cfg, rehearsal_root=tmp_path / "rehearsal")
    reh = tmp_path / "rehearsal" / "nvidia-campaign-v4-pilot"
    reh.mkdir(parents=True)
    (reh / rh.REHEARSAL_MARKER).write_text("x")
    assert rh.rehearsal_state(reh, {**cfg, "rehearsal": True}, rehearsal_root=tmp_path / "rehearsal") is True
    # a marker without the flag (or the flag without the marker) is not a rehearsal: refused
    with pytest.raises(rh.RehearsalError, match="STATE_MISMATCH"):
        rh.rehearsal_state(reh, cfg, rehearsal_root=tmp_path / "rehearsal")


# --- run-limits record L7 (signed 2026-11-25): the rehearsal includes the extremes -------------------

_CAPS = {"main7b": 3.0, "external3b": 6.0}  # the lambda caps of the Task 4 timeout tests
_HOURLY_USD = 2.19  # the A100 SXM rate of rental 1 (docs/evidence/stage-c-rehearsal-2026-11-24)
_SERVER_START_S = 60.0  # per server (re)start; the A100 fixture's vLLM start-up took 38.2 s and 38.8 s


def _pilot_plan():
    """The v4 pilot runs in collect order, with the frozen warm-up timeouts of the Task 4 tests
    (P05 ``t_hat`` 6.394 s, every other client-driven cell 0.5 s), applied as collect applies them."""
    from dataclasses import replace

    from paper1.nvidia_campaign import build_macroblock_schedule
    from paper1.nvidia_contract import expand_runs, load_campaign
    from paper1.nvidia_feasibility import compute_warmup_timeouts
    from tests.operator_workflow_fixtures import REPO_ROOT
    from tests.test_nvidia_warmup_timeouts import GPU, _dev_prior

    toml = REPO_ROOT / "configs" / "nvidia-campaign-v4-pilot.toml"
    ordered = build_macroblock_schedule(expand_runs(load_campaign(toml)), lambda_cap_by_model=_CAPS)
    frozen = compute_warmup_timeouts(ordered, timing_prior=_dev_prior(toml), lambda_cap_by_model=_CAPS, gpu_name=GPU)
    ordered = [replace(r, warmup_timeout_s=frozen[r.run_id]["timeout_s"]) for r in ordered]
    return ordered, frozen


def _expected_warmup(frozen) -> dict[str, float]:
    return {rid: float(e["expected_warmup_s"]) for rid, e in frozen.items()}


def _cells(runs) -> list[tuple[str, str, str]]:
    return [(str(r.model_id), str(r.stage), str(r.cell_id)) for r in runs]


def test_rehearsal_adds_slowest_cell_per_family() -> None:
    ordered, frozen = _pilot_plan()
    chosen = rh.select_rehearsal_runs(ordered, expected_warmup_s=_expected_warmup(frozen))
    # by the signed run-limits record L7 (2026-11-25): today's 4 cells, then the slowest cell of each
    # stage family (stage up to its first "-", plus the model) that is not already one of them.
    assert sorted(_cells(chosen)) == sorted([
        ("main7b", "OPEN-DEV", "RHO092"),
        ("main7b", "OPEN-DEV-NOSAMPLER", "RHO092"),
        ("main7b", "PILOT-E6", "BURST075"),
        ("external3b", "CL-MIX1-3B", "K04"),
        ("main7b", "E1", "P05"),  # E1/main7b: 639.4 s expected warm-up
        ("main7b", "CL-MIX1", "K01"),  # CL/main7b: sequential K01, 50 s
        ("main7b", "OPEN-DEV", "RHO040"),  # OPEN/main7b: 100 / (0.40 x 3.0) = 83.3 s
        ("external3b", "OPEN-DEV-3B", "RHO075"),  # OPEN/external3b: its only cell
    ])
    assert len({r.run_id for r in chosen}) == len(chosen) == 8  # by the signed run-limits record L7 (2026-11-25)
    by_id = {r.run_id: r for r in ordered}
    for run in chosen:
        signed = by_id[run.run_id]
        assert run.completion_target == rh.rehearsal_target(signed.completion_target)
        assert run.completion_target <= run.attempt_budget <= signed.attempt_budget
        assert run.warmup_timeout_s == frozen[run.run_id]["timeout_s"]  # the frozen timeout is kept
    # Ties between seeds go to the first run in collect order.
    p05 = next(r for r in chosen if r.cell_id == "P05")
    assert p05.run_id == next(r.run_id for r in ordered if r.cell_id == "P05")


def test_rehearsal_order_has_both_model_switches() -> None:
    ordered, frozen = _pilot_plan()
    chosen = rh.select_rehearsal_runs(ordered, expected_warmup_s=_expected_warmup(frozen))
    # Today's 4 runs keep their order at the front.
    assert [(r.stage, r.cell_id) for r in chosen[:4]] == list(rh.REHEARSAL_CELLS)
    models = [str(r.model_id) for r in chosen]
    switches = {(models[i - 1], models[i]): i for i in range(1, len(models)) if models[i - 1] != models[i]}
    # by the signed run-limits record L7 (2026-11-25): both switches of the collect order, each after an
    # earlier run of the same (single) collect process.
    assert set(switches) == {("main7b", "external3b"), ("external3b", "main7b")}
    assert all(i >= 1 for i in switches.values())
    assert switches[("main7b", "external3b")] < switches[("external3b", "main7b")]
    # The collect order itself has both switches (what the rehearsal must cover).
    plan_models = [str(r.model_id) for r in ordered]
    plan_switches = {(a, b) for a, b in itertools.pairwise(plan_models) if a != b}
    assert plan_switches == set(switches)


def test_old_freeze_keeps_four_runs() -> None:
    """A freeze without ``warmup_timeouts`` (no timing prior) keeps today's rehearsal: 4 runs."""
    ordered, _frozen = _pilot_plan()
    by_id = {r.run_id: r for r in ordered}
    for chosen in (rh.select_rehearsal_runs(ordered), rh.select_rehearsal_runs(ordered, expected_warmup_s=None)):
        assert [(r.stage, r.cell_id) for r in chosen] == list(rh.REHEARSAL_CELLS)
        assert [r.run_id for r in chosen] == [
            next(o.run_id for o in ordered if (o.stage, o.cell_id) == cell) for cell in rh.REHEARSAL_CELLS
        ]
        assert all(r.completion_target == rh.rehearsal_target(by_id[r.run_id].completion_target) for r in chosen)


def test_rehearsal_refuses_a_run_without_expected_warmup() -> None:
    ordered, frozen = _pilot_plan()
    partial = _expected_warmup(frozen)
    partial.pop(next(r.run_id for r in ordered if r.cell_id == "P05"))
    with pytest.raises(rh.RehearsalError, match="REHEARSAL_EXPECTED_WARMUP_MISSING"):
        rh.select_rehearsal_runs(ordered, expected_warmup_s=partial)


def _expected_rehearsal_seconds(chosen, frozen) -> float:
    """Run-limits record L8.1: the expected time of the rehearsal of ``chosen`` (in order).

    Per run: the frozen expected warm-up (fallback for a run without a frozen entry: half its nominal
    timeout), plus the reduced measurement (closed loop and sequential: completion target x t_hat / c;
    open loop: the reduced attempt budget / lambda, lambda = rho x lambda_cap, as every arrival may be
    sent), plus the frozen expected drain, plus ``_SERVER_START_S`` for each server start (the first run
    and every change of (model, seed), as the campaign runner restarts on each).
    """
    total, block = 0.0, None
    for run in chosen:
        entry = frozen.get(run.run_id)
        c = int(run.client_concurrency or 1)
        if entry is None:
            warmup = run.warmup_timeout_s / 2.0
            t_hat = warmup * c / run.warmup_min
            drain = t_hat
        else:
            warmup, t_hat, drain = entry["expected_warmup_s"], entry["t_hat_s"], entry["expected_drain_s"]
        if run.arrival_mode.value in {"SEQUENTIAL", "CLOSED_LOOP"}:
            measure = run.completion_target * t_hat / c
        else:
            measure = run.attempt_budget / (float(run.rho_nominal) * _CAPS[run.model_id])
        start = _SERVER_START_S if (run.model_id, run.replicate_seed) != block else 0.0
        block = (run.model_id, run.replicate_seed)
        total += warmup + measure + drain + start
    return total


def test_rehearsal_cap_covers_expected_time_with_margin() -> None:
    ordered, frozen = _pilot_plan()
    chosen = rh.select_rehearsal_runs(ordered, expected_warmup_s=_expected_warmup(frozen))
    expected_s = _expected_rehearsal_seconds(chosen, frozen)
    cap_s = math.ceil(1.5 * expected_s / 300.0) * 300.0
    cap_usd = math.ceil(cap_s * _HOURLY_USD / 3600.0 / 0.5) * 0.5
    assert rh.REHEARSAL_MAX_SECONDS == cap_s  # by the signed run-limits record L8 (2026-11-25), L8.1 sizing
    assert rh.REHEARSAL_MAX_USD == cap_usd  # by the signed run-limits record L8 (2026-11-25), L8.1 sizing
    assert rh.REHEARSAL_MAX_SECONDS >= 1.5 * expected_s
    assert rh.REHEARSAL_MAX_USD >= 1.5 * expected_s * _HOURLY_USD / 3600.0
