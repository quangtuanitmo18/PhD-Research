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


def test_a_plan_without_the_four_pilot_cells_rehearses_the_first_run_of_each_family() -> None:
    """Reviewer round-20 ruling C.0 (a) point 1 (2026-12-15) replaces the REHEARSAL_CELL_MISSING refusal: a plan that
    lacks the four pilot cells rehearses the first run in plan order of each stage family."""
    runs = [_Run("CL-MIX1", "K04", 200, 220, "cl-0"), _Run("CL-MIX1", "K01", 200, 220, "cl-1"),
            _Run("OPEN-DEV", "RHO092", 200, 220, "open-0")]
    assert rh.rehearsal_rule(runs) == "FAMILY_FIRST"
    chosen = rh.select_rehearsal_runs(runs)
    assert [r.run_id for r in chosen] == ["cl-0", "open-0"]  # by the reviewer round-20 ruling C.0 (a) (2026-12-15)
    assert all(r.completion_target == 20 and r.attempt_budget == 22 for r in chosen)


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


_RENTAL1_PRIOR = Path(__file__).resolve().parent / "data" / "rental1-timing-prior.json"
_PRE_L8_CAP = (2700.0, 2.0)  # amendment §9.4 of 2026-11-20: the floor of ruling R20


def _rental1_prior_at_a1_cap() -> dict:
    """The rental-1 prior with only the cap field of its MIX1 workload cells rewritten to [1024].

    # by the signed uniform-cap amendment A1 (2026-11-25) (ruling P5): the unmodified prior is refused for the MIX1 cells
    (PRIOR_OUTPUT_CAP_MISMATCH, tests/test_nvidia_warmup_timeouts.py); this keeps the computation coverage
    with the rental-1 latencies. E1 cells keep their caps.
    """
    prior = json.loads(_RENTAL1_PRIOR.read_text(encoding="utf-8"))
    for cell in prior["cells"].values():
        if isinstance(cell["output_max_tokens"], list):
            cell["output_max_tokens"] = [1024]
    # by the signed uniform-cap amendment A4 (2026-11-25): E1 P05 now runs at 1024; rental 1 measured it at 512. Only the cap field is rewritten.
    prior["cells"]["main7b/E1/P05"]["output_max_tokens"] = 1024
    return prior


def _half_nominal_entry(run) -> dict:
    """The stated fallback for a run with no timing source: half its nominal warm-up timeout as the
    expected warm-up, ``t_hat`` = that x c / warmup_min, drain = ``t_hat``, timeout = nominal."""
    c = int(run.client_concurrency or 1)
    warmup = run.warmup_timeout_s / 2.0
    t_hat = warmup * c / run.warmup_min
    return {"expected_warmup_s": warmup, "timeout_s": run.warmup_timeout_s, "source": "FALLBACK_HALF_NOMINAL",
            "t_hat_s": t_hat, "expected_drain_s": t_hat}


def _rental1_plan():
    """The v4 pilot runs in collect order, with warm-up timeouts computed (Task 4) from the REAL rental-1
    timing prior (``tests/data/rental1-timing-prior.json``, warm-up-derived). The prior has no external3b
    closed-loop cell, so ``CL-MIX1-3B/K04`` has no source (FEASIBILITY_NO_TIMING_SOURCE) and takes
    ``_half_nominal_entry``."""
    from dataclasses import replace

    from paper1.nvidia_campaign import build_macroblock_schedule
    from paper1.nvidia_contract import expand_runs, load_campaign
    from paper1.nvidia_feasibility import compute_warmup_timeouts
    from tests.operator_workflow_fixtures import REPO_ROOT
    from tests.test_nvidia_warmup_timeouts import GPU

    prior = _rental1_prior_at_a1_cap()  # by the signed uniform-cap amendment A1 (2026-11-25)
    toml = REPO_ROOT / "configs" / "nvidia-campaign-v4-pilot.toml"
    ordered = build_macroblock_schedule(expand_runs(load_campaign(toml)), lambda_cap_by_model=_CAPS)
    frozen: dict[str, dict] = {}
    for run in ordered:
        try:
            frozen.update(compute_warmup_timeouts([run], timing_prior=prior, lambda_cap_by_model=_CAPS, gpu_name=GPU))
        except ValueError as exc:
            assert "FEASIBILITY_NO_TIMING_SOURCE" in str(exc)
            frozen[run.run_id] = _half_nominal_entry(run)
    ordered = [replace(r, warmup_timeout_s=frozen[r.run_id]["timeout_s"]) for r in ordered]
    return ordered, frozen


def _run_seconds(run, entry, caps: dict[str, float] | None = None) -> float:
    """Expected warm-up + reduced measurement + expected drain of one reduced rehearsal run.

    Measurement: closed loop and sequential, completion target x t_hat / c; open loop, the reduced
    attempt budget / (rho x lambda_cap), as every arrival may be sent."""
    c = int(run.client_concurrency or 1)
    if run.arrival_mode.value in {"SEQUENTIAL", "CLOSED_LOOP"}:
        measure = run.completion_target * entry["t_hat_s"] / c
    else:
        measure = run.attempt_budget / (float(run.rho_nominal) * (caps or _CAPS)[run.model_id])
    return entry["expected_warmup_s"] + measure + entry["expected_drain_s"]


def _worst_case_rehearsal_seconds(chosen, frozen, caps: dict[str, float] | None = None) -> tuple[float, float]:
    """Run-limits record L8.1 with ruling R20: (expected rehearsal time, worst case).

    Expected: per run ``_run_seconds`` plus ``_SERVER_START_S`` for each server start (the first run and
    every change of (model, seed), as the campaign runner restarts on each). Worst case: expected plus
    one L5 rerun of one selected run, the run that adds the most. A rerun happens only because attempt 1
    used its whole warm-up timeout (final review I4), so attempt 1 counts at ``timeout_s`` plus
    ``WARMUP_WATCHDOG_MARGIN_S`` instead of its expected warm-up, and attempt 2 at its normal expected
    time (``_run_seconds`` plus one ``_SERVER_START_S``)."""
    from paper1.nvidia_campaign import WARMUP_WATCHDOG_MARGIN_S

    total, block = 0.0, None
    for run in chosen:
        start = _SERVER_START_S if (run.model_id, run.replicate_seed) != block else 0.0
        block = (run.model_id, run.replicate_seed)
        total += _run_seconds(run, frozen[run.run_id], caps) + start

    def rerun_cost(run) -> float:
        entry = frozen[run.run_id]
        attempt_1_extra = entry["timeout_s"] + WARMUP_WATCHDOG_MARGIN_S - entry["expected_warmup_s"]
        return attempt_1_extra + _run_seconds(run, entry, caps) + _SERVER_START_S

    return total, total + max(rerun_cost(r) for r in chosen)


def test_rehearsal_cap_covers_expected_time_with_margin() -> None:
    ordered, frozen = _rental1_plan()
    chosen = rh.select_rehearsal_runs(ordered, expected_warmup_s=_expected_warmup(frozen))
    # The real prior selects the same 8 cells as the Task 4 test prior.
    assert sorted(_cells(chosen)) == sorted([
        ("main7b", "OPEN-DEV", "RHO092"), ("main7b", "OPEN-DEV-NOSAMPLER", "RHO092"),
        ("main7b", "PILOT-E6", "BURST075"), ("external3b", "CL-MIX1-3B", "K04"),
        ("main7b", "E1", "P05"), ("main7b", "CL-MIX1", "K01"), ("main7b", "OPEN-DEV", "RHO040"),
        ("external3b", "OPEN-DEV-3B", "RHO075"),
    ])  # by the signed run-limits record L7 (2026-11-25)
    expected_s, worst_s = _worst_case_rehearsal_seconds(chosen, frozen)
    sized_s = math.ceil(1.5 * worst_s / 300.0) * 300.0
    sized_usd = math.ceil(sized_s * _HOURLY_USD / 3600.0 / 0.5) * 0.5
    cap_s, cap_usd = max(_PRE_L8_CAP[0], sized_s), max(_PRE_L8_CAP[1], sized_usd)
    # E1-P05 is the rerun run. Recomputed under the pilot [limits] of B3 (warm-up 1800 s, drain 600 s) and
    # WARMUP_WATCHDOG_MARGIN_S 60 s (was 1948.5 s / 3451.8 s). Sized 1.5 x 4828.5 s -> 7500 s / 5.0 USD;
    # the signed cap (B3: 15600 s / 10 USD; since 2026-12-15 18600 s / 11.5 USD) is above the sized value.
    assert round(expected_s, 1) == 2692.5 and round(worst_s, 1) == 4828.5  # by the signed uniform-cap amendment B3 (2026-11-25)
    assert sized_s == 7500.0 and sized_usd == 5.0  # by the signed uniform-cap amendment B3 (2026-11-25)
    assert rh.REHEARSAL_MAX_SECONDS == 18600.0  # by the signed rehearsal-cap record 2026-12-15 (option b); was 15600.0 (B3)
    assert rh.REHEARSAL_MAX_USD == 11.5  # by the signed rehearsal-cap record 2026-12-15 (option b); was 10.0 (B3)
    assert rh.REHEARSAL_MAX_SECONDS >= cap_s and rh.REHEARSAL_MAX_USD >= cap_usd
    assert rh.REHEARSAL_MAX_SECONDS >= _PRE_L8_CAP[0] and rh.REHEARSAL_MAX_USD >= _PRE_L8_CAP[1]  # never lowered
    assert rh.REHEARSAL_MAX_SECONDS >= 1.5 * worst_s > 1.5 * expected_s
    assert rh.REHEARSAL_MAX_USD >= 1.5 * worst_s * _HOURLY_USD / 3600.0


def test_rental1_prior_has_no_source_for_the_3b_closed_loop_cell() -> None:
    """Final review I1, the known gap: with the real rental-1 prior the pilot freeze refuses
    FEASIBILITY_NO_TIMING_SOURCE for the 3B closed-loop cell (the prior has no external3b closed-loop
    source). Until that decision (operator addendum section 5) is made, the pilot is frozen without a
    prior and its rehearsal runs the 4 base runs (REHEARSAL_L7_NOT_APPLIED)."""
    from paper1.nvidia_campaign import build_macroblock_schedule
    from paper1.nvidia_contract import expand_runs, load_campaign
    from paper1.nvidia_feasibility import compute_warmup_timeouts
    from tests.operator_workflow_fixtures import REPO_ROOT
    from tests.test_nvidia_warmup_timeouts import GPU

    prior = _rental1_prior_at_a1_cap()  # by the signed uniform-cap amendment A1 (2026-11-25)
    toml = REPO_ROOT / "configs" / "nvidia-campaign-v4-pilot.toml"
    ordered = build_macroblock_schedule(expand_runs(load_campaign(toml)), lambda_cap_by_model=_CAPS)
    cl_3b = [r for r in ordered if r.model_id == "external3b" and r.stage == "CL-MIX1-3B" and r.cell_id == "K04"]
    assert len(cl_3b) == 1
    with pytest.raises(ValueError, match="FEASIBILITY_NO_TIMING_SOURCE"):
        compute_warmup_timeouts(ordered, timing_prior=prior, lambda_cap_by_model=_CAPS, gpu_name=GPU)
    with pytest.raises(ValueError, match="FEASIBILITY_NO_TIMING_SOURCE"):
        compute_warmup_timeouts(cl_3b, timing_prior=prior, lambda_cap_by_model=_CAPS, gpu_name=GPU)


# --- reviewer round-20 ruling C.0, option (a) (2026-12-15): the DEV campaign is rehearsed ---------------------------

_PILOT2_PRIOR = Path(__file__).resolve().parent / "data" / "pilot2-timing-prior.json"
# The pilot-2 capacity estimates (qualification/capacity-<model>.json lambda_cap_hat_rps of the pilot-2 export,
# ~/paper1-results/nvidia-campaign-v4-pilot-pilot2/analysis-extract-001; engineering values, read only).
_PILOT2_CAPS = {"main7b": 1.5254128320078224, "external3b": 2.4228144171366797}


def _plan(campaign: str, caps: dict[str, float]):
    from paper1.nvidia_campaign import build_macroblock_schedule
    from paper1.nvidia_contract import expand_runs, load_campaign
    from tests.operator_workflow_fixtures import REPO_ROOT

    toml = REPO_ROOT / "configs" / f"{campaign}.toml"
    return build_macroblock_schedule(expand_runs(load_campaign(toml)), lambda_cap_by_model=caps)


def _dev_plan_with_pilot2_prior():
    """The v4 DEV runs in collect order, warm-up timeouts computed (Task 4) from the pilot-2 timing prior
    (``tests/data/pilot2-timing-prior.json``: the ``timing-prior`` output of the pilot-2 export, SHA-256 e5a7d6b6…;
    pilot-2 run table row 25: "timing prior for DEV") at the pilot-2 lambda caps."""
    from dataclasses import replace

    from paper1.nvidia_feasibility import compute_warmup_timeouts
    from tests.test_nvidia_warmup_timeouts import GPU

    prior = json.loads(_PILOT2_PRIOR.read_text(encoding="utf-8"))
    ordered = _plan("nvidia-campaign-v4-dev", _PILOT2_CAPS)
    frozen = compute_warmup_timeouts(ordered, timing_prior=prior, lambda_cap_by_model=_PILOT2_CAPS, gpu_name=GPU)
    return [replace(r, warmup_timeout_s=frozen[r.run_id]["timeout_s"]) for r in ordered], frozen


def test_v4_dev_rehearsal_takes_the_first_run_of_each_family() -> None:
    """Reproducer of C.0: on the release before the ruling this refused REHEARSAL_CELL_MISSING
    OPEN-DEV-NOSAMPLER/RHO092 (v4-dev, 44 runs)."""
    ordered = _plan("nvidia-campaign-v4-dev", _CAPS)
    assert len(ordered) == 44
    chosen = rh.select_rehearsal_runs(ordered)
    assert rh.rehearsal_rule(ordered) == "FAMILY_FIRST"
    # by the reviewer round-20 ruling C.0 (a) point 1: one run per stage family, the first in plan order
    assert _cells(chosen) == [("main7b", "CL-MIX1", "K16"), ("main7b", "OPEN-DEV", "RHO075"), ("main7b", "E1", "P03")]
    position = {r.run_id: i for i, r in enumerate(ordered)}
    for run in chosen:
        family = [r for r in ordered if rh.stage_family(r) == rh.stage_family(run)]
        assert run.run_id == family[0].run_id
    assert [position[r.run_id] for r in chosen] == sorted(position[r.run_id] for r in chosen)
    by_id = {r.run_id: r for r in ordered}
    assert all(r.completion_target == rh.rehearsal_target(by_id[r.run_id].completion_target) for r in chosen)


def test_v4_dev_rehearsal_adds_the_l7_runs() -> None:
    ordered, frozen = _dev_plan_with_pilot2_prior()
    warm = _expected_warmup(frozen)
    chosen = rh.select_rehearsal_runs(ordered, expected_warmup_s=warm)
    # by the reviewer round-20 ruling C.0 (a) point 1: the first run of each family plus, per family, the run with the
    # longest expected warm-up (L7); DEV is 7B only, so it has no model change
    assert _cells(chosen) == [
        ("main7b", "CL-MIX1", "K16"), ("main7b", "OPEN-DEV", "RHO075"), ("main7b", "E1", "P03"),
        ("main7b", "E1", "P05"), ("main7b", "OPEN-DEV", "RHO020"), ("main7b", "CL-MIX1", "K01-S"),
    ]
    picked = {r.run_id for r in chosen}
    for family in {rh.stage_family(r) for r in ordered}:
        members = [r for r in ordered if rh.stage_family(r) == family]
        top = max(warm[r.run_id] for r in members)
        assert any(warm[r.run_id] == top and r.run_id in picked for r in members), family
    position = {r.run_id: i for i, r in enumerate(ordered)}
    assert [position[r.run_id] for r in chosen] == sorted(position[r.run_id] for r in chosen)  # plan order
    assert all(r.warmup_timeout_s == frozen[r.run_id]["timeout_s"] for r in chosen)


def test_v4_dev_rehearsal_fits_the_signed_cap() -> None:
    """The signed rehearsal-cap record (docs/decisions/2026-12-15-paper1-dev-rehearsal-cap-record.md, option (b),
    signed 2026-12-15), section 1: the DEV set under the pilot-2 prior and caps, by the module-header rule."""
    ordered, frozen = _dev_plan_with_pilot2_prior()
    chosen = rh.select_rehearsal_runs(ordered, expected_warmup_s=_expected_warmup(frozen))
    expected_s, worst_s = _worst_case_rehearsal_seconds(chosen, frozen, _PILOT2_CAPS)
    # by the signed rehearsal-cap record 2026-12-15, section 1 (expected 7 144.9 s, worst 12 336.9 s)
    assert round(expected_s, 1) == 7144.9 and round(worst_s, 1) == 12336.9
    sized_s = math.ceil(1.5 * worst_s / 300.0) * 300.0
    sized_usd = math.ceil(sized_s * _HOURLY_USD / 3600.0 / 0.5) * 0.5
    assert sized_s == 18600.0 and sized_usd == 11.5  # by the signed rehearsal-cap record 2026-12-15, section 2 (b)
    assert rh.REHEARSAL_MAX_SECONDS >= sized_s and rh.REHEARSAL_MAX_USD >= sized_usd
    assert expected_s / rh.REHEARSAL_MAX_SECONDS <= 0.70  # run-limits L6; record section 3 item 1: 0.38


def test_v4_pilot_rehearsal_set_is_unchanged_by_option_a() -> None:
    """Round-20 ruling C.0 (a) point 1: "The pilot set is unchanged" (v4-pilot config, 26 runs -> 4 runs)."""
    ordered = _plan("nvidia-campaign-v4-pilot", _CAPS)
    assert len(ordered) == 26
    assert rh.rehearsal_rule(ordered) == "PILOT_CELLS"
    chosen = rh.select_rehearsal_runs(ordered)
    assert [(r.stage, r.cell_id) for r in chosen] == list(rh.REHEARSAL_CELLS)
    assert len(chosen) == 4


def test_family_first_rehearsal_covers_every_model_change() -> None:
    @dataclass(frozen=True)
    class _MRun:
        stage: str
        cell_id: str
        model_id: str
        run_id: str
        completion_target: int = 200
        attempt_budget: int = 220

    runs = [_MRun("CL-A", "K1", "a", "r0"), _MRun("CL-A", "K2", "a", "r1"), _MRun("OPEN-B", "R1", "b", "r2"),
            _MRun("OPEN-B", "R2", "b", "r3"), _MRun("CL-A", "K3", "a", "r4")]
    warm = {"r0": 10.0, "r1": 50.0, "r2": 10.0, "r3": 10.0, "r4": 10.0}
    chosen = rh.select_rehearsal_runs(runs, expected_warmup_s=warm)
    models = [r.model_id for r in chosen]
    assert {(a, b) for a, b in itertools.pairwise(models) if a != b} == {("a", "b"), ("b", "a")}
    assert [r.run_id for r in chosen] == ["r0", "r1", "r2", "r3", "r4"]


@pytest.mark.parametrize("campaign", ["nvidia-campaign-v4-dev-3b", "nvidia-campaign-v4-final", "nvidia-campaign-v4-main",
                                      "nvidia-campaign-v4-dev-topup", "nvidia-campaign-v4-dev-replacement"])
def test_only_the_pilot_and_dev_are_rehearsed(tmp_path: Path, campaign: str) -> None:
    """Round-20 ruling C.0 (a) point 2: rehearse only DEV (7B); no rehearsal for DEV-3B or FINAL. Refused at init and
    by every command's rehearsal guard (``rehearsal_state``)."""
    src = tmp_path / "campaigns" / campaign
    (src / "manifest").mkdir(parents=True)
    (src / "manifest" / "main-manifest.json").write_text("{}")
    (src / "manifest" / "runtime-config.json").write_text(json.dumps({"campaign_id": campaign}))
    with pytest.raises(rh.RehearsalError, match="REHEARSAL_NOT_FOR_CAMPAIGN"):
        rh.init_rehearsal_from_frozen(src, rehearsal_root=tmp_path / "rehearsal")
    assert not (tmp_path / "rehearsal" / campaign).exists()
    planted = tmp_path / "rehearsal" / campaign
    planted.mkdir(parents=True)
    (planted / rh.REHEARSAL_MARKER).write_text("x")
    with pytest.raises(rh.RehearsalError, match="REHEARSAL_NOT_FOR_CAMPAIGN"):
        rh.rehearsal_state(planted, {"rehearsal": True}, rehearsal_root=tmp_path / "rehearsal")


def test_the_dev_campaign_can_be_rehearsed(tmp_path: Path) -> None:
    dev = tmp_path / "campaigns" / "nvidia-campaign-v4-dev"
    (dev / "manifest").mkdir(parents=True)
    (dev / "manifest" / "main-manifest.json").write_text("{}")
    (dev / "manifest" / "runtime-config.json").write_text(json.dumps({"campaign_id": "nvidia-campaign-v4-dev"}))
    reh = rh.init_rehearsal_from_frozen(dev, rehearsal_root=tmp_path / "rehearsal")
    cfg = json.loads((reh / "manifest" / "runtime-config.json").read_text())
    assert rh.rehearsal_state(reh, cfg, rehearsal_root=tmp_path / "rehearsal") is True


def test_cli_init_campaign_rehearsal_refuses_dev_3b(tmp_path: Path, capsys) -> None:
    prep = _prep_module()
    src = tmp_path / "campaigns" / "nvidia-campaign-v4-dev-3b"
    (src / "manifest").mkdir(parents=True)
    (src / "manifest" / "main-manifest.json").write_text("{}")
    (src / "manifest" / "runtime-config.json").write_text(json.dumps({"campaign_id": "nvidia-campaign-v4-dev-3b"}))
    rc = prep.main(["init-campaign", "--campaign", "nvidia-campaign-v4-dev-3b", "--root", str(tmp_path / "rehearsal"),
                    "--rehearsal", "--from-frozen", str(src)])
    assert rc == 2
    assert "REHEARSAL_NOT_FOR_CAMPAIGN" in capsys.readouterr().out + capsys.readouterr().err
