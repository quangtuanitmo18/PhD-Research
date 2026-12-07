"""Config-digest note option A' (signed 2026-12-07), §6.1-§6.4: the pure rules.

Two signed contract digests from the release descriptor, the closed stable / per-capture field
lists of the preflight payload, the same-host rule with R4.12 host evidence, and the per-campaign
namespace of the capacity raw-file inventory. The command-level tests (three fixture campaigns)
are in ``tests/test_nvidia_v4_three_campaign_freeze.py``.
"""

from __future__ import annotations

import copy

import pytest

from paper1 import nvidia_v4_calibration_provenance as prov
from paper1.nvidia_calibration import host_identity_evidence
from paper1.nvidia_release import compute_build_code_sha256

DEV, DEV_3B = "nvidia-campaign-v4-dev", "nvidia-campaign-v4-dev-3b"
V4_IDS = (DEV, DEV_3B, "nvidia-campaign-v4-final", "nvidia-campaign-v4-main", "nvidia-campaign-v4-pilot")


def _release(**overrides: str) -> dict:
    digests = {f"configs/{cid}.toml": format(i + 1, "x") * 64 for i, cid in enumerate(V4_IDS)}
    digests["tracked.txt"] = "e" * 64
    phase = {
        cid: {"campaign_id": cid, "contract_path": f"configs/{cid}.toml",
              "contract_sha256": digests[f"configs/{cid}.toml"], "schema_version": "1.3.0"}
        for cid in V4_IDS
    }
    for cid, sha in overrides.items():
        phase[cid.replace("_", "-")]["contract_sha256"] = sha
    return {"file_digests": digests, "phase_campaigns_v4": phase}


def _source(release: dict) -> str:
    return compute_build_code_sha256(release["file_digests"])


def test_two_signed_digests_come_from_phase_campaigns_v4() -> None:
    rel = _release()
    got = prov.v4_calibration_config_digests(rel, source_sha256=_source(rel))
    assert got == {"main7b": "1" * 64, "external3b": "2" * 64}


def test_release_of_another_source_is_refused() -> None:
    rel = _release()
    with pytest.raises(ValueError, match="build_code_sha256"):
        prov.v4_calibration_config_digests(rel, source_sha256="0" * 64)


def test_entry_disagreeing_with_file_digests_is_refused() -> None:
    rel = _release(nvidia_campaign_v4_dev="9" * 64)
    with pytest.raises(ValueError, match="file_digests"):
        prov.v4_calibration_config_digests(rel, source_sha256=_source(rel))


def test_missing_phase_campaigns_v4_is_refused() -> None:
    rel = _release()
    del rel["phase_campaigns_v4"]
    with pytest.raises(ValueError, match="phase_campaigns_v4"):
        prov.v4_calibration_config_digests(rel, source_sha256=_source(rel))


def test_the_field_lists_are_the_28_payload_keys_of_the_note() -> None:
    assert len(prov.PREFLIGHT_STABLE_FIELDS) == 21
    assert len(prov.PREFLIGHT_PER_CAPTURE_FIELDS) == 7
    assert not prov.PREFLIGHT_STABLE_FIELDS & prov.PREFLIGHT_PER_CAPTURE_FIELDS


def _payload(**changes: object) -> dict:
    base = {
        "schema_version": "paper1-nvidia-preflight-v2", "captured_on_gpu_host": True, "gpu_health_checked": True,
        "release_id": "rel", "image_digest": "sha256:" + "a" * 64, "gpu_count": 1, "gpu_name": "A100",
        "gpu_uuid": "GPU-1", "gpu_total_memory_mib": 81920, "mig_mode": "Disabled", "driver_version": "550",
        "cuda_runtime_version": "12.4", "torch_version": "2.6.0", "vllm_version": "0.25.0",
        "harness_python_version": "3.12.9", "vllm_cli_help_sha256": "3" * 64,
        "effective_serving_config_sha256": "4" * 64, "observed_model_revisions": {"main7b": "r7", "external3b": "r3"},
        "vcpu_count": 16, "ram_total_gb": 128.0,
        "host_cpu": {"cpu_model_name": "EPYC", "cpu_sockets": 2, "kernel_release": "6.8"},
        "workspace_free_disk_gb": 200.0, "listening_ports": [22], "listening_sockets": [], "foreign_gpu_pids": [],
        "gpu_temperature_c": 40.0, "nvidia_smi_sha256": "2" * 64, "sanitized_log_sha256": "5" * 64,
    }
    base.update(changes)
    return base


def _three(**final_changes: object) -> dict:
    return {
        DEV: _payload(),
        DEV_3B: _payload(gpu_temperature_c=51.0, sanitized_log_sha256="6" * 64, workspace_free_disk_gb=150.0),
        "nvidia-campaign-v4-final": _payload(**final_changes),
    }


def test_per_capture_fields_are_ignored() -> None:
    res = prov.compare_preflight_stable_fields(_three(listening_ports=[22, 8000], nvidia_smi_sha256="7" * 64))
    assert res.differing == ()
    assert res.host_change is False


@pytest.mark.parametrize(
    "field,value",
    [("image_digest", "sha256:" + "b" * 64), ("vllm_version", "0.26.0"),
     ("effective_serving_config_sha256", "8" * 64), ("release_id", "other")],
)
def test_a_changed_stable_field_refuses(field: str, value: object) -> None:
    with pytest.raises(ValueError, match=field):
        prov.compare_preflight_stable_fields(_three(**{field: value}))


@pytest.mark.parametrize("field,value", [("gpu_uuid", "GPU-2"), ("host_cpu", {"cpu_model_name": "Xeon"})])
def test_a_host_field_difference_is_a_host_change(field: str, value: object) -> None:
    res = prov.compare_preflight_stable_fields(_three(**{field: value}))
    assert res.differing == (field,)
    assert res.host_change is True


def test_a_payload_field_in_neither_list_refuses() -> None:
    with pytest.raises(ValueError, match="new_probe_field"):
        prov.compare_preflight_stable_fields(_three(new_probe_field=1))


def test_a_missing_host_cpu_refuses() -> None:
    three = _three()
    del three[DEV_3B]["host_cpu"]
    with pytest.raises(ValueError, match="host_cpu"):
        prov.compare_preflight_stable_fields(three)


def test_host_records_pass_only_two_recomputed_records_that_allow_final() -> None:
    caps = {"main7b": 10.0, "external3b": 16.0}
    good = {"main7b": host_identity_evidence("main7b", 10.0, 10.2),
            "external3b": host_identity_evidence("external3b", 16.0, 15.6)}
    assert prov.verify_host_identity_records(good, frozen_lambda_caps=caps) == good

    with pytest.raises(ValueError, match="external3b"):
        prov.verify_host_identity_records({"main7b": good["main7b"]}, frozen_lambda_caps=caps)
    with pytest.raises(ValueError, match="final_may_start"):
        prov.verify_host_identity_records(
            {**good, "main7b": host_identity_evidence("main7b", 10.0, 12.0)}, frozen_lambda_caps=caps
        )
    with pytest.raises(ValueError, match="frozen"):
        prov.verify_host_identity_records(
            {**good, "main7b": host_identity_evidence("main7b", 9.0, 9.1)}, frozen_lambda_caps=caps
        )
    forged = copy.deepcopy(good)
    forged["external3b"]["relative_difference"] = 0.0
    with pytest.raises(ValueError, match="recompute"):
        prov.verify_host_identity_records(forged, frozen_lambda_caps=caps)


def test_inventory_is_namespaced_by_the_source_campaign() -> None:
    inv = {"qualification/overhead.json": "6" * 64}
    assert prov.namespaced_capacity_inventory("main7b", inv) == {f"{DEV}/qualification/overhead.json": "6" * 64}
    assert prov.namespaced_capacity_inventory("external3b", inv) == {
        f"{DEV_3B}/qualification/overhead.json": "6" * 64
    }
