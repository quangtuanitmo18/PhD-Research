"""Adversarial stress-test suite for Milestone 1: Preflight & Hardware/Driver Overrides.

Empirically challenges:
1. Boundary conditions and corner cases for driver versions and GPU SKUs:
   - Exactly "534.99" (Must reject under all conditions).
   - Exactly "535.00" (Must reject without override, accept with override).
   - Exactly "549.99" (Must reject without override, accept with override).
   - Exactly "550.00" (Must accept without override).
   - "NVIDIA RTX 4090 24GB" (Must reject under all conditions, even with override or injection).
   - "NVIDIA H100 80GB HBM3" with memory 81500 MiB (Must reject due to memory < 81920 MiB).
   - "NVIDIA H100 80GB HBM3" with memory 81919 MiB vs 81920 MiB.
   - "NVIDIA A100-SXM4-80GB" with memory 81920 MiB (Must pass natively).
2. init-campaign:
   - Full CLI execution on temporary path, verifying every directory and file.
   - Fail-closed behavior on missing workload assets, invalid campaign IDs, and corrupted inputs.
   - Idempotency and determinism.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import replace
from pathlib import Path

import pytest

from paper1.nvidia_qualification import (
    PINNED_BASE_IMAGE_DIGEST,
    PINNED_VLLM_COMMIT,
    PINNED_VLLM_MANIFEST_SHA256,
    ReleaseExpectation,
    RuntimeEvidence,
    check_runtime,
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
    cli_help = "--served-model-name --dtype --max-model-len"
    serving_cfg = '{"scheduler":"fcfs"}'
    base = RuntimeEvidence(
        captured_on_gpu_host=True,
        image_digest=PINNED_BASE_IMAGE_DIGEST,
        gpu_count=1,
        gpu_name="NVIDIA A100-SXM4-80GB",
        gpu_uuid="GPU-11112222-3333-4444-5555-666677778888",
        gpu_total_memory_mib=81920,
        mig_mode="Disabled",
        driver_version="550.54.14",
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


# ==============================================================================
# 1. DRIVER BOUNDARIES & CORNER CASES
# ==============================================================================


def test_driver_534_99_strictly_rejected_under_all_conditions() -> None:
    """Driver 534.99 is < 535 and must be unconditionally rejected."""
    ev = runtime_evidence_fixture(driver_version="534.99")

    # 1. Default release
    rep1 = check_runtime(release_fixture(), ev)
    assert rep1.preflight_ok is False
    assert "UNSUPPORTED_DRIVER_VERSION" in rep1.errors

    # 2. Release with hardware_overrides={"allow_driver_535": True}
    rel_ovr = release_fixture(hardware_overrides={"allow_driver_535": True})
    rep2 = check_runtime(rel_ovr, ev)
    assert rep2.preflight_ok is False
    assert "UNSUPPORTED_DRIVER_VERSION" in rep2.errors

    # 3. Runtime config override
    rep3 = check_runtime(
        release_fixture(),
        ev,
        runtime_cfg={"hardware_overrides": {"allow_driver_535": True}},
    )
    assert rep3.preflight_ok is False
    assert "UNSUPPORTED_DRIVER_VERSION" in rep3.errors

    # 4. Env override PAPER1_ALLOW_DRIVER_535=1
    os.environ["PAPER1_ALLOW_DRIVER_535"] = "1"
    try:
        rep4 = check_runtime(release_fixture(), ev)
        assert rep4.preflight_ok is False
        assert "UNSUPPORTED_DRIVER_VERSION" in rep4.errors
    finally:
        os.environ.pop("PAPER1_ALLOW_DRIVER_535", None)

    # 5. Env override PAPER1_MIN_DRIVER_MAJOR=530 (attempt to lower below 535)
    os.environ["PAPER1_MIN_DRIVER_MAJOR"] = "530"
    try:
        rep5 = check_runtime(release_fixture(), ev)
        assert rep5.preflight_ok is False
        assert "UNSUPPORTED_DRIVER_VERSION" in rep5.errors
    finally:
        os.environ.pop("PAPER1_MIN_DRIVER_MAJOR", None)


def test_driver_535_00_boundary_behavior() -> None:
    """Driver 535.00 must reject without override and accept with override."""
    ev = runtime_evidence_fixture(driver_version="535.00")

    # Without override -> Reject
    rep_no_ovr = check_runtime(release_fixture(), ev)
    assert rep_no_ovr.preflight_ok is False
    assert "UNSUPPORTED_DRIVER_VERSION" in rep_no_ovr.errors

    # With release override -> Accept
    rel_ovr = release_fixture(hardware_overrides={"allow_driver_535": True})
    rep_ovr = check_runtime(rel_ovr, ev)
    assert rep_ovr.preflight_ok is True
    assert "UNSUPPORTED_DRIVER_VERSION" not in rep_ovr.errors
    assert "OVERRIDE_DRIVER_535_ACCEPTED" in rep_ovr.warnings
    assert rep_ovr.hardware_overrides.get("driver_major") == 535

    # With runtime_cfg override -> Accept
    rep_cfg = check_runtime(
        release_fixture(),
        ev,
        runtime_cfg={"hardware_overrides": {"allow_driver_535": True}},
    )
    assert rep_cfg.preflight_ok is True
    assert "OVERRIDE_DRIVER_535_ACCEPTED" in rep_cfg.warnings
    assert rep_cfg.hardware_overrides.get("driver_major") == 535

    # With env override -> Accept
    os.environ["PAPER1_ALLOW_DRIVER_535"] = "1"
    try:
        rep_env = check_runtime(release_fixture(), ev)
        assert rep_env.preflight_ok is True
        assert "OVERRIDE_DRIVER_535_ACCEPTED" in rep_env.warnings
    finally:
        os.environ.pop("PAPER1_ALLOW_DRIVER_535", None)


def test_driver_549_99_boundary_behavior() -> None:
    """Driver 549.99 is the upper boundary of driver 535-549 requiring override."""
    ev = runtime_evidence_fixture(driver_version="549.99")

    # Without override -> Reject (default requires >= 550)
    rep_no_ovr = check_runtime(release_fixture(), ev)
    assert rep_no_ovr.preflight_ok is False
    assert "UNSUPPORTED_DRIVER_VERSION" in rep_no_ovr.errors

    # With override -> Accept
    rel_ovr = release_fixture(hardware_overrides={"allow_driver_535": True})
    rep_ovr = check_runtime(rel_ovr, ev)
    assert rep_ovr.preflight_ok is True
    assert "OVERRIDE_DRIVER_535_ACCEPTED" in rep_ovr.warnings
    assert rep_ovr.hardware_overrides.get("driver_major") == 549


def test_driver_550_00_passes_natively() -> None:
    """Driver 550.00 is the native minimum driver version and must pass without overrides."""
    ev = runtime_evidence_fixture(driver_version="550.00")
    rep = check_runtime(release_fixture(), ev)
    assert rep.preflight_ok is True
    assert "UNSUPPORTED_DRIVER_VERSION" not in rep.errors
    assert "OVERRIDE_DRIVER_535_ACCEPTED" not in rep.warnings
    assert "driver_major" not in rep.hardware_overrides


def test_driver_malformed_and_missing_strings() -> None:
    """Malformed driver version strings must fail closed with UNSUPPORTED_DRIVER_VERSION."""
    rel = release_fixture(hardware_overrides={"allow_driver_535": True})
    for bad_driver in (None, "", "not_a_version", "v550.00", "-550", "abc.def"):
        ev = runtime_evidence_fixture(driver_version=bad_driver)
        rep = check_runtime(rel, ev)
        assert rep.preflight_ok is False
        assert "UNSUPPORTED_DRIVER_VERSION" in rep.errors


# ==============================================================================
# 2. GPU HARDWARE & SKU BOUNDARIES
# ==============================================================================


def test_gpu_rtx_4090_strictly_rejected_under_all_conditions() -> None:
    """NVIDIA RTX 4090 must be strictly rejected under all circumstances."""
    for sku_name in (
        "NVIDIA RTX 4090 24GB",
        "NVIDIA GeForce RTX 4090",
        "GeForce RTX 4090",
        "RTX 4090 24GB",
    ):
        ev = runtime_evidence_fixture(
            gpu_name=sku_name,
            gpu_total_memory_mib=24576,
            driver_version="550.54.14",
        )

        # 1. Default
        rep1 = check_runtime(release_fixture(), ev)
        assert rep1.preflight_ok is False
        assert "MISSING_OR_INVALID_GPU" in rep1.errors

        # 2. Even with allow_h100 override active
        rel_h100 = release_fixture(hardware_overrides={"allow_h100": True})
        rep2 = check_runtime(rel_h100, ev)
        assert rep2.preflight_ok is False
        assert "MISSING_OR_INVALID_GPU" in rep2.errors

        # 3. Adversarial injection attempt via PAPER1_ALLOWED_GPUS
        os.environ["PAPER1_ALLOWED_GPUS"] = "RTX 4090,4090,GeForce"
        try:
            rep3 = check_runtime(release_fixture(), ev)
            assert rep3.preflight_ok is False
            assert "MISSING_OR_INVALID_GPU" in rep3.errors
        finally:
            os.environ.pop("PAPER1_ALLOWED_GPUS", None)


def test_gpu_unapproved_skus_rejected() -> None:
    """All unapproved SKUs must be rejected even with 80GB memory and driver >= 550."""
    rel = release_fixture(hardware_overrides={"allow_h100": True})
    for unapproved in (
        "NVIDIA L40",
        "Tesla V100-SXM2-32GB",
        "Tesla T4",
        "NVIDIA A10",
        "NVIDIA RTX 6000 Ada Generation",
        "NVIDIA H200 141GB",
    ):
        ev = runtime_evidence_fixture(
            gpu_name=unapproved,
            gpu_total_memory_mib=81920,
            driver_version="550.54.14",
        )
        rep = check_runtime(rel, ev)
        assert rep.preflight_ok is False
        assert "MISSING_OR_INVALID_GPU" in rep.errors


def test_gpu_h100_81500_mib_memory_rejection() -> None:
    """H100 with memory 81500 MiB must be rejected due to memory < 81920 MiB."""
    ev = runtime_evidence_fixture(
        gpu_name="NVIDIA H100 80GB HBM3",
        gpu_total_memory_mib=81500,
        driver_version="550.54.14",
    )
    rel_h100 = release_fixture(hardware_overrides={"allow_h100": True})
    rep = check_runtime(rel_h100, ev)
    assert rep.preflight_ok is False
    assert "MISSING_OR_INVALID_GPU" in rep.errors


def test_gpu_memory_exact_bva_81919_vs_81920() -> None:
    """Exact BVA on memory: 81919 MiB fails, 81920 MiB passes."""
    # A100 at 81919 MiB fails
    ev_a100_81919 = runtime_evidence_fixture(
        gpu_name="NVIDIA A100-SXM4-80GB",
        gpu_total_memory_mib=81919,
        driver_version="550.54.14",
    )
    rep_a100_bad = check_runtime(release_fixture(), ev_a100_81919)
    assert rep_a100_bad.preflight_ok is False
    assert "MISSING_OR_INVALID_GPU" in rep_a100_bad.errors

    # A100 at 81920 MiB passes
    ev_a100_81920 = runtime_evidence_fixture(
        gpu_name="NVIDIA A100-SXM4-80GB",
        gpu_total_memory_mib=81920,
        driver_version="550.54.14",
    )
    rep_a100_good = check_runtime(release_fixture(), ev_a100_81920)
    assert rep_a100_good.preflight_ok is True

    # H100 at 81919 MiB fails with override
    rel_h100 = release_fixture(hardware_overrides={"allow_h100": True})
    ev_h100_81919 = runtime_evidence_fixture(
        gpu_name="NVIDIA H100 80GB HBM3",
        gpu_total_memory_mib=81919,
        driver_version="550.54.14",
    )
    rep_h100_bad = check_runtime(rel_h100, ev_h100_81919)
    assert rep_h100_bad.preflight_ok is False
    assert "MISSING_OR_INVALID_GPU" in rep_h100_bad.errors

    # H100 at 81920 MiB passes with override
    ev_h100_81920 = runtime_evidence_fixture(
        gpu_name="NVIDIA H100 80GB HBM3",
        gpu_total_memory_mib=81920,
        driver_version="550.54.14",
    )
    rep_h100_good = check_runtime(rel_h100, ev_h100_81920)
    assert rep_h100_good.preflight_ok is True


def test_gpu_a100_passes_natively() -> None:
    """NVIDIA A100-SXM4-80GB with 81920 MiB and driver >= 550 passes natively."""
    ev = runtime_evidence_fixture(
        gpu_name="NVIDIA A100-SXM4-80GB",
        gpu_total_memory_mib=81920,
        driver_version="550.54.14",
    )
    rep = check_runtime(release_fixture(), ev)
    assert rep.preflight_ok is True
    assert rep.errors == ()
    assert "OVERRIDE_H100_ACCEPTED" not in rep.warnings
    assert "OVERRIDE_DRIVER_535_ACCEPTED" not in rep.warnings
    assert rep.hardware_overrides == {}


def test_gpu_h100_rejects_without_and_passes_with_override() -> None:
    """NVIDIA H100 80GB rejects without override, passes with override and records warning."""
    ev = runtime_evidence_fixture(
        gpu_name="NVIDIA H100 80GB HBM3",
        gpu_total_memory_mib=81920,
        driver_version="550.54.14",
    )

    # Without override -> Reject
    rep_no_ovr = check_runtime(release_fixture(), ev)
    assert rep_no_ovr.preflight_ok is False
    assert "MISSING_OR_INVALID_GPU" in rep_no_ovr.errors

    # With override -> Pass
    rel_ovr = release_fixture(hardware_overrides={"allow_h100": True})
    rep_ovr = check_runtime(rel_ovr, ev)
    assert rep_ovr.preflight_ok is True
    assert "OVERRIDE_H100_ACCEPTED" in rep_ovr.warnings
    assert "HARDWARE_OVERRIDE_H100_ACCEPTED" in rep_ovr.warnings
    assert rep_ovr.hardware_overrides.get("gpu_sku") == "H100"


# ==============================================================================
# 3. INIT-CAMPAIGN CLI & FAIL-CLOSED CHECKS
# ==============================================================================


@pytest.fixture
def helper_module():
    import importlib.util

    script_path = (
        Path(__file__).resolve().parents[1]
        / "environment"
        / "nvidia"
        / "prepare-operator-inputs.py"
    )
    spec = importlib.util.spec_from_file_location(
        "prepare_operator_inputs", script_path
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_init_campaign_temporary_path_and_file_verification(
    tmp_path: Path, helper_module
) -> None:
    """Verify init-campaign generates all required directories and files on a temp path."""
    mod = helper_module
    campaign_root = tmp_path / "campaigns"
    cid = "test-camp-adversarial-01"

    # Create mock workload
    wl_src = tmp_path / "workload-src"
    wl_dir = wl_src / "workloads"
    wl_dir.mkdir(parents=True)
    skel_file = wl_dir / "measurement-open-skeleton.jsonl"
    skel_rows = [
        {
            "run_id": "nvidia-campaign-v1-main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed11",
            "phase": "measurement",
            "integrated_intensity_draw": 0.5,
        },
        {
            "run_id": "nvidia-campaign-v1-main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed11",
            "phase": "measurement",
            "integrated_intensity_draw": 1.25,
        },
    ]
    skel_file.write_text(
        "\n".join(json.dumps(r) for r in skel_rows) + "\n", encoding="utf-8"
    )

    receipt_file = tmp_path / "mock-prepared-assets-receipt.json"
    receipt_file.write_text(json.dumps({"verified": True}), encoding="utf-8")

    # Create real Condition A, B, C source directories to hash
    src_a = tmp_path / "src-a"
    src_b = tmp_path / "src-b"
    src_c = tmp_path / "src-c"
    for d in (src_a, src_b, src_c):
        (d / "vllm").mkdir(parents=True)
        (d / "vllm" / "version.py").write_text('__version__ = "0.25.0"\n', encoding="utf-8")
    for d in (src_b, src_c):
        (d / "vllm" / "admission.patch").write_text("diff --git a/vllm/engine.py b/vllm/engine.py\n", encoding="utf-8")

    # Run init-campaign CLI via main() with real condition source paths
    ret = mod.main(
        [
            "init-campaign",
            "--campaign",
            cid,
            "--root",
            str(campaign_root),
            "--workload-root",
            str(wl_src),
            "--receipt",
            str(receipt_file),
            "--condition-a-source",
            str(src_a),
            "--condition-b-source",
            str(src_b),
            "--condition-c-source",
            str(src_c),
        ]
    )
    assert ret == 0

    camp_dir = campaign_root / cid
    assert camp_dir.is_dir()

    # 1. Verify directory structure
    assert (camp_dir / "manifest").is_dir()
    assert (camp_dir / "qualification").is_dir()
    assert (camp_dir / "logs" / "admission").is_dir()
    assert (camp_dir / "workload").is_dir()

    # 2. Verify runtime-config.json
    rt_cfg_p = camp_dir / "manifest" / "runtime-config.json"
    assert rt_cfg_p.is_file()
    rt_cfg = json.loads(rt_cfg_p.read_text(encoding="utf-8"))
    assert rt_cfg["schema_version"] == "paper1-nvidia-runtime-config-v1"
    assert rt_cfg["campaign_id"] == cid
    assert rt_cfg["prepared_assets_receipt"] == str(receipt_file.resolve())
    assert rt_cfg["workload_dir"] == str(camp_dir / "workload")
    assert rt_cfg["warmup_schedule_dir"] == str(camp_dir / "workload")
    assert rt_cfg["skeletons_path"] == "manifest/skeletons.json"
    assert rt_cfg["source_manifests_path"] == "manifest/source-manifests.json"
    assert rt_cfg["admission_log_dir"] == str(camp_dir / "logs" / "admission")
    assert rt_cfg["single_gpu_lifecycle"] is True

    # 3. Verify source-manifests.json matches actual disk file SHA-256 digests
    sm_p = camp_dir / "manifest" / "source-manifests.json"
    assert sm_p.is_file()
    sm = json.loads(sm_p.read_text(encoding="utf-8"))
    assert sm["schema_version"] == "paper1-nvidia-source-manifests-v1"
    expected_ver_sha = hashlib.sha256((src_a / "vllm" / "version.py").read_bytes()).hexdigest()
    expected_patch_sha = hashlib.sha256((src_b / "vllm" / "admission.patch").read_bytes()).hexdigest()
    assert sm["a_source_manifest"] == {"vllm/version.py": expected_ver_sha}
    assert sm["b_source_manifest"] == {
        "vllm/version.py": expected_ver_sha,
        "vllm/admission.patch": expected_patch_sha,
    }
    assert sm["b_source_manifest"] == sm["c_source_manifest"]
    assert sm["a_source_manifest"] != sm["b_source_manifest"]

    # 3b. Verify init-campaign without source inputs NEVER fabricates source-manifests.json and blocks qualification
    cid_no_src = "test-camp-no-sources"
    ret_no_src = mod.main(
        [
            "init-campaign",
            "--campaign",
            cid_no_src,
            "--root",
            str(campaign_root),
            "--workload-root",
            str(wl_src),
            "--receipt",
            str(receipt_file),
        ]
    )
    assert ret_no_src == 0
    camp_no_src = campaign_root / cid_no_src
    assert not (camp_no_src / "manifest" / "source-manifests.json").exists()
    from paper1.nvidia_commands import _resolve_source_manifests_from_cfg

    rt_no_src = json.loads((camp_no_src / "manifest" / "runtime-config.json").read_text(encoding="utf-8"))
    with pytest.raises(ValueError, match="missing a_source_manifest"):
        _resolve_source_manifests_from_cfg(rt_no_src, camp_no_src)

    # 4. Verify skeletons.json
    sk_p = camp_dir / "manifest" / "skeletons.json"
    assert sk_p.is_file()
    skels = json.loads(sk_p.read_text(encoding="utf-8"))
    assert len(skels) == 1
    sk = skels[0]
    assert (
        sk["run_id"]
        == "nvidia-campaign-v1-main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed11"
    )
    assert sk["unit_arrival_offsets_s"] == [0.5, 1.25]
    expected_sha = hashlib.sha256(json.dumps([0.5, 1.25]).encode()).hexdigest()
    assert sk["skeleton_sha256"] == expected_sha


def test_init_campaign_fails_closed_missing_workload_root(
    tmp_path: Path, helper_module
) -> None:
    """Missing workload root must fail closed with exit code 2."""
    mod = helper_module
    ret = mod.main(
        [
            "init-campaign",
            "--campaign",
            "test-camp-missing-wl",
            "--root",
            str(tmp_path / "campaigns"),
            "--workload-root",
            str(tmp_path / "non-existent-workload-root"),
        ]
    )
    assert ret == 2


def test_init_campaign_fails_closed_invalid_campaign_id(
    tmp_path: Path, helper_module
) -> None:
    """Invalid campaign IDs (e.g. path traversal, special characters) must fail closed."""
    mod = helper_module
    wl_src = tmp_path / "wl"
    wl_src.mkdir()
    for bad_cid in ("../bad", "camp/sub", "campaign with spaces", "camp@1"):
        ret = mod.main(
            [
                "init-campaign",
                "--campaign",
                bad_cid,
                "--root",
                str(tmp_path / "campaigns"),
                "--workload-root",
                str(wl_src),
            ]
        )
        assert ret == 2, f"Campaign ID {bad_cid!r} must be rejected"


def test_init_campaign_fails_closed_corrupted_source_manifests(
    tmp_path: Path, helper_module
) -> None:
    """Providing a corrupted source-manifests file must fail closed."""
    mod = helper_module
    wl_src = tmp_path / "wl"
    wl_src.mkdir()
    corrupt_sm = tmp_path / "corrupt-source-manifests.json"
    corrupt_sm.write_text("{invalid_json: true", encoding="utf-8")

    ret = mod.main(
        [
            "init-campaign",
            "--campaign",
            "test-camp-corrupt-sm",
            "--root",
            str(tmp_path / "campaigns"),
            "--workload-root",
            str(wl_src),
            "--source-manifests",
            str(corrupt_sm),
        ]
    )
    assert ret == 2


def test_init_campaign_corrupted_skeleton_lines_handled_cleanly(
    tmp_path: Path, helper_module
) -> None:
    """Corrupted lines in measurement-open-skeleton.jsonl are handled safely."""
    mod = helper_module
    wl_src = tmp_path / "wl_corrupt"
    wl_src.mkdir()
    sk_file = wl_src / "measurement-open-skeleton.jsonl"
    sk_file.write_text(
        "invalid json line\n"
        '{"run_id": "valid-run-01", "integrated_intensity_draw": 1.0}\n'
        "{broken\n",
        encoding="utf-8",
    )

    campaign_root = tmp_path / "campaigns"
    cid = "test-camp-corrupt-skel"
    ret = mod.main(
        [
            "init-campaign",
            "--campaign",
            cid,
            "--root",
            str(campaign_root),
            "--workload-root",
            str(wl_src),
        ]
    )
    assert ret == 0
    # Because JSON decode error occurred, _parse_skeletons_from_jsonl safely returns empty list []
    sk_p = campaign_root / cid / "manifest" / "skeletons.json"
    assert sk_p.is_file()
    assert json.loads(sk_p.read_text(encoding="utf-8")) == []


def test_init_campaign_idempotence(tmp_path: Path, helper_module) -> None:
    """Running init-campaign multiple times on the same path must be idempotent and deterministic."""
    mod = helper_module
    campaign_root = tmp_path / "campaigns"
    cid = "test-camp-idempotence"
    wl_src = tmp_path / "wl"
    wl_src.mkdir()
    (wl_src / "workloads").mkdir()
    sk_file = wl_src / "workloads" / "measurement-open-skeleton.jsonl"
    sk_file.write_text(
        json.dumps(
            {
                "run_id": "test-run-01",
                "phase": "measurement",
                "integrated_intensity_draw": 0.5,
            }
        )
        + "\n",
        encoding="utf-8",
    )

    args = [
        "init-campaign",
        "--campaign",
        cid,
        "--root",
        str(campaign_root),
        "--workload-root",
        str(wl_src),
    ]

    ret1 = mod.main(args)
    assert ret1 == 0
    rt1 = (campaign_root / cid / "manifest" / "runtime-config.json").read_text(
        encoding="utf-8"
    )

    # Re-run
    ret2 = mod.main(args)
    assert ret2 == 0
    rt2 = (campaign_root / cid / "manifest" / "runtime-config.json").read_text(
        encoding="utf-8"
    )

    assert rt1 == rt2
