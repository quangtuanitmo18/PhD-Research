"""Spec v4 S6: the freeze and estimate commands driven on seeded campaign directories
(review of 2026-11-15: changes on the execution path are tested through the commands).

No GPU and no workload assets: qualification and calibration files are seeded by the existing
operator-workflow fixture, re-seated on a campaign v4 directory.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from paper1 import nvidia_calibration as cal
from paper1 import nvidia_commands as cmds
from paper1.nvidia_evidence import build_stage_manifest
from tests.operator_workflow_fixtures import REPO_ROOT, OperatorWorkflowFixture

DEV = "nvidia-campaign-v4-dev"
DEV_3B = "nvidia-campaign-v4-dev-3b"
MAIN = "nvidia-campaign-v4-main"
THREE_B_FILES = (
    "capacity-external3b.json", "deadline-cal-external3b.json", "capacity-workload-external3b.json",
)
SKEL_7B = [{"run_id": f"{DEV}-main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed11", "model_id": "main7b",
            "stage": "OPEN-DEV", "rho_nominal": 0.40, "unit_arrival_offsets_s": [0.5, 1.5, 3.0],
            "skeleton_sha256": "a" * 64}]
SKEL_3B = [{"run_id": f"{DEV_3B}-external3b-OPEN-DEV-3B-RHO075-NATURAL_EOS-seed11", "model_id": "external3b",
            "stage": "OPEN-DEV-3B", "rho_nominal": 0.75, "unit_arrival_offsets_s": [0.5, 1.5, 3.0],
            "skeleton_sha256": "b" * 64}]


class _Seeded:
    """Seed <root>/<campaign_id> with qualification and calibration files for a given config."""

    def __init__(self, tmp_path: Path) -> None:
        self.tmp = tmp_path
        self.fix = OperatorWorkflowFixture(tmp_path)
        self.template = self.fix.campaign  # holds the preflight report
        self.root = self.fix.root

    def seat(self, campaign_id: str, *, config: str | None = None, drop_3b: bool = False) -> tuple[Path, Path]:
        toml = REPO_ROOT / "configs" / f"{config or campaign_id}.toml"
        target = self.root / campaign_id
        shutil.copytree(self.template, target)
        self.fix.campaign_id, self.fix.campaign = campaign_id, target
        self.fix.config_sha256 = hashlib.sha256(toml.read_bytes()).hexdigest()
        self.fix.seed_qualification_and_calibration()
        (target / "manifest" / "runtime-config.json").write_text("{}", encoding="utf-8")
        # CAP-CAL decision C7: a campaign v4 freeze binds the workload evidence of every model.
        for model in ("main7b", "external3b"):
            (target / "qualification" / f"capacity-workload-{model}.json").write_text(
                json.dumps({"schema_version": "paper1-cap-cal-evidence-v2", "model_id": model}),
                encoding="utf-8",
            )
        if drop_3b:
            for name in THREE_B_FILES:
                (target / "qualification" / name).unlink()
        return target, toml

    def candidate(self, campaign_dir: Path, toml: Path, skeletons: list) -> dict:
        manifest, _freeze, _ = cmds.prepare_candidate_main_manifest(
            campaign_dir, campaign_id=campaign_dir.name, max_seconds=3600.0, max_usd=25.0,
            runtime_hooks={"campaign_config_path": str(toml), "skeletons": skeletons}, persist_schedules=False,
            hourly_rate_usd=1.99,  # note D4: the same rate the approvals declare
        )
        return manifest

    def freeze(self, campaign_dir: Path, toml: Path, skeletons: list, manifest_sha256: str, tag: str) -> int:
        approvals = self.tmp / f"approvals-{tag}.json"
        approvals.write_text(json.dumps({
            "schema_version": "paper1-nvidia-approvals-v2", "campaign_id": campaign_dir.name,
            "manifest_sha256": manifest_sha256, "operator_cost_approved": True,
            "researcher_approval": "sig-r", "supervisor_approval": "sig-s",
            "max_seconds": 3600.0, "max_usd": 25.0,
            "hourly_rate_usd": 1.99,  # fixture: the rate the code used to assume (note D4 needs a declared one)
        }), encoding="utf-8")
        return cmds.campaign_main(
            ["freeze", "--campaign", campaign_dir.name, "--root", str(self.root), "--approvals", str(approvals)],
            runtime_hooks={"campaign_config_path": str(toml), "skeletons": skeletons},
        )


def _tree(directory: Path) -> dict[str, str]:
    return {p.relative_to(directory).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(directory.rglob("*")) if p.is_file()}


@pytest.fixture
def seeded(tmp_path: Path) -> _Seeded:
    return _Seeded(tmp_path)


def test_freeze_stores_quantile_labels_for_schema_1_3_0_only(seeded: _Seeded, monkeypatch) -> None:
    seen: list[object] = []
    original = cal.freeze_rates_and_deadlines

    def spy(**kwargs):
        seen.append(kwargs.get("include_deadline_quantiles"))
        return original(**kwargs)

    monkeypatch.setattr(cal, "freeze_rates_and_deadlines", spy)
    v4_dir, v4_toml = seeded.seat(DEV)
    manifest = seeded.candidate(v4_dir, v4_toml, SKEL_7B)
    assert seen == [True]
    labels = manifest["scenario_freeze"]["deadline_quantiles_ms"]
    assert set(labels) == {"main7b", "external3b"}
    assert set(labels["main7b"]) == {"q0.50", "q0.90", "q0.95", "2xq0.95"}
    assert labels["main7b"]["q0.90"] in manifest["scenario_freeze"]["deadline_grids_ms"]["main7b"]

    v3_dir, v3_toml = seeded.seat("nvidia-campaign-v3-dev")
    v3_skel = [{**SKEL_7B[0], "run_id": "nvidia-campaign-v3-dev-main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed11"}]
    v3_manifest = seeded.candidate(v3_dir, v3_toml, v3_skel)
    assert seen == [True, False]
    assert "deadline_quantiles_ms" not in v3_manifest["scenario_freeze"]


def test_a_later_freeze_never_rewrites_an_existing_7b_freeze(seeded: _Seeded) -> None:
    """Q7 invariant: freezing the 3B calibration campaign, re-running freeze, or adding 3B
    calibration files afterwards leaves every file of the 7B freeze byte-identical."""
    d7, t7 = seeded.seat(DEV, drop_3b=True)
    sha7 = str(seeded.candidate(d7, t7, SKEL_7B)["manifest_sha256"])
    assert seeded.freeze(d7, t7, SKEL_7B, sha7, "a") == 0
    frozen = _tree(d7)
    for name in ("qualification/scenario-freeze.json", "manifest/main-manifest.json", "main.json",
                 "manifest/approvals.json"):
        assert name in frozen
    scenario = json.loads((d7 / "qualification" / "scenario-freeze.json").read_text(encoding="utf-8"))
    assert sorted(scenario["capacities_rps"]) == ["main7b"]

    # 1. the 3B calibration campaign freezes in its own directory
    d3, t3 = seeded.seat(DEV_3B)
    sha3 = str(seeded.candidate(d3, t3, SKEL_3B)["manifest_sha256"])
    assert seeded.freeze(d3, t3, SKEL_3B, sha3, "b") == 0
    assert _tree(d7) == frozen
    scenario_3b = json.loads((d3 / "qualification" / "scenario-freeze.json").read_text(encoding="utf-8"))
    assert sorted(scenario_3b["capacities_rps"]) == ["external3b", "main7b"]
    assert scenario_3b["capacities_rps"]["main7b"] == scenario["capacities_rps"]["main7b"]

    # 2. the same freeze again is a no-op
    assert seeded.freeze(d7, t7, SKEL_7B, sha7, "c") == 0
    assert _tree(d7) == frozen

    # 3. 3B calibration files appear in the 7B directory afterwards: freeze refuses, nothing changes
    side, side_toml = seeded.seat("side-directory", config=DEV)  # 3B files that match the 7B config
    for name in THREE_B_FILES:
        shutil.copy(side / "qualification" / name, d7 / "qualification" / name)
    both = seeded.candidate(d7, t7, SKEL_7B)
    assert sorted(both["scenario_freeze"]["capacities_rps"]) == ["external3b", "main7b"]
    assert both["manifest_sha256"] != sha7
    assert seeded.freeze(d7, t7, SKEL_7B, str(both["manifest_sha256"]), "d") == 2
    after = _tree(d7)
    assert {k: v for k, v in after.items() if k not in {f"qualification/{n}" for n in THREE_B_FILES}} == frozen
    assert side_toml == t7


def test_estimate_refuses_a_campaign_v4_with_final_runs(seeded: _Seeded, capsys) -> None:
    """CAP-CAL decision C4 (2026-11-15): FINAL uses the DEV calibration and is never calibrated,
    so ``estimate`` refuses the FINAL and the union configs and rewrites no calibration file.

    This replaces the earlier test that drove ``estimate`` on the union config to check that a
    GAMMA_RENEWAL run is not counted as closed loop in the ETA: with C4 that path is not reachable
    for a campaign v4 (GAMMA_RENEWAL exists only in FINAL).
    """

    class _Unused:
        def measure_closed_loop_r0(self) -> float:
            raise AssertionError("no calibration may start")

    for campaign_id in (MAIN, "nvidia-campaign-v4-final"):
        campaign_dir, toml = seeded.seat(campaign_id)
        stage = build_stage_manifest(
            campaign_id=campaign_id, stage_scope="estimate", source_sha256=seeded.fix.source_sha256,
            config_sha256=seeded.fix.config_sha256, runtime_sha256=seeded.fix.runtime_sha256,
            max_seconds=3600.0, max_usd=15.0,
        )
        auth = seeded.tmp / f"estimate-authorisation-{campaign_id}.json"
        from tests.v4_installed_vllm_fixture import write_stage_authorization

        write_stage_authorization(campaign_dir, stage, auth)  # the operator's step, before estimate
        before = _tree(campaign_dir)
        code = cmds.campaign_main(
            ["estimate", "--campaign", campaign_id, "--root", str(seeded.root), "--authorization", str(auth)],
            runtime_hooks={"capacity_runners": {"main7b": _Unused(), "external3b": _Unused()},
                           "skeletons": [], "campaign_config_path": str(toml)},
        )
        assert code == 2
        assert "has FINAL runs; FINAL uses the DEV calibration" in capsys.readouterr().err
        after = _tree(campaign_dir)
        assert {k: v for k, v in after.items() if "watchdog" not in k and "budget" not in k} == {
            k: v for k, v in before.items() if "watchdog" not in k and "budget" not in k
        }
