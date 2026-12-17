"""Tests for Task 4 Linux image assets, runtime capture, preflight checks, and compatibility."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

from paper1.nvidia_qualification import (
    PINNED_BASE_IMAGE_DIGEST,
    ReleaseExpectation,
    RuntimeEvidence,
    _probe_cuda_runtime_version,
    _probe_effective_serving_config,
    _probe_foreign_gpu_pids,
    _probe_free_disk_gb,
    _probe_linux_ram_gb,
    _probe_linux_vcpu,
    _probe_listening_ports,
    _probe_model_revisions_on_disk,
    _probe_python_package_version,
    _probe_running_image_digest,
    _probe_vllm_cli_help,
    build_session_instructions,
    capture_runtime,
    check_runtime,
    make_system_probe_runner,
    sanitize_log_text,
    verify_compatibility,
)
from paper1.vllm_admission import (
    PINNED_VLLM_COMMIT,
    PINNED_VLLM_MANIFEST_SHA256,
)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def release_fixture(**overrides: object) -> ReleaseExpectation:
    base = ReleaseExpectation(
        release_id="rel-20261015-01",
        image_digest=PINNED_BASE_IMAGE_DIGEST,
        vllm_version="0.25.0",
        vllm_commit=PINNED_VLLM_COMMIT,
        source_manifest_sha256=PINNED_VLLM_MANIFEST_SHA256,
        patch_sha256="a" * 64,
        model_revisions={
            "main7b": "a09a35458c702b33eeacc393d103063234e8bc28",
            "external3b": "aa8e72537993ba99e69dfaafa59ed015b17504d1",
        },
        min_free_disk_gb=100.0,
        min_vcpu=16,
        min_ram_gb=64.0,
        min_driver_major=550,
        expected_gpu_name_substring="A100",
        expected_gpu_memory_mib=81920,
        image_pull_verified_by_provider=False,
    )
    return replace(base, **overrides)


def runtime_evidence_fixture(**overrides: object) -> RuntimeEvidence:
    raw_smi = "GPU 0: NVIDIA A100-SXM4-80GB (UUID: GPU-11112222-3333-4444-5555-666677778888)"
    cli_help = (
        "--served-model-name --dtype --tensor-parallel-size --pipeline-parallel-size "
        "--max-model-len --max-num-seqs --max-num-batched-tokens --gpu-memory-utilization "
        "--kv-cache-dtype --scheduling-policy --no-async-scheduling --enable-chunked-prefill "
        "--no-enable-prefix-caching --generation-config --seed --enable-per-request-metrics"
    )
    serving_cfg = '{"chunked_prefill":true,"max_model_len":8192,"max_num_seqs":16,"prefix_cache":false,"scheduler":"fcfs"}'
    base = RuntimeEvidence(
        captured_on_gpu_host=True,
        image_digest=PINNED_BASE_IMAGE_DIGEST,
        gpu_count=1,
        gpu_name="NVIDIA A100-SXM4-80GB",
        gpu_uuid="GPU-11112222-3333-4444-5555-666677778888",
        gpu_total_memory_mib=81920,
        mig_mode="Disabled",
        driver_version="550.90.07",
        cuda_runtime_version="12.4",
        torch_version="2.6.0+cu124",
        vllm_version="0.25.0",
        harness_python_version="3.12.9",
        vcpu_count=24,
        ram_total_gb=128.0,
        workspace_free_disk_gb=150.0,
        listening_ports=(22,),
        foreign_gpu_pids=(),
        observed_model_revisions={
            "main7b": "a09a35458c702b33eeacc393d103063234e8bc28",
            "external3b": "aa8e72537993ba99e69dfaafa59ed015b17504d1",
        },
        gpu_temperature_c=42.0,
        nvidia_smi_sha256=_sha(raw_smi),
        vllm_cli_help_sha256=_sha(cli_help),
        effective_serving_config_sha256=_sha(serving_cfg),
        sanitized_log_excerpt="INFO vllm startup complete on 127.0.0.1:8000",
    )
    return replace(base, **overrides)


def test_preflight_accepts_valid_runtime_and_null_optional_temperature() -> None:
    rel = release_fixture()
    ev = runtime_evidence_fixture(gpu_temperature_c=None)
    report = check_runtime(rel, ev)
    assert report.preflight_ok is True
    assert "OPTIONAL_GPU_TEMPERATURE_UNSUPPORTED" in report.warnings
    assert report.rent_ready is False  # provider image pull is still False


def test_preflight_rejects_wrong_model_revision_image_digest_and_driver() -> None:
    rel = release_fixture()
    bad_rev = runtime_evidence_fixture(
        observed_model_revisions={
            "main7b": "0" * 40,
            "external3b": "aa8e72537993ba99e69dfaafa59ed015b17504d1",
        }
    )
    assert "MODEL_REVISION_MISMATCH" in check_runtime(rel, bad_rev).errors

    bad_img = runtime_evidence_fixture(image_digest="sha256:" + "9" * 64)
    assert "IMAGE_DIGEST_MISMATCH" in check_runtime(rel, bad_img).errors

    bad_drv = runtime_evidence_fixture(driver_version="525.60.13")
    assert "UNSUPPORTED_DRIVER_VERSION" in check_runtime(rel, bad_drv).errors


def test_preflight_rejects_missing_gpu_mig_foreign_listener_and_low_disk() -> None:
    rel = release_fixture()

    no_gpu = runtime_evidence_fixture(gpu_count=0, gpu_uuid=None)
    assert "MISSING_OR_INVALID_GPU" in check_runtime(rel, no_gpu).errors

    mig_enabled = runtime_evidence_fixture(mig_mode="Enabled")
    assert "MIG_OR_SHARED_GPU_FORBIDDEN" in check_runtime(rel, mig_enabled).errors

    foreign_port = runtime_evidence_fixture(listening_ports=(22, 8000))
    assert "FOREIGN_LISTENER_DETECTED" in check_runtime(rel, foreign_port).errors

    foreign_pid = runtime_evidence_fixture(foreign_gpu_pids=(4312,))
    assert "FOREIGN_GPU_PROCESS_DETECTED" in check_runtime(rel, foreign_pid).errors

    low_disk = runtime_evidence_fixture(workspace_free_disk_gb=99.5)
    assert "INSUFFICIENT_FREE_DISK" in check_runtime(rel, low_disk).errors


def test_preflight_rejects_secret_bearing_capture_and_missing_evidence_hashes() -> None:
    rel = release_fixture()
    secret_ev = runtime_evidence_fixture(
        sanitized_log_excerpt="token=hf_ABCDEFGHIJKLMNOPQRSTUVWXYZ123456"
    )
    assert "SECRET_MATERIAL_IN_CAPTURE" in check_runtime(rel, secret_ev).errors

    missing_hash_ev = runtime_evidence_fixture(nvidia_smi_sha256="")
    assert "MISSING_EVIDENCE_HASH" in check_runtime(rel, missing_hash_ev).errors


def test_verify_compatibility_rejects_invented_flag_and_requires_evidence_hashes() -> None:
    valid_fixtures = (
        {
            "id": "chatcmpl-test-1",
            "usage": {"prompt_tokens": 32, "completion_tokens": 16},
            "metrics": {
                "queue_time_ms": 4.0,
                "time_to_first_token_ms": 12.0,
                "generation_time_ms": 28.0,
            },
            "fixture_sha256": _sha("fixture-1"),
        },
    )
    valid_mapping = {
        "vllm_version": "0.25.0",
        "vllm_commit": PINNED_VLLM_COMMIT,
        "source_manifest_sha256": PINNED_VLLM_MANIFEST_SHA256,
        "cli_help_sha256": _sha("cli-help"),
        "supported_flags": (
            "--served-model-name",
            "--dtype",
            "--tensor-parallel-size",
            "--pipeline-parallel-size",
            "--max-model-len",
            "--max-num-seqs",
            "--max-num-batched-tokens",
            "--gpu-memory-utilization",
            "--kv-cache-dtype",
            "--scheduling-policy",
            "--no-async-scheduling",
            "--enable-chunked-prefill",
            "--no-enable-prefix-caching",
            "--generation-config",
            "--seed",
            "--enable-per-request-metrics",
        ),
        "required_flags": (
            "--scheduling-policy",
            "--no-async-scheduling",
            "--enable-chunked-prefill",
            "--no-enable-prefix-caching",
            "--enable-per-request-metrics",
        ),
    }

    ok = verify_compatibility(valid_fixtures, valid_mapping)
    assert ok.version_compatibility_verified is True
    assert ok.evidence_sha256

    # Invented / unverified flag or self-asserted compatibility_verified without evidence fails closed
    invented_mapping = {
        **valid_mapping,
        "required_flags": (*valid_mapping["required_flags"], "--invented-vllm-flag"),
    }
    bad_flag = verify_compatibility(valid_fixtures, invented_mapping)
    assert bad_flag.version_compatibility_verified is False
    assert "UNSUPPORTED_CLI_FLAG" in bad_flag.errors

    no_hash_fixtures = (
        {
            "id": "chatcmpl-test-1",
            "usage": {"prompt_tokens": 32, "completion_tokens": 16},
            "metrics": {
                "queue_time_ms": 4.0,
                "time_to_first_token_ms": 12.0,
                "generation_time_ms": 28.0,
            },
            "fixture_sha256": "",
        },
    )
    bad_hash = verify_compatibility(no_hash_fixtures, valid_mapping)
    assert bad_hash.version_compatibility_verified is False
    assert "MISSING_RESPONSE_FIXTURE_HASH" in bad_hash.errors


def test_capture_runtime_on_cpu_host_explicitly_reports_gpu_unchecked() -> None:
    evidence = capture_runtime(
        probe_runner=lambda cmd: {
            "uname": "Darwin arm64",
            "python": "3.12.9",
            "vcpu": "12",
            "ram_gb": "36.0",
            "free_disk_gb": "180.0",
            "ports": "22",
        }.get(cmd, "")
    )
    assert evidence.captured_on_gpu_host is False
    assert evidence.gpu_health_checked is False


def test_dockerfile_entrypoint_and_session_instructions_meet_security_contract() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    dockerfile = (repo_root / "environment" / "nvidia" / "Dockerfile").read_text("utf-8")
    entrypoint = (repo_root / "environment" / "nvidia" / "entrypoint.sh").read_text("utf-8")
    build_script = (repo_root / "environment" / "nvidia" / "build-release.sh").read_text("utf-8")

    assert PINNED_BASE_IMAGE_DIGEST in dockerfile
    assert ":latest" not in dockerfile
    assert "PasswordAuthentication no" in entrypoint
    assert "ssh-keygen -A" in entrypoint
    assert "BEGIN OPENSSH PRIVATE KEY" not in dockerfile
    assert "BEGIN OPENSSH PRIVATE KEY" not in entrypoint
    assert "--platform linux/amd64" in build_script

    session = build_session_instructions(
        campaign_id="p1-nv-20261015T230000Z-a1b2",
        image_digest=PINNED_BASE_IMAGE_DIGEST,
        release_archive_path="/workspace/releases/release-v1.tar",
        ssh_host="203.0.113.10",
        ssh_port=22022,
        ssh_user="root",
        local_inbox_dir="/Users/quangtuan/inbox",
        authorized_max_usd=35.0,
    )
    assert "StrictHostKeyChecking=no" not in session.env_file_contents
    assert "p1-nv-20261015T230000Z-a1b2" in session.env_file_contents
    assert sanitize_log_text("api_key=sk-abcdefghijklmnopqrstuvwxyz123456") != (
        "api_key=sk-abcdefghijklmnopqrstuvwxyz123456"
    )


def test_inconclusive_overhead_blocks_main() -> None:
    from paper1.nvidia_qualification import (
         make_overhead_fixture,
        qualify_fixture,
        run_qualification,
    )

    overhead_inconclusive_fixture = make_overhead_fixture(
        burst32_queued_blocks=4  # requires >= 10/12 blocks with queued-while-active in burst32 (addendum 2026-12-17)
    )
    report = qualify_fixture(overhead_inconclusive_fixture)
    assert not report.main_allowed
    assert report.status == "INCONCLUSIVE"
    assert report.attempts_per_model == 6048  # 2 regimes x 12 blocks x 3 conditions x 84 (addendum 2026-12-17)
    assert report.total_overhead_attempts == 12096

    # Also verify 5% boundary and burst4 not requiring queue_while_active
    pass_fixture = make_overhead_fixture(
        burst4_queued_blocks=0,
        burst32_queued_blocks=10,  # the minimum, 10 of 12 (was 5 of 6)
        cb_ratio=1.02,
        ba_ratio=1.00,
    )
    pass_report = run_qualification(
        pass_fixture.config, pass_fixture.backend, pass_fixture.evidence_sink
    )
    assert pass_report.status == "QUALIFIED"
    assert pass_report.main_allowed is True
    assert len(pass_fixture.evidence_sink) == 1

    # C/B upper 95% CI >= 1.05 fails
    fail_cb_fixture = make_overhead_fixture(cb_ratio=1.06, ba_ratio=1.00)
    fail_cb_report = qualify_fixture(fail_cb_fixture)
    assert fail_cb_report.status == "FAILED"
    assert fail_cb_report.main_allowed is False


def test_c1_c2_i1_capture_runtime_parses_real_fields_dockerfile_wires_patch_and_nan_blocks_qualification() -> None:
    # C1: capture_runtime must parse real SKU/UUID/memory/MIG and compute vllm help & config hashes
    fake_outputs = {
        "uname -s": "Linux",
        "uname -m": "x86_64",
        "nvidia-smi": (
            "driver_version=550.54.15\n"
            "gpu_count=1\n"
            "gpu_name=NVIDIA L40S\n"
            "gpu_uuid=GPU-9876-REAL\n"
            "memory_total_mib=46068\n"
            "mig_mode=Enabled\n"
        ),
        "vllm --help=all": "vLLM CLI help v0.25.0",
        "serving-config": "vllm serve --max-model-len 8192",
    }
    ev = capture_runtime(probe_runner=lambda cmd: fake_outputs.get(cmd, ""))
    assert ev.gpu_name == "NVIDIA L40S"
    assert ev.gpu_uuid == "GPU-9876-REAL"
    assert ev.gpu_total_memory_mib == 46068
    assert ev.mig_mode == "Enabled"
    assert len(ev.vllm_cli_help_sha256) == 64
    assert len(ev.effective_serving_config_sha256) == 64

    # C2: Dockerfile must sync uv.lock or install dependencies, put venv on PATH, and apply vllm patch
    dockerfile_text = Path("environment/nvidia/Dockerfile").read_text(encoding="utf-8")
    assert "vllm-0.25.0-admission.patch" in dockerfile_text
    assert 'PATH="/opt/paper1-harness-venv/bin' in dockerfile_text
    assert "--no-deps" not in dockerfile_text

    # I1: NaN latency or wrong block order or incomplete fixed length must fail qualification
    from paper1.nvidia_qualification import make_overhead_fixture, run_qualification

    base = list(make_overhead_fixture(cb_ratio=1.01, ba_ratio=1.00))
    nan_rows = list(base)
    nan_rows[0] = replace(nan_rows[0], mean_client_latency_ms=float("nan"))
    nan_report = run_qualification(lambda: nan_rows)
    assert nan_report.status == "FAILED"
    assert nan_report.main_allowed is False

    inc_rows = list(base)
    inc_rows[0] = replace(inc_rows[0], fixed_length_incomplete=1)
    inc_report = run_qualification(lambda: inc_rows)
    assert inc_report.status == "FAILED"
    assert inc_report.main_allowed is False


def test_t5_qualification_rejects_duplicates_bad_parity_and_serializes_roundtrip() -> None:
    from paper1.nvidia_qualification import (
        ConditionBlockMeasurement,
        make_overhead_fixture,
        preflight_report_from_dict,
        preflight_report_to_dict,
        qualification_report_from_dict,
        qualification_report_to_dict,
        release_expectation_from_dict,
        run_qualification,
        run_runtime_qualification,
    )

    base_fix = make_overhead_fixture(
        cb_ratio=1.01,
        ba_ratio=1.00,
        source_sha256="1" * 64,
        config_sha256="2" * 64,
        runtime_sha256="3" * 64,
        raw_file_inventory={"qualification/overhead.json": "4" * 64},
    )
    base_rows = list(base_fix.backend())

    # 1. Duplicate (model_id, regime_id, block_index, condition) -> FAILED
    dup_rows = list(base_rows)
    dup_rows[1] = dup_rows[0]
    dup_rep = run_qualification(base_fix.config, lambda: dup_rows)
    assert dup_rep.status == "FAILED"
    assert dup_rep.main_allowed is False
    assert any(r.startswith("DUPLICATE_CONDITION_BLOCK_") for r in dup_rep.reasons)

    # 2. Condition B nonzero collector events -> FAILED
    b_events_rows = list(base_rows)
    for idx, row in enumerate(b_events_rows):
        if row.condition == "B":
            b_events_rows[idx] = replace(row, b_collector_events=3)
            break
    b_events_rep = run_qualification(base_fix.config, lambda: b_events_rows)
    assert b_events_rep.status == "FAILED"
    assert b_events_rep.main_allowed is False
    assert any(r.startswith("B_COLLECTOR_NOT_DISABLED_") for r in b_events_rep.reasons)

    # 3. B/C source parity failure -> FAILED
    bc_bad_rows = list(base_rows)
    bc_bad_rows[0] = replace(bc_bad_rows[0], bc_source_parity_ok=False)
    bc_bad_rep = run_qualification(base_fix.config, lambda: bc_bad_rows)
    assert bc_bad_rep.status == "FAILED"
    assert any(r.startswith("BC_SOURCE_PARITY_FAILED_") for r in bc_bad_rep.reasons)

    # 4. Condition C API parity failure or zero collector events -> FAILED
    c_bad_rows = list(base_rows)
    for idx, row in enumerate(c_bad_rows):
        if row.condition == "C":
            c_bad_rows[idx] = replace(row, c_api_parity_ok=False, c_collector_events=0)
            break
    c_bad_rep = run_qualification(base_fix.config, lambda: c_bad_rows)
    assert c_bad_rep.status == "FAILED"
    assert any(r.startswith("C_API_PARITY_FAILED_") for r in c_bad_rep.reasons)
    assert any(r.startswith("C_COLLECTOR_EVENTS_MISSING_") for r in c_bad_rep.reasons)

    # 5. capture_runtime parses foreign_gpu_pids, observed_model_revisions, and gpu_temperature_c
    probe_map = {
        "uname -s": "Linux",
        "uname -m": "x86_64",
        "nvidia-smi": (
            "driver_version=550.54.15\n"
            "gpu_count=1\n"
            "gpu_name=NVIDIA A100-SXM4-80GB\n"
            "gpu_uuid=GPU-1111\n"
            "memory_total_mib=81920\n"
            "mig_mode=Disabled\n"
            "temperature_c=44.5\n"
        ),
        "foreign-gpu-pids": "4100,4200",
        "model-revisions": '{"main7b":"rev7","external3b":"rev3"}',
        "vllm --help=all": "--scheduling-policy --no-async-scheduling",
        "serving-config": "max-model-len=8192",
    }
    captured = capture_runtime(probe_runner=lambda cmd: probe_map.get(cmd, ""))
    assert captured.captured_on_gpu_host is True
    assert captured.gpu_health_checked is True
    assert captured.foreign_gpu_pids == (4100, 4200)
    assert captured.observed_model_revisions == {"main7b": "rev7", "external3b": "rev3"}
    assert captured.gpu_temperature_c == 44.5

    # 6. run_runtime_qualification and serialization round-trip
    row_by_key = {
        (r.model_id, r.regime_id, r.block_index, r.condition): r for r in base_rows
    }

    def _block_runner(
        model_id: str,
        regime_id: str,
        block_index: int,
        condition: str,
        attempts: int,
    ) -> ConditionBlockMeasurement:
        row = row_by_key[(model_id, regime_id, block_index, condition)]
        assert row.setup_attempts + row.measured_attempts == attempts
        return row

    rt_qual = run_runtime_qualification(
        base_fix.config,
        block_runner=_block_runner,
    )
    assert rt_qual.status == "QUALIFIED"
    assert rt_qual.main_allowed is True
    qual_dict = qualification_report_to_dict(rt_qual)
    roundtrip_qual = qualification_report_from_dict(qual_dict)
    assert roundtrip_qual == rt_qual

    rel = release_expectation_from_dict(
        {
            "release_id": "rel-test",
            "image_digest": PINNED_BASE_IMAGE_DIGEST,
            "vllm_version": "0.25.0",
            "vllm_commit": PINNED_VLLM_COMMIT,
            "source_manifest_sha256": PINNED_VLLM_MANIFEST_SHA256,
            "patch_sha256": "a" * 64,
            "model_revisions": {
                "main7b": "a09a35458c702b33eeacc393d103063234e8bc28",
                "external3b": "aa8e72537993ba99e69dfaafa59ed015b17504d1",
            },
        }
    )
    pf_rep = check_runtime(rel, runtime_evidence_fixture())
    pf_roundtrip = preflight_report_from_dict(preflight_report_to_dict(pf_rep))
    assert pf_roundtrip == pf_rep

    # 7. sanitize_log_text redacts Authorization Bearer, OPENAI_API_KEY, HF_TOKEN, and generic secrets
    from paper1.nvidia_qualification import (
        ProbeMeasurement,
        run_live_qualification_probes,
        sanitize_log_text,
    )

    dirty_log = (
        "Authorization: Bearer sk-proj-1234567890abcdef "
        "OPENAI_API_KEY=sk-live-secret999 "
        "HF_TOKEN=hf_abcdefghijklmnopqrstuvwxyz1234 "
        "api_key=my_secret_key_value "
        "https://user:pass123@example.com/v1/models"
    )
    cleaned_log = sanitize_log_text(dirty_log)
    assert "sk-proj-1234567890abcdef" not in cleaned_log
    assert "sk-live-secret999" not in cleaned_log
    assert "hf_abcdefghijklmnopqrstuvwxyz1234" not in cleaned_log
    assert "my_secret_key_value" not in cleaned_log
    assert "pass123" not in cleaned_log
    assert "[REDACTED_SECRET]" in cleaned_log

    # 8. run_live_qualification_probes aggregates ProbeMeasurement blocks and E0/state probes
    from paper1.nvidia_qualification import _convert_probe_measurement
    from paper1.vllm_admission import AdmissionConfig, AdmissionEvent

    def _make_cond_c_events(
        measured_reqs: list[dict[str, object]],
        *,
        overlap: bool = False,
    ) -> tuple[AdmissionEvent, ...]:
        events: list[AdmissionEvent] = []
        seq = 0
        start_idx = 0
        if overlap and len(measured_reqs) >= 2:
            r0 = measured_reqs[0]
            r1 = measured_reqs[1]
            id0, eng0, ext0 = str(r0["request_id"]), str(r0["engine_request_id"]), str(r0["response_id"])
            id1, eng1, ext1 = str(r1["request_id"]), str(r1["engine_request_id"]), str(r1["response_id"])
            s0, e0 = int(r0["send_start_ns"]), int(r0["client_received_ns"])
            s1, e1 = int(r1["send_start_ns"]), int(r1["client_received_ns"])
            q0, sch0, cmp0 = s0 + 5_000_000, s0 + 15_000_000, e0 - 5_000_000
            q1, sch1, cmp1 = s1 + 5_000_000, s1 + 15_000_000, e1 - 5_000_000
            events.extend(
                [
                    AdmissionEvent(
                        request_id=id0,
                        engine_request_id=eng0,
                        event_kind="QUEUED",
                        decision_id=None,
                        monotonic_ns=q0,
                        clock_domain_id="host-monotonic:qual-node",
                        running_ids=(),
                        waiting_ids=(eng0,),
                        preempted_ids=(),
                        terminal_reason=None,
                        external_request_id=ext0,
                        native_queued_ns=q0,
                        log_stats_enabled=True,
                        event_seq=0,
                    ),
                    AdmissionEvent(
                        request_id=id0,
                        engine_request_id=eng0,
                        event_kind="FIRST_SCHEDULED",
                        decision_id="dec-000001",
                        monotonic_ns=sch0,
                        clock_domain_id="host-monotonic:qual-node",
                        running_ids=(eng0,),
                        waiting_ids=(),
                        preempted_ids=(),
                        terminal_reason=None,
                        external_request_id=ext0,
                        native_scheduled_ns=sch0,
                        log_stats_enabled=True,
                        event_seq=1,
                    ),
                    AdmissionEvent(
                        request_id=id1,
                        engine_request_id=eng1,
                        event_kind="QUEUED",
                        decision_id=None,
                        monotonic_ns=q1,
                        clock_domain_id="host-monotonic:qual-node",
                        running_ids=(eng0,),
                        waiting_ids=(eng1,),
                        preempted_ids=(),
                        terminal_reason=None,
                        external_request_id=ext1,
                        native_queued_ns=q1,
                        log_stats_enabled=True,
                        event_seq=2,
                    ),
                    AdmissionEvent(
                        request_id=id1,
                        engine_request_id=eng1,
                        event_kind="FIRST_SCHEDULED",
                        decision_id="dec-000002",
                        monotonic_ns=sch1,
                        clock_domain_id="host-monotonic:qual-node",
                        running_ids=(eng0, eng1),
                        waiting_ids=(),
                        preempted_ids=(),
                        terminal_reason=None,
                        external_request_id=ext1,
                        native_scheduled_ns=sch1,
                        log_stats_enabled=True,
                        event_seq=3,
                    ),
                    AdmissionEvent(
                        request_id=id0,
                        engine_request_id=eng0,
                        event_kind="COMPLETED",
                        decision_id=None,
                        monotonic_ns=cmp0,
                        clock_domain_id="host-monotonic:qual-node",
                        running_ids=(eng1,),
                        waiting_ids=(),
                        preempted_ids=(),
                        terminal_reason="length",
                        external_request_id=ext0,
                        native_output_envelope_ns=cmp0,
                        pre_finish_status="RUNNING",
                        log_stats_enabled=True,
                        event_seq=4,
                    ),
                    AdmissionEvent(
                        request_id=id1,
                        engine_request_id=eng1,
                        event_kind="COMPLETED",
                        decision_id=None,
                        monotonic_ns=cmp1,
                        clock_domain_id="host-monotonic:qual-node",
                        running_ids=(),
                        waiting_ids=(),
                        preempted_ids=(),
                        terminal_reason="length",
                        external_request_id=ext1,
                        native_output_envelope_ns=cmp1,
                        pre_finish_status="RUNNING",
                        log_stats_enabled=True,
                        event_seq=5,
                    ),
                ]
            )
            seq = 6
            start_idx = 2
        for req in measured_reqs[start_idx:]:
            req_id = str(req["request_id"])
            eng_id = str(req["engine_request_id"])
            ext_id = str(req["response_id"])
            send_ns = int(req["send_start_ns"])
            recv_ns = int(req["client_received_ns"])
            q_ns = send_ns + 5_000_000
            sched_ns = q_ns + 10_000_000
            comp_ns = recv_ns - 5_000_000
            events.extend(
                [
                    AdmissionEvent(
                        request_id=req_id,
                        engine_request_id=eng_id,
                        event_kind="QUEUED",
                        decision_id=None,
                        monotonic_ns=q_ns,
                        clock_domain_id="host-monotonic:qual-node",
                        running_ids=(),
                        waiting_ids=(eng_id,),
                        preempted_ids=(),
                        terminal_reason=None,
                        external_request_id=ext_id,
                        native_queued_ns=q_ns,
                        log_stats_enabled=True,
                        event_seq=seq,
                    ),
                    AdmissionEvent(
                        request_id=req_id,
                        engine_request_id=eng_id,
                        event_kind="FIRST_SCHEDULED",
                        decision_id=f"dec-{seq + 1:06d}",
                        monotonic_ns=sched_ns,
                        clock_domain_id="host-monotonic:qual-node",
                        running_ids=(eng_id,),
                        waiting_ids=(),
                        preempted_ids=(),
                        terminal_reason=None,
                        external_request_id=ext_id,
                        native_scheduled_ns=sched_ns,
                        log_stats_enabled=True,
                        event_seq=seq + 1,
                    ),
                    AdmissionEvent(
                        request_id=req_id,
                        engine_request_id=eng_id,
                        event_kind="COMPLETED",
                        decision_id=None,
                        monotonic_ns=comp_ns,
                        clock_domain_id="host-monotonic:qual-node",
                        running_ids=(),
                        waiting_ids=(),
                        preempted_ids=(),
                        terminal_reason="length",
                        external_request_id=ext_id,
                        native_output_envelope_ns=comp_ns,
                        pre_finish_status="RUNNING",
                        log_stats_enabled=True,
                        event_seq=seq + 2,
                    ),
                ]
            )
            seq += 3
        return tuple(events)

    def _live_overhead_probe(
        model_id: str,
        regime_id: str,
        block_index: int,
        condition: str,
    ) -> ProbeMeasurement:
        row = row_by_key[(model_id, regime_id, block_index, condition)]
        lat_ns = round(row.mean_client_latency_ms * 1_000_000.0)
        decode_ms = max(1.0, row.mean_client_latency_ms - 30.0)
        is_overlap = bool(row.overlap_observed or row.queued_while_active_observed)
        measured_reqs = []
        for i in range(row.measured_attempts):
            if is_overlap and i == 1:
                send_ns = 1_015_000_000
            else:
                send_ns = 1_000_000_000 + i * 200_000_000
            measured_reqs.append(
                {
                    "request_id": f"meas-{i}",
                    "response_id": f"chatcmpl-{i}",
                    "engine_request_id": f"eng-{i}",
                    "prompt_id": f"prompt-{regime_id}-{block_index}-{i}",
                    "input_tokens": 64,
                    "status": "ok",
                    "completed": True,
                    "generation_mode": "FIXED_LENGTH",
                    "finish_reason": "length",
                    "output_tokens_max": 128,
                    "output_tokens_actual": 128,
                    "send_start_ns": send_ns,
                    "client_received_ns": send_ns + lat_ns,
                    "client_clock_domain_id": "host-monotonic:qual-node",
                    "client_latency_ms": row.mean_client_latency_ms,
                    "api_queue_ms": 10.0,
                    "api_ttft_after_schedule_ms": 10.0,
                    "api_decode_ms": decode_ms,
                }
            )
        return ProbeMeasurement(
            model_id=model_id,
            regime_id=regime_id,
            block_index=block_index,
            condition=condition,
            setup_requests=[
                {
                    "request_id": f"setup-{i}",
                    "prompt_id": f"setup-prompt-{regime_id}-{block_index}-{i}",
                    "input_tokens": 64,
                    "generation_mode": "FIXED_LENGTH",
                    "status": "ok",
                    "output_tokens_max": 128,
                    "output_tokens_actual": 128,
                }
                for i in range(row.setup_attempts)
            ],
            measured_requests=measured_reqs,
            admission_events=(
                _make_cond_c_events(measured_reqs, overlap=is_overlap) if condition == "C" else ()
            ),
            admission_config=(
                AdmissionConfig(
                    clock_domain_id="host-monotonic:qual-node",
                    require_bc_source_identity=False,
                )
                if condition == "C"
                else None
            ),
            a_source_manifest={"vllm": "a-src"},
            b_source_manifest={"vllm": "b-src"},
            c_source_manifest={"vllm": "b-src"},
            measured_makespan_ms=row.measured_makespan_ms,
            overlap_observed=row.overlap_observed,
            queued_while_active_observed=row.queued_while_active_observed,
            seed=11 + block_index,
        )

    from paper1.vllm_admission import GenerationMode, RequestRow, RequestStatus

    def _valid_state_probe(_m: str) -> tuple[tuple[AdmissionEvent, ...], tuple[RequestRow, ...], AdmissionConfig]:
        sample_reqs = [
            {
                "request_id": "state-req-0",
                "response_id": "state-chatcmpl-0",
                "engine_request_id": "state-eng-0",
                "send_start_ns": 1_000_000_000,
                "client_received_ns": 1_080_000_000,
            }
        ]
        events = _make_cond_c_events(sample_reqs)
        req_rows = (
            RequestRow(
                request_id="state-req-0",
                response_id="state-chatcmpl-0",
                engine_request_id="state-eng-0",
                generation_mode=GenerationMode.FIXED_LENGTH,
                output_tokens_max=128,
                output_tokens_actual=128,
                request_status=RequestStatus.COMPLETED,
                finish_reason="length",
                client_send_ns=1_000_000_000,
                client_clock_domain_id="host-monotonic:qual-node",
                api_queue_ms=10.0,
                api_ttft_after_schedule_ms=10.0,
                api_decode_ms=50.0,
            ),
        )
        adm_cfg = AdmissionConfig(
            clock_domain_id="host-monotonic:qual-node",
            require_bc_source_identity=False,
        )
        return events, req_rows, adm_cfg

    live_rep = run_live_qualification_probes(
        base_fix.config,
        overhead_probe_runner=_live_overhead_probe,
        e0_probe_runner=lambda _m: [{"completed": True, "output_tokens_actual": 128}],
        state_probe_runner=_valid_state_probe,
    )
    assert live_rep.reasons == ()
    assert live_rep.status == "QUALIFIED"
    assert live_rep.main_allowed is True
    assert "qualification/e0-main7b.json" in (live_rep.raw_file_inventory or {})
    assert "qualification/state-main7b.json" in (live_rep.raw_file_inventory or {})
    assert qualification_report_from_dict(qualification_report_to_dict(live_rep)) == live_rep

    # 8b. [P1 #6] Missing e0_probe_runner or state_probe_runner fails closed
    missing_runners_rep = run_live_qualification_probes(
        base_fix.config,
        overhead_probe_runner=_live_overhead_probe,
    )
    assert missing_runners_rep.status == "FAILED"
    assert missing_runners_rep.main_allowed is False
    assert any("E0_PROBE_RUNNER_MISSING" in r for r in missing_runners_rep.reasons)
    assert any("STATE_PROBE_RUNNER_MISSING" in r for r in missing_runners_rep.reasons)

    # 8c. [P1 #6] Unpaired A/B/C workload prompts within a block fail closed
    def _unpaired_overhead_probe(
        model_id: str,
        regime_id: str,
        block_index: int,
        condition: str,
    ) -> ProbeMeasurement:
        pm = _live_overhead_probe(model_id, regime_id, block_index, condition)
        if condition == "C":
            tampered_reqs = [dict(r, prompt_id=f"unpaired-{i}") for i, r in enumerate(pm.measured_requests)]
            return replace(pm, measured_requests=tampered_reqs)
        return pm

    unpaired_rep = run_live_qualification_probes(
        base_fix.config,
        overhead_probe_runner=_unpaired_overhead_probe,
        e0_probe_runner=lambda _m: [{"completed": True, "output_tokens_actual": 128}],
        state_probe_runner=_valid_state_probe,
    )
    assert unpaired_rep.status == "FAILED"
    assert unpaired_rep.main_allowed is False
    assert any("OVERHEAD_WORKLOAD_PAIRING_MISMATCH" in r for r in unpaired_rep.reasons)

    # 9. run_live_qualification_probes fails closed cleanly without ImportError when E0 or state probe fails
    failed_live_rep = run_live_qualification_probes(
        base_fix.config,
        overhead_probe_runner=_live_overhead_probe,
        e0_probe_runner=lambda _m: [{"completed": False, "http_error": True, "output_tokens_actual": 0}],
        state_probe_runner=_valid_state_probe,
    )
    assert failed_live_rep.status == "FAILED"
    assert failed_live_rep.main_allowed is False
    assert failed_live_rep.evidence_sha256 == ""
    assert any("E0_REQUEST_FAILED" in r for r in failed_live_rep.reasons)

    # 10. _convert_probe_measurement validates Condition C trace with non-None AdmissionConfig
    cond_c_probe = ProbeMeasurement(
        model_id="main7b",
        regime_id="seq1",
        block_index=0,
        condition="C",
        setup_requests=[],
        measured_requests=[
            {
                "request_id": "req-0",
                "response_id": "chatcmpl-0",
                "engine_request_id": "eng-0",
                "status": "ok",
                "completed": True,
                "send_start_ns": 100_000_000,
                "client_received_ns": 180_000_000,
                "client_clock_domain_id": "host-monotonic:qual-node",
                "output_tokens_max": 128,
                "output_tokens_actual": 128,
                "finish_reason": "length",
                "api_queue_ms": 10.0,
                "api_ttft_after_schedule_ms": 10.0,
                "api_decode_ms": 50.0,
            }
        ],
        admission_events=(
            AdmissionEvent(
                request_id="req-0",
                engine_request_id="eng-0",
                event_kind="QUEUED",
                decision_id=None,
                monotonic_ns=105_000_000,
                clock_domain_id="host-monotonic:qual-node",
                running_ids=(),
                waiting_ids=("eng-0",),
                preempted_ids=(),
                terminal_reason=None,
                external_request_id="chatcmpl-0",
                native_queued_ns=105_000_000,
                log_stats_enabled=True,
                event_seq=0,
            ),
            AdmissionEvent(
                request_id="req-0",
                engine_request_id="eng-0",
                event_kind="FIRST_SCHEDULED",
                decision_id="dec-000001",
                monotonic_ns=115_000_000,
                clock_domain_id="host-monotonic:qual-node",
                running_ids=("eng-0",),
                waiting_ids=(),
                preempted_ids=(),
                terminal_reason=None,
                external_request_id="chatcmpl-0",
                native_scheduled_ns=115_000_000,
                log_stats_enabled=True,
                event_seq=1,
            ),
            AdmissionEvent(
                request_id="req-0",
                engine_request_id="eng-0",
                event_kind="COMPLETED",
                decision_id=None,
                monotonic_ns=175_000_000,
                clock_domain_id="host-monotonic:qual-node",
                running_ids=(),
                waiting_ids=(),
                preempted_ids=(),
                terminal_reason="length",
                external_request_id="chatcmpl-0",
                native_output_envelope_ns=175_000_000,
                pre_finish_status="RUNNING",
                log_stats_enabled=True,
                event_seq=2,
            ),
        ),
        admission_config=AdmissionConfig(
            clock_domain_id="host-monotonic:qual-node",
            require_bc_source_identity=False,
        ),
        a_source_manifest={"vllm": "a-src"},
        b_source_manifest={"vllm": "b-src"},
        c_source_manifest={"vllm": "b-src"},
    )
    conv_c = _convert_probe_measurement(cond_c_probe)
    assert conv_c.event_integrity_ok is True
    assert conv_c.c_api_parity_ok is True
    assert conv_c.bc_source_parity_ok is True
    assert conv_c.c_collector_events is None

    # Missing B/C or A source manifests must NOT default bc_source_parity_ok to True
    missing_bc_probe = replace(cond_c_probe, b_source_manifest=None, c_source_manifest=None)
    conv_no_bc = _convert_probe_measurement(missing_bc_probe)
    assert conv_no_bc.bc_source_parity_ok is False

    missing_a_probe = replace(cond_c_probe, a_source_manifest=None, a_source_manifest_sha256="")
    conv_no_a = _convert_probe_measurement(missing_a_probe)
    assert conv_no_a.bc_source_parity_ok is False

    # Missing AdmissionConfig or dict admission_events must fail Condition C validation
    dict_c_probe = replace(cond_c_probe, admission_events=({"event": "admitted"},), admission_config=None)
    conv_dict_c = _convert_probe_measurement(dict_c_probe)
    assert conv_dict_c.event_integrity_ok is False
    assert conv_dict_c.c_api_parity_ok is False

    bad_c_probe = replace(
        cond_c_probe,
        measured_requests=[
            {
                **cond_c_probe.measured_requests[0],
                "api_decode_ms": 90.0,
            }
        ],
    )
    conv_bad_c = _convert_probe_measurement(bad_c_probe)
    assert conv_bad_c.event_integrity_ok is False
    assert conv_bad_c.c_api_parity_ok is False

    # Returning raw ConditionBlockMeasurement instead of ProbeMeasurement in run_live_qualification_probes
    # must fail closed with OVERHEAD_WORKLOAD_PAIRING_MISMATCH
    raw_block_report = run_live_qualification_probes(
        base_fix.config,
        overhead_probe_runner=lambda m, r, b, c: _convert_probe_measurement(
            _live_overhead_probe(m, r, b, c)
        ),
        e0_probe_runner=lambda _m: [{"completed": True, "output_tokens_actual": 128}],
        state_probe_runner=_valid_state_probe,
    )
    assert raw_block_report.main_allowed is False
    assert any("OVERHEAD_WORKLOAD_PAIRING_MISMATCH" in r for r in raw_block_report.reasons)

    # [Blocker 3] NATURAL_EOS or differing output_tokens_actual (1 / 64 / 127 with max=128) across A/B/C
    # must fail closed in qualification
    actual_by_cond = {"A": 1, "B": 64, "C": 127}

    def _natural_diff_len_probe(model_id: str, regime_id: str, block_idx: int, cond: str) -> ProbeMeasurement:
        p = _live_overhead_probe(model_id, regime_id, block_idx, cond)
        act_tok = actual_by_cond[cond]
        new_setup = [
            {
                **r,
                "generation_mode": "NATURAL_EOS",
                "output_tokens_max": 128,
                "output_tokens_actual": act_tok,
                "finish_reason": "stop",
            }
            for r in p.setup_requests
        ]
        new_meas = [
            {
                **r,
                "generation_mode": "NATURAL_EOS",
                "output_tokens_max": 128,
                "output_tokens_actual": act_tok,
                "finish_reason": "stop",
            }
            for r in p.measured_requests
        ]
        return replace(p, setup_requests=new_setup, measured_requests=new_meas)

    nat_report = run_live_qualification_probes(
        base_fix.config,
        overhead_probe_runner=_natural_diff_len_probe,
        e0_probe_runner=lambda _m: [
            {"completed": True, "generation_mode": "FIXED_LENGTH", "output_tokens_max": 16, "output_tokens_actual": 16},
            {"completed": True, "generation_mode": "NATURAL_EOS", "output_tokens_max": 32, "output_tokens_actual": 12},
        ],
        state_probe_runner=_valid_state_probe,
    )
    assert nat_report.status == "FAILED"
    assert nat_report.main_allowed is False
    assert any("OVERHEAD_WORKLOAD_PAIRING_MISMATCH" in r for r in nat_report.reasons)
    assert any("EVENT_INTEGRITY_FAILED" in r for r in nat_report.reasons)

    # Even with FIXED_LENGTH mode, if actual tokens < max tokens (e.g. 64 != 128), qualification fails closed
    def _incomplete_fixed_probe(model_id: str, regime_id: str, block_idx: int, cond: str) -> ProbeMeasurement:
        p = _live_overhead_probe(model_id, regime_id, block_idx, cond)
        if cond == "B":
            new_meas = [{**r, "output_tokens_actual": 64} for r in p.measured_requests]
            return replace(p, measured_requests=new_meas)
        return p

    inc_report = run_live_qualification_probes(
        base_fix.config,
        overhead_probe_runner=_incomplete_fixed_probe,
        e0_probe_runner=lambda _m: [
            {"completed": True, "generation_mode": "FIXED_LENGTH", "output_tokens_max": 16, "output_tokens_actual": 16},
            {"completed": True, "generation_mode": "NATURAL_EOS", "output_tokens_max": 32, "output_tokens_actual": 12},
        ],
        state_probe_runner=_valid_state_probe,
    )
    assert inc_report.status == "FAILED"
    assert inc_report.main_allowed is False
    assert any("OVERHEAD_WORKLOAD_PAIRING_MISMATCH" in r for r in inc_report.reasons)
    assert any("EVENT_INTEGRITY_FAILED" in r for r in inc_report.reasons)

    # [Blocker 7] Qualification trace reader reconciles collector events where request_id=None
    # using external_request_id ("cmpl-...") and client response_id ("chatcmpl-...")
    import asyncio
    import json
    import tempfile
    import threading
    from dataclasses import asdict
    from pathlib import Path
    from typing import Any
    from unittest.mock import patch

    from paper1.backends.base import BackendResult
    from paper1.nvidia_commands import (
        _build_production_qualify_probes,
        _read_admission_events_from_disk,
        _read_condition_b_events_from_disk,
    )
    from paper1.records import (
        RequestStatus as RecRequestStatus,
    )

    with tempfile.TemporaryDirectory() as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        trace_path = tmp_dir / "cond-c-null-reqid.jsonl"
        raw_trace_rows = [
            asdict(
                replace(
                    ev,
                    request_id=None,
                    engine_request_id="cmpl-req-0-0",
                    external_request_id="cmpl-req-0",
                    running_ids=("cmpl-req-0-0",) if ev.running_ids else (),
                    waiting_ids=("cmpl-req-0-0",) if ev.waiting_ids else (),
                )
            )
            for ev in cond_c_probe.admission_events
        ]
        trace_path.write_text(
            "\n".join(json.dumps(r) for r in raw_trace_rows) + "\n",
            encoding="utf-8",
        )
        client_reqs_c = [
            {
                "request_id": "req-0",
                "response_id": "chatcmpl-req-0",
                "engine_request_id": None,
                "prompt_id": "p-0",
                "input_tokens": 64,
                "generation_mode": "FIXED_LENGTH",
                "completed": True,
                "http_error": False,
                "send_start_ns": 100_000_000,
                "first_token_ns": 120_000_000,
                "recv_end_ns": 180_000_000,
                "client_clock_domain_id": "host-monotonic:qual-node",
                "output_tokens_max": 128,
                "output_tokens_actual": 128,
                "finish_reason": "length",
                "api_queue_ms": 10.0,
                "api_ttft_after_schedule_ms": 10.0,
                "api_decode_ms": 50.0,
            }
        ]
        reconciled_c_events = _read_admission_events_from_disk(
            {"c_admission_log_path": str(trace_path)},
            tmp_dir,
            model_id="main7b",
            target_request_ids={"req-0"},
            client_requests=client_reqs_c,
        )
        assert len(reconciled_c_events) == 3
        assert all(ev.request_id == "req-0" for ev in reconciled_c_events)
        assert all(ev.external_request_id == "chatcmpl-req-0" for ev in reconciled_c_events)
        assert client_reqs_c[0]["engine_request_id"] == "cmpl-req-0-0"

        reconciled_probe_c = replace(
            cond_c_probe,
            measured_requests=client_reqs_c,
            admission_events=reconciled_c_events,
        )
        conv_reconciled_c = _convert_probe_measurement(reconciled_probe_c)
        assert conv_reconciled_c.event_integrity_ok is True
        assert conv_reconciled_c.c_api_parity_ok is True

        # Condition B trace reader also reconciles request_id=None via external_request_id/engine_request_id
        b_trace_path = tmp_dir / "cond-b-null-reqid.jsonl"
        b_trace_path.write_text(
            "\n".join(json.dumps(r) for r in raw_trace_rows) + "\n",
            encoding="utf-8",
        )
        client_reqs_b = [
            {
                "request_id": "req-0",
                "response_id": "chatcmpl-req-0",
                "engine_request_id": None,
            }
        ]
        reconciled_b_events = _read_condition_b_events_from_disk(
            {"b_admission_log_path": str(b_trace_path)},
            tmp_dir,
            model_id="main7b",
            regime_id="seq1",
            block_index=0,
            target_request_ids={"req-0"},
            client_requests=client_reqs_b,
        )
        assert len(reconciled_b_events) == 3
        assert all(ev.request_id == "req-0" for ev in reconciled_b_events)

        # [Blocker 6] _build_production_qualify_probes overhead_probe dispatches real burst4 and burst32 waves
        in_flight_lock = threading.Lock()
        current_in_flight = 0
        peak_by_regime: dict[str, int] = {"burst4": 0, "burst32": 0}
        active_regime = "burst32"

        class _FakeQualBackend:
            def get_observed_response_id(self, req_id: str) -> str:
                return f"chatcmpl-{req_id}"

            async def generate(self, spec: Any) -> BackendResult:
                nonlocal current_in_flight
                is_measured = "-m" in str(spec.request_id)
                with in_flight_lock:
                    if is_measured:
                        current_in_flight += 1
                        peak_by_regime[active_regime] = max(
                            peak_by_regime[active_regime], current_in_flight
                        )
                if is_measured:
                    await asyncio.sleep(0.03)
                with in_flight_lock:
                    if is_measured:
                        current_in_flight -= 1
                return BackendResult(
                    request_id=spec.request_id,
                    content="ok",
                    input_tokens=int(spec.expected_input_tokens),
                    output_tokens_actual=int(spec.output_tokens_max),
                    client_send_ns=100_000_000,
                    client_first_token_ns=110_000_000,
                    client_received_ns=150_000_000,
                    finish_reason="length",
                    request_status=RecRequestStatus.COMPLETED,
                    raw_metrics={
                        "response_id": f"chatcmpl-{spec.request_id}",
                        "engine_request_id": f"eng-{spec.request_id}",
                        "api_queue_ms": 5.0,
                        "api_ttft_after_schedule_ms": 5.0,
                        "api_decode_ms": 40.0,
                    },
                )

        rt_cfg_burst = {
            "base_url": "http://127.0.0.1:18000/v1",
            "clock_domain_id": "host-monotonic:qual-node",
            "client_clock_domain_id": "host-monotonic:qual-node",
            "overhead_setup_attempts": 8,
            "overhead_measured_attempts": 32,
        }
        with (
            patch("paper1.nvidia_commands._check_http_health", return_value=True),
            patch(
                "paper1.nvidia_commands._resolve_source_manifests_from_cfg",
                return_value=({"vllm": "a"}, {"vllm": "b"}, {"vllm": "b"}),
            ),
            patch("paper1.nvidia_commands._load_workload_bundles_from_cfg", return_value={}),
            patch(
                "paper1.nvidia_commands._select_prompt_item",
                side_effect=lambda _b, _s, _m, idx, default_in_tok, default_out_max, default_mode: {
                    "prompt_id": f"p-{idx}",
                    "prompt_text": "prompt",
                    "input_tokens": default_in_tok,
                    "output_tokens_max": default_out_max,
                    "generation_mode": default_mode,
                },
            ),
            patch(
                "paper1.nvidia_commands._fetch_prometheus_metrics",
                side_effect=lambda _u, timeout_s=5.0: (
                    {"running": 16, "waiting": 16, "drained": False}
                    if current_in_flight > 0
                    else {"running": 0, "waiting": 0, "drained": True}
                ),
            ),
            patch(
                "paper1.backends.openai_stream.OpenAIStreamingBackend.from_generation_contract",
                return_value=_FakeQualBackend(),
            ),
        ):
            probes = _build_production_qualify_probes(rt_cfg_burst, tmp_dir)
            assert probes is not None
            overhead_fn, _e0_fn, _state_fn = probes

            active_regime = "burst32"
            pm_32 = overhead_fn("main7b", "burst32", 0, "A")
            assert len(pm_32.measured_requests) == 32
            assert peak_by_regime["burst32"] == 32
            assert pm_32.queued_while_active_observed is True

            active_regime = "burst4"
            pm_4 = overhead_fn("main7b", "burst4", 0, "A")
            assert len(pm_4.measured_requests) == 32
            assert peak_by_regime["burst4"] == 4

        # Conflicting alias fields in ProbeMeasurement (e.g. output_tokens_actual=128 vs completion_tokens=1) fail closed
        def _alias_conflict_probe(model_id: str, regime_id: str, block_idx: int, cond: str) -> ProbeMeasurement:
            p = _live_overhead_probe(model_id, regime_id, block_idx, cond)
            if cond == "B":
                bad_meas = [
                    {**r, "output_tokens_actual": 128, "usage": {"prompt_tokens": 256, "completion_tokens": 1}}
                    for r in p.measured_requests
                ]
                return replace(p, measured_requests=bad_meas)
            return p

        alias_report = run_live_qualification_probes(
            base_fix.config,
            overhead_probe_runner=_alias_conflict_probe,
            e0_probe_runner=lambda _m: [
                {"completed": True, "generation_mode": "FIXED_LENGTH", "output_tokens_max": 16, "output_tokens_actual": 16},
                {"completed": True, "generation_mode": "NATURAL_EOS", "output_tokens_max": 32, "output_tokens_actual": 12},
            ],
            state_probe_runner=_valid_state_probe,
        )
        assert alias_report.status == "FAILED"
        assert alias_report.main_allowed is False
        assert any("OVERHEAD_WORKLOAD_PAIRING_MISMATCH" in r for r in alias_report.reasons)
        assert any("EVENT_INTEGRITY_FAILED" in r for r in alias_report.reasons)


def test_init_campaign_creates_required_files_and_manifests(tmp_path: Path) -> None:
    """Validate that init_campaign helper scaffolding creates all required files and manifests."""
    import importlib.util

    helper_path = Path(__file__).resolve().parents[1] / "environment" / "nvidia" / "prepare-operator-inputs.py"
    spec = importlib.util.spec_from_file_location("prepare_operator_inputs", helper_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    # Prepare mock workload directory with skeleton and receipt
    wl_src = tmp_path / "workload_source"
    wl_src.mkdir(parents=True)
    skel_file = wl_src / "measurement-open-skeleton.jsonl"
    skel_rows = [
        {
            "run_id": "nvidia-campaign-v1-main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed11",
            "phase": "MEASUREMENT",
            "integrated_intensity_draw": 1.25,
        },
        {
            "run_id": "nvidia-campaign-v1-main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed11",
            "phase": "MEASUREMENT",
            "integrated_intensity_draw": 2.50,
        },
        {
            "run_id": "nvidia-campaign-v1-external3b-OPEN-DEV-RHO050-NATURAL_EOS-seed11",
            "phase": "MEASUREMENT",
            "integrated_intensity_draw": 0.75,
        },
    ]
    skel_file.write_text("\n".join(json.dumps(r) for r in skel_rows) + "\n", encoding="utf-8")
    receipt_file = tmp_path / "mock-prepared-assets-receipt.json"
    receipt_file.write_text(json.dumps({"verified": True}), encoding="utf-8")

    campaign_root = tmp_path / "campaigns"
    cid = "test-camp-01"

    src_a = tmp_path / "cond_a_src"
    src_b = tmp_path / "cond_b_src"
    src_c = tmp_path / "cond_c_src"
    for d in (src_a, src_b, src_c):
        (d / "vllm").mkdir(parents=True)
        (d / "vllm" / "version.py").write_text('__version__ = "0.25.0"\n', encoding="utf-8")
    for d in (src_b, src_c):
        (d / "vllm" / "admission.patch").write_text("patch-content\n", encoding="utf-8")

    res = mod.init_campaign(
        campaign_id=cid,
        root=campaign_root,
        workload_root=wl_src,
        receipt_path=receipt_file,
        condition_a_source=src_a,
        condition_b_source=src_b,
        condition_c_source=src_c,
    )
    assert res["campaign_id"] == cid
    assert res["schema_version"] == "paper1-nvidia-initialized-campaign-v1"

    campaign_dir = campaign_root / cid
    assert campaign_dir.is_dir()
    assert (campaign_dir / "manifest").is_dir()
    assert (campaign_dir / "qualification").is_dir()
    assert (campaign_dir / "logs" / "admission").is_dir()
    assert (campaign_dir / "workload").is_dir()
    assert (campaign_dir / "workload" / "measurement-open-skeleton.jsonl").is_file()

    # Verify runtime-config.json
    rt_cfg_path = campaign_dir / "manifest" / "runtime-config.json"
    assert rt_cfg_path.is_file()
    rt_cfg = json.loads(rt_cfg_path.read_text(encoding="utf-8"))
    assert rt_cfg["schema_version"] == "paper1-nvidia-runtime-config-v1"
    assert rt_cfg["campaign_id"] == cid
    assert rt_cfg["prepared_assets_receipt"] == str(receipt_file.resolve())
    assert rt_cfg["workload_dir"] == str(campaign_dir / "workload")
    assert rt_cfg["warmup_schedule_dir"] == str(campaign_dir / "workload")
    assert rt_cfg["skeletons_path"] == "manifest/skeletons.json"
    assert rt_cfg["source_manifests_path"] == "manifest/source-manifests.json"
    assert rt_cfg["admission_log_dir"] == str(campaign_dir / "logs" / "admission")

    # Verify source-manifests.json
    sm_path = campaign_dir / "manifest" / "source-manifests.json"
    assert sm_path.is_file()
    sm = json.loads(sm_path.read_text(encoding="utf-8"))
    assert "a_source_manifest" in sm
    assert "b_source_manifest" in sm
    assert "c_source_manifest" in sm
    assert sm["b_source_manifest"] == sm["c_source_manifest"]
    assert sm["a_source_manifest"] != sm["b_source_manifest"]

    # Verify skeletons.json
    sk_path = campaign_dir / "manifest" / "skeletons.json"
    assert sk_path.is_file()
    skeletons = json.loads(sk_path.read_text(encoding="utf-8"))
    assert isinstance(skeletons, list)
    assert len(skeletons) == 2
    rids = {s["run_id"] for s in skeletons}
    assert "nvidia-campaign-v1-main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed11" in rids
    assert "nvidia-campaign-v1-external3b-OPEN-DEV-RHO050-NATURAL_EOS-seed11" in rids
    for s in skeletons:
        assert len(s["skeleton_sha256"]) == 64
        assert isinstance(s["unit_arrival_offsets_s"], list)
        assert len(s["unit_arrival_offsets_s"]) >= 1

    # Also test CLI main invocation for init-campaign without source manifests (must not fabricate source-manifests.json)
    cid_cli = "test-camp-cli"
    ret = mod.main([
        "init-campaign",
        "--campaign", cid_cli,
        "--root", str(campaign_root),
        "--workload-root", str(wl_src),
        "--receipt", str(receipt_file),
    ])
    assert ret == 0
    assert (campaign_root / cid_cli / "manifest" / "runtime-config.json").is_file()
    assert not (campaign_root / cid_cli / "manifest" / "source-manifests.json").exists()


def test_preflight_passes_for_a100_driver_550() -> None:
    """Validate check_runtime passes on default A100 host with driver >= 550 and emits no override warnings."""
    rel = release_fixture(expected_gpu_name_substring="A100", min_driver_major=550)
    ev = runtime_evidence_fixture(
        gpu_name="NVIDIA A100-SXM4-80GB",
        driver_version="550.54.14",
        gpu_total_memory_mib=81920,
    )
    report = check_runtime(rel, ev)
    assert report.preflight_ok is True
    assert report.errors == ()
    assert "OVERRIDE_H100_ACCEPTED" not in report.warnings
    assert "OVERRIDE_DRIVER_535_ACCEPTED" not in report.warnings
    assert report.hardware_overrides == {}


def test_preflight_passes_with_warnings_for_h100_and_driver_535_configured() -> None:
    """Validate check_runtime accepts H100 80GB and driver >= 535 when explicitly overridden, recording warnings."""
    # 1. Via release.hardware_expectations
    rel_hw = release_fixture(
        hardware_expectations={
            "allowed_gpu_name_substrings": ["A100", "H100"],
            "min_driver_major": 535,
        }
    )
    ev_h100 = runtime_evidence_fixture(
        gpu_name="NVIDIA H100 80GB HBM3",
        driver_version="535.183.01",
        gpu_total_memory_mib=81920,
    )
    rep1 = check_runtime(rel_hw, ev_h100)
    assert rep1.preflight_ok is True
    assert rep1.errors == ()
    assert "OVERRIDE_H100_ACCEPTED" in rep1.warnings
    assert "OVERRIDE_DRIVER_535_ACCEPTED" in rep1.warnings
    assert rep1.hardware_overrides.get("gpu_sku") == "H100"
    assert rep1.hardware_overrides.get("driver_major") == 535

    # 2. Via runtime_cfg parameter
    rel_default = release_fixture()
    rt_cfg = {"hardware_overrides": {"allow_h100": True, "allow_driver_535": True}}
    rep2 = check_runtime(rel_default, ev_h100, runtime_cfg=rt_cfg)
    assert rep2.preflight_ok is True
    assert "OVERRIDE_H100_ACCEPTED" in rep2.warnings
    assert "OVERRIDE_DRIVER_535_ACCEPTED" in rep2.warnings

    # 3. Via environment overrides
    os.environ["PAPER1_ALLOW_H100"] = "1"
    os.environ["PAPER1_ALLOW_DRIVER_535"] = "1"
    try:
        rep3 = check_runtime(rel_default, ev_h100)
        assert rep3.preflight_ok is True
        assert "OVERRIDE_H100_ACCEPTED" in rep3.warnings
        assert "OVERRIDE_DRIVER_535_ACCEPTED" in rep3.warnings
    finally:
        os.environ.pop("PAPER1_ALLOW_H100", None)
        os.environ.pop("PAPER1_ALLOW_DRIVER_535", None)


def test_preflight_fails_for_unapproved_skus() -> None:
    """Validate check_runtime strictly rejects unapproved SKUs even when overrides are enabled."""
    rel = release_fixture(
        hardware_expectations={
            "allowed_gpu_name_substrings": ["A100", "H100"],
            "min_driver_major": 535,
        }
    )
    for unapproved in ("NVIDIA GeForce RTX 4090", "NVIDIA L40", "Tesla V100-SXM2-32GB", "Tesla T4", "NVIDIA A10"):
        ev = runtime_evidence_fixture(
            gpu_name=unapproved,
            driver_version="535.183.01",
            gpu_total_memory_mib=81920,
        )
        rep = check_runtime(rel, ev)
        assert rep.preflight_ok is False
        assert "MISSING_OR_INVALID_GPU" in rep.errors


def test_preflight_fails_for_driver_below_535() -> None:
    """Validate check_runtime strictly rejects driver versions below 535 even when override is configured."""
    rel = release_fixture(
        hardware_expectations={
            "allowed_gpu_name_substrings": ["A100", "H100"],
            "min_driver_major": 535,
        }
    )
    for bad_driver in ("534.99", "525.85.12", "470.82"):
        ev = runtime_evidence_fixture(
            gpu_name="NVIDIA H100 80GB HBM3",
            driver_version=bad_driver,
            gpu_total_memory_mib=81920,
        )
        rep = check_runtime(rel, ev)
        assert rep.preflight_ok is False
        assert "UNSUPPORTED_DRIVER_VERSION" in rep.errors


def test_preflight_fails_for_insufficient_gpu_memory() -> None:
    """Validate check_runtime rejects GPUs with less than 80GB (81920 MiB) memory."""
    rel = release_fixture(hardware_expectations={"allowed_gpu_name_substrings": ["A100", "H100"]})
    ev = runtime_evidence_fixture(
        gpu_name="NVIDIA H100 80GB HBM3",
        driver_version="550.54.14",
        gpu_total_memory_mib=81919,
    )
    rep = check_runtime(rel, ev)
    assert rep.preflight_ok is False
    assert "MISSING_OR_INVALID_GPU" in rep.errors


def test_preflight_fails_for_h100_or_driver_535_without_override() -> None:
    """Validate default configuration strictly rejects H100 and driver 535 when no override is given."""
    rel = release_fixture()

    ev_h100 = runtime_evidence_fixture(gpu_name="NVIDIA H100 80GB HBM3", driver_version="550.54.14")
    rep_h100 = check_runtime(rel, ev_h100)
    assert rep_h100.preflight_ok is False
    assert "MISSING_OR_INVALID_GPU" in rep_h100.errors

    ev_535 = runtime_evidence_fixture(gpu_name="NVIDIA A100-SXM4-80GB", driver_version="535.183.01")
    rep_535 = check_runtime(rel, ev_535)
    assert rep_535.preflight_ok is False
    assert "UNSUPPORTED_DRIVER_VERSION" in rep_535.errors


def test_probe_linux_ram_cgroup_v2_and_v1(tmp_path: Path) -> None:
    """Test real Linux RAM probing via /proc/meminfo and cgroup v1/v2 limits."""
    meminfo = tmp_path / "meminfo"
    meminfo.write_text("MemTotal:       131804240 kB\nMemFree:        10000000 kB\n", encoding="utf-8")

    # 1. Unrestricted host RAM (> 125 GB)
    ram_str = _probe_linux_ram_gb(proc_meminfo_path=meminfo)
    assert float(ram_str) > 125.0

    # 2. cgroup v2 limit: 64 GiB
    cg2 = tmp_path / "memory.max"
    cg2.write_text(str(64 * (1024**3)) + "\n", encoding="utf-8")
    assert _probe_linux_ram_gb(proc_meminfo_path=meminfo, cgroup_v2_path=cg2) == "64.00"

    # 3. cgroup v2 unlimited ("max")
    cg2.write_text("max\n", encoding="utf-8")
    assert float(_probe_linux_ram_gb(proc_meminfo_path=meminfo, cgroup_v2_path=cg2)) > 125.0

    # 4. cgroup v1 limit: 32 GiB
    cg1 = tmp_path / "memory.limit_in_bytes"
    cg1.write_text(str(32 * (1024**3)) + "\n", encoding="utf-8")
    assert _probe_linux_ram_gb(proc_meminfo_path=meminfo, cgroup_v1_path=cg1) == "32.00"

    # 5. cgroup v1 unlimited (>= 2**62 or PAGE_COUNTER_MAX)
    cg1.write_text("9223372036854771712\n", encoding="utf-8")
    assert float(_probe_linux_ram_gb(proc_meminfo_path=meminfo, cgroup_v1_path=cg1)) > 125.0

    # 6. Missing meminfo fails closed
    assert _probe_linux_ram_gb(proc_meminfo_path=tmp_path / "absent_meminfo") == ""


def test_probe_linux_vcpu_cgroup_and_affinity(tmp_path: Path) -> None:
    """Test real Linux vCPU probing via affinity and cgroup v1/v2 quotas."""
    # 1. Unrestricted base affinity (24 cores)
    assert _probe_linux_vcpu(base_cpu_override=24.0) == "24"

    # 2. cgroup v2 quota: 1600000 / 100000 = 16 cores
    cg2_cpu = tmp_path / "cpu.max"
    cg2_cpu.write_text("1600000 100000\n", encoding="utf-8")
    assert _probe_linux_vcpu(cgroup_v2_path=cg2_cpu, base_cpu_override=24.0) == "16"

    # 3. cgroup v2 unlimited ("max 100000")
    cg2_cpu.write_text("max 100000\n", encoding="utf-8")
    assert _probe_linux_vcpu(cgroup_v2_path=cg2_cpu, base_cpu_override=24.0) == "24"

    # 4. cgroup v1 quota: 800000 / 100000 = 8 cores
    cg1_quota = tmp_path / "cpu.cfs_quota_us"
    cg1_period = tmp_path / "cpu.cfs_period_us"
    cg1_quota.write_text("800000\n", encoding="utf-8")
    cg1_period.write_text("100000\n", encoding="utf-8")
    assert (
        _probe_linux_vcpu(
            cgroup_v1_quota_path=cg1_quota,
            cgroup_v1_period_path=cg1_period,
            base_cpu_override=24.0,
        )
        == "8"
    )

    # 5. cgroup v1 unlimited (-1)
    cg1_quota.write_text("-1\n", encoding="utf-8")
    assert (
        _probe_linux_vcpu(
            cgroup_v1_quota_path=cg1_quota,
            cgroup_v1_period_path=cg1_period,
            base_cpu_override=24.0,
        )
        == "24"
    )


def test_probe_free_disk_gb_workspace_priority(tmp_path: Path, monkeypatch) -> None:
    """Test free disk capacity prioritizes /workspace and enforces >= 100GB requirement."""
    ws = tmp_path / "workspace"
    ws.mkdir()
    root = tmp_path / "root"
    root.mkdir()
    mounts = tmp_path / "proc_mounts"
    mounts.write_text(
        "overlay / overlay rw,relatime 0 0\n"
        f"/dev/nvme1n1 {ws} ext4 rw,relatime 0 0\n",
        encoding="utf-8",
    )

    def mock_usage(path: Path | str) -> object:
        p_str = str(path)
        if "workspace" in p_str:
            return type("Usage", (), {"free": 250 * (1024**3)})()
        return type("Usage", (), {"free": 20 * (1024**3)})()

    monkeypatch.setattr(shutil, "disk_usage", mock_usage)

    # Explicit test fixture workspace_path + proc_mounts_path passes
    assert float(_probe_free_disk_gb(workspace_path=ws, proc_mounts_path=mounts)) == 250.0

    # Production runtime_cfg attempting to override workspace_path or require_persistent_mount is rejected
    assert (
        _probe_free_disk_gb(runtime_cfg={"workspace_path": str(ws)})
        == "ERROR:WORKSPACE_DISK_PROBE_FAILED"
    )
    assert (
        _probe_free_disk_gb(runtime_cfg={"require_persistent_mount": False})
        == "ERROR:WORKSPACE_DISK_PROBE_FAILED"
    )

    # Under 100 GB triggers INSUFFICIENT_FREE_DISK
    rel = release_fixture(min_free_disk_gb=100.0)
    ev = runtime_evidence_fixture(workspace_free_disk_gb=85.0)
    rep = check_runtime(rel, ev)
    assert rep.preflight_ok is False
    assert "INSUFFICIENT_FREE_DISK" in rep.errors


def test_probe_upstream_python_and_versions(tmp_path: Path) -> None:
    """Test python/package version probing via upstream python binary."""
    mock_py = tmp_path / "mock_py.sh"
    mock_py.write_text(
        "#!/bin/sh\n"
        "arg=\"$2\"\n"
        "case \"$arg\" in\n"
        "  *vllm*\"__version__\"*) echo \"0.25.0\" ;;\n"
        "  *torch*\"cuda\"*) echo \"12.4\" ;;\n"
        "  *torch*\"__version__\"*) echo \"2.6.0+cu124\" ;;\n"
        "  *) exit 1 ;;\n"
        "esac\n",
        encoding="utf-8",
    )
    mock_py.chmod(0o755)

    assert _probe_python_package_version("vllm", str(mock_py)) == "0.25.0"
    assert _probe_python_package_version("torch", str(mock_py)) == "2.6.0+cu124"
    assert _probe_cuda_runtime_version(str(mock_py)) == "12.4"

    # Failing / non-existent python fails closed
    assert _probe_python_package_version("vllm", str(tmp_path / "absent")) == ""
    assert _probe_cuda_runtime_version(str(tmp_path / "absent")) == ""


def test_probe_vllm_help_collection(tmp_path: Path) -> None:
    """Test vLLM CLI help probing and verification that empty help triggers MISSING_EVIDENCE_HASH."""
    mock_help_py = tmp_path / "mock_help.sh"
    mock_help_py.write_text(
        "#!/bin/sh\n"
        "echo '--served-model-name --dtype --scheduling-policy --no-async-scheduling'\n",
        encoding="utf-8",
    )
    mock_help_py.chmod(0o755)

    help_text = _probe_vllm_cli_help(str(mock_help_py))
    assert "--scheduling-policy" in help_text

    # Missing help causes empty hash and check_runtime failure
    ev = runtime_evidence_fixture(vllm_cli_help_sha256="")
    rep = check_runtime(release_fixture(), ev)
    assert rep.preflight_ok is False
    assert "MISSING_EVIDENCE_HASH" in rep.errors


def test_effective_serving_config_separation() -> None:
    """Test effective serving config derivation strictly separates planned from observed flags."""
    from paper1.nvidia_qualification import _probe_effective_serving_config_with_source

    cfg_str, cfg_src = _probe_effective_serving_config_with_source()
    assert cfg_src == "planned_launcher"
    assert "observed" not in cfg_src
    assert _probe_effective_serving_config() == cfg_str
    assert "--dtype bfloat16" in cfg_str
    assert "--scheduling-policy fcfs" in cfg_str
    assert "--gpu-memory-utilization 0.90" in cfg_str

    cfg_sha = hashlib.sha256(cfg_str.encode("utf-8")).hexdigest()
    assert len(cfg_sha) == 64

    # Live process cmdline observation
    live_cfg, live_src = _probe_effective_serving_config_with_source(
        proc_cmdline_override="python3 -m vllm.entrypoints.cli.main serve --model /workspace/models/qwen"
    )
    assert live_src == "observed_proc_cmdline"
    assert live_cfg == "python3 -m vllm.entrypoints.cli.main serve --model /workspace/models/qwen"

    # Empty serving config fails closed
    ev = runtime_evidence_fixture(effective_serving_config_sha256="")
    rep = check_runtime(release_fixture(), ev)
    assert rep.preflight_ok is False
    assert "MISSING_EVIDENCE_HASH" in rep.errors


def test_probe_materialized_model_revisions_on_disk(tmp_path: Path) -> None:
    """Test verification of materialized REVISION files on disk and symlink rejection."""
    models_dir = tmp_path / "models"
    m7 = models_dir / "main7b"
    m7.mkdir(parents=True)
    (m7 / "REVISION").write_text("a09a35458c702b33eeacc393d103063234e8bc28\n", encoding="utf-8")

    e3 = models_dir / "external3b"
    e3.mkdir(parents=True)
    (e3 / "REVISION").write_text("aa8e72537993ba99e69dfaafa59ed015b17504d1\n", encoding="utf-8")

    raw = _probe_model_revisions_on_disk(model_asset_root=models_dir)
    parsed = json.loads(raw)
    assert parsed == {
        "main7b": "a09a35458c702b33eeacc393d103063234e8bc28",
        "external3b": "aa8e72537993ba99e69dfaafa59ed015b17504d1",
    }

    # Symlinked REVISION file must be rejected
    (m7 / "REVISION").unlink()
    sym_target = tmp_path / "fake_rev"
    sym_target.write_text("a09a35458c702b33eeacc393d103063234e8bc28\n", encoding="utf-8")
    (m7 / "REVISION").symlink_to(sym_target)
    assert _probe_model_revisions_on_disk(model_asset_root=models_dir) == ""

    # Missing REVISION file returns empty string
    (m7 / "REVISION").unlink()
    assert _probe_model_revisions_on_disk(model_asset_root=models_dir) == ""


def test_image_digest_no_synthetic_fallback(tmp_path: Path) -> None:
    """Test that capture_runtime never synthesizes image digest when probe returns empty."""
    ev = capture_runtime(probe_runner=lambda cmd: "")
    assert ev.image_digest == ""

    rep = check_runtime(release_fixture(), ev)
    assert rep.preflight_ok is False
    assert "IMAGE_DIGEST_MISMATCH" in rep.errors

    # Bare receipt without v2 schema/release binding is rejected
    receipt = tmp_path / "release-build-receipt.json"
    digest = "sha256:" + "d" * 64
    receipt.write_text(json.dumps({"built_image_digest": digest}), encoding="utf-8")
    assert _probe_running_image_digest(receipt_path=receipt) == "ERROR:BUILD_RECEIPT_INVALID"

    # Valid v2 receipt on disk WITHOUT verified container runtime is rejected
    baked_root = tmp_path / "opt_paper1"
    baked_env = baked_root / "environment" / "nvidia"
    baked_env.mkdir(parents=True)
    rel_bytes = (
        json.dumps({"release_id": "rel-test", "build_code_sha256": "2" * 64}) + "\n"
    ).encode("utf-8")
    (baked_env / "release.json").write_bytes(rel_bytes)
    rel_sha = hashlib.sha256(rel_bytes).hexdigest()

    receipt.write_text(
        json.dumps(
            {
                "schema_version": "paper1-nvidia-build-receipt-v2",
                "base_image_digest": PINNED_BASE_IMAGE_DIGEST,
                "built_image_digest": digest,
                "built_image_digest_status": "IMAGE_BUILT",
                "release_descriptor_sha256": rel_sha,
                "build_code_sha256": "2" * 64,
            }
        ),
        encoding="utf-8",
    )
    assert (
        _probe_running_image_digest(
            receipt_path=receipt,
            container_release_root=tmp_path / "missing_opt_paper1",
        )
        == "ERROR:CONTAINER_RUNTIME_IDENTITY_MISMATCH"
    )
    assert (
        _probe_running_image_digest(
            receipt_path=receipt,
            container_release_root=baked_root,
        )
        == digest
    )


def test_probe_listening_ports_proc_net_tcp(tmp_path: Path) -> None:
    """Test /proc/net/tcp parsing for state 0A (TCP_LISTEN) without hardcoded port 22 fallback."""
    tcp_file = tmp_path / "tcp"
    # Port 22 decimal = 0016 hex
    tcp_file.write_text(
        "  sl  local_address rem_address   st tx_queue rx_queue\n"
        "   0: 00000000:0016 00000000:0000 0A 00000000:00000000\n",
        encoding="utf-8",
    )
    assert _probe_listening_ports(tcp_path=tcp_file, tcp6_path=tmp_path / "absent") == "22"

    # Add foreign port 8000 decimal = 1F40 hex
    tcp_file.write_text(
        "  sl  local_address rem_address   st tx_queue rx_queue\n"
        "   0: 00000000:0016 00000000:0000 0A 00000000:00000000\n"
        "   1: 00000000:1F40 00000000:0000 0A 00000000:00000000\n",
        encoding="utf-8",
    )
    assert _probe_listening_ports(tcp_path=tcp_file, tcp6_path=tmp_path / "absent") == "22 8000"

    # When foreign port is detected, check_runtime fails
    ev = runtime_evidence_fixture(listening_ports=(22, 8000))
    rep = check_runtime(release_fixture(), ev)
    assert rep.preflight_ok is False
    assert "FOREIGN_LISTENER_DETECTED" in rep.errors

    # Empty socket file returns empty string (never fabricates 22)
    tcp_file.write_text("  sl  local_address rem_address   st tx_queue rx_queue\n", encoding="utf-8")
    assert _probe_listening_ports(tcp_path=tcp_file, tcp6_path=tmp_path / "absent") == ""


def test_foreign_gpu_pids_and_pid_namespace(monkeypatch) -> None:
    """Test foreign GPU PID isolation, self-PID exclusion, and unobservable usage detection."""
    own_pid = os.getpid()

    # Self PID is excluded
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda args, **kwargs: type("Proc", (), {"returncode": 0, "stdout": f"{own_pid}, 200\n"})(),
    )
    assert _probe_foreign_gpu_pids() == ""

    # Foreign PID is detected
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda args, **kwargs: type("Proc", (), {"returncode": 0, "stdout": f"{own_pid}, 200\n4100, 1500\n"})(),
    )
    assert _probe_foreign_gpu_pids() == "4100"

    # Foreign PID fails qualification check
    ev = runtime_evidence_fixture(foreign_gpu_pids=(4100,))
    rep = check_runtime(release_fixture(), ev)
    assert rep.preflight_ok is False
    assert "FOREIGN_GPU_PROCESS_DETECTED" in rep.errors

    # Unobservable process: high memory used (> 1000 MiB) with 0 compute apps flags sentinel 999999
    def mock_unobservable(args: list[str], **kwargs: object) -> object:
        cmd_str = " ".join(args)
        if "compute-apps" in cmd_str:
            return type("Proc", (), {"returncode": 0, "stdout": ""})()
        if "memory.used" in cmd_str:
            return type("Proc", (), {"returncode": 0, "stdout": "2500\n"})()
        return type("Proc", (), {"returncode": 1, "stdout": ""})()

    monkeypatch.setattr(subprocess, "run", mock_unobservable)
    assert _probe_foreign_gpu_pids() == "999999"


def test_capture_runtime_synthetic_defaults_eliminated() -> None:
    """Verify all synthetic fallbacks in capture_runtime are removed and fail closed."""
    ev = capture_runtime(probe_runner=lambda cmd: "")
    assert ev.gpu_count == 0
    assert ev.gpu_name is None
    assert ev.gpu_uuid is None
    assert ev.gpu_total_memory_mib is None
    assert ev.mig_mode is None
    assert ev.image_digest == ""
    assert ev.listening_ports == ()
    assert ev.harness_python_version == ""
    assert ev.ram_total_gb == 0.0
    assert ev.vcpu_count == 0
    assert ev.workspace_free_disk_gb == 0.0
    assert ev.vllm_version is None
    assert ev.effective_serving_config_sha256 == ""
    assert ev.vllm_cli_help_sha256 == ""
    assert ev.nvidia_smi_sha256 == ""

    rep = check_runtime(release_fixture(), ev)
    assert rep.preflight_ok is False
    assert "IMAGE_DIGEST_MISMATCH" in rep.errors
    assert "MISSING_EVIDENCE_HASH" in rep.errors
    assert "INSUFFICIENT_HOST_CPU_OR_RAM" in rep.errors


def test_make_system_probe_runner_live_context(tmp_path: Path) -> None:
    """Test make_system_probe_runner passes context for model revisions, image digest, and disk."""
    ws = tmp_path / "workspace"
    ws.mkdir()
    campaign = tmp_path / "campaign"
    campaign.mkdir()
    manifest = campaign / "manifest"
    manifest.mkdir()

    baked_root = tmp_path / "opt_paper1"
    baked_env = baked_root / "environment" / "nvidia"
    baked_env.mkdir(parents=True)
    rel_bytes = (
        json.dumps({"release_id": "rel-test", "build_code_sha256": "4" * 64}) + "\n"
    ).encode("utf-8")
    (baked_env / "release.json").write_bytes(rel_bytes)
    rel_sha = hashlib.sha256(rel_bytes).hexdigest()

    # Staged v2 build receipt
    receipt = manifest / "release-build-receipt.json"
    digest = "sha256:" + "e" * 64
    receipt.write_text(
        json.dumps(
            {
                "schema_version": "paper1-nvidia-build-receipt-v2",
                "base_image_digest": PINNED_BASE_IMAGE_DIGEST,
                "built_image_digest": digest,
                "built_image_digest_status": "IMAGE_BUILT",
                "release_descriptor_sha256": rel_sha,
                "build_code_sha256": "4" * 64,
            }
        ),
        encoding="utf-8",
    )

    # Staged model revisions
    models = campaign / "models"
    m7 = models / "main7b"
    m7.mkdir(parents=True)
    (m7 / "REVISION").write_text("rev_7\n", encoding="utf-8")
    e3 = models / "external3b"
    e3.mkdir(parents=True)
    (e3 / "REVISION").write_text("rev_3\n", encoding="utf-8")

    runner = make_system_probe_runner(
        campaign_dir=campaign,
        runtime_cfg={"upstream_python": "/usr/bin/python3"},
        container_release_root=baked_root,
        workspace_path=ws,
    )
    assert runner("image_digest") == digest
    parsed_revs = json.loads(runner("model_revisions"))
    assert parsed_revs == {"main7b": "rev_7", "external3b": "rev_3"}


def test_probe_model_revisions_rejects_intermediate_directory_symlink(tmp_path: Path) -> None:
    models_dir = tmp_path / "models"
    models_dir.mkdir()

    untrusted = tmp_path / "untrusted_dir"
    untrusted.mkdir()
    (untrusted / "REVISION").write_text("external_rev_7\n", encoding="utf-8")

    (models_dir / "main7b").symlink_to(untrusted)

    e3 = models_dir / "external3b"
    e3.mkdir()
    (e3 / "REVISION").write_text("rev_3\n", encoding="utf-8")

    raw = _probe_model_revisions_on_disk(model_asset_root=models_dir)
    assert raw == ""


def test_p1_1_probe_failures_never_silent_or_unrestricted(tmp_path: Path, monkeypatch) -> None:
    """Regression test for [P1-1]:
    1. Failed GPU process query -> ERROR:GPU_PROCESS_PROBE_FAILED (never empty list)
    2. Unreadable /proc/net/tcp* and failed ss -> ERROR:LISTENING_PORTS_PROBE_FAILED (never empty port list)
    3. Corrupted memory.max on 128 GB host -> "" (never 128 GB host RAM fallback)
    4. Corrupted cpu.max on 32-CPU host -> "" (never 32 host CPU fallback)
    """
    # 1. GPU process query fails (returncode != 0, OSError, or malformed output)
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda args, **kwargs: type("Proc", (), {"returncode": 1, "stdout": "NVIDIA-SMI has failed\n"})(),
    )
    assert _probe_foreign_gpu_pids() == "ERROR:GPU_PROCESS_PROBE_FAILED"

    def raise_oserror(*args: object, **kwargs: object) -> object:
        raise OSError("nvidia-smi missing")

    monkeypatch.setattr(subprocess, "run", raise_oserror)
    assert _probe_foreign_gpu_pids() == "ERROR:GPU_PROCESS_PROBE_FAILED"

    # Malformed output on memory.used query
    def mock_malformed_mem(args: list[str], **kwargs: object) -> object:
        cmd_str = " ".join(args)
        if "compute-apps" in cmd_str:
            return type("Proc", (), {"returncode": 0, "stdout": ""})()
        return type("Proc", (), {"returncode": 0, "stdout": "ERR_CORRUPT\n"})()

    monkeypatch.setattr(subprocess, "run", mock_malformed_mem)
    assert _probe_foreign_gpu_pids() == "ERROR:GPU_PROCESS_PROBE_FAILED"

    # 2. Unreadable/missing /proc/net/tcp* + failed ss -> ERROR:LISTENING_PORTS_PROBE_FAILED
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda args, **kwargs: type("Proc", (), {"returncode": 1, "stdout": ""})(),
    )
    assert (
        _probe_listening_ports(
            tcp_path=tmp_path / "missing_tcp",
            tcp6_path=tmp_path / "missing_tcp6",
        )
        == "ERROR:LISTENING_PORTS_PROBE_FAILED"
    )
    corrupt_tcp = tmp_path / "corrupt_tcp"
    corrupt_tcp.write_text("corrupted socket table without header\n", encoding="utf-8")
    assert (
        _probe_listening_ports(
            tcp_path=corrupt_tcp,
            tcp6_path=tmp_path / "missing_tcp6",
        )
        == "ERROR:LISTENING_PORTS_PROBE_FAILED"
    )

    # 3. Corrupted memory.max on 128 GB host -> "" (never 128 GB fallback)
    meminfo_128gb = tmp_path / "meminfo_128gb"
    meminfo_128gb.write_text(
        f"MemTotal:       {128 * 1024 * 1024} kB\nMemFree:        64000000 kB\n",
        encoding="utf-8",
    )
    corrupt_mem_max = tmp_path / "memory.max"
    for bad_payload in ("corrupted_bytes\n", "\n", "-500\n", "0\n", "128GB\n"):
        corrupt_mem_max.write_text(bad_payload, encoding="utf-8")
        assert (
            _probe_linux_ram_gb(
                proc_meminfo_path=meminfo_128gb,
                cgroup_v2_path=corrupt_mem_max,
            )
            == ""
        )

    corrupt_cg1_mem = tmp_path / "memory.limit_in_bytes"
    corrupt_cg1_mem.write_text("corrupt_v1\n", encoding="utf-8")
    assert (
        _probe_linux_ram_gb(
            proc_meminfo_path=meminfo_128gb,
            cgroup_v1_path=corrupt_cg1_mem,
        )
        == ""
    )

    # 4. Corrupted cpu.max on 32-CPU host -> "" (never 32 CPU fallback)
    corrupt_cpu_max = tmp_path / "cpu.max"
    for bad_cpu_payload in ("corrupted_cpu\n", "\n", "abc 100000\n", "0 100000\n", "-1 100000\n", "1600000\n"):
        corrupt_cpu_max.write_text(bad_cpu_payload, encoding="utf-8")
        assert (
            _probe_linux_vcpu(
                cgroup_v2_path=corrupt_cpu_max,
                base_cpu_override=32.0,
            )
            == ""
        )

    # Verify capture_runtime + check_runtime fail closed when probes return ERROR sentinels
    probe_map = {
        "nvidia-smi": (
            "driver_version=550.90.07\n"
            "gpu_count=1\n"
            "gpu_name=NVIDIA A100-SXM4-80GB\n"
            "gpu_uuid=GPU-11112222-3333-4444-5555-666677778888\n"
            "memory_total_mib=81920\n"
            "mig_mode=Disabled\n"
            "temperature_c=40.0\n"
        ),
        "ports": "ERROR:LISTENING_PORTS_PROBE_FAILED",
        "foreign_gpu_pids": "ERROR:GPU_PROCESS_PROBE_FAILED",
        "vcpu": "",
        "ram_gb": "",
        "free_disk_gb": "250.0",
        "python": "3.12.9",
        "vllm": "0.25.0",
        "vllm --help=all": "--scheduling-policy --no-async-scheduling",
        "serving-config": "vllm serve --dtype bfloat16",
        "image_digest": PINNED_BASE_IMAGE_DIGEST,
        "model_revisions": '{"main7b":"a09a35458c702b33eeacc393d103063234e8bc28","external3b":"aa8e72537993ba99e69dfaafa59ed015b17504d1"}',
    }
    ev = capture_runtime(probe_runner=lambda cmd: probe_map.get(cmd, ""))
    assert "LISTENING_PORTS_PROBE_FAILED" in ev.probe_errors
    assert "GPU_PROCESS_PROBE_FAILED" in ev.probe_errors
    assert ev.probe_status["listening_ports"] == "error"
    assert ev.probe_status["foreign_gpu_pids"] == "error"
    assert ev.probe_status["vcpu"] == "error"
    assert ev.probe_status["ram_gb"] == "error"
    assert ev.vcpu_count == 0
    assert ev.ram_total_gb == 0.0

    rep = check_runtime(release_fixture(), ev)
    assert rep.preflight_ok is False
    assert "GPU_PROCESS_PROBE_FAILED" in rep.errors
    assert "FOREIGN_GPU_PROCESS_DETECTED" in rep.errors
    assert "LISTENING_PORTS_PROBE_FAILED" in rep.errors
    assert "FOREIGN_LISTENER_DETECTED" in rep.errors
    assert "INSUFFICIENT_HOST_CPU_OR_RAM" in rep.errors


def test_p1_2_effective_serving_config_provenance_and_no_hardcoded_fallback(tmp_path: Path) -> None:
    """Regression test for [P1-2]:
    - Pre-launch config is derived dynamically from SingleGpuServerLifecycleManager._build_server_command
      and labeled 'planned_launcher' (never 'observed').
    - Invalid launcher config or missing observed process fails closed with '' (no static fallback).
    - Post-launch /proc/<pid>/cmdline observation validates contract flags, labels 'observed_proc_cmdline',
      and matches the pre-launch canonical hash.
    """
    from paper1.nvidia_qualification import _probe_effective_serving_config_with_source
    from paper1.nvidia_runtime import SingleGpuServerLifecycleManager

    # 1. Pre-launch planned config is labeled 'planned_launcher', never 'observed'
    planned_cfg, planned_src = _probe_effective_serving_config_with_source(campaign_dir=tmp_path)
    assert planned_src == "planned_launcher"
    assert "observed" not in planned_src
    assert "--max-num-seqs 16" in planned_cfg
    assert "--host 127.0.0.1" in planned_cfg

    # 2. If runtime_cfg has contract violation (e.g. extra_server_args overriding --max-num-seqs),
    # _probe_effective_serving_config fails closed with "" (no hardcoded fallback string!)
    bad_cfg_str, bad_src = _probe_effective_serving_config_with_source(
        campaign_dir=tmp_path,
        runtime_cfg={"extra_server_args": ["--max-num-seqs", "32"]},
    )
    assert bad_cfg_str == ""
    assert bad_src == "invalid_planned_launcher"

    # 3. When require_observed=True or server_pid is provided without a live process, fails closed
    obs_missing_str, obs_missing_src = _probe_effective_serving_config_with_source(
        campaign_dir=tmp_path,
        require_observed=True,
    )
    assert obs_missing_str == ""
    assert obs_missing_src == "missing_observed_process"

    dead_pid_str, dead_pid_src = _probe_effective_serving_config_with_source(
        campaign_dir=tmp_path,
        runtime_cfg={"server_pid": 888888, "proc_root": str(tmp_path)},
    )
    assert dead_pid_str == ""
    assert dead_pid_src == "missing_observed_process"

    # 4. Live process in proc_root with valid locked flags is observed and matches planned hash
    mgr = SingleGpuServerLifecycleManager(campaign_dir=tmp_path, port=18000)
    cmd_tokens, _ = mgr._build_server_command("main7b", "C")
    pid_dir = tmp_path / "4242"
    pid_dir.mkdir(parents=True)
    (pid_dir / "cmdline").write_bytes(b"\x00".join(t.encode("utf-8") for t in cmd_tokens) + b"\x00")

    live_cfg_str, live_src = _probe_effective_serving_config_with_source(
        campaign_dir=tmp_path,
        runtime_cfg={"server_pid": 4242, "proc_root": str(tmp_path)},
        require_observed=True,
    )
    assert live_src == "observed_proc_cmdline"
    assert live_cfg_str == planned_cfg
    assert (
        hashlib.sha256(live_cfg_str.encode("utf-8")).hexdigest()
        == hashlib.sha256(planned_cfg.encode("utf-8")).hexdigest()
    )

    # 5. Live process in proc_root with tampered flag (--max-num-seqs 32) fails closed
    tampered_tokens = [*cmd_tokens, "--max-num-seqs", "32"]
    (pid_dir / "cmdline").write_bytes(b"\x00".join(t.encode("utf-8") for t in tampered_tokens) + b"\x00")
    tampered_str, tampered_src = _probe_effective_serving_config_with_source(
        campaign_dir=tmp_path,
        runtime_cfg={"server_pid": 4242, "proc_root": str(tmp_path)},
        require_observed=True,
    )
    assert tampered_str == ""
    assert tampered_src == "invalid_observed_process"

    # 6. check_runtime rejects planned_launcher evidence when require_observed_serving_config=True
    ev_planned = replace(runtime_evidence_fixture(), serving_config_source="planned_launcher")
    rep_obs_req = check_runtime(
        release_fixture(),
        ev_planned,
        runtime_cfg={"require_observed_serving_config": True},
    )
    assert rep_obs_req.preflight_ok is False
    assert "OBSERVED_SERVING_CONFIG_REQUIRED" in rep_obs_req.errors


def test_p1_a_base_built_and_running_container_identity_separation(tmp_path: Path) -> None:
    """Regression test for [P1-A]:
    - Generates a real v2 build receipt using write_build_delivery_receipt() + build-metadata.json.
    - Verifies base_image_digest, built_image_digest, built_image_id, and oci_manifest_digest are written.
    - Rejects receipt missing base_image_digest (no silent fallback to exp_base_digest).
    - Rejects valid receipt on /workspace when independent container runtime (/opt/paper1) is missing.
    - Rejects runtime_cfg attempting to self-report running_container_image_digest or container_release_root.
    - Accepts built_image_digest != base_image_digest ONLY when receipt, release descriptor, and
      baked /opt/paper1 container runtime match.
    """
    from paper1.nvidia_qualification import release_expectation_from_dict
    from paper1.nvidia_release import compute_build_code_sha256, write_build_delivery_receipt

    repo_root = Path(__file__).resolve().parents[1]
    prod_rel_file = repo_root / "environment" / "nvidia" / "release.json"
    prod_rel_bytes = prod_rel_file.read_bytes()
    prod_rel_dict = json.loads(prod_rel_bytes.decode("utf-8"))
    prod_rel_sha = hashlib.sha256(prod_rel_bytes).hexdigest()

    rel = release_expectation_from_dict(prod_rel_dict, release_descriptor_sha256=prod_rel_sha)
    assert rel.base_image_digest == PINNED_BASE_IMAGE_DIGEST
    assert rel.release_descriptor_sha256 == prod_rel_sha

    built_manifest_digest = "sha256:" + "c" * 64
    built_config_id = "sha256:" + "d" * 64
    assert built_manifest_digest != rel.base_image_digest

    build_meta_file = tmp_path / "build-metadata.json"
    build_meta_file.write_text(
        json.dumps(
            {
                "containerimage.digest": built_manifest_digest,
                "containerimage.config.digest": built_config_id,
            }
        ),
        encoding="utf-8",
    )

    campaign = tmp_path / "campaign"
    manifest = campaign / "manifest"
    manifest.mkdir(parents=True)
    receipt_file = manifest / "release-build-receipt.json"

    # Generate receipt via the real write_build_delivery_receipt() function against the verified release
    written_receipt = write_build_delivery_receipt(
        release_json_path=prod_rel_file,
        receipt_path=receipt_file,
        repo_root=repo_root,
        built_image_digest=built_config_id,
        built_image_id=built_config_id,
        build_metadata_path=build_meta_file,
    )
    assert written_receipt["base_image_digest"] == PINNED_BASE_IMAGE_DIGEST
    assert written_receipt["built_image_digest"] == built_manifest_digest
    assert written_receipt["oci_manifest_digest"] == built_manifest_digest
    assert written_receipt["built_image_id"] == built_config_id

    # Also stage a lightweight baked_root with a tracked file to test file-digest tampering
    baked_root = tmp_path / "opt_paper1"
    baked_env = baked_root / "environment" / "nvidia"
    baked_env.mkdir(parents=True)
    tracked_py = baked_root / "src" / "paper1" / "dummy.py"
    tracked_py.parent.mkdir(parents=True)
    tracked_py_bytes = b"# tracked container code\n"
    tracked_py.write_bytes(tracked_py_bytes)
    tracked_py_sha = hashlib.sha256(tracked_py_bytes).hexdigest()
    file_digests_map = {"src/paper1/dummy.py": tracked_py_sha}
    code_sha = compute_build_code_sha256(file_digests_map)
    staged_rel_dict = {
        **prod_rel_dict,
        "file_digests": file_digests_map,
        "build_code_sha256": code_sha,
    }
    baked_rel_file = baked_env / "release.json"
    baked_rel_bytes = (json.dumps(staged_rel_dict, indent=2) + "\n").encode("utf-8")
    baked_rel_file.write_bytes(baked_rel_bytes)
    staged_rel_sha = hashlib.sha256(baked_rel_bytes).hexdigest()
    staged_rel = release_expectation_from_dict(
        staged_rel_dict, release_descriptor_sha256=staged_rel_sha
    )
    staged_receipt = {
        **written_receipt,
        "release_descriptor_sha256": staged_rel_sha,
        "build_code_sha256": code_sha,
    }
    staged_receipt_file = tmp_path / "staged-receipt.json"
    staged_receipt_file.write_text(json.dumps(staged_receipt, indent=2) + "\n", encoding="utf-8")

    base_probes = {
        "nvidia-smi": (
            "driver_version=550.90.07\n"
            "gpu_count=1\n"
            "gpu_name=NVIDIA A100-SXM4-80GB\n"
            "gpu_uuid=GPU-11112222-3333-4444-5555-666677778888\n"
            "memory_total_mib=81920\n"
            "mig_mode=Disabled\n"
            "temperature_c=40.0\n"
        ),
        "ports": "22",
        "foreign_gpu_pids": "",
        "vcpu": "24",
        "ram_gb": "128.0",
        "free_disk_gb": "250.0",
        "python": "3.12.9",
        "vllm": "0.25.0",
        "vllm --help=all": "--scheduling-policy --no-async-scheduling",
        "serving-config": "vllm serve --dtype bfloat16",
        "model_revisions": json.dumps(rel.model_revisions),
    }

    # 1. Valid receipt + verified baked container runtime (repo_root) PASSES
    ev_ok = capture_runtime(
        probe_runner=lambda cmd: base_probes.get(cmd, ""),
        campaign_dir=campaign,
        release=rel,
        receipt_path=receipt_file,
        container_release_root=repo_root,
    )
    assert ev_ok.base_image_digest == PINNED_BASE_IMAGE_DIGEST
    assert ev_ok.built_image_digest == built_manifest_digest
    assert ev_ok.image_digest == built_manifest_digest
    assert ev_ok.container_image_identity_source == "verified_receipt_and_baked_release"
    rep_ok = check_runtime(rel, ev_ok)
    assert rep_ok.preflight_ok is True
    assert rep_ok.errors == ()

    # 2. Valid receipt on /workspace WITHOUT independent runtime verification (/opt/paper1 missing) -> BLOCKED
    ev_no_runtime = capture_runtime(
        probe_runner=lambda cmd: base_probes.get(cmd, ""),
        campaign_dir=campaign,
        release=rel,
        receipt_path=receipt_file,
        container_release_root=tmp_path / "nonexistent_opt_paper1",
    )
    rep_no_runtime = check_runtime(rel, ev_no_runtime)
    assert rep_no_runtime.preflight_ok is False
    assert "CONTAINER_RUNTIME_IDENTITY_MISMATCH" in rep_no_runtime.errors
    assert "IMAGE_DIGEST_MISMATCH" in rep_no_runtime.errors

    # 3. Receipt missing base_image_digest -> BLOCKED (no default fallback to PINNED_BASE_IMAGE_DIGEST)
    no_base_receipt = {k: v for k, v in written_receipt.items() if k != "base_image_digest"}
    receipt_no_base_file = tmp_path / "receipt-no-base.json"
    receipt_no_base_file.write_text(json.dumps(no_base_receipt, indent=2) + "\n", encoding="utf-8")
    ev_no_base = capture_runtime(
        probe_runner=lambda cmd: base_probes.get(cmd, ""),
        campaign_dir=campaign,
        release=rel,
        receipt_path=receipt_no_base_file,
        container_release_root=repo_root,
    )
    rep_no_base = check_runtime(rel, ev_no_base)
    assert rep_no_base.preflight_ok is False
    assert "BUILD_RECEIPT_INVALID" in rep_no_base.errors
    assert "IMAGE_DIGEST_MISMATCH" in rep_no_base.errors

    # 4. Forged receipt (wrong build_code_sha256 from another release) -> BLOCKED
    forged_receipt = {**written_receipt, "build_code_sha256": "9" * 64}
    forged_file = tmp_path / "receipt-forged.json"
    forged_file.write_text(json.dumps(forged_receipt, indent=2) + "\n", encoding="utf-8")
    ev_forged = capture_runtime(
        probe_runner=lambda cmd: base_probes.get(cmd, ""),
        campaign_dir=campaign,
        release=rel,
        receipt_path=forged_file,
        container_release_root=repo_root,
    )
    rep_forged = check_runtime(rel, ev_forged)
    assert rep_forged.preflight_ok is False
    assert "BUILD_RECEIPT_RELEASE_MISMATCH" in rep_forged.errors
    assert "IMAGE_DIGEST_MISMATCH" in rep_forged.errors

    # 5. Tampered tracked file inside container (/opt/paper1/src/paper1/dummy.py) -> BLOCKED
    tracked_py.write_bytes(b"# tampered container code\n")
    ev_tampered = capture_runtime(
        probe_runner=lambda cmd: base_probes.get(cmd, ""),
        campaign_dir=campaign,
        release=staged_rel,
        receipt_path=staged_receipt_file,
        container_release_root=baked_root,
    )
    rep_tampered = check_runtime(staged_rel, ev_tampered)
    assert rep_tampered.preflight_ok is False
    assert "CONTAINER_RUNTIME_IDENTITY_MISMATCH" in rep_tampered.errors
    assert "IMAGE_DIGEST_MISMATCH" in rep_tampered.errors
    tracked_py.write_bytes(tracked_py_bytes)

    # 6. Production runtime_cfg attempting to self-report running_container_image_digest -> BLOCKED
    self_reported_cfg = {"running_container_image_digest": built_manifest_digest}
    ev_self_rep = capture_runtime(
        probe_runner=lambda cmd: base_probes.get(cmd, ""),
        campaign_dir=campaign,
        runtime_cfg=self_reported_cfg,
        release=rel,
        receipt_path=receipt_file,
        container_release_root=repo_root,
    )
    rep_self_rep = check_runtime(rel, ev_self_rep, runtime_cfg=self_reported_cfg)
    assert rep_self_rep.preflight_ok is False
    assert "CONTAINER_RUNTIME_IDENTITY_MISMATCH" in rep_self_rep.errors
    assert "IMAGE_DIGEST_MISMATCH" in rep_self_rep.errors


def test_p1_c_workspace_disk_probe_rejects_missing_or_unmounted_workspace(
    tmp_path: Path, monkeypatch
) -> None:
    """Regression test for [P1-C]:
    - Missing /workspace fails closed (never walks up parent directories or falls back to '.').
    - Unmounted /workspace residing on rootfs '/' (e.g. overlay with 120 GB free) fails closed.
    - Symlinked /workspace fails closed.
    - Production runtime_cfg setting require_persistent_mount=False or proc_mounts_path fails closed.
    - Valid persistent mount in /proc/mounts passes when free disk >= 100 GB.
    """
    def mock_usage(path: Path | str) -> object:
        return type("Usage", (), {"free": 120 * (1024**3)})()

    monkeypatch.setattr(shutil, "disk_usage", mock_usage)

    # 1. Non-existent /workspace path (even though tmp_path parent exists with 120 GB free)
    missing_ws = tmp_path / "nonexistent_workspace" / "nested"
    assert _probe_free_disk_gb(workspace_path=missing_ws) == "ERROR:WORKSPACE_DISK_PROBE_FAILED"

    # 2. Symlinked /workspace path is rejected
    real_dir = tmp_path / "real_storage"
    real_dir.mkdir()
    symlink_ws = tmp_path / "symlink_workspace"
    symlink_ws.symlink_to(real_dir)
    assert _probe_free_disk_gb(workspace_path=symlink_ws) == "ERROR:WORKSPACE_DISK_PROBE_FAILED"

    # 3. /workspace directory exists on container rootfs '/' (overlay has 120 GB free, /workspace not mounted)
    unmounted_ws = tmp_path / "workspace"
    unmounted_ws.mkdir()
    mounts_root_only = tmp_path / "proc_mounts_root_only"
    mounts_root_only.write_text(
        "overlay / overlay rw,relatime 0 0\n"
        "tmpfs /dev/shm tmpfs rw,nosuid,nodev 0 0\n",
        encoding="utf-8",
    )
    assert (
        _probe_free_disk_gb(
            workspace_path=unmounted_ws,
            proc_mounts_path=mounts_root_only,
        )
        == "ERROR:WORKSPACE_DISK_PROBE_FAILED"
    )

    # 4. Production runtime_cfg attempting require_persistent_mount=False or fake proc_mounts_path -> BLOCKED
    mounts_valid = tmp_path / "proc_mounts_valid"
    mounts_valid.write_text(
        "overlay / overlay rw,relatime 0 0\n"
        f"/dev/nvme1n1 {unmounted_ws} ext4 rw,relatime 0 0\n",
        encoding="utf-8",
    )
    assert (
        _probe_free_disk_gb(
            runtime_cfg={"workspace_path": str(unmounted_ws), "require_persistent_mount": False},
        )
        == "ERROR:WORKSPACE_DISK_PROBE_FAILED"
    )
    assert (
        _probe_free_disk_gb(
            workspace_path=unmounted_ws,
            runtime_cfg={"proc_mounts_path": str(mounts_valid)},
        )
        == "ERROR:WORKSPACE_DISK_PROBE_FAILED"
    )
    ev_bypass_cfg = capture_runtime(
        probe_runner=lambda cmd: "250.0" if cmd == "free_disk_gb" else "",
        runtime_cfg={"require_persistent_mount": False},
    )
    assert "WORKSPACE_DISK_PROBE_FAILED" in ev_bypass_cfg.probe_errors
    rep_bypass_cfg = check_runtime(
        release_fixture(),
        ev_bypass_cfg,
        runtime_cfg={"require_persistent_mount": False},
    )
    assert rep_bypass_cfg.preflight_ok is False
    assert "WORKSPACE_DISK_PROBE_FAILED" in rep_bypass_cfg.errors
    assert "INSUFFICIENT_FREE_DISK" in rep_bypass_cfg.errors

    # Verify capture_runtime + check_runtime fail closed when disk probe fails
    ev_disk_err = capture_runtime(
        probe_runner=lambda cmd: (
            "ERROR:WORKSPACE_DISK_PROBE_FAILED" if cmd == "free_disk_gb" else ""
        )
    )
    assert "WORKSPACE_DISK_PROBE_FAILED" in ev_disk_err.probe_errors
    assert ev_disk_err.probe_status["workspace_free_disk_gb"] == "error"
    rep_disk_err = check_runtime(release_fixture(), ev_disk_err)
    assert rep_disk_err.preflight_ok is False
    assert "WORKSPACE_DISK_PROBE_FAILED" in rep_disk_err.errors
    assert "INSUFFICIENT_FREE_DISK" in rep_disk_err.errors

    # 5. Valid persistent volume mounted at unmounted_ws in /proc/mounts succeeds via explicit test fixture args
    assert (
        float(
            _probe_free_disk_gb(
                workspace_path=unmounted_ws,
                proc_mounts_path=mounts_valid,
            )
        )
        == 120.0
    )
