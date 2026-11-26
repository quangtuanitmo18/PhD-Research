"""Rehearsal campaigns (docs/decisions/2026-11-20-paper1-v4-rehearsal-mode-note.md, §9)."""

from __future__ import annotations

import hashlib
import json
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
