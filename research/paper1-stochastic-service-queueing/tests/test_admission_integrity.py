"""Sample-size record 2026-12-04 §6D.5 F3 (and 6D.12 item 3): admission session discovery, seal status,
segment-equals-slice check, and the visible post-stop check in qualify. Synthetic campaign trees only.
"""

from __future__ import annotations

import json
from pathlib import Path

from paper1.nvidia_campaign import SEALED_FINAL_ADMISSION_LOG_SUBDIR
from paper1.nvidia_raw_evidence import (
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

    assert sorted(names) == sorted([open_one.name, open_final.name])
    assert admission_session_status(open_one) == "SEALED"
    assert admission_session_status(open_final) == "SEALED"
    assert seal_unsealed_admission_sessions(root, stop_mode="stop_owned") == []


# --- Task 6: segment-equals-slice and the export defect marker ---------------------------------------

from paper1.nvidia_raw_evidence import (
    admission_integrity_problems,
    admission_segment_problems,
)


def _run_bundle(
    root: Path, run_id: str, sidecar: bytes, *, offset: int | None, split_dir: str = "raw"
) -> None:
    run_dir = root / split_dir / run_id
    (run_dir / "evidence").mkdir(parents=True)
    (run_dir / "evidence" / "admission-trace.jsonl").write_bytes(sidecar)
    source = f"/workspace/campaigns/{root.name}/logs/admission/admission-main7b-c.jsonl"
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

    assert admission_segment_problems(root, runs) == []
    assert admission_segment_problems(root, runs, run_ids={"run-2"}) == []


def test_a_changed_byte_is_a_segment_mismatch(tmp_path: Path) -> None:
    root, runs, _first, _second = _two_run_tree(tmp_path)
    sidecar = root / "raw" / "run-2" / "evidence" / "admission-trace.jsonl"
    data = bytearray(sidecar.read_bytes())
    data[10] ^= 0x01
    sidecar.write_bytes(bytes(data))

    assert admission_segment_problems(root, runs) == ["ADMISSION_SEGMENT_MISMATCH:run-2"]


def test_a_missing_session_file_is_reported(tmp_path: Path) -> None:
    root, runs, _first, _second = _two_run_tree(tmp_path)
    (root / "logs" / "admission" / "admission-main7b-c.jsonl").unlink()

    assert admission_segment_problems(root, runs) == [
        "ADMISSION_SEGMENT_SOURCE_MISSING:run-1",
        "ADMISSION_SEGMENT_SOURCE_MISSING:run-2",
    ]


def test_an_unreadable_bundle_is_reported(tmp_path: Path) -> None:
    root, runs, _first, _second = _two_run_tree(tmp_path)
    (root / "raw" / "run-1" / "bundle.json").write_text("{not json", encoding="utf-8")

    assert admission_segment_problems(root, runs) == ["ADMISSION_SEGMENT_UNREADABLE:run-1"]


def test_runs_not_complete_are_not_checked(tmp_path: Path) -> None:
    root, runs, _first, _second = _two_run_tree(tmp_path)
    (root / "raw" / "run-2" / "evidence" / "admission-trace.jsonl").write_bytes(b"changed\n")
    runs["run-2"]["status"] = "PARTIAL"

    assert admission_segment_problems(root, runs) == []


def test_a_final_run_is_read_from_sealed_final(tmp_path: Path) -> None:
    root = _campaign(tmp_path)
    data = _trace_bytes(("f0",))
    _session(root, "logs/admission", "admission-main7b-c.jsonl", data)
    _run_bundle(root, "run-f", data, offset=0, split_dir="sealed-final")
    runs = {"run-f": {"run_id": "run-f", "split": "FINAL", "status": "COMPLETE"}}

    assert admission_segment_problems(root, runs) == []


def test_integrity_problems_list_unsealed_sessions_and_segment_defects(tmp_path: Path) -> None:
    root, runs, _first, _second = _two_run_tree(tmp_path)
    ledger = {"runs": runs}

    assert admission_integrity_problems(root, ledger) == [
        "ADMISSION_SESSION_UNSEALED:admission-main7b-c.jsonl"
    ]
    seal_trace_from_file(root / "logs" / "admission" / "admission-main7b-c.jsonl", stop_mode="drain")
    assert admission_integrity_problems(root, ledger) == []


def _exported_inventory(archive: Path) -> dict[str, object]:
    import tarfile

    with tarfile.open(archive, "r:") as tf:
        member = tf.extractfile("manifest/export-inventory.json")
        assert member is not None
        return json.loads(member.read().decode("utf-8"))


def _exportable_runner(tmp_path: Path):
    # Built as in tests/test_nvidia_campaign.py::test_export_and_verify_copy_rejects_traversal_...
    from test_nvidia_campaign import FakeBackend, _make_test_runner

    from paper1.nvidia_contract import expand_runs, load_campaign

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
    from paper1.nvidia_campaign import export_campaign_archive, verify_campaign_copy

    runner = _exportable_runner(tmp_path)
    trace = _session(Path(runner.root_dir), "logs/admission", "admission-main7b-c.jsonl")

    archive, sums = export_campaign_archive(runner.root_dir, tmp_path / "export-1")

    assert _exported_inventory(archive)["admission_evidence_defects"] == [
        "ADMISSION_SESSION_UNSEALED:admission-main7b-c.jsonl"
    ]
    receipt = verify_campaign_copy(archive, sums_path=sums, receipt_out=tmp_path / "r1.json")
    assert receipt["completed_runs"] == 2

    seal_trace_from_file(trace, stop_mode="drain")
    archive, _sums = export_campaign_archive(runner.root_dir, tmp_path / "export-2")
    assert _exported_inventory(archive)["admission_evidence_defects"] == []


def test_export_marks_a_failed_seal(tmp_path: Path) -> None:
    from paper1.nvidia_campaign import export_campaign_archive

    runner = _exportable_runner(tmp_path)
    trace = _session(
        Path(runner.root_dir), "logs/admission", "admission-main7b-c.jsonl", _trace_bytes()[:-1]
    )
    seal_trace_from_file(trace, stop_mode="drain")

    archive, _sums = export_campaign_archive(runner.root_dir, tmp_path / "export")

    assert _exported_inventory(archive)["admission_evidence_defects"] == [
        "ADMISSION_SESSION_SEAL_FAILED:admission-main7b-c.jsonl"
    ]


# --- Task 7: the visible post-stop check in qualify (6D.12 item 3) ------------------------------------


def test_qualify_refuses_when_a_session_is_not_sealed(tmp_path: Path) -> None:
    from paper1.nvidia_commands import _qualify_post_stop_admission_check

    root = _campaign(tmp_path)
    good = _session(root, "logs/admission", "admission-main7b-c.jsonl")
    seal_trace_from_file(good, stop_mode="drain")
    bad = _session(root, "logs/admission", "admission-main7b-c-2.jsonl", _trace_bytes()[:-1])
    seal_trace_from_file(bad, stop_mode="drain")

    assert _qualify_post_stop_admission_check(root) == ("admission-main7b-c-2.jsonl:SEAL_FAILED",)

    bad.write_bytes(_trace_bytes())
    Path(f"{bad}.seal.json").unlink()
    seal_trace_from_file(bad, stop_mode="drain")
    assert _qualify_post_stop_admission_check(root) == ()


def test_qualify_check_reports_an_unsealed_session(tmp_path: Path) -> None:
    from paper1.nvidia_commands import _qualify_post_stop_admission_check

    root = _campaign(tmp_path)
    _session(root, "logs/admission", "admission-main7b-c.jsonl")

    assert _qualify_post_stop_admission_check(root) == ("admission-main7b-c.jsonl:UNSEALED",)
