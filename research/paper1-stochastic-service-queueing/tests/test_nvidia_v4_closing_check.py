"""S6 closing capacity check (signed sample-size record 2026-12-04 §5, form (i)).

Two closed-loop k = 16 replicates per model (seeds 1101 and 1102, TRAIN pool, mark-balanced, at least
1 600 completions at c = 16) after that model's last FINAL run. The reference is the opening value
(the DEV capacity report bound by the FINAL campaign); a difference above 5 % is reported and never
acted on; results go under ``closing/`` and never into the qualification files.
"""

from __future__ import annotations

from typing import Any

import pytest

from paper1 import nvidia_calibration as cal
from paper1 import nvidia_capacity_qualification as cq


def _entry(replicate: int, seed: int, mu: float | None, *, status: str = cq.STATUS_RESOLVED) -> dict[str, Any]:
    return {"replicate": replicate, "seed": seed, "status": status,
            "reason": None if status == cq.STATUS_RESOLVED else cq.REASON_D16_SHORT,
            "qualification_completions": 1600, "mu16_rps": mu}


def _opening_dict(mu: list[float], *, completions: int = 1600, model_id: str = "main7b") -> dict[str, Any]:
    entries = [_entry(i, seed, value) for i, (seed, value) in enumerate(zip(cq.QUALIFICATION_SEEDS, mu), start=1)]
    agg = cq.aggregate_replicates(entries, qualification_completions=completions)
    report = cq.build_capacity_report_v3(
        model_id=model_id, entries=entries, aggregate=agg, qualification_completions=completions,
        source_sha256="1" * 64, config_sha256="2" * 64, runtime_sha256="3" * 64, raw_file_inventory=None,
    )
    return cal.capacity_report_to_dict(report)


def test_closing_constants() -> None:
    assert cq.CLOSING_DIRNAME == "closing"
    assert cq.CLOSING_REPLICATES == 2
    assert cq.CLOSING_REPORT_SCHEMA == "paper1-nvidia-closing-capacity-v1"
    assert cq.CLOSING_REPORT_ABOVE == 0.05
    assert cq.S6_OPENING_CAMPAIGN == {"main7b": "nvidia-campaign-v4-dev", "external3b": "nvidia-campaign-v4-dev-3b"}


def test_closing_report_pairs_both_seeds_on_replicate_means_and_never_acts() -> None:
    """Record 1 of 2026-12-07 §2 (replaces pre-DEV note §3): the DEV opening has two replicates (1101, 1102);
    the headline is mean(closing) / mean(opening), the per-seed ratios are reported beside it."""
    opening = _opening_dict(mu=[10.0, 10.2])
    entries = [_entry(1, 1101, 10.6), _entry(2, 1102, 10.4)]
    agg = cq.aggregate_replicates(entries, qualification_completions=1600)
    rep = cq.build_closing_check_report(model_id="main7b", opening=opening, opening_sha256="a" * 64,
                                        entries=entries, aggregate=agg, qualification_completions=1600)
    assert rep["schema"] == "paper1-nvidia-closing-capacity-v1"
    assert rep["model_id"] == "main7b"
    assert [p["seed"] for p in rep["paired"]] == [1101, 1102]
    assert rep["paired"][0]["opening_mu16_rps"] == pytest.approx(10.0)
    assert rep["paired"][0]["closing_mu16_rps"] == pytest.approx(10.6)
    assert rep["paired"][0]["ratio"] == pytest.approx(1.06)
    assert rep["paired"][0]["relative_change"] == pytest.approx(0.06)
    assert rep["paired"][1]["ratio"] == pytest.approx(10.4 / 10.2)
    assert rep["paired_seeds"] == [1101, 1102] and rep["pairing"] == "REPLICATE_MEANS"
    assert rep["ratio"] == pytest.approx(10.5 / 10.1)
    assert rep["relative_change"] == pytest.approx(10.5 / 10.1 - 1) and rep["reported_above_5pct"] is False
    assert rep["relative_change_lambda_vs_opening"] == pytest.approx(10.5 / 10.1 - 1)  # descriptive only
    assert rep["action"] == "NONE_DESCRIPTIVE" and rep["protocol"]["seeds"] == [1101, 1102]
    assert rep["protocol"] == {"k": 16, "seeds": [1101, 1102], "qualification_completions": 1600,
                               "method": "CLOSED_LOOP_MU16", "pool_split": "TRAIN"}
    assert rep["opening"] == {"capacity_sha256": "a" * 64, "lambda_cap_hat_rps": pytest.approx(10.1),
                              "replicates": [{"seed": 1101, "mu16_rps": pytest.approx(10.0)},
                                             {"seed": 1102, "mu16_rps": pytest.approx(10.2)}]}
    assert rep["closing"] == {"replicates": entries, "aggregate": agg}
    assert rep["status"] == cq.STATUS_RESOLVED


def test_closing_report_headline_is_the_replicate_mean_ratio_not_one_seed() -> None:
    """Record 1 §2: the 5 % flag follows the ratio of replicate means; a single seed above 5 % does not
    raise it, and the per-seed ratios stay beside the headline."""
    opening = _opening_dict(mu=[10.0, 10.0])
    entries = [_entry(1, 1101, 10.6), _entry(2, 1102, 9.8)]  # 1101 pair +6 %, 1102 pair -2 %, means +2 %
    agg = cq.aggregate_replicates(entries, qualification_completions=1600)
    rep = cq.build_closing_check_report(model_id="main7b", opening=opening, opening_sha256="a" * 64,
                                        entries=entries, aggregate=agg, qualification_completions=1600)
    assert [p["ratio"] for p in rep["paired"]] == [pytest.approx(1.06), pytest.approx(0.98)]
    assert rep["ratio"] == pytest.approx(1.02) and rep["reported_above_5pct"] is False
    assert rep["action"] == "NONE_DESCRIPTIVE"

    no_pair = [_entry(1, 1101, None, status=cq.STATUS_UNRESOLVED), _entry(2, 1102, 9.0)]
    agg = cq.aggregate_replicates(no_pair, qualification_completions=1600)
    rep = cq.build_closing_check_report(model_id="main7b", opening=opening, opening_sha256="a" * 64,
                                        entries=no_pair, aggregate=agg, qualification_completions=1600)
    # one seed paired: reported beside, but no headline (the record pairs both seeds)
    assert [p["seed"] for p in rep["paired"]] == [1102] and rep["paired"][0]["ratio"] == pytest.approx(0.9)
    assert rep["ratio"] is None and rep["relative_change"] is None and rep["reported_above_5pct"] is False
    assert rep["relative_change_lambda_vs_opening"] is None and rep["status"] == cq.STATUS_UNRESOLVED


def test_closing_report_without_a_second_opening_replicate_has_no_headline() -> None:
    """An opening with seed 1101 only (the pre-record-1 replicates = 1 layout) cannot pair both seeds."""
    opening = _opening_dict(mu=[10.0])
    entries = [_entry(1, 1101, 10.6), _entry(2, 1102, 10.4)]
    agg = cq.aggregate_replicates(entries, qualification_completions=1600)
    rep = cq.build_closing_check_report(model_id="main7b", opening=opening, opening_sha256="a" * 64,
                                        entries=entries, aggregate=agg, qualification_completions=1600)
    assert [p["seed"] for p in rep["paired"]] == [1101]
    assert rep["ratio"] is None and rep["relative_change"] is None and rep["reported_above_5pct"] is False


def test_closing_report_flags_a_drift_above_5pct_and_keeps_unresolved() -> None:
    opening = _opening_dict(mu=[10.0, 10.0])
    entries = [_entry(1, 1101, 9.4), _entry(2, 1102, 9.4)]
    agg = cq.aggregate_replicates(entries, qualification_completions=1600)
    rep = cq.build_closing_check_report(model_id="main7b", opening=opening, opening_sha256="a" * 64,
                                        entries=entries, aggregate=agg, qualification_completions=1600)
    assert rep["relative_change"] == pytest.approx(-0.06)
    assert rep["relative_change_lambda_vs_opening"] == pytest.approx(-0.06)
    assert rep["reported_above_5pct"] is True
    assert rep["action"] == "NONE_DESCRIPTIVE"  # reported, never acted on (§5)

    unresolved = [_entry(1, 1101, 9.9), _entry(2, 1102, None, status=cq.STATUS_UNRESOLVED)]
    agg = cq.aggregate_replicates(unresolved, qualification_completions=1600)
    rep = cq.build_closing_check_report(model_id="main7b", opening=opening, opening_sha256="a" * 64,
                                        entries=unresolved, aggregate=agg, qualification_completions=1600)
    assert rep["status"] == cq.STATUS_UNRESOLVED
    assert rep["relative_change_lambda_vs_opening"] is None
    assert rep["action"] == "NONE_DESCRIPTIVE"
    # record 1 §2: the resolved seed-1101 pair is reported beside, but both seeds are needed for the headline
    assert [p["seed"] for p in rep["paired"]] == [1101]
    assert rep["paired"][0]["relative_change"] == pytest.approx(-0.01)
    assert rep["relative_change"] is None and rep["reported_above_5pct"] is False


# ---- Task 3: the ``closing`` stage scope in evidence and export ------------------------------------


def test_closing_stage_manifest_and_authorization_round_trip() -> None:
    from paper1.nvidia_evidence import (
        build_stage_manifest,
        validate_authorization,
        verify_manifest_integrity,
    )

    cid = "nvidia-campaign-v4-final"
    stage = build_stage_manifest(
        campaign_id=cid, stage_scope="closing", source_sha256="1" * 64, config_sha256="2" * 64,
        runtime_sha256="3" * 64, max_seconds=3600.0, max_usd=15.0,
    )
    assert stage["stage_scope"] == "closing"
    assert verify_manifest_integrity(stage, campaign_id=cid, expected_stage_scope="closing") == stage["manifest_sha256"]
    with pytest.raises(ValueError, match="stage_scope mismatch"):
        verify_manifest_integrity(stage, campaign_id=cid, expected_stage_scope="estimate")
    with pytest.raises(ValueError, match="stage_scope must be"):
        build_stage_manifest(campaign_id=cid, stage_scope="final", source_sha256="1" * 64,
                             config_sha256="2" * 64, runtime_sha256="3" * 64, max_seconds=1.0, max_usd=1.0)

    auth = {"schema_version": "paper1-nvidia-authorization-v1", "manifest_sha256": stage["manifest_sha256"],
            "run_scope": cid, "stage_scope": "closing", "max_seconds": 3600.0, "max_usd": 15.0}
    validated = validate_authorization(auth, manifest_sha256=stage["manifest_sha256"], run_scope=cid,
                                       expected_stage_scope="closing")
    assert validated["stage_scope"] == "closing"
    with pytest.raises(ValueError, match="cannot substitute for main authorization"):
        validate_authorization(auth, manifest_sha256=stage["manifest_sha256"], run_scope=cid,
                               expected_stage_scope="main")


def test_export_packs_closing_dir(tmp_path) -> None:
    import tarfile
    from pathlib import Path

    from paper1.nvidia_campaign import export_campaign_archive
    from paper1.nvidia_contract import expand_runs, load_campaign
    from tests.test_nvidia_campaign import FakeBackend, _make_test_runner

    runner = _make_test_runner(
        campaign_id="p1-nv-20261015T120000Z-closing", root_dir=tmp_path / "campaign",
        runs=expand_runs(load_campaign(Path("configs/nvidia-campaign-v1.toml")))[:2], backend=FakeBackend(),
    )
    runner.initialize_ledger()
    runner.resume_collection()
    closing = Path(runner.root_dir) / "closing"
    closing.mkdir()
    (closing / "capacity-closing-main7b.json").write_text('{"schema": "paper1-nvidia-closing-capacity-v1"}\n',
                                                         encoding="utf-8")
    archive_path, _sums = export_campaign_archive(runner.root_dir, tmp_path / "export")
    with tarfile.open(archive_path) as tf:
        names = tf.getnames()
    assert any(name.endswith("closing/capacity-closing-main7b.json") for name in names), names


# ---- Task 4: ``paper1ctl closing-check`` ---------------------------------------------------------

FINAL = "nvidia-campaign-v4-final"
MODELS = ("main7b", "external3b")


def _tree(directory) -> dict[str, str]:
    import hashlib

    return {p.relative_to(directory).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(directory.rglob("*")) if p.is_file()}


def _write_json(path, payload) -> None:
    import json

    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _rt(camp, *, replicates: int = 2, completions: int = 1600) -> None:
    _write_json(camp / "manifest" / "runtime-config.json", {
        "capacity_qualification_replicates": replicates, "capacity_qualification_completions": completions})


def _main_budget_usage(camp, elapsed_s: float) -> dict[str, Any]:
    """The budget usage the FINAL collect left behind: ``elapsed_s`` under the main authorization.

    The watchdog of a campaign directory is cumulative (run-limits record L8.3): the closing check's
    watchdog starts from it, so the closing authorization must cover it."""
    import json
    import time

    from paper1.nvidia_runtime import BudgetWatchdog

    usage = camp / "manifest" / "budget-usage.json"
    if not usage.is_file():
        watchdog = BudgetWatchdog(campaign_id=FINAL, campaign_dir=camp, authorization_sha256="e" * 64,
                                  max_seconds=10 * elapsed_s + 3600.0, max_usd=10_000.0, clock=time.monotonic)
        watchdog.check_and_advance("stage_boundary")
        watchdog.persist()
        loaded = json.loads(usage.read_text(encoding="utf-8"))
        for key in ("cumulative_elapsed_seconds", "billed_seconds"):
            loaded[key] = float(elapsed_s)  # the collect's elapsed time, as persisted by its watchdog
        loaded.pop("cumulative_estimated_usd", None)
        usage.write_text(json.dumps(loaded, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    loaded = json.loads(usage.read_text(encoding="utf-8"))
    return {k: loaded[k] for k in ("campaign_id", "cumulative_elapsed_seconds", "last_clock_reading",
                                   "clock_session_id") if k in loaded}


def _ledger_status(camp, status: str, *, model_id: str | None = None, elapsed_s: float = 120.0) -> None:
    from pathlib import Path

    from paper1.nvidia_contract import expand_runs, load_campaign
    from tests.operator_workflow_fixtures import REPO_ROOT

    runs = expand_runs(load_campaign(Path(REPO_ROOT / "configs" / f"{FINAL}.toml")))
    last = {r.model_id: r.run_id for r in runs}  # the last run of each model
    entries = {
        r.run_id: {"run_id": r.run_id, "model_id": r.model_id, "split": r.split.value, "stage": r.stage,
                   "status": status if r.run_id == last[model_id or r.model_id] else "COMPLETE",
                   "bundle_sha256": None, "reason": None}
        for r in runs
    }
    _write_json(camp / "manifest" / "campaign-ledger.json",
                {"campaign_id": FINAL, "state": "CAPTURE_COMPLETE", "authorization_sha256": "e" * 64,
                 "budget_usage": _main_budget_usage(camp, elapsed_s),
                 "runs": entries})  # the main authorization of the FINAL collect, consumed


def _workload(camp, fingerprint: dict, *, model_id: str = "main7b") -> None:
    _write_json(camp / "qualification" / f"capacity-workload-{model_id}.json",
                {"schema_version": "paper1-cap-cal-evidence-v2", "model_id": model_id, "workload": fingerprint})


def _opening(camp, *, completions: int = 1600, model_id: str = "main7b", mu: float = 320.0) -> None:
    _write_json(camp / "qualification" / f"capacity-{model_id}.json",
                # record 1 of 2026-12-07 §2: the DEV opening has two replicates (seeds 1101, 1102)
                _opening_dict(mu=[mu, mu], completions=completions, model_id=model_id))


def _seat_final(tmp_path, *, stage_scope: str = "closing", campaign_id: str = FINAL):
    from paper1.nvidia_evidence import build_stage_manifest
    from tests.test_nvidia_capacity_closed_loop import _PoolRunner
    from tests.test_nvidia_v4_freeze_estimate_e2e import _Seeded
    from tests.v4_installed_vllm_fixture import write_stage_authorization

    seeded = _Seeded(tmp_path)
    camp, toml = seeded.seat(campaign_id)
    _rt(camp)
    fingerprint = _PoolRunner().workload_fingerprint
    for model_id in MODELS:
        _opening(camp, model_id=model_id)
        _workload(camp, fingerprint, model_id=model_id)
    if campaign_id == FINAL:
        _ledger_status(camp, "COMPLETE")
    stage = build_stage_manifest(
        campaign_id=campaign_id, stage_scope=stage_scope, source_sha256=seeded.fix.source_sha256,
        config_sha256=seeded.fix.config_sha256, runtime_sha256=seeded.fix.runtime_sha256,
        max_seconds=3600.0, max_usd=15.0,
    )
    auth = seeded.tmp / f"{stage_scope}-authorisation-{campaign_id}.json"
    write_stage_authorization(camp, stage, auth)
    return seeded, camp, toml, auth


def _run_closing(seeded, camp, toml, auth, **hooks: Any) -> int:
    from paper1 import nvidia_commands as cmds
    from tests.test_nvidia_capacity_closed_loop import _PoolRunner

    all_hooks = {"capacity_runners": {m: _PoolRunner() for m in MODELS}, "campaign_config_path": str(toml),
                 "release_manifest": seeded.fix.release_path, **hooks}
    return cmds.campaign_main(
        ["closing-check", "--campaign", camp.name, "--root", str(seeded.root), "--authorization", str(auth)],
        runtime_hooks=all_hooks,
    )


def test_closing_check_writes_only_under_closing_and_pairs_with_the_opening(tmp_path, capsys) -> None:
    import json

    from tests.test_nvidia_capacity_closed_loop import _SyntheticRunner

    seeded, camp, toml, auth = _seat_final(tmp_path)
    before = _tree(camp / "qualification")
    runner = _SyntheticRunner()
    assert _run_closing(seeded, camp, toml, auth, capacity_qualification_runner=runner) == 0
    out = capsys.readouterr().out.split()
    assert out == ["CLOSING_CHECK_WRITTEN", "closing/capacity-closing-main7b.json",
                   "CLOSING_CHECK_WRITTEN", "closing/capacity-closing-external3b.json"]
    rep = json.loads((camp / "closing" / "capacity-closing-main7b.json").read_text(encoding="utf-8"))
    assert rep["schema"] == "paper1-nvidia-closing-capacity-v1" and rep["protocol"]["seeds"] == [1101, 1102]
    assert rep["status"] == "RESOLVED" and rep["action"] == "NONE_DESCRIPTIVE"
    assert [p["seed"] for p in rep["paired"]] == [1101, 1102]  # record 1 §2: both seeds paired
    assert rep["opening"]["capacity_sha256"] == hashlib_sha256(camp / "qualification" / "capacity-main7b.json")
    assert [(r.model_id, r.seed) for r in runner.requests] == [
        ("main7b", 1101), ("main7b", 1102), ("external3b", 1101), ("external3b", 1102)]
    assert all(r.out_dir.is_relative_to(camp / "closing") for r in runner.requests)
    assert all(r.qualification_completions == 1600 for r in runner.requests)
    assert all(row["prompt_id"].startswith("p-") for r in runner.requests for row in r.prompts)  # the TRAIN pool
    assert _tree(camp / "qualification") == before
    # a second attempt keeps the evidence of the first one
    assert _run_closing(seeded, camp, toml, auth, capacity_qualification_runner=_SyntheticRunner()) == 0
    kept = sorted(p.name for p in (camp / "closing" / "capacity-cl").iterdir())
    assert "main7b" in kept and any(name.startswith("main7b") and name != "main7b" for name in kept)


def test_closing_check_reports_a_drift_above_5pct_and_still_exits_0(tmp_path, capsys) -> None:
    import json

    from tests.test_nvidia_capacity_closed_loop import _SyntheticRunner

    seeded, camp, toml, auth = _seat_final(tmp_path)
    _opening(camp, mu=100.0)  # the synthetic closing value is far above it
    assert _run_closing(seeded, camp, toml, auth, capacity_qualification_runner=_SyntheticRunner()) == 0
    rep = json.loads((camp / "closing" / "capacity-closing-main7b.json").read_text(encoding="utf-8"))
    assert rep["reported_above_5pct"] is True and rep["action"] == "NONE_DESCRIPTIVE"


def hashlib_sha256(path) -> str:
    import hashlib

    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.parametrize(("edit", "code"), [
    (lambda c: _ledger_status(c, "PLANNED_NOT_STARTED"), "CLOSING_BEFORE_LAST_FINAL_RUN"),
    (lambda c: _ledger_status(c, "STARTED", model_id="external3b"), "CLOSING_BEFORE_LAST_FINAL_RUN"),
    (lambda c: (c / "manifest" / "launcher.lock.json").write_text("{}", encoding="utf-8"),
     "CLOSING_BEFORE_LAST_FINAL_RUN"),
    (lambda c: _workload(c, {"schema_version": "other"}), "CLOSING_POOL_MISMATCH"),
    (lambda c: _rt(c, replicates=1), "CLOSING_REPLICATES_NOT_2"),
    (lambda c: _opening(c, completions=3200), "CLOSING_OPENING_INVALID"),
    (lambda c: (c / "qualification" / "capacity-external3b.json").unlink(), "CLOSING_OPENING_INVALID"),
], ids=["ledger-planned", "ledger-started-3b", "launcher-lock", "pool", "replicates", "opening-n", "opening-missing"])
def test_closing_check_refusals_write_nothing(tmp_path, edit, code, capsys) -> None:
    from tests.test_nvidia_capacity_closed_loop import _SyntheticRunner

    seeded, camp, toml, auth = _seat_final(tmp_path)
    edit(camp)
    runner = _SyntheticRunner()
    assert _run_closing(seeded, camp, toml, auth, capacity_qualification_runner=runner) == 2
    assert not (camp / "closing").exists() and not runner.requests
    assert code in capsys.readouterr().err


def test_closing_check_refuses_a_dev_campaign_and_a_main_authorization(tmp_path, capsys) -> None:
    from tests.test_nvidia_capacity_closed_loop import _SyntheticRunner

    seeded, camp, toml, auth = _seat_final(tmp_path, campaign_id="nvidia-campaign-v4-dev")
    assert _run_closing(seeded, camp, toml, auth, capacity_qualification_runner=_SyntheticRunner()) == 2
    assert "CLOSING_NOT_V4_FINAL" in capsys.readouterr().err
    assert not (camp / "closing").exists()

    # an estimate stage authorization is not a closing one
    seeded, camp, toml, auth = _seat_final(tmp_path / "estimate", stage_scope="estimate")
    assert _run_closing(seeded, camp, toml, auth, capacity_qualification_runner=_SyntheticRunner()) == 2
    assert "AUTH_IS_NONE" in capsys.readouterr().err
    assert not (camp / "closing").exists()


def test_closing_check_is_in_the_open_file_and_rehearsal_guards() -> None:
    from paper1 import nvidia_commands as cmds

    assert "closing-check" in cmds.OPEN_FILE_GATED_COMMANDS
    assert "closing-check" in cmds._REHEARSAL_REFUSED_COMMANDS
    assert "closing-check" in cmds._REHEARSAL_GUARDED_COMMANDS


def test_qualification_runner_takes_the_closing_stage_scope() -> None:
    import inspect

    from paper1 import nvidia_commands as cmds

    params = inspect.signature(cmds._make_qualification_runner).parameters
    assert params["stage_scope"].default == "estimate"


def test_closing_check_budget_counts_only_the_closing_authorization(tmp_path) -> None:
    """The FINAL directory keeps the collect's elapsed time; by the signed budget-scope note (2026-11-23,
    B1/B3) the closing authorization's cap counts only the time spent under it, so a collect that ran
    longer than the closing cap does not stop the closing check."""
    import json

    from tests.test_nvidia_capacity_closed_loop import _SyntheticRunner

    seeded, camp, toml, auth = _seat_final(tmp_path)
    for name in ("budget-usage.json", "campaign-ledger.json"):
        (camp / "manifest" / name).unlink()
    _ledger_status(camp, "COMPLETE", elapsed_s=7200.0)  # more than the closing authorization's 3 600 s
    assert _run_closing(seeded, camp, toml, auth, capacity_qualification_runner=_SyntheticRunner()) == 0
    usage = json.loads((camp / "manifest" / "budget-usage.json").read_text(encoding="utf-8"))
    assert usage["cumulative_elapsed_seconds"] >= 7200.0  # the campaign cumulative is still recorded


def test_closing_check_real_path_writes_run_bundles_under_closing(tmp_path, capsys) -> None:
    """The real closed-loop path (``NvidiaRuntime`` with stage scope ``closing``) on the concurrent fake
    engine: the replicate bundles go to ``closing/capacity-cl/<model>/rep<r>/``, nothing else changes."""
    import json

    from paper1 import nvidia_raw_evidence as raw_evidence
    from tests.test_nvidia_capacity_closed_loop import CLOCK, ConcurrentFakeEngine, _drain_runner

    seeded, camp, toml, auth = _seat_final(tmp_path)
    trace = tmp_path / "condition-c-admission.jsonl"
    _write_json(camp / "manifest" / "runtime-config.json", {
        "capacity_qualification_replicates": 2, "capacity_qualification_completions": 150,
        "clock_domain_id": CLOCK, "client_clock_domain_id": CLOCK, "c_admission_log_path": str(trace),
        "a_source_manifest": {"core.py": "a" * 64}, "b_source_manifest": {"core.py": "b" * 64},
        "c_source_manifest": {"core.py": "b" * 64},
    })
    for model_id in MODELS:
        _opening(camp, completions=150, model_id=model_id)
    before = _tree(camp / "qualification")
    sealed_before = _tree(camp / "sealed-final") if (camp / "sealed-final").exists() else {}
    engine = ConcurrentFakeEngine(trace, service_s=0.06)
    code = _run_closing(seeded, camp, toml, auth, capacity_qualification_backends={m: engine for m in MODELS},
                        drain_runner=_drain_runner, client_clock_domain_probe=lambda: CLOCK)
    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert engine.max_running == 16
    for model_id in MODELS:
        rep = json.loads((camp / "closing" / f"capacity-closing-{model_id}.json").read_text(encoding="utf-8"))
        assert [r["seed"] for r in rep["closing"]["replicates"]] == [1101, 1102]
        for index in (1, 2):
            rep_dir = camp / "closing" / "capacity-cl" / model_id / f"rep{index}"
            assert (rep_dir / "bundle.json").is_file() and (rep_dir / "evidence" / "admission-trace.jsonl").is_file()
            assert raw_evidence.verify_run_evidence(rep_dir).ok
    assert _tree(camp / "qualification") == before
    assert (_tree(camp / "sealed-final") if (camp / "sealed-final").exists() else {}) == sealed_before
    assert not (camp / "manifest" / "launcher.lock.json").exists()


def test_closing_check_health_checks_every_model_before_writing(tmp_path, monkeypatch, capsys) -> None:
    """Review I1 (batch 2): an unhealthy 3B server refuses before any replicate; nothing is written."""
    from paper1 import nvidia_commands as cmds
    from tests.test_nvidia_capacity_closed_loop import _SyntheticRunner

    class _Switcher:
        def __init__(self) -> None:
            self.switched: list[str] = []

        def switch_model(self, model_id: str) -> str:
            self.switched.append(model_id)
            return f"http://127.0.0.1:8000/{model_id}"

        def drain_and_stop(self) -> None:
            pass

    monkeypatch.setattr(cmds, "_check_http_health", lambda url, *a, **k: not str(url).endswith("external3b"))
    seeded, camp, toml, auth = _seat_final(tmp_path)
    runner, switcher = _SyntheticRunner(), _Switcher()
    assert _run_closing(seeded, camp, toml, auth, capacity_qualification_runner=runner,
                        server_switcher=switcher) == 2
    assert "SERVER_NOT_HEALTHY" in capsys.readouterr().err
    assert not runner.requests and not (camp / "closing").exists()

    # healthy: the pre-check ends on the first model's server, which the first replicate reuses
    monkeypatch.setattr(cmds, "_check_http_health", lambda url, *a, **k: True)
    switcher = _Switcher()
    assert _run_closing(seeded, camp, toml, auth, capacity_qualification_runner=_SyntheticRunner(),
                        server_switcher=switcher) == 0
    assert switcher.switched == ["external3b", "main7b", "main7b", "external3b"]


def test_closing_check_refuses_without_the_opening_runtime_config(tmp_path, capsys, monkeypatch) -> None:
    """Review M1 (batch 2): the live pool needs the opening campaign's own runtime config; no fallback to
    PAPER1_NVIDIA_RUNTIME_CONFIG or to None."""
    from tests.test_nvidia_capacity_closed_loop import _PoolRunner, _SyntheticRunner

    seeded, camp, toml, auth = _seat_final(tmp_path)
    decoy = tmp_path / "env-runtime-config.json"
    decoy.write_text("{}", encoding="utf-8")
    monkeypatch.setenv("PAPER1_NVIDIA_RUNTIME_CONFIG", str(decoy))
    runner = _SyntheticRunner()
    # 7B keeps the hook pool; 3B takes the live pool of nvidia-campaign-v4-dev-3b, which is not on this root
    assert _run_closing(seeded, camp, toml, auth, capacity_qualification_runner=runner,
                        capacity_runners={"main7b": _PoolRunner()}) == 2
    err = capsys.readouterr().err
    assert "CLOSING_POOL_MISMATCH" in err and "nvidia-campaign-v4-dev-3b" in err and "runtime-config.json" in err
    assert not runner.requests and not (camp / "closing").exists()


# ---- record 1 of 2026-12-07 §9.4: the FINAL-start / DEV-opening ratio with the 5 % stop ---------------


def _final_start(opening_mu: list[float], final_mu: list[float | None]) -> dict[str, Any]:
    opening = _opening_dict(mu=opening_mu)
    entries = [
        _entry(i, seed, mu, status=cq.STATUS_RESOLVED if mu is not None else cq.STATUS_UNRESOLVED)
        for i, (seed, mu) in enumerate(zip(cq.QUALIFICATION_SEEDS, final_mu), start=1)
    ]
    agg = cq.aggregate_replicates(entries, qualification_completions=1600)
    return cq.build_final_start_check_report(model_id="main7b", opening=opening, opening_sha256="a" * 64,
                                             entries=entries, aggregate=agg, qualification_completions=1600)


def test_final_start_ratio_stop() -> None:
    """Record 1 §9.4: ratio 1.051 stops before the model's FINAL block, 1.049 continues; the ratio is on the
    replicate means (§2) with the per-seed ratios beside it; the threshold is R4.12's 5 %."""
    from paper1.nvidia_calibration import HOST_IDENTITY_TOLERANCE

    assert cq.FINAL_START_STOP_ABOVE == HOST_IDENTITY_TOLERANCE == 0.05
    stop = _final_start([10.0, 10.0], [10.61, 10.41])  # means 10.51 / 10.0
    assert stop["ratio"] == pytest.approx(1.051)
    assert stop["final_block_may_start"] is False and stop["decision"] == cq.FINAL_START_STOP
    assert stop["reason"].startswith("FINAL_START_CAPACITY_RATIO_OUTSIDE_5PCT")
    go = _final_start([10.0, 10.0], [10.59, 10.39])  # means 10.49 / 10.0
    assert go["ratio"] == pytest.approx(1.049)
    assert go["final_block_may_start"] is True and go["decision"] == cq.FINAL_START_CONTINUE and go["reason"] is None
    low = _final_start([10.0, 10.0], [9.48, 9.50])  # 0.949: below by more than 5 %
    assert low["final_block_may_start"] is False
    assert [p["ratio"] for p in go["paired"]] == [pytest.approx(1.059), pytest.approx(1.039)]
    assert go["pairing"] == "REPLICATE_MEANS" and go["paired_seeds"] == [1101, 1102]
    assert go["enters_scenario_freeze"] is False  # §9.3: no rate is re-derived from it
    assert go["schema"] == cq.FINAL_START_REPORT_SCHEMA


def test_final_start_without_both_pairs_does_not_start_the_block() -> None:
    """R4.12 "FINAL may start only if" within 5 %: no ratio (a seed unresolved, or a one-replicate opening)
    gives no start."""
    unresolved = _final_start([10.0, 10.0], [10.0, None])
    assert unresolved["ratio"] is None and unresolved["final_block_may_start"] is False
    assert unresolved["reason"].startswith("NO_RATIO")
    one_seed_opening = _final_start([10.0], [10.0, 10.0])
    assert one_seed_opening["ratio"] is None and one_seed_opening["final_block_may_start"] is False
