"""Sample-size record 2026-12-04 §6D.5 F3 (and 6D.12 item 3): admission session discovery, seal status,
segment-equals-slice check, and the visible post-stop check in qualify. Synthetic campaign trees only.
"""

from __future__ import annotations

import json
import tarfile
from pathlib import Path

import paper1.nvidia_qualification as qual
import paper1.nvidia_runtime as rt
from paper1 import nvidia_commands as cmds
from paper1.nvidia_campaign import (
    SEALED_FINAL_ADMISSION_LOG_SUBDIR,
    export_campaign_archive,
    verify_campaign_copy,
)
from paper1.nvidia_commands import _qualify_post_stop_admission_check
from paper1.nvidia_contract import expand_runs, load_campaign
from paper1.nvidia_raw_evidence import (
    admission_integrity_problems,
    admission_segment_problems,
    admission_session_status,
    admission_session_traces,
    seal_unsealed_admission_sessions,
)
from paper1.vllm_admission import (
    AdmissionEvent,
    _serialize_event_bytes,
    collector_receipt_path,
    seal_trace_from_file,
)
from tests.test_nvidia_campaign import FakeBackend, _make_test_runner
from tests.test_nvidia_patch_evidence_gaps import _qualify
from tests.test_nvidia_v4_freeze_estimate_e2e import DEV, _Seeded

CAMPAIGN_ID = "main-v4-synthetic"


def _event(seq: int, rid: str, kind: str) -> AdmissionEvent:
    return AdmissionEvent(
        request_id=rid,
        engine_request_id=f"eng-{rid}",
        event_kind=kind,
        decision_id=None,
        monotonic_ns=1_000_000 + seq,
        clock_domain_id="synthetic-clock",
        running_ids=(),
        waiting_ids=(),
        preempted_ids=(),
        terminal_reason="stop" if kind == "COMPLETED" else None,
        external_request_id=f"ext-{rid}",
        event_seq=seq,
    )


def _trace_bytes(rids: tuple[str, ...] = ("r0", "r1", "r2"), start: int = 0) -> bytes:
    lines: list[bytes] = []
    seq = start
    for rid in rids:
        for kind in ("QUEUED", "FIRST_SCHEDULED", "COMPLETED"):
            lines.append(_serialize_event_bytes(_event(seq, rid, kind)))
            seq += 1
    return b"".join(lines)


def _session(campaign: Path, rel_dir: str, name: str, data: bytes | None = None) -> Path:
    trace = campaign / rel_dir / name
    trace.parent.mkdir(parents=True, exist_ok=True)
    trace.write_bytes(_trace_bytes() if data is None else data)
    collector_receipt_path(trace).write_text(
        json.dumps({"flush_status": "IN_PROGRESS"}), encoding="utf-8"
    )
    return trace


def _campaign(tmp_path: Path) -> Path:
    root = tmp_path / CAMPAIGN_ID
    root.mkdir(parents=True, exist_ok=True)
    return root


def test_only_session_traces_with_a_receipt_are_listed(tmp_path: Path) -> None:
    root = _campaign(tmp_path)
    session = _session(root, "logs/admission", "admission-main7b-c.jsonl")
    final_session = _session(root, SEALED_FINAL_ADMISSION_LOG_SUBDIR, "admission-main7b-c-2.jsonl")
    sidecar = root / "raw" / "run-1" / "evidence" / "admission-trace.jsonl"
    sidecar.parent.mkdir(parents=True)
    sidecar.write_bytes(_trace_bytes())
    no_receipt = root / "logs" / "admission" / "admission-main7b-c-3.jsonl"
    no_receipt.write_bytes(_trace_bytes())

    assert admission_session_traces(root) == sorted([session, final_session])
    assert admission_session_traces(root, include_sealed_final=False) == [session]


def test_a_symlinked_session_is_not_listed(tmp_path: Path) -> None:
    root = _campaign(tmp_path)
    real = _session(tmp_path / "elsewhere", "x", "admission-main7b-c.jsonl")
    link = root / "logs" / "admission" / "admission-main7b-c.jsonl"
    link.parent.mkdir(parents=True)
    link.symlink_to(real)
    collector_receipt_path(link).write_text("{}", encoding="utf-8")

    assert admission_session_traces(root) == []


def test_status_follows_the_seal(tmp_path: Path) -> None:
    root = _campaign(tmp_path)
    trace = _session(root, "logs/admission", "admission-main7b-c.jsonl")

    assert admission_session_status(trace) == "UNSEALED"
    seal_trace_from_file(trace, stop_mode="drain")
    assert admission_session_status(trace) == "SEALED"
    with trace.open("ab") as handle:
        handle.write(_serialize_event_bytes(_event(9, "r9", "QUEUED")))
    assert admission_session_status(trace) == "SEAL_STALE"


def test_a_failed_seal_is_reported(tmp_path: Path) -> None:
    root = _campaign(tmp_path)
    trace = _session(root, "logs/admission", "admission-main7b-c.jsonl", _trace_bytes()[:-1])
    seal_trace_from_file(trace, stop_mode="no_drain")

    assert admission_session_status(trace) == "SEAL_FAILED"


def test_seal_unsealed_sessions_seals_only_the_unsealed_ones(tmp_path: Path) -> None:
    root = _campaign(tmp_path)
    sealed = _session(root, "logs/admission", "admission-main7b-c.jsonl")
    seal_trace_from_file(sealed, stop_mode="drain")
    open_one = _session(root, "logs/admission", "admission-main7b-c-2.jsonl")
    open_final = _session(root, SEALED_FINAL_ADMISSION_LOG_SUBDIR, "admission-main7b-c-3.jsonl")

    names = seal_unsealed_admission_sessions(root, stop_mode="stop_owned")

    assert sorted(names) == sorted(
        [p.relative_to(root).as_posix() for p in (open_one, open_final)]
    )
    assert admission_session_status(open_one) == "SEALED"
    assert admission_session_status(open_final) == "SEALED"
    assert seal_unsealed_admission_sessions(root, stop_mode="stop_owned") == []


# --- Task 6: segment-equals-slice and the export defect marker ---------------------------------------


def _run_bundle(
    root: Path, run_id: str, sidecar: bytes, *, offset: int | None, split_dir: str = "raw",
    campaign_id: str | None = None,
) -> None:
    run_dir = root / split_dir / run_id
    (run_dir / "evidence").mkdir(parents=True)
    (run_dir / "evidence" / "admission-trace.jsonl").write_bytes(sidecar)
    source = f"/workspace/campaigns/{campaign_id or root.name}/logs/admission/admission-main7b-c.jsonl"
    segment = None if offset is None else {"byte_offset": offset, "first_event_seq": 0}
    bundle = {
        "outcome": {
            "raw_evidence": {
                "status": "CAPTURED",
                "admission_trace_source_path": source,
                "admission_trace_segment": segment,
            }
        }
    }
    (run_dir / "bundle.json").write_text(json.dumps(bundle), encoding="utf-8")


def _two_run_tree(tmp_path: Path) -> tuple[Path, dict[str, dict[str, object]], bytes, bytes]:
    root = _campaign(tmp_path)
    first = _trace_bytes(("a0", "a1"), start=0)
    second = _trace_bytes(("b0",), start=6)
    _session(root, "logs/admission", "admission-main7b-c.jsonl", first + second)
    _run_bundle(root, "run-1", first, offset=None)
    _run_bundle(root, "run-2", second, offset=len(first))
    runs = {
        "run-1": {"run_id": "run-1", "split": "TRAIN", "status": "COMPLETE"},
        "run-2": {"run_id": "run-2", "split": "TRAIN", "status": "COMPLETE"},
    }
    return root, runs, first, second


def test_a_segment_equal_to_its_slice_passes(tmp_path: Path) -> None:
    root, runs, _first, _second = _two_run_tree(tmp_path)

    assert admission_segment_problems(root, runs, campaign_id=root.name) == []
    assert admission_segment_problems(root, runs, run_ids={"run-2"}, campaign_id=root.name) == []


def test_a_changed_byte_is_a_segment_mismatch(tmp_path: Path) -> None:
    root, runs, _first, _second = _two_run_tree(tmp_path)
    sidecar = root / "raw" / "run-2" / "evidence" / "admission-trace.jsonl"
    data = bytearray(sidecar.read_bytes())
    data[10] ^= 0x01
    sidecar.write_bytes(bytes(data))

    assert admission_segment_problems(root, runs, campaign_id=root.name) == ["ADMISSION_SEGMENT_MISMATCH:run-2"]


def test_a_missing_session_file_is_reported(tmp_path: Path) -> None:
    root, runs, _first, _second = _two_run_tree(tmp_path)
    (root / "logs" / "admission" / "admission-main7b-c.jsonl").unlink()

    assert admission_segment_problems(root, runs, campaign_id=root.name) == [
        "ADMISSION_SEGMENT_SOURCE_MISSING:run-1",
        "ADMISSION_SEGMENT_SOURCE_MISSING:run-2",
    ]


def test_an_unreadable_bundle_is_reported(tmp_path: Path) -> None:
    root, runs, _first, _second = _two_run_tree(tmp_path)
    (root / "raw" / "run-1" / "bundle.json").write_text("{not json", encoding="utf-8")

    assert admission_segment_problems(root, runs, campaign_id=root.name) == ["ADMISSION_SEGMENT_UNREADABLE:run-1"]


def test_runs_not_complete_are_not_checked(tmp_path: Path) -> None:
    root, runs, _first, _second = _two_run_tree(tmp_path)
    (root / "raw" / "run-2" / "evidence" / "admission-trace.jsonl").write_bytes(b"changed\n")
    runs["run-2"]["status"] = "PARTIAL"

    assert admission_segment_problems(root, runs, campaign_id=root.name) == []


def test_a_final_run_is_read_from_sealed_final(tmp_path: Path) -> None:
    root = _campaign(tmp_path)
    data = _trace_bytes(("f0",))
    _session(root, "logs/admission", "admission-main7b-c.jsonl", data)
    _run_bundle(root, "run-f", data, offset=0, split_dir="sealed-final")
    runs = {"run-f": {"run_id": "run-f", "split": "FINAL", "status": "COMPLETE"}}

    assert admission_segment_problems(root, runs, campaign_id=root.name) == []


def test_segments_check_on_an_extract_dir_named_otherwise(tmp_path: Path) -> None:
    """A2 final review I2: the report runs on ``$R/extract``; the campaign id comes from the ledger, not from
    the directory name."""
    root = tmp_path / "extract"
    root.mkdir()
    first = _trace_bytes(("a0", "a1"), start=0)
    second = _trace_bytes(("b0",), start=6)
    session = _session(root, "logs/admission", "admission-main7b-c.jsonl", first + second)
    _run_bundle(root, "run-1", first, offset=None, campaign_id=CAMPAIGN_ID)
    _run_bundle(root, "run-2", second, offset=len(first), campaign_id=CAMPAIGN_ID)
    runs = {
        "run-1": {"run_id": "run-1", "split": "TRAIN", "status": "COMPLETE"},
        "run-2": {"run_id": "run-2", "split": "TRAIN", "status": "COMPLETE"},
    }
    seal_trace_from_file(session, stop_mode="drain")

    assert admission_segment_problems(root, runs, campaign_id=CAMPAIGN_ID) == []
    assert admission_integrity_problems(root, {"campaign_id": CAMPAIGN_ID, "runs": runs}) == []
    sidecar = root / "raw" / "run-2" / "evidence" / "admission-trace.jsonl"
    sidecar.write_bytes(b"changed\n")
    assert admission_integrity_problems(root, {"campaign_id": CAMPAIGN_ID, "runs": runs}) == [
        "ADMISSION_SEGMENT_MISMATCH:run-2"
    ]


def test_integrity_problems_list_unsealed_sessions_and_segment_defects(tmp_path: Path) -> None:
    root, runs, _first, _second = _two_run_tree(tmp_path)
    ledger = {"runs": runs}

    assert admission_integrity_problems(root, ledger) == [
        "ADMISSION_SESSION_UNSEALED:logs/admission/admission-main7b-c.jsonl"
    ]
    seal_trace_from_file(root / "logs" / "admission" / "admission-main7b-c.jsonl", stop_mode="drain")
    assert admission_integrity_problems(root, ledger) == []


def _exported_inventory(archive: Path) -> dict[str, object]:
    with tarfile.open(archive, "r:") as tf:
        member = tf.extractfile("manifest/export-inventory.json")
        assert member is not None
        return json.loads(member.read().decode("utf-8"))


def _exportable_runner(tmp_path: Path):
    # Built as in tests/test_nvidia_campaign.py::test_export_and_verify_copy_rejects_traversal_...
    config = load_campaign(Path("configs/nvidia-campaign-v1.toml"))
    runner = _make_test_runner(
        campaign_id="p1-nv-20261015T120000Z-export",
        root_dir=tmp_path / "campaign",
        runs=expand_runs(config)[:2],
        backend=FakeBackend(),
    )
    runner.initialize_ledger()
    runner.resume_collection()
    return runner


def test_export_marks_an_unsealed_session_and_still_exports(tmp_path: Path) -> None:
    # Reviewer ruling 1: export never refuses on an evidence defect; it marks the inventory.
    runner = _exportable_runner(tmp_path)
    trace = _session(Path(runner.root_dir), "logs/admission", "admission-main7b-c.jsonl")

    archive, sums = export_campaign_archive(runner.root_dir, tmp_path / "export-1")

    assert _exported_inventory(archive)["admission_evidence_defects"] == [
        "ADMISSION_SESSION_UNSEALED:logs/admission/admission-main7b-c.jsonl"
    ]
    receipt = verify_campaign_copy(archive, sums_path=sums, receipt_out=tmp_path / "r1.json")
    assert receipt["completed_runs"] == 2

    seal_trace_from_file(trace, stop_mode="drain")
    archive, _sums = export_campaign_archive(runner.root_dir, tmp_path / "export-2")
    assert _exported_inventory(archive)["admission_evidence_defects"] == []


def test_export_records_vllm_truncation_flags_by_existence_only(tmp_path: Path) -> None:
    """A2 final review I4 (ruling): export lists each ``<log>.truncated`` flag of logs/vllm and of
    sealed-final/logs/vllm in the inventory; a FINAL log is never opened (its content here has no marker)."""
    runner = _exportable_runner(tmp_path)
    root = Path(runner.root_dir)
    exported = export_campaign_archive(runner.root_dir, tmp_path / "export-0")[0]
    assert _exported_inventory(exported)["vllm_log_truncations"] == []
    dev = root / "logs" / "vllm"
    final = root / "sealed-final" / "logs" / "vllm"
    for d in (dev, final):
        d.mkdir(parents=True, exist_ok=True)
    (dev / "main7b-C-1.log").write_bytes(b"x\n")
    (dev / "main7b-C-1.log.truncated").write_bytes(b"")
    (dev / "main7b-C-2.log").write_bytes(b"y\n")
    (final / "main7b-C-3.log").write_bytes(b"no marker in here\n")
    (final / "main7b-C-3.log.truncated").write_bytes(b"")

    archive, _sums = export_campaign_archive(runner.root_dir, tmp_path / "export")

    assert _exported_inventory(archive)["vllm_log_truncations"] == [
        "logs/vllm/main7b-C-1.log",
        "sealed-final/logs/vllm/main7b-C-3.log",
    ]


def test_export_marks_a_failed_seal(tmp_path: Path) -> None:
    runner = _exportable_runner(tmp_path)
    trace = _session(
        Path(runner.root_dir), "logs/admission", "admission-main7b-c.jsonl", _trace_bytes()[:-1]
    )
    seal_trace_from_file(trace, stop_mode="drain")

    archive, _sums = export_campaign_archive(runner.root_dir, tmp_path / "export")

    assert _exported_inventory(archive)["admission_evidence_defects"] == [
        "ADMISSION_SESSION_SEAL_FAILED:logs/admission/admission-main7b-c.jsonl"
    ]


# --- Task 7: the visible post-stop check in qualify (6D.12 item 3) ------------------------------------


def test_qualify_refuses_when_a_session_is_not_sealed(tmp_path: Path) -> None:
    root = _campaign(tmp_path)
    good = _session(root, "logs/admission", "admission-main7b-c.jsonl")
    seal_trace_from_file(good, stop_mode="drain")
    bad = _session(root, "logs/admission", "admission-main7b-c-2.jsonl", _trace_bytes()[:-1])
    seal_trace_from_file(bad, stop_mode="drain")

    assert _qualify_post_stop_admission_check(root) == ("logs/admission/admission-main7b-c-2.jsonl:SEAL_FAILED",)

    bad.write_bytes(_trace_bytes())
    Path(f"{bad}.seal.json").unlink()
    seal_trace_from_file(bad, stop_mode="drain")
    assert _qualify_post_stop_admission_check(root) == ()


def test_qualify_check_reports_an_unsealed_session(tmp_path: Path) -> None:
    root = _campaign(tmp_path)
    _session(root, "logs/admission", "admission-main7b-c.jsonl")

    assert _qualify_post_stop_admission_check(root) == ("logs/admission/admission-main7b-c.jsonl:UNSEALED",)


# --- Fix round 1 (review of batch 2) ------------------------------------------------------------------


def test_the_same_trace_name_in_logs_and_sealed_final_is_told_apart(tmp_path: Path) -> None:
    # Review I2: the FINAL log directory restarts the name sequence at -c.jsonl, so sessions are named
    # by their campaign-relative path in every code, return value and qualify detail.
    root = _campaign(tmp_path)
    qualify_session = _session(root, "logs/admission", "admission-main7b-c.jsonl")
    final_session = _session(root, SEALED_FINAL_ADMISSION_LOG_SUBDIR, "admission-main7b-c.jsonl")
    final_label = f"{SEALED_FINAL_ADMISSION_LOG_SUBDIR}/admission-main7b-c.jsonl"

    assert admission_integrity_problems(root, {"runs": {}}) == [
        "ADMISSION_SESSION_UNSEALED:logs/admission/admission-main7b-c.jsonl",
        f"ADMISSION_SESSION_UNSEALED:{final_label}",
    ]
    assert _qualify_post_stop_admission_check(root) == (
        "logs/admission/admission-main7b-c.jsonl:UNSEALED",
        f"{final_label}:UNSEALED",
    )

    seal_trace_from_file(qualify_session, stop_mode="drain")
    assert admission_integrity_problems(root, {"runs": {}}) == [f"ADMISSION_SESSION_UNSEALED:{final_label}"]
    assert seal_unsealed_admission_sessions(root, stop_mode="stop_owned") == [final_label]
    assert admission_session_status(final_session) == "SEALED"


def _cli_export(runner, dest: Path) -> int:
    root_dir = Path(runner.root_dir)
    return cmds.campaign_main(
        ["export", "--campaign", root_dir.name, "--root", str(root_dir.parent), "--destination", str(dest)],
        runtime_hooks={"test_allow_target_overrides": True},
    )


def test_cli_export_reports_admission_defects_and_names_the_remedy(tmp_path: Path, capsys) -> None:
    # Review I1: export never refuses (rc 0) but the operator sees the defects on the pod.
    runner = _exportable_runner(tmp_path)
    _session(Path(runner.root_dir), "logs/admission", "admission-main7b-c.jsonl")
    capsys.readouterr()

    assert _cli_export(runner, tmp_path / "export") == 0

    out, err = capsys.readouterr()
    payload = json.loads(out.strip().splitlines()[-1])
    assert payload["admission_evidence_defects"] == [
        "ADMISSION_SESSION_UNSEALED:logs/admission/admission-main7b-c.jsonl"
    ]
    assert "WARNING" in err
    assert "ADMISSION_SESSION_UNSEALED" in err
    assert "paper1ctl stop-owned" in err


def test_cli_export_of_a_clean_campaign_carries_an_empty_defect_list(tmp_path: Path, capsys) -> None:
    runner = _exportable_runner(tmp_path)
    capsys.readouterr()

    assert _cli_export(runner, tmp_path / "export") == 0

    out, err = capsys.readouterr()
    assert json.loads(out.strip().splitlines()[-1])["admission_evidence_defects"] == []
    assert "WARNING" not in err


class _StoppingManager:
    """Stands in for the lifecycle manager in qualify; its stop leaves a session unsealed."""

    leave_unsealed = True

    def __init__(self, *, campaign_dir, runtime_cfg, watchdog=None, runtime=None) -> None:
        self.campaign_dir = Path(campaign_dir)

    def switch_model(self, *_a, **_k) -> None:
        return None

    def drain_and_stop(self) -> None:
        if _StoppingManager.leave_unsealed:
            _session(self.campaign_dir, "logs/admission", "admission-main7b-c.jsonl")


def _qualify_with_stopping_manager(tmp_path: Path, monkeypatch, *, cb_ratio: float):
    fixture = qual.make_overhead_fixture(cb_ratio=cb_ratio, ba_ratio=1.00)
    report = qual.run_qualification(fixture.config, fixture.backend)
    monkeypatch.setattr(rt, "SingleGpuServerLifecycleManager", _StoppingManager)
    monkeypatch.setattr(qual, "run_live_qualification_probes", lambda **_k: report)

    def never_called(*_a, **_k):
        raise AssertionError("the probes are replaced by the fixture report")

    monkeypatch.setattr(
        cmds, "_build_production_qualify_probes", lambda *_a: (never_called, never_called, never_called)
    )
    seeded = _Seeded(tmp_path)
    campaign_dir, toml = seeded.seat(DEV)
    rc = _qualify(seeded, DEV, toml, {"runtime_config": {"single_gpu_lifecycle": True}})
    return rc, campaign_dir


def test_qualify_wiring_fails_on_an_unsealed_session(tmp_path: Path, monkeypatch) -> None:
    rc, campaign_dir = _qualify_with_stopping_manager(tmp_path, monkeypatch, cb_ratio=1.01)

    assert rc == 2
    body = json.loads((campaign_dir / "qualification" / "qualification-failure.json").read_text())
    assert body["reasons"] == ["ADMISSION_SESSION_UNSEALED"]
    assert body["detail"] == "logs/admission/admission-main7b-c.jsonl:UNSEALED"
    assert not (campaign_dir / "qualification" / "qualification-report.json").exists()


def test_qualify_wiring_keeps_the_overhead_gate_reasons(tmp_path: Path, monkeypatch) -> None:
    # Review m4: a failed overhead gate keeps its reasons and numbers in the failure record.
    rc, campaign_dir = _qualify_with_stopping_manager(tmp_path, monkeypatch, cb_ratio=1.40)

    assert rc == 2
    body = json.loads((campaign_dir / "qualification" / "qualification-failure.json").read_text())
    assert body["reasons"][0] == "ADMISSION_SESSION_UNSEALED"
    assert any(r.startswith("CB_OVERHEAD_EXCEEDED_") for r in body["reasons"])
    assert body["overhead_bounds"]
    assert body["reported_status"] == "FAILED"
