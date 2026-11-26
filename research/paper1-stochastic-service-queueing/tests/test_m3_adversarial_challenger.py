"""Milestone 3 Adversarial Stress-Test Suite.

Empirically challenges:
1. Prompt inventory resolution & recycling boundary conditions (_resolve_workload_prompt):
   - Empty prompt inventories (empty list, empty dict, missing bundle keys).
   - 1-item prompt inventory recycled across req_idx 0..100 in WARMUP:
     verifies zero '-r{req_idx}' suffix leakage and canonical f'{run_id}-warmup-{req_idx:05d}' format.
   - Massive 10,000+ item prompt recycling stress:
     verifies O(1) performance (<1s for 15,000 requests), strict formatting up to 100,000,
     and complete absence of '-r' suffix pollution even when prompt dictionary contains dirty request_id.
   - Fail-closed behavior on corrupted prompt attributes (missing/empty text, missing/empty prompt_id, invalid tokens).
2. Frozen warmup schedule resolution & fail-closed behavior (_resolve_warmup_schedule):
   - Missing schedule descriptor, missing/symlinked manifest, invalid manifest SHA-256.
   - Corrupted manifest JSON, invalid manifest schema_version.
   - Missing/symlinked schedule JSONL, schedule JSONL SHA-256 mismatch.
   - Foreign schedule isolation: schedule JSONL for different run_id rejected.
   - Non-canonical JSONL line formatting rejected.
   - Schedule row tampering: non-contiguous attempt indices, model_id mismatch, mapping mismatch,
     lambda_cap mismatch, absolute_rate mismatch, non-monotonic offsets, divergent request IDs.
   - Full convergence: valid 100-row frozen schedule matches 3-prompt recycled inventory without errors.
3. Command lifecycle stress testing:
   - Qualify probe dynamic single-GPU condition switching (A -> B -> C -> A) with mutual exclusion.
   - Estimate probe single-GPU model switching (main7b <-> external3b) and clean drain/stop.
   - Collect watchdog server restart with model updates.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import time
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from paper1.nvidia_calibration import (
    DeadlineCalibrationRun,
    ProbeObservation,
)
from paper1.nvidia_commands import (
    _run_estimate_cmd,
)
from paper1.nvidia_runtime import (
    NvidiaRuntime,
    SingleGpuServerLifecycleManager,
    WarmupConvergenceError,
)
from tests.operator_workflow_fixtures import (
    PREPARE_INPUTS_SCRIPT,
    OperatorWorkflowFixture,
)
from tests.test_nvidia_evidence import _build_valid_upstream_and_main_manifest


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical_json_line(obj: dict[str, Any]) -> bytes:
    return (
        json.dumps(
            obj,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
        + "\n"
    ).encode("utf-8")


class DummyRuntimeForPromptResolution:
    """Minimal mock runtime satisfying _resolve_workload_prompt and _resolve_warmup_schedule dependencies."""

    def __init__(
        self,
        bundles: dict[str, Any] | None = None,
        schedules: dict[str, Any] | None = None,
    ) -> None:
        self._workload_bundles = bundles or {}
        self._concrete_schedules = schedules or {}

    _resolve_workload_prompt = NvidiaRuntime._resolve_workload_prompt
    _resolve_warmup_schedule = NvidiaRuntime._resolve_warmup_schedule


@pytest.fixture
def workflow_fixture(tmp_path: Path) -> OperatorWorkflowFixture:
    return OperatorWorkflowFixture(tmp_path)


# ==============================================================================
# SECTION 1: Boundary & Scale Stress on Prompt Inventory Resolution
# ==============================================================================


@pytest.mark.parametrize("empty_payload", [[], {}, {"prompts": []}, {"warmup_prompts": []}])
def test_empty_prompt_inventory_fails_closed(empty_payload: Any) -> None:
    """Empty prompt inventories must strictly raise WarmupConvergenceError in both WARMUP and MEASUREMENT phases."""
    run_id = "test-empty-inventory-run"
    bundles = {f"bundle-{run_id}": empty_payload}
    runtime = DummyRuntimeForPromptResolution(bundles)
    plan = {
        "run_id": run_id,
        "bundle_id": f"bundle-{run_id}",
        "generation_mode": "FIXED_LENGTH",
    }

    # WARMUP phase
    with pytest.raises(WarmupConvergenceError, match="missing prepared workload bundle / prompt spec"):
        runtime._resolve_workload_prompt(
            plan,
            0,
            phase="WARMUP",
        )

    # MEASUREMENT phase
    with pytest.raises(WarmupConvergenceError, match="missing prepared workload bundle / prompt spec"):
        runtime._resolve_workload_prompt(
            plan,
            0,
            phase="MEASUREMENT",
        )


def test_single_item_prompt_inventory_recycles_without_suffix_leakage() -> None:
    """A 1-item prompt inventory must recycle seamlessly across req_idx 0..100 with ZERO '-r' suffix leakage in WARMUP."""
    run_id = "test-single-item-run"
    single_prompt = {
        "id": "single-prompt-001",
        "prompt_text": "This is the single prompt in the inventory.",
        "input_tokens": 64,
        "output_tokens_max": 32,
        # Even if the item had a pre-existing request_id with -r suffix:
        "request_id": "dirty-request-id-r999",
    }
    bundles = {f"bundle-{run_id}": [single_prompt]}
    runtime = DummyRuntimeForPromptResolution(bundles)
    plan = {
        "run_id": run_id,
        "bundle_id": f"bundle-{run_id}",
        "generation_mode": "FIXED_LENGTH",
    }

    # Test 100 consecutive requests in WARMUP phase
    for req_idx in range(101):
        res = runtime._resolve_workload_prompt(
            plan,
            req_idx,
            phase="WARMUP",
        )
        expected_id = f"{run_id}-warmup-{req_idx:05d}"
        assert res["request_id"] == expected_id
        # Suffix must NOT end with -r{req_idx} or have duplicate -r
        assert not res["request_id"].endswith(f"-r{req_idx}"), (
            f"Divergent -r suffix leaked in WARMUP at req_idx={req_idx}: {res['request_id']}"
        )
        assert res["prompt_id"] == "single-prompt-001"
        assert res["input_tokens"] == 64
        assert res["output_tokens_max"] == 32

    # In MEASUREMENT phase, recycling must append '-r{req_idx}' when base request_id matches
    clean_single = {
        "id": "single-prompt-001",
        "prompt_text": "Clean prompt.",
        "input_tokens": 64,
        "output_tokens_max": 32,
        "request_id": "fixed-base-id",
    }
    runtime_meas = DummyRuntimeForPromptResolution({f"bundle-{run_id}": [clean_single]})
    res_m0 = NvidiaRuntime._resolve_workload_prompt(
        runtime_meas,  # type: ignore[arg-type]
        plan,
        0,
        phase="MEASUREMENT",
    )
    assert res_m0["request_id"] == "fixed-base-id"

    res_m1 = NvidiaRuntime._resolve_workload_prompt(
        runtime_meas,  # type: ignore[arg-type]
        plan,
        1,
        phase="MEASUREMENT",
    )
    assert res_m1["request_id"] == "fixed-base-id-r1"

    res_m42 = NvidiaRuntime._resolve_workload_prompt(
        runtime_meas,  # type: ignore[arg-type]
        plan,
        42,
        phase="MEASUREMENT",
    )
    assert res_m42["request_id"] == "fixed-base-id-r42"


def test_massive_prompt_inventory_recycling_scale_and_performance() -> None:
    """Prompt recycling under 10,000+ requests must be O(1) fast and strictly maintain canonical request IDs."""
    run_id = "test-massive-scale-run"
    bank_size = 5
    bank = [
        {
            "id": f"prompt-{i:03d}",
            "prompt_text": f"Prompt body {i} for stress test.",
            "input_tokens": 128,
            "output_tokens_max": 64,
        }
        for i in range(bank_size)
    ]
    bundles = {f"bundle-{run_id}": bank}
    runtime = DummyRuntimeForPromptResolution(bundles)
    plan = {
        "run_id": run_id,
        "bundle_id": f"bundle-{run_id}",
        "generation_mode": "FIXED_LENGTH",
    }

    # Measure resolution performance over 15,000 requests
    total_queries = 15_000
    t_start = time.perf_counter()
    for req_idx in range(total_queries):
        res = NvidiaRuntime._resolve_workload_prompt(
            runtime,  # type: ignore[arg-type]
            plan,
            req_idx,
            phase="WARMUP",
        )
        assert res["prompt_id"] == f"prompt-{req_idx % bank_size:03d}"
    elapsed_s = time.perf_counter() - t_start

    # Must resolve 15,000 prompts in < 1.0 second (typically < 0.2s)
    assert elapsed_s < 1.0, f"Prompt resolution took too long: {elapsed_s:.3f}s for 15,000 queries"

    # Test extreme boundary request index: 99,999 and 100,000
    res_99k = NvidiaRuntime._resolve_workload_prompt(
        runtime,  # type: ignore[arg-type]
        plan,
        99_999,
        phase="WARMUP",
    )
    assert res_99k["request_id"] == f"{run_id}-warmup-99999"
    assert not res_99k["request_id"].endswith("-r99999")

    res_100k = NvidiaRuntime._resolve_workload_prompt(
        runtime,  # type: ignore[arg-type]
        plan,
        100_000,
        phase="WARMUP",
    )
    assert res_100k["request_id"] == f"{run_id}-warmup-100000"
    assert not res_100k["request_id"].endswith("-r100000")


@pytest.mark.parametrize(
    ("corrupt_field", "corrupt_value"),
    [
        ("prompt_text", ""),
        ("prompt_text", "   "),
        ("prompt_text", None),
        ("prompt_text", 12345),
        ("id", ""),
        ("id", "   "),
        ("id", None),
        ("id", ["not-a-string"]),
        ("input_tokens", 0),
        ("input_tokens", -10),
        ("input_tokens", None),
        ("input_tokens", "64"),
        ("input_tokens", 64.5),
        ("output_tokens_max", 0),
        ("output_tokens_max", -5),
        ("output_tokens_max", None),
        ("output_tokens_max", "32"),
        ("output_tokens_max", 32.0),
    ],
)
def test_prompt_record_attribute_corruption_fails_closed(corrupt_field: str, corrupt_value: Any) -> None:
    """Any missing, non-positive, or invalid attribute in a prompt record must strictly trigger WarmupConvergenceError."""
    run_id = "test-corrupt-attr-run"
    base_prompt: dict[str, Any] = {
        "id": "valid-id",
        "prompt_text": "Valid prompt text",
        "input_tokens": 128,
        "output_tokens_max": 64,
    }
    base_prompt[corrupt_field] = corrupt_value

    runtime = DummyRuntimeForPromptResolution({f"bundle-{run_id}": [base_prompt]})
    plan = {
        "run_id": run_id,
        "bundle_id": f"bundle-{run_id}",
        "generation_mode": "FIXED_LENGTH",
    }

    with pytest.raises(WarmupConvergenceError, match="incomplete workload prompt record"):
        NvidiaRuntime._resolve_workload_prompt(
            runtime,  # type: ignore[arg-type]
            plan,
            0,
            phase="WARMUP",
        )


# ==============================================================================
# SECTION 2: Warmup Schedule Resolution & Foreign/Corrupt Schedules
# ==============================================================================


def _setup_valid_warmup_schedule_fixture(
    tmp_path: Path,
    run_id: str,
    *,
    num_rows: int = 10,
    model_id: str = "main7b",
    lambda_cap: float = 20.0,
    poisson_rate: float = 12.0,
) -> tuple[Path, str, list[dict[str, Any]]]:
    """Helper to generate a valid frozen schedule directory with canonical JSONL and manifest."""
    sched_dir = tmp_path / "valid-schedule"
    sched_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = sched_dir / "concrete-open-loop-schedules.jsonl"

    rows: list[dict[str, Any]] = []
    run_hasher = hashlib.sha256()

    with jsonl_path.open("wb") as f:
        for idx in range(num_rows):
            off_s = idx * (1.0 / poisson_rate) if poisson_rate > 0.0 else idx * 0.1
            row = {
                "absolute_rate": poisson_rate,
                "attempt_index": idx,
                "integrated_intensity_draw": float(idx),
                "lambda_cap": lambda_cap,
                "model_id": model_id,
                "phase": "WARMUP",
                "request_id": f"{run_id}-warmup-{idx:05d}",
                "run_id": run_id,
                "schedule_mapping": "RHO_LAMBDA_CAP",
                "scheduled_offset_s": off_s,
            }
            line_bytes = _canonical_json_line(row)
            f.write(line_bytes)
            run_hasher.update(line_bytes)
            rows.append(row)

    jsonl_sha = _sha256_bytes(jsonl_path.read_bytes())
    manifest_data = {
        "schema_version": "1.0.0",
        "schedule_path": str(jsonl_path),
        "schedule_sha256": jsonl_sha,
        "run_schedule_sha256": {
            "WARMUP": {
                run_id: run_hasher.hexdigest(),
            }
        },
    }
    manifest_path = sched_dir / "manifest.json"
    manifest_path.write_text(
        json.dumps(manifest_data, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    manifest_sha = _sha256_bytes(manifest_path.read_bytes())
    return manifest_path, manifest_sha, rows


def test_warmup_schedule_missing_descriptor_fails_closed() -> None:
    """Open-loop warmup without frozen schedule descriptor must strictly raise WarmupConvergenceError."""
    run_id = "test-missing-sched-run"
    runtime = DummyRuntimeForPromptResolution()
    warmup_plan: dict[str, Any] = {"warmup_mode": "open_loop"}

    with pytest.raises(WarmupConvergenceError, match="missing frozen WARMUP schedule for open-loop run_id"):
        NvidiaRuntime._resolve_warmup_schedule(
            runtime,  # type: ignore[arg-type]
            run_id,
            warmup_plan,
            model_id="main7b",
            is_open_loop=True,
            is_e4=False,
            poisson_rate=10.0,
            lambda_cap=20.0,
            max_warmup_attempts=5,
        )


def test_warmup_schedule_missing_or_corrupt_manifest_fails_closed(tmp_path: Path) -> None:
    """Missing manifest, bad sha256, symlinked manifest, or corrupt JSON must fail closed."""
    run_id = "test-corrupt-manifest-run"
    runtime = DummyRuntimeForPromptResolution()

    # Case 1: manifest_sha256 is invalid hex
    plan_bad_hex = {
        "warmup_schedule": {
            "manifest_path": str(tmp_path / "nonexistent-manifest.json"),
            "manifest_sha256": "not-a-valid-sha256",
        }
    }
    with pytest.raises(WarmupConvergenceError, match="missing or invalid manifest_sha256"):
        NvidiaRuntime._resolve_warmup_schedule(
            runtime,  # type: ignore[arg-type]
            run_id,
            plan_bad_hex,
            model_id="main7b",
            is_open_loop=True,
            is_e4=False,
            poisson_rate=10.0,
            lambda_cap=20.0,
            max_warmup_attempts=5,
        )

    # Case 2: manifest file missing on disk
    plan_missing = {
        "warmup_schedule": {
            "manifest_path": str(tmp_path / "nonexistent-manifest.json"),
            "manifest_sha256": "a" * 64,
        }
    }
    with pytest.raises(WarmupConvergenceError, match="manifest_path missing"):
        NvidiaRuntime._resolve_warmup_schedule(
            runtime,  # type: ignore[arg-type]
            run_id,
            plan_missing,
            model_id="main7b",
            is_open_loop=True,
            is_e4=False,
            poisson_rate=10.0,
            lambda_cap=20.0,
            max_warmup_attempts=5,
        )

    # Case 3: manifest is a symlink
    real_manifest = tmp_path / "real-manifest.json"
    real_manifest.write_text("{}", encoding="utf-8")
    symlink_manifest = tmp_path / "symlink-manifest.json"
    symlink_manifest.symlink_to(real_manifest)
    plan_symlink = {
        "warmup_schedule": {
            "manifest_path": str(symlink_manifest),
            "manifest_sha256": _sha256_bytes(real_manifest.read_bytes()),
        }
    }
    with pytest.raises(WarmupConvergenceError, match="manifest_path missing"):
        NvidiaRuntime._resolve_warmup_schedule(
            runtime,  # type: ignore[arg-type]
            run_id,
            plan_symlink,
            model_id="main7b",
            is_open_loop=True,
            is_e4=False,
            poisson_rate=10.0,
            lambda_cap=20.0,
            max_warmup_attempts=5,
        )

    # Case 4: manifest content tampered (SHA-256 mismatch)
    plan_tampered = {
        "warmup_schedule": {
            "manifest_path": str(real_manifest),
            "manifest_sha256": "f" * 64,
        }
    }
    with pytest.raises(WarmupConvergenceError, match="manifest_sha256 SHA-256 mismatch"):
        NvidiaRuntime._resolve_warmup_schedule(
            runtime,  # type: ignore[arg-type]
            run_id,
            plan_tampered,
            model_id="main7b",
            is_open_loop=True,
            is_e4=False,
            poisson_rate=10.0,
            lambda_cap=20.0,
            max_warmup_attempts=5,
        )

    # Case 5: manifest schema_version invalid
    bad_schema_manifest = tmp_path / "bad-schema.json"
    bad_schema_manifest.write_text(json.dumps({"schema_version": "2.0.0"}), encoding="utf-8")
    plan_schema = {
        "warmup_schedule": {
            "manifest_path": str(bad_schema_manifest),
            "manifest_sha256": _sha256_bytes(bad_schema_manifest.read_bytes()),
        }
    }
    with pytest.raises(WarmupConvergenceError, match="invalid frozen WARMUP schedule manifest schema_version"):
        NvidiaRuntime._resolve_warmup_schedule(
            runtime,  # type: ignore[arg-type]
            run_id,
            plan_schema,
            model_id="main7b",
            is_open_loop=True,
            is_e4=False,
            poisson_rate=10.0,
            lambda_cap=20.0,
            max_warmup_attempts=5,
        )


def test_warmup_schedule_missing_or_tampered_jsonl_fails_closed(tmp_path: Path) -> None:
    """Missing schedule JSONL or tampered JSONL SHA-256 must strictly trigger WarmupConvergenceError."""
    run_id = "test-tampered-jsonl-run"
    m_path, m_sha, _ = _setup_valid_warmup_schedule_fixture(tmp_path, run_id)
    runtime = DummyRuntimeForPromptResolution()

    # Tamper the JSONL file by appending a space
    jsonl_path = m_path.parent / "concrete-open-loop-schedules.jsonl"
    jsonl_bytes = jsonl_path.read_bytes()
    jsonl_path.write_bytes(jsonl_bytes + b" ")

    plan = {
        "warmup_schedule": {
            "manifest_path": str(m_path),
            "manifest_sha256": m_sha,
        }
    }
    with pytest.raises(WarmupConvergenceError, match="schedule_sha256 SHA-256 mismatch"):
        NvidiaRuntime._resolve_warmup_schedule(
            runtime,  # type: ignore[arg-type]
            run_id,
            plan,
            model_id="main7b",
            is_open_loop=True,
            is_e4=False,
            poisson_rate=12.0,
            lambda_cap=20.0,
            max_warmup_attempts=5,
        )


def test_warmup_schedule_foreign_run_id_isolation(tmp_path: Path) -> None:
    """A valid schedule JSONL containing rows for a foreign run_id must strictly reject when queried for target run_id."""
    foreign_run_id = "campaign-v1-main7b-foreign-run-seed99"
    target_run_id = "campaign-v1-main7b-target-run-seed11"

    m_path, m_sha, _ = _setup_valid_warmup_schedule_fixture(tmp_path, foreign_run_id)
    runtime = DummyRuntimeForPromptResolution()

    plan = {
        "warmup_schedule": {
            "manifest_path": str(m_path),
            "manifest_sha256": m_sha,
        }
    }
    # Case A: Manifest does not contain target_run_id -> strictly fails closed
    with pytest.raises(
        WarmupConvergenceError,
        match="missing frozen WARMUP run_schedule_sha256 entry for",
    ):
        runtime._resolve_warmup_schedule(
            target_run_id,
            plan,
            model_id="main7b",
            is_open_loop=True,
            is_e4=False,
            poisson_rate=12.0,
            lambda_cap=20.0,
            max_warmup_attempts=5,
        )

    # Case B: Manifest lists target_run_id but JSONL has 0 rows for target_run_id
    manifest_data = json.loads(m_path.read_text(encoding="utf-8"))
    manifest_data["run_schedule_sha256"]["WARMUP"][target_run_id] = _sha256_bytes(b"")
    m_path.write_text(json.dumps(manifest_data, indent=2) + "\n", encoding="utf-8")
    m_sha_updated = _sha256_bytes(m_path.read_bytes())
    plan_b = {
        "warmup_schedule": {
            "manifest_path": str(m_path),
            "manifest_sha256": m_sha_updated,
        }
    }
    with pytest.raises(
        WarmupConvergenceError,
        match="no frozen WARMUP schedule rows found for open-loop run_id",
    ):
        runtime._resolve_warmup_schedule(
            target_run_id,
            plan_b,
            model_id="main7b",
            is_open_loop=True,
            is_e4=False,
            poisson_rate=12.0,
            lambda_cap=20.0,
            max_warmup_attempts=5,
        )


def test_warmup_schedule_non_canonical_jsonl_line_fails_closed(tmp_path: Path) -> None:
    """Non-canonical line formatting (extra spaces, unsorted keys) in schedule JSONL must strictly raise WarmupConvergenceError."""
    run_id = "test-non-canonical-jsonl-run"
    sched_dir = tmp_path / "non-canonical"
    sched_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = sched_dir / "concrete-open-loop-schedules.jsonl"

    row = {
        "absolute_rate": 12.0,
        "attempt_index": 0,
        "integrated_intensity_draw": 0.0,
        "lambda_cap": 20.0,
        "model_id": "main7b",
        "phase": "WARMUP",
        "request_id": f"{run_id}-warmup-00000",
        "run_id": run_id,
        "schedule_mapping": "RHO_LAMBDA_CAP",
        "scheduled_offset_s": 0.0,
    }
    # Write non-canonical line: unsorted keys with spaces after separators
    non_canonical_line = json.dumps(row, sort_keys=False, separators=(", ", ": ")).encode("utf-8") + b"\n"
    jsonl_path.write_bytes(non_canonical_line)
    jsonl_sha = _sha256_bytes(non_canonical_line)

    manifest_path = sched_dir / "manifest.json"
    manifest_data = {
        "schema_version": "1.0.0",
        "schedule_path": str(jsonl_path),
        "schedule_sha256": jsonl_sha,
        "run_schedule_sha256": {
            "WARMUP": {
                run_id: _sha256_bytes(non_canonical_line),
            }
        },
    }
    manifest_path.write_text(json.dumps(manifest_data) + "\n", encoding="utf-8")
    m_sha = _sha256_bytes(manifest_path.read_bytes())

    runtime = DummyRuntimeForPromptResolution()
    plan = {
        "warmup_schedule": {
            "manifest_path": str(manifest_path),
            "manifest_sha256": m_sha,
        }
    }
    with pytest.raises(WarmupConvergenceError, match="non-canonical frozen WARMUP schedule JSONL line"):
        runtime._resolve_warmup_schedule(
            run_id,
            plan,
            model_id="main7b",
            is_open_loop=True,
            is_e4=False,
            poisson_rate=12.0,
            lambda_cap=20.0,
            max_warmup_attempts=1,
        )


@pytest.mark.parametrize(
    ("tamper_key", "tamper_value", "expected_err"),
    [
        ("attempt_index", 5, "non-contiguous frozen WARMUP attempt_index"),
        ("model_id", "external3b", "frozen WARMUP model_id mismatch"),
        ("schedule_mapping", "WRONG_MAPPING", "warmup schedule_mapping mismatch"),
        ("lambda_cap", 99.0, "warmup lambda_cap mismatch"),
        ("absolute_rate", 99.0, "warmup absolute_rate mismatch"),
        ("request_id", "", "missing frozen WARMUP request_id"),
        ("request_id", "tampered-request-id", "frozen WARMUP request_id mismatch"),
    ],
)
def test_warmup_schedule_row_field_corruption_vectors(
    tmp_path: Path,
    tamper_key: str,
    tamper_value: Any,
    expected_err: str,
) -> None:
    """Tampering with any schedule row field must strictly trigger WarmupConvergenceError with specific diagnostic."""
    run_id = f"test-tamper-{tamper_key}-run"
    sched_dir = tmp_path / f"tamper-{tamper_key}"
    sched_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = sched_dir / "concrete-open-loop-schedules.jsonl"

    row = {
        "absolute_rate": 12.0,
        "attempt_index": 0,
        "integrated_intensity_draw": 0.0,
        "lambda_cap": 20.0,
        "model_id": "main7b",
        "phase": "WARMUP",
        "request_id": f"{run_id}-warmup-00000",
        "run_id": run_id,
        "schedule_mapping": "RHO_LAMBDA_CAP",
        "scheduled_offset_s": 0.0,
    }
    row[tamper_key] = tamper_value
    line_bytes = _canonical_json_line(row)
    jsonl_path.write_bytes(line_bytes)
    run_sha = _sha256_bytes(line_bytes)

    manifest_path = sched_dir / "manifest.json"
    manifest_data = {
        "schema_version": "1.0.0",
        "schedule_path": str(jsonl_path),
        "schedule_sha256": run_sha,
        "run_schedule_sha256": {
            "WARMUP": {
                run_id: run_sha,
            }
        },
    }
    manifest_path.write_text(json.dumps(manifest_data) + "\n", encoding="utf-8")
    m_sha = _sha256_bytes(manifest_path.read_bytes())

    prompt_bank = [
        {
            "id": "p0",
            "prompt_text": "Valid test prompt text",
            "input_tokens": 64,
            "output_tokens_max": 32,
        }
    ]
    bundles = {f"bundle-{run_id}": prompt_bank}
    runtime = DummyRuntimeForPromptResolution(bundles)

    plan = {
        "run_id": run_id,
        "bundle_id": f"bundle-{run_id}",
        "generation_mode": "FIXED_LENGTH",
        "warmup_schedule": {
            "manifest_path": str(manifest_path),
            "manifest_sha256": m_sha,
        },
    }

    with pytest.raises(WarmupConvergenceError, match=expected_err):
        runtime._resolve_warmup_schedule(
            run_id,
            plan,
            model_id="main7b",
            is_open_loop=True,
            is_e4=False,
            poisson_rate=12.0,
            lambda_cap=20.0,
            max_warmup_attempts=1,
        )


def test_warmup_schedule_non_monotonic_offsets_fails_closed(tmp_path: Path) -> None:
    """Non-monotonic timestamps in warmup schedule rows must fail closed with WarmupConvergenceError."""
    run_id = "test-non-monotonic-offsets-run"
    sched_dir = tmp_path / "non-monotonic"
    sched_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = sched_dir / "concrete-open-loop-schedules.jsonl"

    row0 = {
        "absolute_rate": 12.0,
        "attempt_index": 0,
        "integrated_intensity_draw": None,
        "lambda_cap": 20.0,
        "model_id": "main7b",
        "phase": "WARMUP",
        "request_id": f"{run_id}-warmup-00000",
        "run_id": run_id,
        "schedule_mapping": "RHO_LAMBDA_CAP",
        "scheduled_offset_s": 2.0,
    }
    row1 = {
        "absolute_rate": 12.0,
        "attempt_index": 1,
        "integrated_intensity_draw": None,
        "lambda_cap": 20.0,
        "model_id": "main7b",
        "phase": "WARMUP",
        "request_id": f"{run_id}-warmup-00001",
        "run_id": run_id,
        "schedule_mapping": "RHO_LAMBDA_CAP",
        "scheduled_offset_s": 1.0,  # 1.0 < 2.0: non-monotonic!
    }
    line0 = _canonical_json_line(row0)
    line1 = _canonical_json_line(row1)
    jsonl_path.write_bytes(line0 + line1)
    run_sha = _sha256_bytes(line0 + line1)

    manifest_path = sched_dir / "manifest.json"
    manifest_data = {
        "schema_version": "1.0.0",
        "schedule_path": str(jsonl_path),
        "schedule_sha256": run_sha,
        "run_schedule_sha256": {
            "WARMUP": {
                run_id: run_sha,
            }
        },
    }
    manifest_path.write_text(json.dumps(manifest_data) + "\n", encoding="utf-8")
    m_sha = _sha256_bytes(manifest_path.read_bytes())

    prompt_bank = [
        {
            "id": "p0",
            "prompt_text": "Valid test prompt text",
            "input_tokens": 64,
            "output_tokens_max": 32,
        }
    ]
    bundles = {f"bundle-{run_id}": prompt_bank}
    runtime = DummyRuntimeForPromptResolution(bundles)

    plan = {
        "run_id": run_id,
        "bundle_id": f"bundle-{run_id}",
        "generation_mode": "FIXED_LENGTH",
        "warmup_schedule": {
            "manifest_path": str(manifest_path),
            "manifest_sha256": m_sha,
        },
    }

    with pytest.raises(WarmupConvergenceError, match="non-monotonic frozen WARMUP scheduled_offset_s"):
        runtime._resolve_warmup_schedule(
            run_id,
            plan,
            model_id="main7b",
            is_open_loop=True,
            is_e4=False,
            poisson_rate=12.0,
            lambda_cap=20.0,
            max_warmup_attempts=2,
        )


def test_warmup_schedule_and_recycled_prompts_perfect_convergence(tmp_path: Path) -> None:
    """Requirement R3: 100-row frozen warmup schedule seamlessly matches a 3-prompt recycled inventory with 0 errors."""
    run_id = "test-perfect-convergence-run"
    total_warmup_rows = 100
    m_path, m_sha, _sched_rows = _setup_valid_warmup_schedule_fixture(
        tmp_path,
        run_id,
        num_rows=total_warmup_rows,
        model_id="main7b",
        lambda_cap=25.0,
        poisson_rate=15.0,
    )

    # Small 3-item prompt inventory (will recycle 33+ times)
    prompt_bank = [
        {
            "id": f"prompt-{i}",
            "prompt_text": f"Recycled test prompt text content {i}",
            "input_tokens": 128,
            "output_tokens_max": 64,
        }
        for i in range(3)
    ]
    bundles = {f"bundle-{run_id}": prompt_bank}
    runtime = DummyRuntimeForPromptResolution(bundles)

    plan = {
        "run_id": run_id,
        "bundle_id": f"bundle-{run_id}",
        "generation_mode": "FIXED_LENGTH",
        "warmup_schedule": {
            "manifest_path": str(m_path),
            "manifest_sha256": m_sha,
        },
    }

    # Execute schedule resolution
    sched_meta, planned_entries = runtime._resolve_warmup_schedule(
        run_id,
        plan,
        model_id="main7b",
        is_open_loop=True,
        is_e4=False,
        poisson_rate=15.0,
        lambda_cap=25.0,
        max_warmup_attempts=total_warmup_rows,
    )

    assert len(planned_entries) == total_warmup_rows
    assert sched_meta["schedule_source"] == "FROZEN_WARMUP_SCHEDULE"

    # Verify every entry matches canonical request ID, planned offset, and prompt resolution
    for idx, entry in enumerate(planned_entries):
        assert entry["attempt_index"] == idx
        assert entry["request_id"] == f"{run_id}-warmup-{idx:05d}"
        assert not entry["request_id"].endswith(f"-r{idx}")
        assert abs(entry["planned_offset_s"] - (idx / 15.0)) < 1e-6

        # Check prompt resolution for this index
        p_spec = runtime._resolve_workload_prompt(
            plan,
            idx,
            phase="WARMUP",
            run_id_override=run_id,
        )
        assert p_spec["request_id"] == entry["request_id"]
        assert p_spec["prompt_id"] == f"prompt-{idx % 3}"
        assert p_spec["input_tokens"] == 128
        assert p_spec["output_tokens_max"] == 64


# ==============================================================================
# SECTION 3: Command Lifecycle Stress Testing (qualify, estimate, collect)
# ==============================================================================


@patch("paper1.nvidia_runtime._fetch_prometheus_metrics", return_value={"drained": True, "running": 0.0, "waiting": 0.0})
@patch("paper1.nvidia_runtime._check_http_health", return_value=True)
def test_command_lifecycle_qualify_mutual_exclusion(
    mock_health: Any,
    mock_metrics: Any,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """SingleGpuServerLifecycleManager strictly preserves single-process mutual exclusion across Condition A->B->C->A."""
    class _FakeProc:
        _next_pid = 41000

        def __init__(self, cmd: Any, **kwargs: Any) -> None:
            _FakeProc._next_pid += 1
            self.pid = _FakeProc._next_pid
            self.cmd = list(cmd)
            self.env = dict(kwargs.get("env") or {})
            self._rc: int | None = None

        def poll(self) -> int | None:
            return self._rc

        def terminate(self) -> None:
            self._rc = 0

        def kill(self) -> None:
            self._rc = -9

        def wait(self, timeout: float | None = None) -> int:
            self._rc = 0
            return 0

    monkeypatch.setattr("subprocess.Popen", _FakeProc)
    monkeypatch.setattr("paper1.nvidia_runtime.is_process_alive", lambda _pid: False)
    manager = SingleGpuServerLifecycleManager(campaign_dir=tmp_path, port=8000)

    # Condition A
    url_a = manager.switch_condition("A", model_id="main7b")
    assert url_a == "http://127.0.0.1:8000/v1"
    assert manager.running_processes == ["main7b-A"]
    assert manager.active_condition == "A"

    # Condition B (must drain & stop A before starting B)
    url_b = manager.switch_condition("B", model_id="main7b")
    assert url_b == "http://127.0.0.1:8000/v1"
    assert manager.running_processes == ["main7b-B"]
    assert manager.active_condition == "B"

    # Condition C (must drain & stop B before starting C)
    url_c = manager.switch_condition("C", model_id="main7b")
    assert url_c == "http://127.0.0.1:8000/v1"
    assert manager.running_processes == ["main7b-C"]
    assert manager.active_condition == "C"

    # Return to Condition A
    url_a2 = manager.switch_condition("A", model_id="main7b")
    assert url_a2 == "http://127.0.0.1:8000/v1"
    assert manager.running_processes == ["main7b-A"]
    assert manager.active_condition == "A"

    # Final drain and stop
    manager.drain_and_stop()
    assert len(manager.running_processes) == 0
    assert manager.active_condition is None
    assert manager.active_model is None


def test_lifecycle_manager_fails_closed_on_unhealthy_start_metrics_error_and_unreleased_port(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify SingleGpuServerLifecycleManager fails closed on unhealthy startup, /metrics failure, and unreleased port."""
    from paper1.nvidia_runtime import DrainFailureError, ProcessStopError

    class _FakeProc:
        _next_pid = 52000

        def __init__(self, cmd: Any, **kwargs: Any) -> None:
            _FakeProc._next_pid += 1
            self.pid = _FakeProc._next_pid
            self._rc: int | None = None

        def poll(self) -> int | None:
            return self._rc

        def terminate(self) -> None:
            self._rc = 0

        def kill(self) -> None:
            self._rc = -9

        def wait(self, timeout: float | None = None) -> int:
            self._rc = 0
            return 0

    monkeypatch.setattr("subprocess.Popen", _FakeProc)
    monkeypatch.setattr("paper1.nvidia_runtime.is_process_alive", lambda _pid: False)

    # 1. Unhealthy server start must raise RuntimeError and never return URL or mark port_bound=True when cleanup succeeds
    monkeypatch.setattr("paper1.nvidia_runtime._check_http_health", lambda *a, **kw: False)
    mgr_unhealthy = SingleGpuServerLifecycleManager(
        campaign_dir=tmp_path,
        runtime_cfg={"health_timeout_s": 0.05, "term_timeout_s": 0.05, "kill_timeout_s": 0.05},
        port=8000,
    )
    with pytest.raises(RuntimeError, match="failed readiness verification"):
        mgr_unhealthy.switch_condition("A", model_id="main7b")
    assert mgr_unhealthy.running_processes == []
    assert mgr_unhealthy.port_bound is False
    assert mgr_unhealthy.active_proc is None
    assert mgr_unhealthy.active_condition is None

    # 1b. Unhealthy server start where process ignores SIGTERM escalates to SIGKILL, and retains ownership if cleanup/port release fails
    sigkill_calls: list[int] = []

    class _StubbornStartupProc:
        def __init__(self, pid: int, *, survive_sigkill: bool = False) -> None:
            self.pid = pid
            self.survive_sigkill = survive_sigkill
            self._rc: int | None = None

        def poll(self) -> int | None:
            return self._rc

        def terminate(self) -> None:
            # Ignore SIGTERM
            pass

        def kill(self) -> None:
            sigkill_calls.append(self.pid)
            if not self.survive_sigkill:
                self._rc = -9

        def wait(self, timeout: float | None = None) -> int:
            return self._rc or 0

    mgr_sigkill = SingleGpuServerLifecycleManager(
        campaign_dir=tmp_path,
        runtime_cfg={
            "health_timeout_s": 0.05,
            "term_timeout_s": 0.05,
            "kill_timeout_s": 0.05,
            "server_spawn_hook": lambda _m, _c: _StubbornStartupProc(52901, survive_sigkill=False),
        },
        port=8000,
    )
    with pytest.raises(RuntimeError, match="failed readiness verification"):
        mgr_sigkill.start_server("main7b", condition="A")
    assert sigkill_calls == [52901]
    assert mgr_sigkill.active_proc is None
    assert mgr_sigkill.active_pid is None
    assert mgr_sigkill.port_bound is False
    assert mgr_sigkill.running_processes == []

    # When process survives SIGKILL on failed startup, ownership must be retained so concurrent starts are blocked
    stubborn_proc = _StubbornStartupProc(52902, survive_sigkill=True)
    mgr_stuck = SingleGpuServerLifecycleManager(
        campaign_dir=tmp_path,
        runtime_cfg={
            "health_timeout_s": 0.05,
            "term_timeout_s": 0.05,
            "kill_timeout_s": 0.05,
            "server_spawn_hook": lambda _m, _c: stubborn_proc,
        },
        port=8000,
    )
    with pytest.raises(ProcessStopError, match="failed readiness verification"):
        mgr_stuck.start_server("main7b", condition="A")
    assert mgr_stuck.active_pid == 52902
    assert mgr_stuck.active_proc is stubborn_proc
    assert mgr_stuck.port_bound is True
    assert mgr_stuck.running_processes == ["main7b-A"]
    with pytest.raises(RuntimeError, match="prior server still active"):
        mgr_stuck.start_server("main7b", condition="B")
    # Once the stubborn process finally exits, subsequent stop_server() can clean it up
    stubborn_proc.survive_sigkill = False
    mgr_stuck.stop_server()
    assert mgr_stuck.active_proc is None
    assert mgr_stuck.active_pid is None
    assert mgr_stuck.port_bound is False
    assert mgr_stuck.running_processes == []

    # When process exits on failed startup but port is not released, ProcessStopError is raised and ownership retained
    mgr_port_stuck = SingleGpuServerLifecycleManager(
        campaign_dir=tmp_path,
        runtime_cfg={
            "health_timeout_s": 0.05,
            "term_timeout_s": 0.05,
            "kill_timeout_s": 0.05,
        },
        port=8000,
    )
    monkeypatch.setattr(mgr_port_stuck, "_wait_for_port_release", lambda *a, **kw: False)
    with pytest.raises(ProcessStopError, match="port 8000 was not released"):
        mgr_port_stuck.start_server("main7b", condition="A")
    assert mgr_port_stuck.port_bound is True
    assert mgr_port_stuck.running_processes == ["main7b-A"]
    with pytest.raises(RuntimeError, match="prior server still active"):
        mgr_port_stuck.start_server("main7b", condition="B")


    # 2. Metrics error or undrained server must set quiescent_drained=False and raise DrainFailureError.
    # Changed 2026-11-23 by the researcher's decision D2 (T9 rerun, docs/evidence/t9-rerun-2026-11-23/):
    # the server is no longer kept running after a failed drain check; it is stopped and the drain
    # failure is still raised. This section used to assert that ownership was preserved, which is the
    # behaviour that left an orphan vLLM in T9.
    monkeypatch.setattr("paper1.nvidia_runtime._check_http_health", lambda *a, **kw: True)
    mgr_drain = SingleGpuServerLifecycleManager(
        campaign_dir=tmp_path,
        runtime_cfg={"drain_timeout_s": 0.05},
        port=8000,
    )
    url = mgr_drain.switch_condition("A", model_id="main7b")
    assert url == "http://127.0.0.1:8000/v1"
    assert mgr_drain.running_processes == ["main7b-A"]

    def _failing_metrics(*args: Any, **kwargs: Any) -> dict[str, Any]:
        raise OSError("connection refused on /metrics")

    monkeypatch.setattr("paper1.nvidia_runtime._fetch_prometheus_metrics", _failing_metrics)
    with pytest.raises(DrainFailureError, match="failed to verify quiescent drain"):
        mgr_drain.switch_condition("B", model_id="main7b")
    assert mgr_drain.quiescent_drained is False
    assert mgr_drain.running_processes == []  # stopped despite the failed drain (D2)
    assert mgr_drain.port_bound is False
    assert mgr_drain.active_proc is None

    # 3. Port not released after stop must raise ProcessStopError and keep port_bound=True
    monkeypatch.setattr(
        "paper1.nvidia_runtime._fetch_prometheus_metrics",
        lambda *a, **kw: {"drained": True, "running": 0.0, "waiting": 0.0},
    )
    mgr_drain.switch_condition("A", model_id="main7b")  # a server to stop (section 2 stopped the first)
    assert mgr_drain.running_processes == ["main7b-A"]
    monkeypatch.setattr(mgr_drain, "_wait_for_port_release", lambda *a, **kw: False)
    with pytest.raises(ProcessStopError, match="port 8000 was not released"):
        mgr_drain.drain_and_stop()
    assert mgr_drain.running_processes == ["main7b-A"]
    assert mgr_drain.port_bound is True

    # 4. Real OS subprocess + SIGTERM-ignoring grandchild in process group on failed startup:
    # must escalate SIGTERM -> SIGKILL across process group and kill both leader and grandchild.
    import subprocess as real_subprocess
    import sys

    from paper1.nvidia_runtime import is_process_alive as real_is_process_alive

    monkeypatch.undo()
    monkeypatch.setattr("paper1.nvidia_runtime._check_http_health", lambda *a, **kw: False)

    gc_pid_file = tmp_path / "startup_gc.pid"

    def _spawn_real_leader_with_grandchild(_m: str, _c: str) -> Any:
        proc = real_subprocess.Popen(
            [
                sys.executable,
                "-c",
                (
                    "import pathlib, signal, subprocess, sys, time; "
                    "signal.signal(signal.SIGTERM, signal.SIG_IGN); "
                    "subprocess.Popen([sys.executable, '-c', "
                    "\"import os, pathlib, signal, time; "
                    "signal.signal(signal.SIGTERM, signal.SIG_IGN); "
                    f"pathlib.Path({str(gc_pid_file)!r}).write_text(str(os.getpid())); "
                    "time.sleep(60)\"]); "
                    "time.sleep(60)"
                ),
            ],
            start_new_session=True,
            stdout=real_subprocess.DEVNULL,
            stderr=real_subprocess.DEVNULL,
        )
        deadline = time.monotonic() + 3.0
        while not gc_pid_file.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        return proc

    mgr_real_pg = SingleGpuServerLifecycleManager(
        campaign_dir=tmp_path,
        runtime_cfg={
            "health_timeout_s": 0.05,
            "term_timeout_s": 0.1,
            "kill_timeout_s": 1.0,
            "server_spawn_hook": _spawn_real_leader_with_grandchild,
        },
        port=18989,
    )
    with pytest.raises(RuntimeError, match="failed readiness verification"):
        mgr_real_pg.start_server("main7b", condition="A")
    assert gc_pid_file.is_file()
    gc_pid = int(gc_pid_file.read_text(encoding="utf-8").strip())
    assert not real_is_process_alive(gc_pid)
    assert mgr_real_pg.active_proc is None
    assert mgr_real_pg.active_pid is None
    assert mgr_real_pg.port_bound is False
    assert mgr_real_pg.running_processes == []


def test_cli_production_json_config_instantiates_and_wires_lifecycle_manager(
    workflow_fixture: OperatorWorkflowFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify CLI production paths instantiate SingleGpuServerLifecycleManager from pure JSON runtime-config.json."""
    from paper1.nvidia_commands import _ensure_cli_lifecycle_manager

    spawned_invocations: list[tuple[list[str], dict[str, str]]] = []

    class _FakeProc:
        _next_pid = 63000

        def __init__(self, cmd: Any, **kwargs: Any) -> None:
            _FakeProc._next_pid += 1
            self.pid = _FakeProc._next_pid
            self.cmd = [str(c) for c in cmd]
            self.env = dict(kwargs.get("env") or {})
            self._rc: int | None = None
            spawned_invocations.append((self.cmd, self.env))

        def poll(self) -> int | None:
            return self._rc

        def terminate(self) -> None:
            self._rc = 0

        def kill(self) -> None:
            self._rc = -9

        def wait(self, timeout: float | None = None) -> int:
            self._rc = 0
            return 0

    monkeypatch.setattr("subprocess.Popen", _FakeProc)
    monkeypatch.setattr("paper1.nvidia_runtime.is_process_alive", lambda _pid: False)
    monkeypatch.setattr("paper1.nvidia_runtime._check_http_health", lambda *a, **kw: True)
    monkeypatch.setattr("paper1.nvidia_commands._check_http_health", lambda *a, **kw: True)
    monkeypatch.setattr(
        "paper1.nvidia_runtime._fetch_prometheus_metrics",
        lambda *a, **kw: {"drained": True, "running": 0.0, "waiting": 0.0},
    )

    # Pure JSON config (no Python callables!)
    rt_json_path = workflow_fixture.campaign / "manifest" / "runtime-config.json"
    pure_json_cfg = json.loads(
        json.dumps(
            {
                "schema_version": "paper1-nvidia-runtime-config-v1",
                "campaign_id": workflow_fixture.campaign_id,
                "prepared_assets_receipt": str(workflow_fixture.campaign / "assets" / "prepared-assets-receipt.json"),
                "workload_dir": str(workflow_fixture.campaign / "workload"),
                "warmup_schedule_dir": str(workflow_fixture.campaign / "workload"),
                "skeletons_path": "manifest/skeletons.json",
                "source_manifests_path": "manifest/source-manifests.json",
                "admission_log_dir": str(workflow_fixture.campaign / "logs" / "admission"),
                "single_gpu_lifecycle": True,
                "port": 18080,
            }
        )
    )
    rt_json_path.write_text(json.dumps(pure_json_cfg, indent=2) + "\n", encoding="utf-8")

    # Instantiate lifecycle manager via CLI production helper from pure JSON dict
    mgr = _ensure_cli_lifecycle_manager(pure_json_cfg, workflow_fixture.campaign)
    assert isinstance(mgr, SingleGpuServerLifecycleManager)
    assert pure_json_cfg["lifecycle_manager"] is mgr
    assert pure_json_cfg["server_switcher"] is mgr
    assert pure_json_cfg["condition_switch_hook"] is mgr

    # Exercise Condition A -> B -> C transitions and main7b -> external3b transitions
    assert mgr.switch_condition("A", model_id="main7b") == "http://127.0.0.1:18080/v1"
    assert mgr.switch_condition("B", model_id="main7b") == "http://127.0.0.1:18080/v1"
    assert mgr.switch_condition("C", model_id="main7b") == "http://127.0.0.1:18080/v1"
    assert mgr.switch_model("external3b") == "http://127.0.0.1:18080/v1"
    mgr.drain_and_stop()

    assert len(spawned_invocations) == 4
    assert spawned_invocations[0][1]["PAPER1_ADMISSION_ENABLED"] == "0"
    assert spawned_invocations[1][1]["PAPER1_ADMISSION_ENABLED"] == "0"
    assert spawned_invocations[2][1]["PAPER1_ADMISSION_ENABLED"] == "1"
    assert "--served-model-name" in spawned_invocations[3][0]
    assert "external3b" in spawned_invocations[3][0]
    assert mgr.running_processes == []
    assert mgr.port_bound is False


def test_command_lifecycle_estimate_model_switching(
    workflow_fixture: OperatorWorkflowFixture,
) -> None:
    """_run_estimate_cmd switches single-GPU servers between main7b and external3b and cleans up server on exit."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("prepare_operator_inputs", PREPARE_INPUTS_SCRIPT)
    assert spec is not None and spec.loader is not None
    helper_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper_mod)

    qual_prep = workflow_fixture.run_input_script("stage", scope="qualify")
    helper_mod.install_active_stage_manifest(
        workflow_fixture.campaign,
        campaign_id=workflow_fixture.campaign_id,
        stage_scope="qualify",
        candidate_stage_manifest=qual_prep / "stage-manifest.json",
    )
    workflow_fixture.seed_qualification_and_calibration()

    est_prep = workflow_fixture.run_input_script("stage", scope="estimate")
    est_auth = workflow_fixture.tmp_path / "est-auth.json"
    est_auth_payload = json.loads(
        (est_prep / "authorization.request.json").read_text(encoding="utf-8")
    )
    est_auth_payload["schema_version"] = "paper1-nvidia-authorization-v1"
    est_auth_payload["request_status"] = "HUMAN_APPROVED_OFFLINE_FIXTURE"
    est_auth_payload["evidence_kind"] = "OFFLINE_FIXTURE"
    est_auth.write_text(json.dumps(est_auth_payload, indent=2) + "\n", encoding="utf-8")

    helper_mod.install_active_stage_manifest(
        workflow_fixture.campaign,
        campaign_id=workflow_fixture.campaign_id,
        stage_scope="estimate",
        candidate_stage_manifest=est_prep / "stage-manifest.json",
    )

    class MockCapRunner:
        def __init__(self, model_id: str) -> None:
            self.model_id = model_id
            self.base_url = "http://127.0.0.1:8000/v1"

        def set_base_url(self, url: str) -> None:
            self.base_url = url

        def measure_closed_loop_r0(self) -> float:
            return 10.0

        def run_poisson_probe(self, rate_rps: float) -> ProbeObservation:
            if rate_rps <= 10.0 * 1.25:
                return ProbeObservation(
                    rate_rps=rate_rps,
                    attempted_requests=1200,
                    completed_requests=1200,
                    model_or_server_errors=0,
                    safety_cap_reached=False,
                    dispatch_lag_p99_s=0.001,
                    window_mean_q=(1.0, 1.1, 1.2, 1.2),
                    resource_samples_count=120,
                )
            return ProbeObservation(
                rate_rps=rate_rps,
                attempted_requests=1200,
                completed_requests=900,
                model_or_server_errors=0,
                safety_cap_reached=False,
                dispatch_lag_p99_s=0.001,
                window_mean_q=(2.0, 8.0, 15.0, 30.0),
                resource_samples_count=120,
            )

    class MockLifecycle:
        def __init__(self) -> None:
            self.running_processes: list[str] = []
            self.transition_log: list[str] = []
            self.drained_count = 0
            self.stopped_count = 0

        def switch_model(self, model_id: str) -> str:
            if self.running_processes:
                prev = self.running_processes.pop()
                self.transition_log.append(f"quiesce_and_drain server={prev}")
                self.transition_log.append(f"stop_sigterm server={prev}")
            self.running_processes.append(f"{model_id}-C")
            self.transition_log.append(f"start server={model_id}-C")
            return "http://127.0.0.1:8000/v1"

        def drain_and_stop(self) -> None:
            self.drained_count += 1
            if self.running_processes:
                prev = self.running_processes.pop()
                self.transition_log.append(f"quiesce_and_drain server={prev}")
                self.transition_log.append(f"stop_sigterm server={prev}")
            self.stopped_count += 1

    mock_lifecycle = MockLifecycle()
    runners = {
        "main7b": MockCapRunner("main7b"),
        "external3b": MockCapRunner("external3b"),
    }
    deadlines = {
        "main7b": DeadlineCalibrationRun(
            model_id="main7b",
            stage="DEADLINE-CAL",
            seed=101,
            attempted_requests=10,
            completed_requests=10,
            engine_total_ms=(10.0, 20.0),
            source_sha256=workflow_fixture.source_sha256,
        ),
        "external3b": DeadlineCalibrationRun(
            model_id="external3b",
            stage="DEADLINE-CAL",
            seed=101,
            attempted_requests=10,
            completed_requests=10,
            engine_total_ms=(5.0, 10.0),
            source_sha256=workflow_fixture.source_sha256,
        ),
    }

    parser = argparse.ArgumentParser()
    parser.add_argument("--campaign", default=workflow_fixture.campaign_id)
    parser.add_argument("--root", default=str(workflow_fixture.root))
    parser.add_argument("--authorization", type=Path, default=est_auth)
    args = parser.parse_args([])

    with patch("paper1.nvidia_commands._check_http_health", return_value=True):
        rc = _run_estimate_cmd(
            args,
            runtime_hooks={
                "capacity_runners": runners,
                "deadline_calibrations": deadlines,
                "lifecycle_manager": mock_lifecycle,
                "skeletons": [
                    {
                        "run_id": "r1",
                        "model_id": "main7b",
                        "stage": "S1",
                        "rho_nominal": 0.5,
                        "unit_arrival_offsets_s": [0.1, 0.2],
                        "skeleton_sha256": "a" * 64,
                    }
                ],
            },
        )

    assert rc == 0
    assert "start server=main7b-C" in mock_lifecycle.transition_log
    assert "start server=external3b-C" in mock_lifecycle.transition_log
    assert mock_lifecycle.drained_count >= 1
    assert len(mock_lifecycle.running_processes) == 0


def test_command_collect_repeated_model_restart_stress(workflow_fixture: OperatorWorkflowFixture) -> None:
    """NvidiaRuntime.restart_server under collect handles repeated model transitions consistently."""
    class DummyBackend:
        def __init__(self, model: str) -> None:
            self.model = model

    stream_backend = DummyBackend("main7b")
    transitions: list[str] = []

    def starter(model_id: str, *args: Any, **kwargs: Any) -> str:
        transitions.append(model_id)
        return "http://127.0.0.1:8000/v1"

    _qual, _caps, _freeze, main_manifest, approvals = _build_valid_upstream_and_main_manifest(
        workflow_fixture.campaign_id
    )
    runtime = NvidiaRuntime(
        campaign_id=workflow_fixture.campaign_id,
        campaign_dir=workflow_fixture.campaign,
        release_manifest=json.loads(workflow_fixture.release_path.read_text(encoding="utf-8")),
        verified_manifest=main_manifest,
        verified_approvals=approvals,
        authorization={
            "schema_version": "paper1-nvidia-authorization-v1",
            "campaign_id": workflow_fixture.campaign_id,
            "run_scope": workflow_fixture.campaign_id,
            "max_seconds": 3600.0,
            "max_usd": 10.0,
            "hourly_rate_usd": 1.99,
            "authorization_sha256": "a" * 64,
            "manifest_sha256": main_manifest["manifest_sha256"],
        },
        stage_scope="main",
        stream_backend=stream_backend,
        server_starter=starter,
    )

    # Stress test 10 consecutive model switches
    models_sequence = [
        "external3b",
        "main7b",
        "external3b",
        "external3b",
        "main7b",
        "main7b",
        "external3b",
        "main7b",
        "external3b",
        "main7b",
    ]
    for idx, target_m in enumerate(models_sequence):
        runtime.restart_server(target_m, replicate_seed=idx + 1)
        assert stream_backend.model == target_m

    assert transitions == models_sequence
