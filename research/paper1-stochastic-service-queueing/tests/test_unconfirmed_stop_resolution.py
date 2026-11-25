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

import hashlib
import json
import shutil
import tarfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from paper1 import nvidia_campaign as camp
from paper1 import nvidia_commands as cmds
from paper1 import nvidia_rehearsal as rh
from paper1 import nvidia_runtime as rt
from tests.v4_pilot_collect_fixtures import (
    PILOT,
    FakeEngine,
    SamplerLog,
    collect_hooks,
    seat_and_freeze,
)

CLEAN = {"gpu_probe": lambda: "", "ports_probe": lambda: "22"}
# by the signed run-limits record L9 (2026-11-25): one v2 record per resolved stop (was the v1 path).
FIRST_RECORD = camp.UNCONFIRMED_STOP_RESOLUTIONS_DIR + "/1.json"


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
    assert after["unconfirmed_stop_resolved"]["path"] == FIRST_RECORD  # by the signed run-limits record L9 (2026-11-25)
    assert _refusal(reh, tmp_path) == "ALREADY_RESOLVED"

    # U5: export accepted; the record is in the archive.
    dest = reh_root / "exports" / "after"
    assert _export(reh_root, dest, rehearsal=True) == 0
    archive, sums = dest / f"{PILOT}-REHEARSAL.tar", dest / f"{PILOT}-REHEARSAL.SHA256SUMS"
    with tarfile.open(archive) as tar:
        assert any(n.endswith(FIRST_RECORD) for n in tar.getnames())  # by the signed run-limits record L9 (2026-11-25)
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
    assert _ledger(reh)["unconfirmed_stop_resolved"]["path"] == FIRST_RECORD  # by the signed run-limits record L9 (2026-11-25)


def test_a_tampered_record_is_not_a_resolution(cut_rehearsal, tmp_path: Path) -> None:
    reh, reh_root = cut_rehearsal["reh"], cut_rehearsal["reh_root"]
    assert cmds.campaign_main(["stop-owned", "--campaign", PILOT, "--root", str(reh_root)],
                              runtime_hooks={"rehearsal_root": reh_root}) == 0
    _resolve(reh, tmp_path)
    record_path = reh / FIRST_RECORD  # by the signed run-limits record L9 (2026-11-25)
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
    # The state an unconfirmed stop leaves (as written by the watchdog and the campaign loop). Final review
    # M5: a stop marked by the current code carries its id (ruling R18), so the injected one does too.
    _set_stop(pilot, "CLEANUP_DEADLINE_EXCEEDED_AT_PHASE_WARMUP")
    first_bundle = (pilot / "raw" / ordered[0] / "bundle.json").read_bytes()

    assert _export(seeded.root, tmp_path / "export-before", rehearsal=False) == 2

    record = _resolve(pilot, tmp_path)
    assert record["original_unconfirmed_stop_reason"] == "CLEANUP_DEADLINE_EXCEEDED_AT_PHASE_WARMUP"
    dest = tmp_path / "export-after"
    assert _export(seeded.root, dest, rehearsal=False) == 0
    tars = list(dest.glob("*.tar"))
    assert len(tars) == 1
    with tarfile.open(tars[0]) as tar:
        assert any(n.endswith(FIRST_RECORD) for n in tar.getnames())  # by the signed run-limits record L9 (2026-11-25)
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


# ---- Signed run-limits record L9 (2026-11-25): a resolution covers the one stop it resolves.

RENTAL1_REASON = ("warmup for nvidia-campaign-v4-pilot-main7b-E1-P05-FIXED_LENGTH-seed11 has 1 unresolved "
                  "in-flight request(s) after cancel grace")


def _marked_stop_id(reason: str) -> str:
    """A fresh stop id from the real marking path (``BudgetWatchdog.mark_unconfirmed_stop``, ruling R18)."""
    wd = SimpleNamespace(_lock=threading.RLock(), stop_confirmed=True, engine_quiescence_confirmed=True,
                         unsafe_unconfirmed_stop=False, unconfirmed_stop_reason=None, unconfirmed_stop_id=None)
    rt.BudgetWatchdog.mark_unconfirmed_stop(wd, reason)  # type: ignore[arg-type]
    assert wd.unsafe_unconfirmed_stop and len(wd.unconfirmed_stop_id) == 32
    return wd.unconfirmed_stop_id


_FRESH = object()


def _set_stop(campaign_dir: Path, reason: str, stop_id: object = _FRESH) -> str | None:
    """The state an unconfirmed stop leaves: the ledger, its budget block and budget-usage.json. By default
    the stop has a fresh id from the real marking path; ``stop_id=None`` is a stop marked before ids existed."""
    sid = _marked_stop_id(reason) if stop_id is _FRESH else stop_id
    fields = {"unsafe_unconfirmed_stop": True, "stop_confirmed": False, "unconfirmed_stop_reason": reason,
              "unconfirmed_stop_id": sid}
    ledger_path = campaign_dir / "manifest" / "campaign-ledger.json"
    ledger = json.loads(ledger_path.read_text())
    for block in (ledger, ledger["budget_usage"]):
        block.update(fields)
    ledger_path.write_text(json.dumps(ledger, indent=2, sort_keys=True) + "\n")
    usage_path = campaign_dir / "manifest" / "budget-usage.json"
    usage = json.loads(usage_path.read_text())
    usage.update(fields)
    usage_path.write_text(json.dumps(usage, indent=2, sort_keys=True) + "\n")
    return sid  # type: ignore[return-value]


def _stop_owned(reh_root: Path) -> None:
    assert cmds.campaign_main(["stop-owned", "--campaign", PILOT, "--root", str(reh_root)],
                              runtime_hooks={"rehearsal_root": reh_root}) == 0


def _resume_refused_for_the_stop(cut_rehearsal, capsys) -> bool:
    capsys.readouterr()
    rc = cut_rehearsal["collect"](2700.0)
    return rc == 2 and "unconfirmed stop" in capsys.readouterr().err


def test_second_unsafe_stop_needs_new_resolution(cut_rehearsal, tmp_path: Path, capsys) -> None:
    reh, reh_root = cut_rehearsal["reh"], cut_rehearsal["reh_root"]
    _stop_owned(reh_root)
    _resolve(reh, tmp_path)
    assert camp.valid_unconfirmed_stop_resolution(reh, PILOT, _ledger(reh))
    assert _ledger(reh)["unconfirmed_stop_reason"] != "CLIENT_TIMEOUT_WITH_IN_FLIGHT_SERVER_REQUEST"
    # A later, different unsafe stop (the resumed collect cut again): the first record does not cover it.
    _set_stop(reh, "CLIENT_TIMEOUT_WITH_IN_FLIGHT_SERVER_REQUEST")
    assert not camp.valid_unconfirmed_stop_resolution(reh, PILOT, _ledger(reh))
    assert _resume_refused_for_the_stop(cut_rehearsal, capsys)


def test_second_resolution_is_written_and_resume_proceeds(cut_rehearsal, tmp_path: Path, capsys) -> None:
    reh, reh_root = cut_rehearsal["reh"], cut_rehearsal["reh_root"]
    _stop_owned(reh_root)
    first = _resolve(reh, tmp_path)
    assert first["schema_version"] == "paper1-nvidia-unconfirmed-stop-resolution-v2"
    assert _ledger(reh)["unconfirmed_stop_resolved"]["path"] == "manifest/unconfirmed-stop-resolutions/1.json"
    assert _refusal(reh, tmp_path) == "ALREADY_RESOLVED"  # the current stop already has a valid record

    _set_stop(reh, "CLIENT_TIMEOUT_WITH_IN_FLIGHT_SERVER_REQUEST")
    _stop_owned(reh_root)
    ledger_bytes = (reh / "manifest" / "campaign-ledger.json").read_bytes()
    second = _resolve(reh, tmp_path)  # no longer ALREADY_RESOLVED: the current stop has no record
    assert second["stop_reason"] == "CLIENT_TIMEOUT_WITH_IN_FLIGHT_SERVER_REQUEST"
    assert second["original_unconfirmed_stop_reason"] == second["stop_reason"]
    assert second["ledger_sha256_at_resolution"] == hashlib.sha256(ledger_bytes).hexdigest()
    cut = [rid for rid, e in _ledger(reh)["runs"].items() if e["status"] == "PARTIAL"]
    assert len(cut) == 1 and first["run_id"] == cut[0]
    assert second["run_id"] is None  # this injected stop moved no run: the run cannot be named
    after = _ledger(reh)
    assert after["unconfirmed_stop_resolved"]["path"] == "manifest/unconfirmed-stop-resolutions/2.json"
    assert [r["path"] for r in after["unconfirmed_stop_resolution_history"]] == [
        "manifest/unconfirmed-stop-resolutions/1.json", "manifest/unconfirmed-stop-resolutions/2.json"]
    assert (reh / "manifest" / "unconfirmed-stop-resolutions" / "1.json").is_file()  # never overwritten
    assert camp.valid_unconfirmed_stop_resolution(reh, PILOT, after)

    capsys.readouterr()
    cut_rehearsal["collect"](2700.0)
    assert "unconfirmed stop" not in capsys.readouterr().err
    runs = _ledger(reh)["runs"]
    assert all(e["status"] == "COMPLETE" for rid, e in runs.items() if rid not in cut)


def _write_v1_record(campaign_dir: Path, reason: str) -> None:
    """The rental-1 shape: a v1 record at the v1 path, the ledger key pointing to it."""
    record = {
        "schema_version": "paper1-nvidia-unconfirmed-stop-resolution-v1",
        "campaign_id": PILOT,
        "original_unconfirmed_stop_reason": reason,
        "checks": {name: {"passed": True} for name in camp.UNCONFIRMED_STOP_RESOLUTION_CHECKS},
        "resolved_utc": "2026-11-24T10:00:00+00:00",
        "boot_id": "boot-rental-1",
        "operator": "Nguyen Quang Tuan (quangtuanitmo18)",
    }
    raw = (json.dumps(record, indent=2, sort_keys=True) + "\n").encode("utf-8")
    (campaign_dir / "manifest" / "unconfirmed-stop-resolution.json").write_bytes(raw)
    ledger_path = campaign_dir / "manifest" / "campaign-ledger.json"
    ledger = json.loads(ledger_path.read_text())
    ledger["unconfirmed_stop_resolved"] = {"path": "manifest/unconfirmed-stop-resolution.json",
                                           "sha256": hashlib.sha256(raw).hexdigest()}
    ledger_path.write_text(json.dumps(ledger, indent=2, sort_keys=True) + "\n")


def test_v1_resolution_with_matching_stop_still_validates(cut_rehearsal, tmp_path: Path, capsys) -> None:
    """Review Focus 1: rental 1's v1 record, whose original reason equals the ledger's current
    unconfirmed_stop_reason, still validates for the export quiescence gate and for resume."""
    reh, reh_root = cut_rehearsal["reh"], cut_rehearsal["reh_root"]
    _stop_owned(reh_root)
    _set_stop(reh, RENTAL1_REASON, stop_id=None)  # rental 1: marked before stop ids existed
    _write_v1_record(reh, RENTAL1_REASON)
    ledger = _ledger(reh)
    assert ledger["unconfirmed_stop_reason"] == RENTAL1_REASON
    assert camp.valid_unconfirmed_stop_resolution(reh, PILOT, ledger)
    camp._verify_campaign_quiescent_for_export(reh, PILOT, ledger)  # export gate: no refusal
    assert _export(reh_root, reh_root / "exports" / "v1", rehearsal=True) == 0
    # Resume accepts it: only the not-started runs run.
    cut = {rid for rid, e in ledger["runs"].items() if e["status"] == "PARTIAL"}
    capsys.readouterr()
    cut_rehearsal["collect"](2700.0)
    assert "unconfirmed stop" not in capsys.readouterr().err
    runs = _ledger(reh)["runs"]
    assert all(runs[rid]["status"] == "PARTIAL" for rid in cut)
    assert all(e["status"] == "COMPLETE" for rid, e in runs.items() if rid not in cut)


def test_export_gate_uses_current_stop(cut_rehearsal, tmp_path: Path) -> None:
    reh, reh_root = cut_rehearsal["reh"], cut_rehearsal["reh_root"]
    _stop_owned(reh_root)
    _resolve(reh, tmp_path)
    camp._verify_campaign_quiescent_for_export(reh, PILOT, _ledger(reh))  # the resolved stop: accepted
    _set_stop(reh, "WORKER_NOT_STOPPED_AT_PHASE_REQUEST")
    with pytest.raises(camp.CompetingLauncherError, match="unconfirmed stop"):
        camp._verify_campaign_quiescent_for_export(reh, PILOT, _ledger(reh))
    assert _export(reh_root, reh_root / "exports" / "second-stop", rehearsal=True) == 2
    # The same holds for a v1 record: a different current stop is not covered.
    v1 = tmp_path / "v1"
    shutil.copytree(reh, v1, symlinks=True)
    _set_stop(v1, RENTAL1_REASON, stop_id=None)
    _write_v1_record(v1, RENTAL1_REASON)
    camp._verify_campaign_quiescent_for_export(v1, PILOT, _ledger(v1))
    _set_stop(v1, "WORKER_NOT_STOPPED_AT_PHASE_REQUEST")
    with pytest.raises(camp.CompetingLauncherError, match="unconfirmed stop"):
        camp._verify_campaign_quiescent_for_export(v1, PILOT, _ledger(v1))


def test_a_second_real_cut_with_the_same_reason_text_needs_new_resolution(cut_rehearsal, tmp_path: Path,
                                                                          capsys) -> None:
    """The watchdog's reasons are generic (``WORKER_NOT_STOPPED_AT_PHASE_WARMUP``): a second cut in the same
    phase repeats the text. The record also binds the runs' statuses, so the resumed run that was cut
    again is a new stop (run-limits record L9)."""
    reh, reh_root = cut_rehearsal["reh"], cut_rehearsal["reh_root"]
    _stop_owned(reh_root)
    reason_1 = _ledger(reh)["unconfirmed_stop_reason"]
    first = _resolve(reh, tmp_path)
    used = json.loads((reh / "manifest" / "budget-usage.json").read_text())["authorization_elapsed_seconds"]
    # The resumed collect is cut again, by the same trigger (a blocked warm-up under the cap).
    assert cut_rehearsal["collect"](used + 3.0, blocked_warmup=True) == 2
    time.sleep(2.0)
    ledger = _ledger(reh)
    assert camp.ledger_records_unconfirmed_stop(ledger)
    assert ledger["unconfirmed_stop_reason"] == reason_1  # the same text
    assert not camp.valid_unconfirmed_stop_resolution(reh, PILOT, ledger)
    assert _resume_refused_for_the_stop(cut_rehearsal, capsys)
    _stop_owned(reh_root)
    second = _resolve(reh, tmp_path)
    assert second["run_id"] != first["run_id"]
    assert not _resume_refused_for_the_stop(cut_rehearsal, capsys)


def test_v1_record_does_not_cover_a_stop_that_has_an_id(cut_rehearsal, tmp_path: Path) -> None:
    """Ruling R18: a v1 record (no id) never validates a stop marked with an id, even with the same reason."""
    reh, reh_root = cut_rehearsal["reh"], cut_rehearsal["reh_root"]
    _stop_owned(reh_root)
    _set_stop(reh, RENTAL1_REASON)  # the same text, but a stop with an id
    _write_v1_record(reh, RENTAL1_REASON)
    assert not camp.valid_unconfirmed_stop_resolution(reh, PILOT, _ledger(reh))
    with pytest.raises(camp.CompetingLauncherError, match="unconfirmed stop"):
        camp._verify_campaign_quiescent_for_export(reh, PILOT, _ledger(reh))


def test_stop_ids_round_trip_through_ledger_and_usage(cut_rehearsal, tmp_path: Path, capsys) -> None:
    """Ruling R18: the real cut stamps one id into the ledger, its budget block and budget-usage.json; the
    record carries it; an accepted resume clears it everywhere."""
    reh, reh_root = cut_rehearsal["reh"], cut_rehearsal["reh_root"]
    ledger = _ledger(reh)
    usage = json.loads((reh / "manifest" / "budget-usage.json").read_text())
    sid = ledger["unconfirmed_stop_id"]
    assert type(sid) is str and len(sid) == 32
    assert ledger["budget_usage"]["unconfirmed_stop_id"] == sid
    assert usage["unconfirmed_stop_id"] == sid
    _stop_owned(reh_root)
    record = _resolve(reh, tmp_path)
    assert record["unconfirmed_stop_id"] == sid
    capsys.readouterr()
    cut_rehearsal["collect"](2700.0)
    assert "unconfirmed stop" not in capsys.readouterr().err
    after = _ledger(reh)
    after_usage = json.loads((reh / "manifest" / "budget-usage.json").read_text())
    assert after.get("unconfirmed_stop_id") is None
    assert after["budget_usage"].get("unconfirmed_stop_id") is None
    assert after_usage.get("unconfirmed_stop_id") is None


def test_two_consecutive_startup_unsafe_stops_need_two_resolutions(cut_rehearsal, tmp_path: Path, capsys) -> None:
    """Review round 1, ruling R18: a startup-phase stop runs before the run is marked STARTED, so a repeat
    gives the same deterministic reason and moves no run. Only the stop id tells the two stops apart."""
    reh, reh_root = cut_rehearsal["reh"], cut_rehearsal["reh_root"]
    reason = "CLEANUP_DEADLINE_EXCEEDED_AT_PHASE_STARTUP"
    _stop_owned(reh_root)
    first_id = _set_stop(reh, reason)
    statuses = {rid: e["status"] for rid, e in _ledger(reh)["runs"].items()}
    first = _resolve(reh, tmp_path)
    assert first["unconfirmed_stop_id"] == first_id
    assert camp.valid_unconfirmed_stop_resolution(reh, PILOT, _ledger(reh))

    second_id = _set_stop(reh, reason)  # the same reason, no run moved: only the id differs
    assert second_id != first_id
    assert {rid: e["status"] for rid, e in _ledger(reh)["runs"].items()} == statuses
    assert not camp.valid_unconfirmed_stop_resolution(reh, PILOT, _ledger(reh))
    with pytest.raises(camp.CompetingLauncherError, match="unconfirmed stop"):
        camp._verify_campaign_quiescent_for_export(reh, PILOT, _ledger(reh))
    assert _export(reh_root, reh_root / "exports" / "second-startup-stop", rehearsal=True) == 2
    assert _resume_refused_for_the_stop(cut_rehearsal, capsys)

    _stop_owned(reh_root)
    second = _resolve(reh, tmp_path)
    assert second["unconfirmed_stop_id"] == second_id
    assert _ledger(reh)["unconfirmed_stop_resolved"]["path"] == "manifest/unconfirmed-stop-resolutions/2.json"
    camp._verify_campaign_quiescent_for_export(reh, PILOT, _ledger(reh))
    assert not _resume_refused_for_the_stop(cut_rehearsal, capsys)


# ---- Final review of the run-limits work (2026-11-25): I3 and M5.

NEW_REASON = "CLIENT_TIMEOUT_WITH_IN_FLIGHT_SERVER_REQUEST"


def _usage(campaign_dir: Path) -> dict:
    return json.loads((campaign_dir / "manifest" / "budget-usage.json").read_text())


def _stop_in_usage_only(campaign_dir: Path, reason: str) -> str:
    """A new stop B that only budget-usage.json records (the watchdog persisted it; the ledger write that
    would follow never happened, e.g. a SIGKILL in between)."""
    sid = _marked_stop_id(reason)
    path = campaign_dir / "manifest" / "budget-usage.json"
    usage = _usage(campaign_dir)
    usage.update({"unsafe_unconfirmed_stop": True, "stop_confirmed": False, "unconfirmed_stop_reason": reason,
                  "unconfirmed_stop_id": sid})
    path.write_text(json.dumps(usage, indent=2, sort_keys=True) + "\n")
    return sid


def test_a_resolved_old_stop_in_the_ledger_never_covers_a_new_stop_in_usage(cut_rehearsal, tmp_path: Path,
                                                                           capsys) -> None:
    """Final review I3 (by the signed run-limits record L9, 2026-11-25): the ledger names an old stop A
    with a valid record, budget-usage.json a new stop B. The watchdog keeps B (never turned into A on a
    persist), resume refuses, resolve writes a record bound to B (not ALREADY_RESOLVED), resume proceeds,
    and record A never validates B."""
    reh, reh_root = cut_rehearsal["reh"], cut_rehearsal["reh_root"]
    _stop_owned(reh_root)
    first = _resolve(reh, tmp_path)
    a_id = first["unconfirmed_stop_id"]
    b_id = _stop_in_usage_only(reh, NEW_REASON)
    assert b_id != a_id
    assert not camp.valid_unconfirmed_stop_resolution(reh, PILOT, _ledger(reh),
                                                      usage=camp.read_budget_usage_for_resolution(reh))

    # A watchdog loaded from this state and persisted keeps B (the loader does not overwrite it with A).
    usage = _usage(reh)
    wd = rt.BudgetWatchdog(campaign_id=PILOT, campaign_dir=reh, authorization_sha256=usage["authorization_sha256"],
                           max_seconds=2700.0, max_usd=2.0)
    assert (wd.unconfirmed_stop_reason, wd.unconfirmed_stop_id) == (NEW_REASON, b_id)
    wd.persist()
    assert (wd.unconfirmed_stop_reason, wd.unconfirmed_stop_id) == (NEW_REASON, b_id)
    assert (_usage(reh)["unconfirmed_stop_reason"], _usage(reh)["unconfirmed_stop_id"]) == (NEW_REASON, b_id)

    # Resume refuses, twice (the refused attempt changes nothing).
    for _ in range(2):
        assert _resume_refused_for_the_stop(cut_rehearsal, capsys)
        assert _usage(reh)["unconfirmed_stop_id"] == b_id
    _stop_owned(reh_root)

    second = _resolve(reh, tmp_path)  # not ALREADY_RESOLVED: record A does not cover B
    assert (second["stop_reason"], second["unconfirmed_stop_id"]) == (NEW_REASON, b_id)
    ledger = _ledger(reh)
    assert ledger["unconfirmed_stop_resolved"]["path"] == "manifest/unconfirmed-stop-resolutions/2.json"
    # Record A, pointed to again, never validates B.
    with_a = {**ledger, "unconfirmed_stop_resolved": ledger["unconfirmed_stop_resolution_history"][0]}
    assert not camp.valid_unconfirmed_stop_resolution(reh, PILOT, with_a,
                                                      usage=camp.read_budget_usage_for_resolution(reh))
    assert camp.valid_unconfirmed_stop_resolution(reh, PILOT, ledger,
                                                  usage=camp.read_budget_usage_for_resolution(reh))
    assert not _resume_refused_for_the_stop(cut_rehearsal, capsys)


def test_resolve_refuses_a_stop_without_id_unless_the_ledger_is_pre_r18(cut_rehearsal, tmp_path: Path) -> None:
    """Final review M5 (by the signed run-limits record L9, 2026-11-25, ruling R18): a v2 record with a null
    stop id would cover any later id-less stop. Resolve refuses STOP_ID_MISSING, except for a ledger
    from before stop ids (no ``unconfirmed_stop_id`` key anywhere, the rental-1 shape)."""
    reh, reh_root = cut_rehearsal["reh"], cut_rehearsal["reh_root"]
    _stop_owned(reh_root)
    _set_stop(reh, RENTAL1_REASON, stop_id=None)  # a post-R18 ledger (it has the key) with an id-less stop
    assert _refusal(reh, tmp_path) == "STOP_ID_MISSING"
    assert _ledger(reh).get("unconfirmed_stop_resolved") is None

    for name in ("campaign-ledger.json", "budget-usage.json"):  # the pre-R18 shape: no key at all
        path = reh / "manifest" / name
        doc = json.loads(path.read_text())
        doc.pop("unconfirmed_stop_id")
        if type(doc.get("budget_usage")) is dict:
            doc["budget_usage"].pop("unconfirmed_stop_id", None)
        path.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n")
    record = _resolve(reh, tmp_path)
    assert record["unconfirmed_stop_id"] is None and record["stop_reason"] == RENTAL1_REASON
    assert camp.valid_unconfirmed_stop_resolution(reh, PILOT, _ledger(reh))
