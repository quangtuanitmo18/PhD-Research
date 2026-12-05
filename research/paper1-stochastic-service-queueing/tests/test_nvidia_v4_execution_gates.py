"""Spec v4 S6 step 5b: campaign v4 execution gates in estimate / freeze / collect.

They only refuse. Order (e) of the sample-size record 2026-12-04 §6A.1 (replacing order A of
2026-11-15): every calibration precedes the one FINAL scenario freeze, which precedes every FINAL
run; the model freezes are not an input of the v4 FINAL scenario freeze (C1, C2, C4).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from paper1 import nvidia_commands as cmds
from paper1.nvidia_commands import campaign_main
from paper1.nvidia_contract import expand_runs, load_campaign
from paper1.nvidia_evidence import resolve_final_model_freeze_paths

CONFIGS = Path(__file__).resolve().parents[1] / "configs"
V4_FINAL = "nvidia-campaign-v4-final"
V3_FINAL = "nvidia-campaign-v3-final"


def _dir(tmp_path: Path, campaign_id: str) -> Path:
    path = tmp_path / campaign_id
    (path / "manifest").mkdir(parents=True)
    (path / "qualification").mkdir()
    return path


def test_v4_is_recognised_by_id_or_by_schema() -> None:
    assert cmds.is_v4_campaign("nvidia-campaign-v4-final")
    assert cmds.is_v4_campaign("nvidia-campaign-v4-dev-3b")
    assert not cmds.is_v4_campaign("nvidia-campaign-v3-final")
    assert not cmds.is_v4_campaign("p1-nv-20261019T180000Z-live")
    assert cmds.is_v4_campaign("renamed-directory", SimpleNamespace(schema_version="1.3.0"))
    assert not cmds.is_v4_campaign("renamed-directory", SimpleNamespace(schema_version="1.2.0"))


def test_estimate_refuses_once_the_scenario_freeze_exists(tmp_path: Path, capsys) -> None:
    camp = _dir(tmp_path, V4_FINAL)
    assert cmds.v4_estimate_refusal(camp, V4_FINAL) is None
    (camp / "qualification" / "scenario-freeze.json").write_text("{}", encoding="utf-8")
    assert "estimate refused" in cmds.v4_estimate_refusal(camp, V4_FINAL)
    before = {p.relative_to(camp).as_posix(): p.read_bytes() for p in camp.rglob("*") if p.is_file()}
    assert campaign_main(["estimate", "--campaign", V4_FINAL, "--root", str(tmp_path)]) == 2
    assert "estimate refused: qualification/scenario-freeze.json exists" in capsys.readouterr().err
    assert {p.relative_to(camp).as_posix(): p.read_bytes() for p in camp.rglob("*") if p.is_file()} == before
    # earlier campaigns are not gated by this rule
    old = _dir(tmp_path, V3_FINAL)
    (old / "qualification" / "scenario-freeze.json").write_text("{}", encoding="utf-8")
    assert cmds.v4_estimate_refusal(old, V3_FINAL) is None


def test_freeze_refuses_once_a_final_run_artifact_exists(tmp_path: Path, capsys) -> None:
    camp = _dir(tmp_path, V4_FINAL)
    approvals = tmp_path / "approvals.json"
    approvals.write_text(json.dumps({"operator_cost_approved": True, "manifest_sha256": "0" * 64}), encoding="utf-8")
    assert cmds.v4_freeze_refusal(camp, V4_FINAL) is None
    (camp / "sealed-final").mkdir()  # the runner creates the empty directory before any run
    (camp / "sealed-final" / "run-a").mkdir()
    assert cmds.v4_freeze_refusal(camp, V4_FINAL) is None  # empty directories are not artifacts
    (camp / "sealed-final" / "run-a" / "bundle.json").write_text("{}", encoding="utf-8")
    assert "sealed-final/run-a/bundle.json" in cmds.v4_freeze_refusal(camp, V4_FINAL)
    code = campaign_main(["freeze", "--campaign", V4_FINAL, "--root", str(tmp_path), "--approvals", str(approvals)])
    assert code == 2
    assert "freeze refused: FINAL run artifacts exist under sealed-final/" in capsys.readouterr().err
    assert not (camp / "qualification" / "scenario-freeze.json").exists()
    assert not (camp / "manifest" / "main-manifest.json").exists()
    old = _dir(tmp_path, V3_FINAL)
    (old / "sealed-final").mkdir()
    (old / "sealed-final" / "x.json").write_text("{}", encoding="utf-8")
    assert cmds.v4_freeze_refusal(old, V3_FINAL) is None


def test_gate_i_provisional_config_is_refused_and_signed_record_lives_in_the_campaign_dir(tmp_path: Path) -> None:
    import shutil
    import tomllib

    from paper1 import nvidia_contract as nc

    camp = _dir(tmp_path, V4_FINAL)
    # the committed final config is SIGNED (sample-size record 2026-12-04 §2); the PROVISIONAL
    # variant has no record and E3 at the floors with the six FINAL seeds
    raw = tomllib.loads((CONFIGS / f"{V4_FINAL}.toml").read_text(encoding="utf-8"))
    raw["final_sample_size"] = {"status": "PROVISIONAL"}
    for cell in raw["cells"]:
        if cell["stage"] == "E3":
            cell["completion_target"] = nc.V4_E3_FLOORS[cell["cell_id"]]
            cell["attempt_budget"] = nc.attempt_budget_for(cell["completion_target"])
            cell["seed_splits"] = {str(seed): "FINAL" for seed in nc.V4_FINAL_SEEDS}
    cfg = nc._parse_config(raw)
    msg = cmds.v4_final_config_refusal(camp, V4_FINAL, cfg)
    assert msg.startswith("collect refused: FINAL runs cannot start from a PROVISIONAL config")
    assert cmds.v4_final_config_refusal(camp, V4_FINAL, None) is None  # hook-supplied runs: no config
    dev = load_campaign(CONFIGS / "nvidia-campaign-v4-dev.toml")
    assert cmds.v4_final_config_refusal(_dir(tmp_path, "nvidia-campaign-v4-dev"), "nvidia-campaign-v4-dev", dev) is None
    v3 = load_campaign(CONFIGS / f"{V3_FINAL}.toml")
    assert cmds.v4_final_config_refusal(_dir(tmp_path, V3_FINAL), V3_FINAL, v3) is None

    record = camp / "manifest" / "e3-final-sizes.json"
    shutil.copy(CONFIGS / "nvidia-campaign-v4-e3-final-sizes.json", record)
    signed = load_campaign(CONFIGS / f"{V4_FINAL}.toml")
    assert cmds.v4_final_config_refusal(camp, V4_FINAL, signed) is None
    record.unlink()
    assert cmds.v4_final_config_refusal(camp, V4_FINAL, signed).startswith("collect refused:")


def test_gate_ii_e5_runs_need_the_sealed_3b_receipt(tmp_path: Path) -> None:
    camp = _dir(tmp_path, V4_FINAL)
    runs = expand_runs(load_campaign(CONFIGS / f"{V4_FINAL}.toml"))
    e3_only = [r for r in runs if r.stage == "E3"]
    receipt = camp / "manifest" / "frozen-models-external3b" / "freeze-receipt.json"
    receipt.parent.mkdir()
    receipt.write_text('{"model": "external3b"}', encoding="utf-8")
    digest = hashlib.sha256(receipt.read_bytes()).hexdigest()
    rt = {"model_freeze_receipt_path_external3b": "manifest/frozen-models-external3b/freeze-receipt.json"}
    sealed = {"model_freeze_receipt_sha256_external3b": digest}

    assert cmds.v4_e5_receipt_refusal(camp, V4_FINAL, None, e3_only, {}, {}, {}) is None  # no E5 run
    assert cmds.v4_e5_receipt_refusal(camp, V4_FINAL, None, runs, {}, rt, sealed) is None

    unsealed = cmds.v4_e5_receipt_refusal(camp, V4_FINAL, None, runs, {}, rt, {})
    assert "does not seal model_freeze_receipt_sha256_external3b" in unsealed
    assert "nvidia-campaign-v4-final-external3b-E5-MIX040-NATURAL_EOS-seed11" in unsealed
    no_path = cmds.v4_e5_receipt_refusal(camp, V4_FINAL, None, runs, {}, {}, sealed)
    assert no_path.startswith("collect refused:") and "needs the 3B freeze receipt" in no_path
    wrong = cmds.v4_e5_receipt_refusal(camp, V4_FINAL, None, runs, {}, rt, {**sealed, "model_freeze_receipt_sha256_external3b": "0" * 64})
    assert "3B freeze receipt SHA-256" in wrong
    outside = cmds.v4_e5_receipt_refusal(camp, V4_FINAL, None, runs, {}, {"model_freeze_receipt_path_external3b": "../x.json"}, sealed)
    assert outside.startswith("collect refused:")
    receipt.write_text('{"model": "edited"}', encoding="utf-8")
    assert "3B freeze receipt SHA-256" in cmds.v4_e5_receipt_refusal(camp, V4_FINAL, None, runs, {}, rt, sealed)
    # v3 E5 runs are not gated
    v3_runs = expand_runs(load_campaign(CONFIGS / f"{V3_FINAL}.toml"))
    assert cmds.v4_e5_receipt_refusal(_dir(tmp_path, V3_FINAL), V3_FINAL, None, v3_runs, {}, {}, {}) is None


def test_v4_final_never_resolves_a_model_freeze_bundle(tmp_path: Path, monkeypatch) -> None:
    """Sample-size record 2026-12-04 §6A.1 C1, C12: the v4 FINAL candidate manifest resolves no
    model-freeze bundle; the resolver itself (still used by v2/v3 FINAL) keeps its behaviour."""
    from tests.test_nvidia_v4_freeze_estimate_e2e import SKEL_FINAL, _seat_v4_final, _Seeded

    seeded = _Seeded(tmp_path / "seeded")
    final_dir, final_toml = _seat_v4_final(seeded)

    def boom(*_a, **_k):
        raise AssertionError("model freeze resolved for a v4 FINAL freeze")

    with monkeypatch.context() as patch:
        patch.setattr("paper1.nvidia_evidence.resolve_final_model_freeze_paths", boom)
        manifest, _freeze, _ = cmds.prepare_candidate_main_manifest(
            final_dir, campaign_id=V4_FINAL, max_seconds=3600.0, max_usd=25.0, hourly_rate_usd=1.99,
            runtime_hooks={"campaign_config_path": str(final_toml), "skeletons": SKEL_FINAL},
        )
    assert manifest["contract_mode"] == "FINAL" and "model_freeze_receipt_sha256" not in manifest

    camp = _dir(tmp_path, V4_FINAL)
    sibling = tmp_path / "nvidia-campaign-v2-dev" / "manifest" / "frozen-models-main7b"
    sibling.mkdir(parents=True)
    (sibling / "manifest.json").write_text("{}", encoding="utf-8")
    (sibling / "freeze-receipt.json").write_text("{}", encoding="utf-8")
    own = camp / "manifest" / "frozen-models-main7b"
    assert resolve_final_model_freeze_paths(camp)[0] == sibling / "manifest.json"  # earlier behaviour
    strict = resolve_final_model_freeze_paths(camp, allow_sibling_fallback=False)
    assert strict == (own / "manifest.json", own / "freeze-receipt.json")
    assert not strict[0].exists()  # nothing is picked up silently; verification will fail on it
    explicit = resolve_final_model_freeze_paths(
        camp, {"frozen_model_bundle_dir": str(tmp_path / "bundle")}, allow_sibling_fallback=False
    )
    assert explicit[0] == tmp_path / "bundle" / "manifest.json"


def test_skeleton_loader_refuses_to_guess_stage_and_load_of_a_v4_run(tmp_path: Path) -> None:
    workloads = tmp_path / "workloads"
    workloads.mkdir()
    e6 = "nvidia-campaign-v4-final-main7b-E6-BURST075-NATURAL_EOS-seed11"
    rows = [{"run_id": e6, "attempt_index": i, "integrated_intensity_draw": float(i + 1)} for i in range(3)]
    (workloads / "measurement-open-skeleton.jsonl").write_text(
        "".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="must come from campaign.json"):
        cmds.load_open_loop_skeletons_from_workload(tmp_path, as_records=False)
