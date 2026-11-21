"""Signed note 2026-11-21 (unconfirmed-stop resolution, U1–U7).

A cap or watchdog timeout that cuts a run while a worker is blocked leaves ``unsafe_unconfirmed_stop``.
Export used to refuse that campaign forever, so its data could not leave the pod.
``resolve-unconfirmed-stop`` proves that no writer is left and records it. Export (U5) and resume (U7)
then accept the campaign; the cut run stays PARTIAL and the flag's history is kept.

The rehearsal case uses the real trigger: a warmup blocked in one long sleep cannot be cancelled, so
the cap leaves an unconfirmed stop. The real-campaign case injects the same flags into the ledger and
budget usage, as the cut leaves them (the boot-id test's pattern).
"""

from __future__ import annotations

import json
import shutil
import tarfile
import time
from pathlib import Path

import pytest

from paper1 import nvidia_campaign as camp
from paper1 import nvidia_commands as cmds
from paper1 import nvidia_rehearsal as rh
from tests.v4_pilot_collect_fixtures import (
    PILOT,
    FakeEngine,
    SamplerLog,
    collect_hooks,
    seat_and_freeze,
)

CLEAN = {"gpu_probe": lambda: "", "ports_probe": lambda: "22"}


def _resolve(campaign_dir: Path, tmp_path: Path, **over):
    proc = tmp_path / "proc-empty"
    proc.mkdir(exist_ok=True)
    kw = {"operator": "T3 test operator", "runtime_cfg": None, "proc_root": proc, "boot_id": "boot-T", **CLEAN, **over}
    return camp.resolve_unconfirmed_stop(campaign_dir, PILOT, **kw)


def _refusal(campaign_dir: Path, tmp_path: Path, **over) -> str:
    with pytest.raises(camp.UnconfirmedStopResolutionRefused) as info:
        _resolve(campaign_dir, tmp_path, **over)
    return info.value.code


def _ledger(campaign_dir: Path) -> dict:
    return json.loads((campaign_dir / "manifest" / "campaign-ledger.json").read_text())


@pytest.fixture
def cut_rehearsal(tmp_path: Path, monkeypatch):
    """A rehearsal whose first run was cut by the cap with an unconfirmed stop (real trigger)."""
    seeded, pilot_dir, _toml, runs, hooks, trace_path = seat_and_freeze(tmp_path / "pilot")
    reh_root = tmp_path / "rehearsal"
    reh = rh.init_rehearsal_from_frozen(pilot_dir, rehearsal_root=reh_root)

    def collect(cap: float, *, blocked_warmup: bool = False) -> int:
        monkeypatch.setattr(rh, "REHEARSAL_MAX_SECONDS", cap)
        h = {**collect_hooks(seeded, reh, runs, hooks, FakeEngine(trace_path), SamplerLog()), "rehearsal_root": reh_root}
        if blocked_warmup:
            inner = h["warmup_runner"]

            def blocked(run_id, plan, timeout, _inner=inner):
                time.sleep(cap + 1.5)  # one uncancellable call: the stop cannot be confirmed
                return _inner(run_id, plan, timeout)

            h["warmup_runner"] = blocked
        return cmds.campaign_main(["collect", "--campaign", PILOT, "--root", str(reh_root),
                                   "--manifest", str(reh / "main.json")], runtime_hooks=h)

    assert collect(3.0, blocked_warmup=True) == 2
    time.sleep(2.0)  # the blocked worker thread ends; nothing else is live
    return {"reh": reh, "reh_root": reh_root, "collect": collect, "runs": runs}


def _export(root: Path, dest: Path, *, rehearsal: bool) -> int:
    # The real-campaign fixture's runtime-config carries the test target overrides (pilot fixture).
    hooks = {"rehearsal_root": root} if rehearsal else {"test_allow_target_overrides": True}
    return cmds.campaign_main(["export", "--campaign", PILOT, "--root", str(root), "--destination", str(dest)],
                              runtime_hooks=hooks)


def test_rehearsal_cut_by_the_cap_is_resolved_then_exported_and_resumed(cut_rehearsal, tmp_path: Path, capsys) -> None:
    reh, reh_root = cut_rehearsal["reh"], cut_rehearsal["reh_root"]
    ledger = _ledger(reh)
    assert camp.ledger_records_unconfirmed_stop(ledger)
    cut = {rid for rid, e in ledger["runs"].items() if e["status"] == "PARTIAL"}
    assert len(cut) == 1

    # Before resolve: export refused, resume refused.
    assert _export(reh_root, reh_root / "exports" / "before", rehearsal=True) == 2
    assert cut_rehearsal["collect"](2700.0) == 2

    # Resolve refuses while the quarantined lock is there, then after stop-owned for each live sign.
    if (reh / "manifest" / "launcher.lock.json").exists():
        assert _refusal(reh, tmp_path) == "LAUNCHER_LOCK_PRESENT"
    assert cmds.campaign_main(["stop-owned", "--campaign", PILOT, "--root", str(reh_root)],
                              runtime_hooks={"rehearsal_root": reh_root}) == 0
    live = tmp_path / "proc-live" / "4242"
    live.mkdir(parents=True)
    (live / "cmdline").write_bytes(b"python\x00-m\x00x\x00--dir\x00" + str(reh).encode() + b"\x00")
    assert _refusal(reh, tmp_path, proc_root=live.parent) == "LIVE_PROCESS_REFERENCES_CAMPAIGN"
    ctl = tmp_path / "proc-ctl" / "4243"
    ctl.mkdir(parents=True)
    (ctl / "cmdline").write_bytes(b"\x00".join([b"paper1ctl", b"collect", b"--campaign", PILOT.encode(),
                                               b"--root", str(reh_root).encode()]) + b"\x00")
    assert _refusal(reh, tmp_path, proc_root=ctl.parent) == "LIVE_PROCESS_REFERENCES_CAMPAIGN"
    assert _refusal(reh, tmp_path, gpu_probe=lambda: "777") == "GPU_COMPUTE_PROCESS_OR_PROBE_FAILED"
    assert _refusal(reh, tmp_path, gpu_probe=lambda: "ERROR:GPU_PROCESS_PROBE_FAILED") == "GPU_COMPUTE_PROCESS_OR_PROBE_FAILED"
    assert _refusal(reh, tmp_path, ports_probe=lambda: "22 8000") == "VLLM_PORT_OPEN_OR_PROBE_FAILED"
    assert _refusal(reh, tmp_path, ports_probe=lambda: "22 8001", runtime_cfg={"port": 8001}) == "VLLM_PORT_OPEN_OR_PROBE_FAILED"
    assert _refusal(reh, tmp_path, operator=" ") == "OPERATOR_MISSING"
    assert _ledger(reh).get("unconfirmed_stop_resolved") is None  # refusals wrote nothing

    record = _resolve(reh, tmp_path)
    assert record["campaign_id"] == PILOT and record["operator"] == "T3 test operator"
    assert all(record["checks"][name]["passed"] for name in camp.UNCONFIRMED_STOP_RESOLUTION_CHECKS)
    after = _ledger(reh)
    assert after["unsafe_unconfirmed_stop"] is True  # U4: kept
    assert after["unconfirmed_stop_resolved"]["path"] == camp.UNCONFIRMED_STOP_RESOLUTION_RELPATH
    assert _refusal(reh, tmp_path) == "ALREADY_RESOLVED"

    # U5: export accepted; the record is in the archive.
    dest = reh_root / "exports" / "after"
    assert _export(reh_root, dest, rehearsal=True) == 0
    archive, sums = dest / f"{PILOT}-REHEARSAL.tar", dest / f"{PILOT}-REHEARSAL.SHA256SUMS"
    with tarfile.open(archive) as tar:
        assert any(n.endswith(camp.UNCONFIRMED_STOP_RESOLUTION_RELPATH) for n in tar.getnames())
    home = tmp_path / "home"
    results = home / "paper1-results" / "rehearsal" / "after"
    receipts = home / "paper1-results" / "rehearsal" / "receipts"
    results.mkdir(parents=True)
    receipts.mkdir()
    shutil.copy2(archive, results / archive.name)
    shutil.copy2(sums, results / sums.name)
    assert cmds.campaign_main(
        ["verify-copy", "--archive", str(results / archive.name), "--sums", str(results / sums.name),
         "--receipt-out", str(receipts / "receipt.json")], runtime_hooks={"results_home": home}) == 0

    # U7: resume runs only the not-started runs; the cut run stays PARTIAL.
    capsys.readouterr()
    cut_rehearsal["collect"](2700.0)
    assert "unconfirmed stop" not in capsys.readouterr().err
    runs = _ledger(reh)["runs"]
    assert all(runs[rid]["status"] == "PARTIAL" for rid in cut)
    assert all(e["status"] == "COMPLETE" for rid, e in runs.items() if rid not in cut)
    assert _ledger(reh)["unconfirmed_stop_resolved"]["path"] == camp.UNCONFIRMED_STOP_RESOLUTION_RELPATH


def test_a_tampered_record_is_not_a_resolution(cut_rehearsal, tmp_path: Path) -> None:
    reh, reh_root = cut_rehearsal["reh"], cut_rehearsal["reh_root"]
    assert cmds.campaign_main(["stop-owned", "--campaign", PILOT, "--root", str(reh_root)],
                              runtime_hooks={"rehearsal_root": reh_root}) == 0
    _resolve(reh, tmp_path)
    record_path = reh / camp.UNCONFIRMED_STOP_RESOLUTION_RELPATH
    record_path.write_text(record_path.read_text().replace("T3 test operator", "someone else"))
    assert not camp.valid_unconfirmed_stop_resolution(reh, PILOT, _ledger(reh))
    assert _export(reh_root, reh_root / "exports" / "tampered", rehearsal=True) == 2
    assert cut_rehearsal["collect"](2700.0) == 2


def test_the_cli_refuses_with_a_reason(cut_rehearsal, capsys) -> None:
    reh_root = cut_rehearsal["reh_root"]
    capsys.readouterr()
    rc = cmds.campaign_main(["resolve-unconfirmed-stop", "--campaign", PILOT, "--root", str(reh_root),
                             "--operator", "T3 test operator"])
    assert rc == 2
    assert "resolve-unconfirmed-stop refused:" in capsys.readouterr().err  # T11: never silent


def test_nothing_to_resolve_on_a_clean_campaign(tmp_path: Path, monkeypatch) -> None:
    seeded, pilot_dir, _toml, runs, hooks, trace_path = seat_and_freeze(tmp_path / "pilot")
    reh_root = tmp_path / "rehearsal"
    reh = rh.init_rehearsal_from_frozen(pilot_dir, rehearsal_root=reh_root)
    monkeypatch.setattr(rh, "REHEARSAL_MAX_SECONDS", 1e-9)  # stops before any worker starts: a clean stop
    h = {**collect_hooks(seeded, reh, runs, hooks, FakeEngine(trace_path), SamplerLog()), "rehearsal_root": reh_root}
    cmds.campaign_main(["collect", "--campaign", PILOT, "--root", str(reh_root), "--manifest", str(reh / "main.json")],
                       runtime_hooks=h)
    assert not camp.ledger_records_unconfirmed_stop(_ledger(reh))
    assert _refusal(reh, tmp_path) == "NOTHING_TO_RESOLVE"


def test_a_real_v4_campaign_is_resolved_and_exported(tmp_path: Path) -> None:
    """A real v4 campaign takes the same resolution and export path. Resume after a resolution is
    covered by the rehearsal test: this fixture's campaign is terminal once its selected runs finish."""
    seeded, pilot, _toml, runs, hooks, trace_path = seat_and_freeze(tmp_path / "pilot")
    ordered = [r.run_id for r in runs]
    config_path = pilot / "manifest" / "runtime-config.json"

    def collect(run_ids: list[str]) -> int:
        cfg = json.loads(config_path.read_text())
        cfg["run_ids"] = run_ids
        config_path.write_text(json.dumps(cfg, indent=2, sort_keys=True) + "\n")
        h = collect_hooks(seeded, pilot, runs, hooks, FakeEngine(trace_path), SamplerLog())
        return cmds.campaign_main(["collect", "--campaign", PILOT, "--root", str(seeded.root),
                                   "--manifest", str(pilot / "main.json")], runtime_hooks=h)

    assert collect(ordered[:1]) == 0
    # The state an unconfirmed stop leaves (as written by the watchdog and the campaign loop).
    ledger_path = pilot / "manifest" / "campaign-ledger.json"
    ledger = json.loads(ledger_path.read_text())
    for block in (ledger, ledger["budget_usage"]):
        block.update({"unsafe_unconfirmed_stop": True, "stop_confirmed": False,
                      "unconfirmed_stop_reason": "CLEANUP_DEADLINE_EXCEEDED_AT_PHASE_WARMUP"})
    ledger_path.write_text(json.dumps(ledger, indent=2, sort_keys=True) + "\n")
    usage_path = pilot / "manifest" / "budget-usage.json"
    usage = json.loads(usage_path.read_text())
    usage.update({"unsafe_unconfirmed_stop": True, "stop_confirmed": False,
                  "unconfirmed_stop_reason": "CLEANUP_DEADLINE_EXCEEDED_AT_PHASE_WARMUP"})
    usage_path.write_text(json.dumps(usage, indent=2, sort_keys=True) + "\n")
    first_bundle = (pilot / "raw" / ordered[0] / "bundle.json").read_bytes()

    assert _export(seeded.root, tmp_path / "export-before", rehearsal=False) == 2

    record = _resolve(pilot, tmp_path)
    assert record["original_unconfirmed_stop_reason"] == "CLEANUP_DEADLINE_EXCEEDED_AT_PHASE_WARMUP"
    dest = tmp_path / "export-after"
    assert _export(seeded.root, dest, rehearsal=False) == 0
    tars = list(dest.glob("*.tar"))
    assert len(tars) == 1
    with tarfile.open(tars[0]) as tar:
        assert any(n.endswith(camp.UNCONFIRMED_STOP_RESOLUTION_RELPATH) for n in tar.getnames())
    assert (pilot / "raw" / ordered[0] / "bundle.json").read_bytes() == first_bundle  # data untouched
    assert _ledger(pilot)["unsafe_unconfirmed_stop"] is True  # U4: the flag is kept as history


def test_the_report_lists_a_resolved_stop_in_gaps(tmp_path: Path) -> None:
    """U5: the measurement report lists the resolution in its gaps section (never hidden)."""
    from analysis.preregistered import measurement_report_v4 as rep

    campaign_dir = tmp_path / "c"
    (campaign_dir / "manifest").mkdir(parents=True)
    record = {"original_unconfirmed_stop_reason": "WORKER_NOT_STOPPED_AT_PHASE_WARMUP"}
    (campaign_dir / camp.UNCONFIRMED_STOP_RESOLUTION_RELPATH).write_text(json.dumps(record))
    ledger = {"unconfirmed_stop_resolved": {"path": camp.UNCONFIRMED_STOP_RESOLUTION_RELPATH, "sha256": "ab" * 32}}
    runs = {"r1": {"status": "PARTIAL", "reason": "BUDGET_CEILING_EXCEEDED", "stage": "OPEN-DEV", "split": "TRAIN"}}
    gaps = rep._gaps(runs, ledger, campaign_dir)
    assert gaps[0]["run_id"] == "r1"
    assert gaps[1]["status"] == "UNCONFIRMED_STOP_RESOLVED"
    assert gaps[1]["reason"] == "WORKER_NOT_STOPPED_AT_PHASE_WARMUP"
    assert rep._gaps(runs) == gaps[:1]  # no resolution: unchanged
