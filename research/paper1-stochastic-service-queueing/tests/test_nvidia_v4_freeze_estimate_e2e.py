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


FINAL = "nvidia-campaign-v4-final"
SKEL_FINAL = [
    {"run_id": f"{FINAL}-main7b-E3-RHO020-NATURAL_EOS-seed11", "model_id": "main7b", "stage": "E3",
     "rho_nominal": 0.20, "unit_arrival_offsets_s": [0.5, 1.5, 3.0], "skeleton_sha256": "c" * 64},
    {"run_id": f"{FINAL}-external3b-E5-MIX040-NATURAL_EOS-seed11", "model_id": "external3b", "stage": "E5",
     "rho_nominal": 0.40, "unit_arrival_offsets_s": [0.5, 1.5, 3.0], "skeleton_sha256": "d" * 64},
]
MODEL_FREEZE_KEYS = (
    "model_freeze_receipt_sha256", "model_freeze_evidence", "model_freeze_receipt_sha256_external3b",
)


def _seat_v4_final(seeded: _Seeded) -> tuple[Path, Path]:
    """A FINAL directory whose two DEV scenario freezes (7B DEV, 3B calibration) are built from
    the same calibration files as its own, copied in and named by its runtime config: the inputs
    of C8 (FINAL freeze equals the DEV calibration), which decision (e) keeps.

    The fixture stamps each campaign's own config digest into its capacity reports, so DEV and
    DEV-3B directories seated separately cannot share one calibration; the DEV freezes are made
    here with ``freeze_rates_and_deadlines`` from the FINAL directory's (verbatim) files.
    """
    final_dir, final_toml = seeded.seat(FINAL)
    qual = final_dir / "qualification"
    caps = {m: cal.capacity_report_from_dict(json.loads((qual / f"capacity-{m}.json").read_text(encoding="utf-8")))
            for m in ("main7b", "external3b")}
    dls = {m: cal.deadline_calibration_from_dict(
        json.loads((qual / f"deadline-cal-{m}.json").read_text(encoding="utf-8"))) for m in ("main7b", "external3b")}
    for name, key, skeletons in (
        ("dev-scenario-freeze.json", cmds.DEV_SCENARIO_FREEZE_PATH_KEY, SKEL_7B),
        ("dev3b-scenario-freeze.json", cmds.DEV3B_SCENARIO_FREEZE_PATH_KEY, SKEL_3B),
    ):
        dev_freeze = cal.freeze_rates_and_deadlines(
            capacities=caps, deadline_calibrations=dls,
            skeletons=[cal.skeleton_schedule_from_dict(s) for s in skeletons],
            operator_cost_approved=True, include_deadline_quantiles=True,
            raw_file_inventory=cmds.v4_capacity_workload_inventory(qual, ("main7b", "external3b")),
        )
        (final_dir / "manifest" / name).write_text(json.dumps(cal.scenario_freeze_to_dict(dev_freeze)), encoding="utf-8")
    (final_dir / "manifest" / "runtime-config.json").write_text(json.dumps({
        cmds.DEV_SCENARIO_FREEZE_PATH_KEY: "manifest/dev-scenario-freeze.json",
        cmds.DEV3B_SCENARIO_FREEZE_PATH_KEY: "manifest/dev3b-scenario-freeze.json",
    }), encoding="utf-8")
    return final_dir, final_toml


def test_v4_final_freeze_needs_no_model_freeze_and_seals_none(seeded: _Seeded, monkeypatch) -> None:
    """Sample-size record 2026-12-04 §6A.1 C1, C4 (decision (e)): the FINAL scenario freeze of a
    campaign v4 resolves no model-freeze bundle and seals no model-freeze receipt (7B or 3B)."""
    final_dir, final_toml = _seat_v4_final(seeded)

    def boom(*_a, **_k):
        raise AssertionError("model freeze resolved for a v4 FINAL freeze")

    monkeypatch.setattr("paper1.nvidia_evidence.resolve_final_model_freeze_paths", boom)
    manifest = seeded.candidate(final_dir, final_toml, SKEL_FINAL)
    assert manifest["contract_mode"] == "FINAL"
    for key in MODEL_FREEZE_KEYS:
        assert key not in manifest


def test_v4_final_freeze_refuses_a_runtime_config_model_freeze_receipt(seeded: _Seeded) -> None:
    """Sample-size record 2026-12-04 §6A.1 C1: a v4 FINAL freeze given a model-freeze receipt is refused."""
    final_dir, final_toml = _seat_v4_final(seeded)
    rt_path = final_dir / "manifest" / "runtime-config.json"
    rt = json.loads(rt_path.read_text(encoding="utf-8"))
    rt_path.write_text(json.dumps({**rt, "model_freeze_receipt_sha256": "a" * 64}), encoding="utf-8")
    with pytest.raises(ValueError, match="carries no model freeze"):
        seeded.candidate(final_dir, final_toml, SKEL_FINAL)


def test_v4_final_manifest_with_stale_model_freeze_fields_is_refused(seeded: _Seeded) -> None:
    """Sample-size record 2026-12-04 §6A.1 C2: a v4 FINAL manifest carrying any model-freeze key is refused."""
    from paper1.nvidia_evidence import canonical_sha256, verify_manifest_integrity

    final_dir, final_toml = _seat_v4_final(seeded)
    manifest = seeded.candidate(final_dir, final_toml, SKEL_FINAL)
    body = {k: v for k, v in manifest.items() if k != "manifest_sha256"}
    verify_manifest_integrity({**body, "manifest_sha256": canonical_sha256(body)}, campaign_id=FINAL)  # the clean one passes
    for key, value in (
        ("model_freeze_receipt_sha256", "a" * 64),
        ("model_freeze_evidence", {"receipt_sha256": "a" * 64}),
        ("model_freeze_receipt_sha256_external3b", "b" * 64),
    ):
        stale = {**body, key: value}
        with pytest.raises(ValueError, match="carries no model freeze"):
            verify_manifest_integrity({**stale, "manifest_sha256": canonical_sha256(stale)}, campaign_id=FINAL)


def test_v2_final_manifest_still_requires_the_model_freeze(seeded: _Seeded) -> None:
    """Decision (e) is scoped to campaign v4: a v2 FINAL manifest without a model freeze is refused as before."""
    from paper1.nvidia_evidence import (
        build_main_manifest,
        canonical_sha256,
        verify_manifest_integrity,
    )
    from paper1.nvidia_qualification import qualification_report_from_dict

    final_dir, final_toml = _seat_v4_final(seeded)
    manifest, freeze, _ = cmds.prepare_candidate_main_manifest(
        final_dir, campaign_id=FINAL, max_seconds=3600.0, max_usd=25.0,
        runtime_hooks={"campaign_config_path": str(final_toml), "skeletons": SKEL_FINAL}, hourly_rate_usd=1.99,
    )
    q_rep = qualification_report_from_dict(
        json.loads((final_dir / "qualification" / "qualification-report.json").read_text(encoding="utf-8"))
    )
    caps = {
        m: cal.capacity_report_from_dict(
            json.loads((final_dir / "qualification" / f"capacity-{m}.json").read_text(encoding="utf-8"))
        )
        for m in ("main7b", "external3b")
    }
    common = {
        "qualification_report": q_rep, "capacity_reports": caps, "scenario_freeze": freeze,
        "source_sha256": str(manifest["source_sha256"]), "config_sha256": str(manifest["config_sha256"]),
        "runtime_sha256": str(manifest["runtime_sha256"]), "raw_file_inventory": manifest["raw_file_inventory"],
        "max_seconds": 3600.0, "max_usd": 25.0, "contract_mode": "FINAL",
    }
    with pytest.raises(ValueError, match="required for FINAL phase"):
        build_main_manifest(campaign_id="nvidia-campaign-v2-final", **common)
    with pytest.raises(ValueError, match="carries no model freeze"):
        build_main_manifest(campaign_id=FINAL, model_freeze_receipt_sha256="a" * 64, **common)
    # the integrity check keeps refusing a v2/v3 FINAL manifest that has no model freeze
    body = {k: v for k, v in manifest.items() if k != "manifest_sha256"}
    v3 = "nvidia-campaign-v3-final"
    v3_body = {**body, "campaign_id": v3, "run_scope": v3}
    with pytest.raises(ValueError, match="required for FINAL phase"):
        verify_manifest_integrity({**v3_body, "manifest_sha256": canonical_sha256(v3_body)}, campaign_id=v3)
