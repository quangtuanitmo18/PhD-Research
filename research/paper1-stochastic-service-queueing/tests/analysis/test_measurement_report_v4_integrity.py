"""Sample-size record 2026-12-04 §8 (M8) and §6D.5/6D.6 (report rows): the report verifies the slice
manifest it reads and shows evidence-integrity failures. Synthetic trees only."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from analysis.preregistered import measurement_report_v4 as rep
from paper1.nvidia_raw_evidence import admission_session_label
from paper1.nvidia_runtime import VLLM_LOG_TRUNCATION_MARKER

SLICE_BODY = json.dumps({"repeat_subset": {}}).encode()


def _asset_root(tmp_path: Path, *, bound_sha: str | None, default_copy: bool = False) -> Path:
    root = tmp_path / "assets"
    root.mkdir()
    manifest: dict = {}
    if bound_sha is not None:
        manifest["slice_bindings"] = {"slice_manifest_sha256": bound_sha}
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    if default_copy:
        (root / "workloads" / "slice").mkdir(parents=True)
        (root / "workloads" / "slice" / "slice-manifest.json").write_bytes(SLICE_BODY)
    return root


def _slice_file(tmp_path: Path, body: bytes = SLICE_BODY) -> Path:
    path = tmp_path / "given-slice-manifest.json"
    path.write_bytes(body)
    return path


def test_a_bound_manifest_given_by_path_is_used(tmp_path: Path) -> None:
    root = _asset_root(tmp_path, bound_sha=hashlib.sha256(SLICE_BODY).hexdigest())
    given = _slice_file(tmp_path)
    assert rep.resolve_slice_manifest(root, given) == given


def test_a_manifest_with_another_sha_is_refused(tmp_path: Path) -> None:
    root = _asset_root(tmp_path, bound_sha=hashlib.sha256(SLICE_BODY).hexdigest())
    other = _slice_file(tmp_path, b'{"repeat_subset": {"x": []}}')
    with pytest.raises(rep.SliceManifestError, match="SLICE_MANIFEST_MISMATCH"):
        rep.resolve_slice_manifest(root, other)


def test_an_unbound_asset_manifest_is_refused(tmp_path: Path) -> None:
    root = _asset_root(tmp_path, bound_sha=None)
    with pytest.raises(rep.SliceManifestError, match="SLICE_MANIFEST_UNBOUND"):
        rep.resolve_slice_manifest(root, _slice_file(tmp_path))


def test_without_a_path_the_default_location_is_used_and_checked(tmp_path: Path) -> None:
    (tmp_path / "good").mkdir()
    good = _asset_root(tmp_path / "good", bound_sha=hashlib.sha256(SLICE_BODY).hexdigest(), default_copy=True)
    assert rep.resolve_slice_manifest(good, None) == good / "workloads" / "slice" / "slice-manifest.json"
    (tmp_path / "bad").mkdir()
    bad = _asset_root(tmp_path / "bad", bound_sha="0" * 64, default_copy=True)
    with pytest.raises(rep.SliceManifestError, match="SLICE_MANIFEST_MISMATCH"):
        rep.resolve_slice_manifest(bad, None)


def test_no_manifest_anywhere_gives_none(tmp_path: Path) -> None:
    root = _asset_root(tmp_path, bound_sha=None)
    assert rep.resolve_slice_manifest(root, None) is None


# ---- Task 10: evidence_integrity (sample-size record 6D.5 F3, 6D.6 G4) ----

def _session(campaign: Path, *, name: str = "admission-main7b-c.jsonl", sub: str = "logs/admission",
             receipt: dict | None = None) -> Path:
    trace = campaign / sub / name
    trace.parent.mkdir(parents=True, exist_ok=True)
    trace.write_bytes(b"")
    receipt_file = trace.with_name(f"{trace.name}.receipt.json")
    receipt_file.write_text(json.dumps(receipt or {"flush_status": "IN_PROGRESS"}), encoding="utf-8")
    return trace


def test_an_unsealed_session_is_a_visible_integrity_failure(tmp_path: Path) -> None:
    trace = _session(tmp_path)
    section = rep._evidence_integrity(tmp_path, {}, set())
    code = f"ADMISSION_SESSION_UNSEALED:{admission_session_label(tmp_path, trace)}"
    assert code in section["failures"]
    assert section["admission_sessions"] == {"logs/admission/admission-main7b-c.jsonl": "UNSEALED"}
    assert section["role"].startswith("INTEGRITY")


def test_a_sealed_session_passes(tmp_path: Path) -> None:
    from paper1.vllm_admission import seal_trace_from_file

    trace = _session(tmp_path)
    seal_trace_from_file(trace, stop_mode="drain")
    section = rep._evidence_integrity(tmp_path, {}, set())
    assert section["admission_sessions"] == {"logs/admission/admission-main7b-c.jsonl": "SEALED"}
    assert section["failures"] == []


def test_a_truncated_vllm_log_is_listed(tmp_path: Path) -> None:
    log_dir = tmp_path / "logs" / "vllm"
    log_dir.mkdir(parents=True)
    (log_dir / "main7b-C.log").write_bytes(b"line\n" + VLLM_LOG_TRUNCATION_MARKER + b"268435456 bytes]\n")
    (log_dir / "other.log").write_bytes(b"fine\n")
    section = rep._evidence_integrity(tmp_path, {}, set())
    assert section["vllm_logs_truncated"] == ["main7b-C.log"]
    assert "VLLM_LOG_TRUNCATED:main7b-C.log" in section["failures"]


def test_a_clean_tree_has_no_integrity_failure(tmp_path: Path) -> None:
    section = rep._evidence_integrity(tmp_path, {}, set())
    assert section["failures"] == []
    assert section["admission_sessions"] == {}
    assert section["vllm_logs_truncated"] == []
    assert section["segment_problems"] == []


def test_sealed_final_is_not_listed(tmp_path: Path) -> None:
    _session(tmp_path, sub="sealed-final/logs/admission", name="admission-final-c.jsonl")
    section = rep._evidence_integrity(tmp_path, {}, set())
    assert section["admission_sessions"] == {}
    assert section["failures"] == []


def test_an_export_inventory_defect_is_reported_and_a_pre_a2_inventory_is_named(tmp_path: Path) -> None:
    inv = tmp_path / "manifest" / "export-inventory.json"
    inv.parent.mkdir()
    inv.write_text(json.dumps({"admission_evidence_defects": ["ADMISSION_SEGMENT_MISMATCH:run-1"]}), encoding="utf-8")
    section = rep._evidence_integrity(tmp_path, {}, set())
    assert "EXPORT_INVENTORY_ADMISSION_DEFECT:ADMISSION_SEGMENT_MISMATCH:run-1" in section["failures"]
    inv.write_text(json.dumps({"other": 1}), encoding="utf-8")
    section = rep._evidence_integrity(tmp_path, {}, set())
    assert section["failures"] == ["EXPORT_INVENTORY_PRE_A2_NO_ADMISSION_KEY"]
    inv.write_text(json.dumps({"admission_evidence_defects": []}), encoding="utf-8")
    assert rep._evidence_integrity(tmp_path, {}, set())["failures"] == []


def test_segments_on_an_extract_dir_use_the_ledger_campaign_id(tmp_path: Path) -> None:
    """A2 final review I2: the report runs on ``$R/extract``; a clean segment is not SOURCE_MISSING."""
    from tests.test_admission_integrity import CAMPAIGN_ID, _run_bundle, _trace_bytes
    from tests.test_admission_integrity import _session as _adm_session

    root = tmp_path / "extract"
    root.mkdir()
    data = _trace_bytes(("a0",))
    _adm_session(root, "logs/admission", "admission-main7b-c.jsonl", data)
    _run_bundle(root, "run-1", data, offset=0, campaign_id=CAMPAIGN_ID)
    runs = {"run-1": {"run_id": "run-1", "split": "TRAIN", "status": "COMPLETE"}}
    section = rep._evidence_integrity(root, runs, {"run-1"}, campaign_id=CAMPAIGN_ID)
    assert section["segment_problems"] == []


def test_a_recorded_final_vllm_truncation_fails_g4_visibly(tmp_path: Path) -> None:
    """A2 final review I4: the report reads FINAL truncation from the export inventory (sealed-final/ is never
    opened); a DEV entry the local scan already lists is not repeated."""
    log_dir = tmp_path / "logs" / "vllm"
    log_dir.mkdir(parents=True)
    (log_dir / "main7b-C.log").write_bytes(b"line\n" + VLLM_LOG_TRUNCATION_MARKER + b"268435456 bytes]\n")
    inv = tmp_path / "manifest" / "export-inventory.json"
    inv.parent.mkdir()
    inv.write_text(json.dumps({"admission_evidence_defects": [], "vllm_log_truncations": [
        "logs/vllm/main7b-C.log", "sealed-final/logs/vllm/main7b-F.log"]}), encoding="utf-8")
    section = rep._evidence_integrity(tmp_path, {}, set())
    assert section["failures"] == ["VLLM_LOG_TRUNCATED:main7b-C.log",
                                   "VLLM_LOG_TRUNCATED:sealed-final/logs/vllm/main7b-F.log"]
    assert section["vllm_log_truncations_recorded"] == ["logs/vllm/main7b-C.log",
                                                         "sealed-final/logs/vllm/main7b-F.log"]
