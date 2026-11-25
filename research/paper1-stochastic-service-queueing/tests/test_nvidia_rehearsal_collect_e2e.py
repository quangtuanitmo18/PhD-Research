"""Rehearsal collect end to end (decision 2026-11-20-paper1-v4-rehearsal-mode-note.md, §9).

A frozen pilot campaign (the e2e fixture) is copied into a rehearsal campaign; collect runs the four
rehearsal runs at reduced targets with the production collector and a fake engine. The pilot
directory must not change; every bundle carries the flag; real paths refuse rehearsal data.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import os
import shutil
from pathlib import Path

import pytest

from analysis.preregistered import campaign_rows
from paper1 import nvidia_commands as cmds
from paper1 import nvidia_rehearsal as rh
from tests.v4_pilot_collect_fixtures import (
    PILOT,
    FakeEngine,
    SamplerLog,
    collect_hooks,
    seat_and_freeze,
)


def _tree_hashes(root: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for dirpath, _d, files in os.walk(root):
        for name in files:
            p = Path(dirpath) / name
            if not p.is_symlink():
                out[str(p.relative_to(root))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


@pytest.fixture(scope="module")
def rehearsal_run(tmp_path_factory):
    import contextlib
    import io

    tmp = tmp_path_factory.mktemp("rehearsal-e2e")
    seeded, pilot_dir, _toml, runs, hooks, trace_path = seat_and_freeze(tmp / "pilot")
    pilot_before = _tree_hashes(pilot_dir)
    reh_root = tmp / "rehearsal"
    reh_dir = rh.init_rehearsal_from_frozen(pilot_dir, rehearsal_root=reh_root)
    engine, sampler = FakeEngine(trace_path), SamplerLog()
    all_hooks = {**collect_hooks(seeded, reh_dir, runs, hooks, engine, sampler, real_warmup=True),
                 "rehearsal_root": reh_root}
    err = io.StringIO()  # a module-scoped fixture cannot use capsys
    with contextlib.redirect_stderr(err):
        rc = cmds.campaign_main(
            ["collect", "--campaign", PILOT, "--root", str(reh_root), "--manifest", str(reh_dir / "main.json")],
            runtime_hooks=all_hooks,
        )
    return {
        "tmp": tmp, "rc": rc, "err": err.getvalue(), "pilot_dir": pilot_dir, "pilot_before": pilot_before, "reh_dir": reh_dir,
        "reh_root": reh_root, "runs": runs, "hooks": all_hooks, "seeded_root": seeded.root,
    }


def test_rehearsal_collects_exactly_the_four_runs(rehearsal_run) -> None:
    assert rehearsal_run["rc"] == 0
    ledger = json.loads((rehearsal_run["reh_dir"] / "manifest" / "campaign-ledger.json").read_text())
    done = {rid for rid, e in ledger["runs"].items() if e.get("status") == "COMPLETE"}
    expected = {r.run_id for r in rh.select_rehearsal_runs(rehearsal_run["runs"])}
    assert done == expected and len(done) == 4


def test_every_rehearsal_bundle_carries_the_flag(rehearsal_run) -> None:
    bundles = list((rehearsal_run["reh_dir"] / "raw").glob("*/bundle.json"))
    assert len(bundles) == 4
    assert all(json.loads(b.read_text())["rehearsal"] is True for b in bundles)


def test_the_pilot_directory_is_unchanged(rehearsal_run) -> None:
    assert _tree_hashes(rehearsal_run["pilot_dir"]) == rehearsal_run["pilot_before"]
    assert not (rehearsal_run["pilot_dir"] / "raw").exists() or not any((rehearsal_run["pilot_dir"] / "raw").iterdir())


def test_rehearsal_refuses_calibration_stages(rehearsal_run) -> None:
    for cmd in ("qualify", "estimate", "preflight"):
        argv = [cmd, "--campaign", PILOT, "--root", str(rehearsal_run["reh_root"])]
        if cmd == "qualify":
            argv += ["--authorization", str(rehearsal_run["reh_dir"] / "main.json")]
        if cmd in {"preflight"}:
            argv += ["--release", str(rehearsal_run["reh_dir"] / "manifest" / "release.json")]
        if cmd == "estimate":
            argv += ["--authorization", str(rehearsal_run["reh_dir"] / "main.json")]
        try:
            rc = cmds.campaign_main(argv, runtime_hooks={"rehearsal_root": rehearsal_run["reh_root"]})
        except SystemExit as exc:  # argparse shape differs per command; refusal must come first anyway
            rc = int(exc.code or 2)
        assert rc == 2


def test_a_rehearsal_bundle_in_a_real_campaign_is_refused_everywhere(rehearsal_run, tmp_path: Path) -> None:
    real_root = tmp_path / "campaigns"
    real = real_root / PILOT
    shutil.copytree(rehearsal_run["pilot_dir"], real)
    rid, src = next(
        (b.parent.name, b) for b in (rehearsal_run["reh_dir"] / "raw").glob("*/bundle.json")
    )
    (real / "raw" / rid).mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, real / "raw" / rid / "bundle.json")
    hooks = {"rehearsal_root": rehearsal_run["reh_root"], "test_allow_target_overrides": True}
    assert cmds.campaign_main(["verify", "--campaign", PILOT, "--root", str(real_root), "--measurement-only"],
                              runtime_hooks=hooks) == 2
    assert cmds.campaign_main(["collect", "--campaign", PILOT, "--root", str(real_root),
                               "--manifest", str(real / "main.json")], runtime_hooks=hooks) == 2
    with pytest.raises(campaign_rows.RehearsalDataError):
        campaign_rows.refuse_rehearsal_bundle(json.loads(src.read_text()), rid)


def test_rehearsal_export_name_and_verify_copy_destination(rehearsal_run, tmp_path: Path) -> None:
    reh_root = rehearsal_run["reh_root"]
    bad = cmds.campaign_main(
        ["export", "--campaign", PILOT, "--root", str(reh_root), "--destination", str(tmp_path / "elsewhere")],
        runtime_hooks={"rehearsal_root": reh_root},
    )
    assert bad == 2
    dest = reh_root / "exports" / "run1"
    rc = cmds.campaign_main(
        ["export", "--campaign", PILOT, "--root", str(reh_root), "--destination", str(dest)],
        runtime_hooks={"rehearsal_root": reh_root},
    )
    assert rc == 0
    archive = dest / f"{PILOT}-REHEARSAL.tar"
    sums = dest / f"{PILOT}-REHEARSAL.SHA256SUMS"
    assert archive.is_file() and sums.is_file()
    home = tmp_path / "home"
    results = home / "paper1-results" / "rehearsal" / "run1"
    results.mkdir(parents=True)
    receipts = home / "paper1-results" / "rehearsal" / "receipts"
    receipts.mkdir()
    shutil.copy2(archive, results / archive.name)
    shutil.copy2(sums, results / sums.name)
    refused = cmds.campaign_main(
        ["verify-copy", "--archive", str(results / archive.name), "--sums", str(results / sums.name),
         "--receipt-out", str(home / "receipt.json")],
        runtime_hooks={"results_home": home},
    )
    assert refused == 2
    ok = cmds.campaign_main(
        ["verify-copy", "--archive", str(results / archive.name), "--sums", str(results / sums.name),
         "--receipt-out", str(receipts / "receipt.json")],
        runtime_hooks={"results_home": home},
    )
    assert ok == 0
    assert json.loads((receipts / "receipt.json").read_text())["rehearsal"] is True


def test_rehearsal_resume_after_the_cap(tmp_path: Path, monkeypatch, capsys) -> None:
    """Observed 2026-11-20 (tests only, no src change): after BUDGET_CEILING_EXCEEDED, a second
    collect with the same cap makes no progress (the used time is cumulative in the ledger); only
    with room left under a larger cap do the not-started runs complete, and a PARTIAL run is not
    retried. On the pod the rehearsal cap is fixed, so a capped rehearsal ends INCONCLUSIVE."""
    seeded, pilot_dir, _toml, runs, hooks, trace_path = seat_and_freeze(tmp_path / "pilot")
    reh_root = tmp_path / "rehearsal"
    reh = rh.init_rehearsal_from_frozen(pilot_dir, rehearsal_root=reh_root)

    def collect(cap: float):
        monkeypatch.setattr(rh, "REHEARSAL_MAX_SECONDS", cap)
        engine, sampler = FakeEngine(trace_path), SamplerLog()
        h = {**collect_hooks(seeded, reh, runs, hooks, engine, sampler), "rehearsal_root": reh_root}
        rc = cmds.campaign_main(["collect", "--campaign", PILOT, "--root", str(reh_root),
                                 "--manifest", str(reh / "main.json")], runtime_hooks=h)
        ledger = json.loads((reh / "manifest" / "campaign-ledger.json").read_text())
        return rc, ledger, {rid: e.get("status") for rid, e in ledger["runs"].items()}

    # Deterministic (decision of 2026-11-21, the boot-id test's pattern): a 1e-9 s cap is already past at
    # the first budget check, so no worker starts. One run is then marked PARTIAL in the ledger, as a cap
    # cut leaves it. The old 0.05 s cap raced start-up (about 2/9 runs had no PARTIAL run; T8 gate).
    # "A cap cuts a running run -> PARTIAL" is covered by test_nvidia_remediation_audit.py.
    cap = 1e-9
    rc1, led1, st1 = collect(cap)
    # At this cap the stop comes at the first stage-boundary budget check, before the run loop (so the
    # ledger has no stop_reason): the command reports the budget error.
    assert rc1 == 2 and "collect failed: BudgetExceededError" in capsys.readouterr().err
    assert led1["budget_usage"]["max_seconds"] == cap
    assert set(st1.values()) == {"PLANNED_NOT_STARTED"}  # no worker started
    ledger_path = reh / "manifest" / "campaign-ledger.json"
    ledger = json.loads(ledger_path.read_text())
    cut_id = min(ledger["runs"])
    ledger["runs"][cut_id].update({"status": "PARTIAL", "reason": "BUDGET_CEILING_EXCEEDED"})
    ledger_path.write_text(json.dumps(ledger, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    st1 = {**st1, cut_id: "PARTIAL"}
    cut = {cut_id}

    rc2, _led2, st2 = collect(cap)
    assert rc2 == 2 and st2 == st1  # same cap: no progress

    rc3, _led3, st3 = collect(2700.0)
    assert all(st3[rid] == "COMPLETE" for rid, s in st1.items() if s == "PLANNED_NOT_STARTED")
    assert all(st3[rid] == "PARTIAL" for rid in cut)  # a PARTIAL run is not retried
    assert rc3 == 2


def test_rehearsal_of_a_prior_frozen_pilot_adds_the_extremes_and_both_switches(tmp_path: Path, monkeypatch) -> None:
    """Run-limits record L7 (signed 2026-11-25): a pilot frozen with a timing prior (per-run warm-up
    timeouts) rehearses today's 4 runs, the slowest run of each stage family (E1-P05 among them) and
    both model switches, in one collect process, at reduced targets; every bundle carries the flag."""
    from paper1.nvidia_runtime import NvidiaRuntime
    from tests.operator_workflow_fixtures import REPO_ROOT
    from tests.test_nvidia_warmup_timeouts import _dev_prior

    toml = REPO_ROOT / "configs" / "nvidia-campaign-v4-pilot.toml"
    seeded, pilot_dir, _toml, runs, hooks, trace_path = seat_and_freeze(tmp_path / "pilot", timing_prior=_dev_prior(toml))
    frozen = json.loads((pilot_dir / "manifest" / "main-manifest.json").read_text())["scenario_freeze"]["warmup_timeouts"]
    reh_root = tmp_path / "rehearsal"
    reh = rh.init_rehearsal_from_frozen(pilot_dir, rehearsal_root=reh_root)
    executed: list[str] = []
    original = NvidiaRuntime.execute_run

    def spy(self, run_plan, adapter_kind):
        executed.append(str(run_plan.run_id))
        return original(self, run_plan, adapter_kind)

    monkeypatch.setattr(NvidiaRuntime, "execute_run", spy)
    engine, sampler = FakeEngine(trace_path), SamplerLog()
    h = {**collect_hooks(seeded, reh, runs, hooks, engine, sampler, real_warmup=True), "rehearsal_root": reh_root}
    rc = cmds.campaign_main(["collect", "--campaign", PILOT, "--root", str(reh_root),
                             "--manifest", str(reh / "main.json")], runtime_hooks=h)
    assert rc == 0
    ledger = json.loads((reh / "manifest" / "campaign-ledger.json").read_text())
    done = {rid for rid, e in ledger["runs"].items() if e.get("status") == "COMPLETE"}
    by_id = {r.run_id: r for r in runs}
    assert done == set(executed)
    assert len(executed) == 8  # by the signed run-limits record L7 (2026-11-25)
    cells = {(by_id[rid].model_id, by_id[rid].stage, by_id[rid].cell_id) for rid in executed}
    assert ("main7b", "E1", "P05") in cells  # by the signed run-limits record L7 (2026-11-25)
    assert {(by_id[rid].stage, by_id[rid].cell_id) for rid in executed} >= set(rh.REHEARSAL_CELLS)
    models = [by_id[rid].model_id for rid in executed]
    switches = {(a, b) for a, b in itertools.pairwise(models) if a != b}
    assert switches == {("main7b", "external3b"), ("external3b", "main7b")}  # by the signed run-limits record L7 (2026-11-25)
    assert all(by_id[rid].warmup_min == 100 and rid in frozen for rid in executed)
    bundles = list((reh / "raw").glob("*/bundle.json"))
    assert len(bundles) == 8 and all(json.loads(b.read_text())["rehearsal"] is True for b in bundles)
    # by the signed run-limits record L7 (2026-11-25): the ledger says L7 applied (final review I1)
    assert ledger["rehearsal_selection"]["l7_applied"] is True
    assert sorted(ledger["rehearsal_selection"]["run_ids"]) == sorted(executed)


def test_rehearsal_without_frozen_timeouts_reports_l7_not_applied(rehearsal_run, capsys) -> None:
    """Final review I1: a pilot frozen without a timing prior (the real rental-1 prior has no 3B
    closed-loop cell, so the freeze refuses with it) carries no warm-up timeouts. The rehearsal then runs
    the 4 base runs only: collect says so on stderr and the ledger records ``l7_applied: false``; it does
    not refuse."""
    assert rehearsal_run["rc"] == 0
    assert "REHEARSAL_L7_NOT_APPLIED: no frozen warm-up timeouts; rehearsal uses the 4 base runs" in rehearsal_run["err"]
    ledger = json.loads((rehearsal_run["reh_dir"] / "manifest" / "campaign-ledger.json").read_text())
    selection = ledger["rehearsal_selection"]
    assert selection["l7_applied"] is False and len(selection["run_ids"]) == 4
    assert set(selection["run_ids"]) == {r.run_id for r in rh.select_rehearsal_runs(rehearsal_run["runs"])}
