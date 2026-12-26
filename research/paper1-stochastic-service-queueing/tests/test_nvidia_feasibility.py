"""Run-limits record L6 (signed 2026-11-25): the feasibility report and the freeze gate.

After estimate and before ``freeze``, every planned run gets its expected warm-up and drain time
(from the L2 time model), the limit each phase gets and the ratio of the two. The whole campaign's
expected time and cost is set against the main authorization. ``freeze`` refuses when a ratio is
below 1.5 or the expected total is more than 70 % of the authorization.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from paper1 import nvidia_commands as cmds
from paper1.nvidia_contract import expand_runs, load_campaign
from paper1.nvidia_feasibility import (
    build_feasibility_report,
    compute_warmup_timeouts,
    feasibility_refusal,
)
from tests.operator_workflow_fixtures import REPO_ROOT
from tests.test_nvidia_v4_freeze_estimate_e2e import DEV, SKEL_7B, _Seeded
from tests.test_nvidia_warmup_timeouts import CAPS, GPU, MAIN, _dev_prior, _prior, _runs, _write

# Rental 1 (stage C, 2026-11-24): the estimate's upper ETA and the main authorization.
RENTAL1_ETA_S = 11262.0
RENTAL1_AUTH = {"max_seconds": 86400.0, "max_usd": 55.0, "hourly_rate_usd": 2.19}
FREEZE_FILES = ("qualification/scenario-freeze.json", "manifest/main-manifest.json", "main.json",
                "manifest/approvals.json")


def _p05_main():
    return _runs(MAIN, "main7b", "E1", "P05")


def test_rental1_p05_under_old_limit_is_refused() -> None:
    """Main P05 at the old fixed 1800 s limit: 1800 / 1278.8 = 1.41 < 1.5."""
    runs = _p05_main()
    timeouts = {
        r.run_id: {"expected_warmup_s": 1278.8, "timeout_s": 1800, "source": "PRIOR_SAME_CELL",
                   "t_hat_s": 6.394, "expected_drain_s": 6.394}
        for r in runs
    }
    report = build_feasibility_report(runs, timeouts, eta_upper_seconds=RENTAL1_ETA_S, **RENTAL1_AUTH)
    first = min(r.run_id for r in runs)
    assert report["runs"][first]["warmup_ratio"] == pytest.approx(1800 / 1278.8)
    assert feasibility_refusal(report) == f"FEASIBILITY_WARMUP_RATIO:{first}"


def test_t_b_timeout_passes() -> None:
    runs = _p05_main()
    timeouts = compute_warmup_timeouts(
        runs, timing_prior=_prior({"main7b/E1/P05": (6.394, 1)}), lambda_cap_by_model=CAPS, gpu_name=GPU
    )
    report = build_feasibility_report(runs, timeouts, eta_upper_seconds=RENTAL1_ETA_S, **RENTAL1_AUTH)
    assert feasibility_refusal(report) is None
    assert report["schema_version"] == "paper1-nvidia-feasibility-v1"
    assert report["timing"] == "TIMING_PRIOR"
    for run in runs:
        row = report["runs"][run.run_id]
        assert row["expected_warmup_s"] == pytest.approx(1278.8)  # by the signed run-limits record L6 (2026-11-25)
        # by the signed run-limits record L6 (2026-11-25), floor by the signed uniform-cap amendment B3 (2026-11-25)
        assert row["warmup_timeout_s"] == 3600
        # by the signed run-limits record L6 (2026-11-25), floor by the signed uniform-cap amendment B3 (2026-11-25)
        assert row["warmup_ratio"] == pytest.approx(3600 / 1278.8)
        assert row["expected_drain_s"] == pytest.approx(6.394)
        assert row["drain_timeout_s"] == 600
        assert row["drain_ratio"] == pytest.approx(600 / 6.394)
        assert row["source"] == "PRIOR_SAME_CELL"
    n = len(runs)
    expected_total = RENTAL1_ETA_S + n * 1278.8 + n * 6.394
    assert report["expected_total_seconds"] == pytest.approx(expected_total)  # by the signed run-limits record L6 (2026-11-25)
    # USD from the main authorization's rate, not the estimate's own USD figure.
    assert report["expected_total_usd"] == pytest.approx(expected_total * 2.19 / 3600)  # by the signed run-limits record L6 (2026-11-25)
    assert report["bound_sourced_runs"] == []


def test_rental1_main_campaign_is_feasible_with_a_t_b_prior() -> None:
    """Sanity on the real numbers: the whole main campaign, ETA 11 262 s, 86 400 s / 55 USD / 2.19 USD/h."""
    cells: dict[str, tuple[float, int]] = {}
    for run in MAIN:
        if run.arrival_mode.value in {"SEQUENTIAL", "CLOSED_LOOP"}:
            t_hat = 6.394 if run.cell_id == "P05" else 0.5
            cells[f"{run.model_id}/{run.stage}/{run.cell_id}"] = (t_hat, int(run.client_concurrency or 1))
    timeouts = compute_warmup_timeouts(MAIN, timing_prior=_prior(cells), lambda_cap_by_model=CAPS, gpu_name=GPU)
    report = build_feasibility_report(MAIN, timeouts, eta_upper_seconds=RENTAL1_ETA_S, **RENTAL1_AUTH)
    assert feasibility_refusal(report) is None
    assert set(report["runs"]) == {r.run_id for r in MAIN}
    assert report["expected_total_seconds"] <= 0.70 * 86400.0
    assert report["expected_total_usd"] <= 0.70 * 55.0


def test_total_over_70_percent_refused() -> None:
    runs = _p05_main()
    timeouts = compute_warmup_timeouts(
        runs, timing_prior=_prior({"main7b/E1/P05": (6.394, 1)}), lambda_cap_by_model=CAPS, gpu_name=GPU
    )
    warm_and_drain = len(runs) * (1278.8 + 6.394)
    # Seconds: just over 70 % of max_seconds.
    over = 0.70 * 86400.0 - warm_and_drain + 1.0
    report = build_feasibility_report(runs, timeouts, eta_upper_seconds=over, **RENTAL1_AUTH)
    assert feasibility_refusal(report) == "FEASIBILITY_TOTAL_SECONDS"
    at_limit = build_feasibility_report(runs, timeouts, eta_upper_seconds=over - 2.0, **RENTAL1_AUTH)
    assert feasibility_refusal(at_limit) is None
    # USD: the seconds pass, but at 20 USD/h the cost is more than 70 % of 55 USD.
    pricey = build_feasibility_report(
        runs, timeouts, eta_upper_seconds=RENTAL1_ETA_S, max_seconds=86400.0, max_usd=55.0, hourly_rate_usd=20.0
    )
    assert pricey["expected_total_usd"] > 0.70 * 55.0
    assert feasibility_refusal(pricey) == "FEASIBILITY_TOTAL_USD"


def test_drain_ratio_refused() -> None:
    """A closed-loop cell whose t_hat (450 s) gives a drain limit of 600 s only 1.33x its need."""
    runs = _runs(MAIN, "main7b", "CL-MIX1", "K16")
    timeouts = compute_warmup_timeouts(
        runs, timing_prior=_prior({"main7b/CL-MIX1/K16": (450.0, 16)}), lambda_cap_by_model=CAPS, gpu_name=GPU
    )
    report = build_feasibility_report(runs, timeouts, eta_upper_seconds=0.0, **RENTAL1_AUTH)
    first = min(r.run_id for r in runs)
    assert report["runs"][first]["warmup_ratio"] >= 2.0
    assert report["runs"][first]["drain_ratio"] == pytest.approx(600 / 450.0)
    assert feasibility_refusal(report) == f"FEASIBILITY_DRAIN_RATIO:{first}"


def test_bound_sourced_runs_are_listed() -> None:
    runs = _runs(MAIN, "main7b", "CL-MIX1", "K08")
    prior = _prior({"main7b/CL-MIX1/K04": (40.0, 4), "main7b/CL-MIX1/K16": (90.0, 16)})
    timeouts = compute_warmup_timeouts(runs, timing_prior=prior, lambda_cap_by_model=CAPS, gpu_name=GPU)
    report = build_feasibility_report(runs, timeouts, eta_upper_seconds=None, **RENTAL1_AUTH)
    assert report["bound_sourced_runs"] == sorted(r.run_id for r in runs)
    # No estimate.json (ruling R3): the totals sum only warm-up and drain.
    assert report["eta_upper_seconds"] is None
    assert report["expected_total_seconds"] == pytest.approx(
        sum(t["expected_warmup_s"] + t["expected_drain_s"] for t in timeouts.values())
    )


def test_no_prior_report_has_totals_from_the_eta_only() -> None:
    report = build_feasibility_report(MAIN, None, eta_upper_seconds=RENTAL1_ETA_S, **RENTAL1_AUTH)
    assert report["timing"] == "NONE"
    assert report["runs"] == {}
    assert report["expected_total_seconds"] == pytest.approx(RENTAL1_ETA_S)
    assert feasibility_refusal(report) is None
    over = build_feasibility_report(MAIN, None, eta_upper_seconds=0.71 * 86400.0, **RENTAL1_AUTH)
    assert feasibility_refusal(over) == "FEASIBILITY_TOTAL_SECONDS"


# --- freeze, driven through the command -------------------------------------------------------------

AUTH = {"max_seconds": 14400.0, "max_usd": 25.0, "hourly_rate_usd": 1.99}


def _estimate(campaign_dir: Path, upper_planning_seconds: float) -> None:
    """``estimate.json`` as ``_run_estimate_cmd`` writes it (only the fields the report reads)."""
    _write(campaign_dir / "estimate.json", {
        "eta_estimate": {"upper_planning_seconds": upper_planning_seconds, "upper_planning_usd": 999.0,
                         "base_seconds": 1.0, "base_usd": 1.0, "within_budget": True},
    })


def _candidate(campaign_dir: Path, toml: Path, prior_path: Path | None) -> dict:
    manifest, _freeze, _ = cmds.prepare_candidate_main_manifest(
        campaign_dir, campaign_id=campaign_dir.name, max_seconds=AUTH["max_seconds"], max_usd=AUTH["max_usd"],
        runtime_hooks={"campaign_config_path": str(toml), "skeletons": SKEL_7B}, persist_schedules=False,
        hourly_rate_usd=AUTH["hourly_rate_usd"], timing_prior_path=prior_path,
    )
    return manifest


def _freeze(seeded: _Seeded, campaign_dir: Path, toml: Path, manifest_sha256: str, tag: str,
            prior_path: Path | None) -> int:
    approvals = _write(seeded.tmp / f"approvals-{tag}.json", {
        "schema_version": "paper1-nvidia-approvals-v2", "campaign_id": campaign_dir.name,
        "manifest_sha256": manifest_sha256, "operator_cost_approved": True,
        "researcher_approval": "sig-r", "supervisor_approval": "sig-s", **AUTH,
    })
    argv = ["freeze", "--campaign", campaign_dir.name, "--root", str(seeded.root), "--approvals", str(approvals)]
    if prior_path is not None:
        argv += ["--timing-prior", str(prior_path)]
    return cmds.campaign_main(argv, runtime_hooks={"campaign_config_path": str(toml), "skeletons": SKEL_7B})


@pytest.fixture
def seeded(tmp_path: Path) -> _Seeded:
    return _Seeded(tmp_path)


def test_freeze_writes_report_and_binds_digest(seeded: _Seeded, capsys) -> None:
    d, toml = seeded.seat(DEV, drop_3b=True)
    _estimate(d, 3000.0)
    prior_path = _write(seeded.tmp / "timing-prior.json", _dev_prior(toml))
    manifest = _candidate(d, toml, prior_path)
    assert _freeze(seeded, d, toml, str(manifest["manifest_sha256"]), "a", prior_path) == 0
    assert "NO_ESTIMATE" not in capsys.readouterr().err
    report_bytes = (d / "qualification" / "feasibility-report.json").read_bytes()
    report = json.loads(report_bytes)
    assert report["verdict"] == "FEASIBLE"
    assert report["refusal"] is None
    assert report["timing"] == "TIMING_PRIOR"
    assert report["eta_upper_seconds"] == pytest.approx(3000.0)
    assert set(report["runs"]) == {r.run_id for r in expand_runs(load_campaign(toml))}
    assert report["authorization"] == AUTH
    scenario = json.loads((d / "qualification" / "scenario-freeze.json").read_text(encoding="utf-8"))
    assert scenario["feasibility_report_sha256"] == hashlib.sha256(report_bytes).hexdigest()
    main = json.loads((d / "manifest" / "main-manifest.json").read_text(encoding="utf-8"))
    assert main["manifest_sha256"] == manifest["manifest_sha256"]
    assert main["scenario_freeze"]["feasibility_report_sha256"] == scenario["feasibility_report_sha256"]
    # Another ETA is another report, so another manifest digest.
    _estimate(d, 3001.0)
    assert _candidate(d, toml, prior_path)["manifest_sha256"] != manifest["manifest_sha256"]


def test_freeze_refusal_writes_no_freeze_files(seeded: _Seeded, capsys) -> None:
    d, toml = seeded.seat(DEV, drop_3b=True)
    prior_path = _write(seeded.tmp / "timing-prior.json", _dev_prior(toml))
    manifest = _candidate(d, toml, prior_path)  # no estimate.json yet: feasible
    _estimate(d, 0.71 * AUTH["max_seconds"])
    with pytest.raises(ValueError, match="FEASIBILITY_TOTAL_SECONDS"):
        _candidate(d, toml, prior_path)
    capsys.readouterr()
    assert _freeze(seeded, d, toml, str(manifest["manifest_sha256"]), "b", prior_path) == 2
    assert "FEASIBILITY_TOTAL_SECONDS" in capsys.readouterr().err
    for name in FREEZE_FILES:
        assert not (d / name).exists(), name
    assert not (d / "qualification" / "feasibility-report.json").exists()
    refused = json.loads((d / "qualification" / "feasibility-report.refused.json").read_text(encoding="utf-8"))
    assert refused["verdict"] == "REFUSED"
    assert refused["refusal"] == "FEASIBILITY_TOTAL_SECONDS"
    # The total check applies without a prior too (ruling R13).
    assert _freeze(seeded, d, toml, str(manifest["manifest_sha256"]), "c", None) == 2
    assert "FEASIBILITY_TOTAL_SECONDS" in capsys.readouterr().err
    for name in FREEZE_FILES:
        assert not (d / name).exists(), name


def test_no_prior_freeze_digest_unchanged_and_report_written(seeded: _Seeded, capsys) -> None:
    d, toml = seeded.seat(DEV, drop_3b=True)
    manifest = _candidate(d, toml, None)
    assert "feasibility_report_sha256" not in manifest["scenario_freeze"]
    assert _freeze(seeded, d, toml, str(manifest["manifest_sha256"]), "d", None) == 0
    err = capsys.readouterr().err
    assert err.count("NO_TIMING_PRIOR") == 1
    assert "NO_ESTIMATE" in err
    scenario = json.loads((d / "qualification" / "scenario-freeze.json").read_text(encoding="utf-8"))
    assert "feasibility_report_sha256" not in scenario
    report = json.loads((d / "qualification" / "feasibility-report.json").read_text(encoding="utf-8"))
    assert report["timing"] == "NONE"
    assert report["runs"] == {}
    assert report["eta_upper_seconds"] is None
    assert report["expected_total_seconds"] == 0.0
    assert report["verdict"] == "FEASIBLE"
    # The ETA changes the report but not the digest of a no-prior freeze.
    _estimate(d, 3000.0)
    assert _candidate(d, toml, None)["manifest_sha256"] == manifest["manifest_sha256"]


# --- the operator flow: candidate-main and freeze give the same report and digest (ruling R13) -------


def _v1_small_prior() -> dict:
    cells: dict[str, tuple[float, int]] = {}
    for run in expand_runs(load_campaign(REPO_ROOT / "configs" / "nvidia-campaign-v1.toml")):
        if run.arrival_mode.value in {"SEQUENTIAL", "CLOSED_LOOP"}:
            cells[f"{run.model_id}/{run.stage}/{run.cell_id}"] = (0.05, int(run.client_concurrency or 1))
    prior = _prior(cells)
    # by the signed uniform-cap amendment A4 (2026-11-25): _prior takes a cell's cap from the v4 plans first, where P05 is now 1024; this prior is for
    # the v1 plan, whose P05 stays at 512 (campaign v1 is historical).
    prior["cells"]["main7b/E1/P05"]["output_max_tokens"] = 512
    return prior


def test_candidate_main_report_and_digest_equal_freeze(tmp_path: Path) -> None:
    from tests.operator_workflow_fixtures import OperatorWorkflowFixture

    fix = OperatorWorkflowFixture(tmp_path)
    fix.seed_qualification_and_calibration()
    rt_path = fix.campaign / "manifest" / "runtime-config.json"
    rt_cfg = json.loads(rt_path.read_text(encoding="utf-8"))
    rt_cfg["campaign_config_path"] = str(REPO_ROOT / "configs" / "nvidia-campaign-v1.toml")
    _write(rt_path, rt_cfg)
    _estimate(fix.campaign, 2000.0)
    prior_path = _write(tmp_path / "timing-prior.json", _v1_small_prior())
    out_dir = tmp_path / "prepared"
    proc = fix.run_input_script_raw(
        "candidate-main", "--campaign", fix.campaign_id, "--root", str(fix.root),
        "--cost-approval", str(fix.write_cost_approval(max_seconds=86400.0, max_usd=55.0)),
        "--output-dir", str(out_dir), "--timing-prior", str(prior_path),
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    candidate = json.loads((out_dir / "candidate-main.json").read_text(encoding="utf-8"))
    cand_report = (out_dir / "feasibility-report.json").read_bytes()
    assert candidate["scenario_freeze"]["feasibility_report_sha256"] == hashlib.sha256(cand_report).hexdigest()

    approvals = _write(tmp_path / "human-approvals.json", {
        "schema_version": "paper1-nvidia-approvals-v2", "evidence_kind": "OFFLINE_FIXTURE",
        "campaign_id": fix.campaign_id, "manifest_sha256": candidate["manifest_sha256"],
        "max_seconds": 86400.0, "max_usd": 55.0, "operator_cost_approved": True,
        "researcher_approval": "fixture-researcher-approved", "supervisor_approval": "fixture-supervisor-approved",
    })
    rc = cmds.campaign_main(
        ["freeze", "--campaign", fix.campaign_id, "--root", str(fix.root), "--approvals", str(approvals),
         "--timing-prior", str(prior_path)],
        runtime_hooks={"assets_verified": True},
    )
    assert rc == 0
    assert (fix.campaign / "qualification" / "feasibility-report.json").read_bytes() == cand_report
    frozen_main = json.loads((fix.campaign / "manifest" / "main-manifest.json").read_text(encoding="utf-8"))
    assert frozen_main == candidate

    # candidate-main refuses the same way as freeze, and publishes nothing.
    _estimate(fix.campaign, 0.71 * 86400.0)
    refused_dir = tmp_path / "prepared-refused"
    proc = fix.run_input_script_raw(
        "candidate-main", "--campaign", fix.campaign_id, "--root", str(fix.root),
        "--cost-approval", str(fix.write_cost_approval(max_seconds=86400.0, max_usd=55.0)),
        "--output-dir", str(refused_dir), "--timing-prior", str(prior_path),
    )
    assert proc.returncode != 0
    assert "FEASIBILITY_TOTAL_SECONDS" in proc.stdout + proc.stderr
    assert not refused_dir.exists()
