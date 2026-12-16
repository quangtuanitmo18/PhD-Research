"""Batch plan (iii) R1 (reviewer requirement (b)): the T3 fake hardware varies per campaign.

The per-capture probe answers of the T3 preflight seam (GPU temperature in the fake ``nvidia-smi``, free disk, the
log tail) are derived from the campaign id and the capture count, so the preflights of DEV, DEV-3B, FINAL, the
replacement and the top-up have different ``runtime_sha256`` (the preflight ``evidence_sha256``) on one host, while
the STABLE fields of the config-digest note (option A', §6.2) stay equal and the A' comparison passes. A changed
stable field still refuses. Values are synthetic test answers, not hardware evidence (guardrail 8).
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest

from paper1.nvidia_calibration import compare_preflight_stable_fields
from paper1.nvidia_evidence import preflight_report_payload
from paper1.nvidia_qualification import ReleaseExpectation, capture_runtime, check_runtime
from tests.t3_fake_vllm import mac_probes as mp
from tests.t3_fake_vllm import preflight_seam as seam

DEV, DEV_3B, FINAL = "nvidia-campaign-v4-dev", "nvidia-campaign-v4-dev-3b", "nvidia-campaign-v4-final"
REPLACEMENT, TOPUP = "nvidia-campaign-v4-dev-replacement", "nvidia-campaign-v4-dev-topup"
CAMPAIGNS = (DEV, DEV_3B, FINAL, REPLACEMENT, TOPUP)
HOST_CPU = {"cpu_model_name": "T3 fake EPYC", "cpu_sockets": 2, "cpu_physical_cores": 64, "cpu_logical_cpus": 128,
            "kernel_release": "6.8.0-t3", "error": None}
REVISIONS = {"main7b": "r7", "external3b": "r3"}


def _stub(cmd: str) -> str:
    """The probes the seam leaves to the real runner, answered the same for every capture (stable)."""
    return ""


def _payload(answers: dict[str, str]) -> tuple[str, dict]:
    """(runtime_sha256, preflight payload) from the seam's answers, through the production capture and check."""
    ev = capture_runtime(probe_runner=mp.mac_probe_runner(_stub, answers, mp.VLLM_HELP))
    # probes the stub cannot answer: filled with one fixed value for every capture (stable fields)
    ev = dataclasses.replace(ev, harness_python_version="3.12.9", observed_model_revisions=dict(REVISIONS),
                             effective_serving_config_sha256="4" * 64, host_cpu=dict(HOST_CPU), probe_errors=(),
                             probe_status={k: "ok" for k in ev.probe_status})
    rel = ReleaseExpectation(image_digest=ev.image_digest, base_image_digest=ev.base_image_digest,
                             built_image_digest=ev.built_image_digest, vllm_version="0.25.0",
                             model_revisions=dict(REVISIONS))
    report = check_runtime(rel, ev)
    assert report.preflight_ok, report.errors
    return str(report.evidence_sha256), preflight_report_payload(report)


def test_per_capture_answers_depend_on_campaign_and_capture_only():
    a = mp.per_capture_answers(DEV, 1)
    assert a == mp.per_capture_answers(DEV, 1)  # deterministic
    assert set(a) == set(mp.PER_CAPTURE_PROBES)
    assert a != mp.per_capture_answers(DEV, 2) and a != mp.per_capture_answers(FINAL, 1)
    for cid in CAMPAIGNS:
        for capture in (1, 2, 3):
            ans = mp.per_capture_answers(cid, capture)
            assert 100.0 < float(ans["free_disk_gb"]) <= 200.0  # above the release minimum (100 GB)
            temp = [ln for ln in ans["nvidia-smi"].splitlines() if ln.startswith("temperature_c=")]
            assert len(temp) == 1 and 25.0 <= float(temp[0].split("=")[1]) <= 60.0
            # nvidia-smi differs from the constant one in the temperature line only (stable GPU fields unchanged)
            assert [ln for ln in ans["nvidia-smi"].splitlines() if not ln.startswith("temperature_c=")] == [
                ln for ln in mp.NVIDIA_SMI.splitlines() if not ln.startswith("temperature_c=")]
            assert cid in ans["logs"] and ans["logs"] == ans["log-excerpt"]


def test_five_campaigns_have_different_runtime_sha256_and_pass_a_prime():
    shas, payloads = {}, {}
    for cid in CAMPAIGNS:
        shas[cid], payloads[cid] = _payload(mp.faked_answers(mp.IMAGE_IDENTITY, campaign_id=cid, capture=1))
    assert len(set(shas.values())) == len(CAMPAIGNS)
    for cid in CAMPAIGNS:  # every per-capture field the seam varies differs from DEV's
        if cid != DEV:
            for field in ("gpu_temperature_c", "nvidia_smi_sha256", "sanitized_log_sha256", "workspace_free_disk_gb"):
                assert payloads[cid][field] != payloads[DEV][field], (cid, field)
    comparison = compare_preflight_stable_fields(payloads)  # A': stable fields equal, per-capture ignored
    assert comparison.differing == () and comparison.host_change is False
    # a second capture of the same campaign (a preflight rerun) differs too
    assert _payload(mp.faked_answers(mp.IMAGE_IDENTITY, campaign_id=DEV, capture=2))[0] != shas[DEV]


def test_without_a_campaign_the_answers_are_the_old_constants():
    old = mp.faked_answers(mp.IMAGE_IDENTITY)
    assert old["nvidia-smi"] == mp.NVIDIA_SMI and old["free_disk_gb"] == "190.0" and "logs" not in old


@pytest.mark.parametrize(("probe", "value"), [("vcpu", "26"), ("driver_version", "595.112.08"),
                                              ("torch", "2.9.1+cu129")])
def test_a_changed_stable_field_refuses(probe, value):
    good = {cid: _payload(mp.faked_answers(mp.IMAGE_IDENTITY, campaign_id=cid, capture=1))[1]
            for cid in (DEV, DEV_3B)}
    bad = {**mp.faked_answers(mp.IMAGE_IDENTITY, campaign_id=FINAL, capture=1), probe: value}
    if probe == "driver_version":
        bad["driver"] = value
        bad["nvidia-smi"] = bad["nvidia-smi"].replace("driver_version=595.112.07", f"driver_version={value}")
    with pytest.raises(ValueError, match="stable preflight field"):
        compare_preflight_stable_fields({**good, FINAL: _payload(bad)[1]})


def test_linux_answers_vary_per_campaign_and_keep_vcpu_ram(monkeypatch, tmp_path):
    monkeypatch.setenv(seam.LOCAL_FAKE_HARDWARE_ENV, "1")
    for k in seam.POD_MARKERS:
        monkeypatch.delenv(k, raising=False)
    (tmp_path / "environ").write_bytes(b"PATH=/usr/bin\0")
    marker = tmp_path / "marker"
    marker.write_text("local\n", encoding="utf-8")
    dev = seam.linux_answers(tmp_path / "environ", marker, campaign_id=DEV, capture=1)
    final = seam.linux_answers(tmp_path / "environ", marker, campaign_id=FINAL, capture=1)
    for k in ("vcpu", "ram_gb"):
        assert dev[k] == final[k] == seam.LOCAL_FAKE_HARDWARE[k]
    for k in ("free_disk_gb", "nvidia-smi", "logs"):
        assert dev[k] != final[k]
    # switch off: free disk stays real (not answered); temperature and log tail still vary per campaign
    monkeypatch.delenv(seam.LOCAL_FAKE_HARDWARE_ENV)
    off = seam.linux_answers(tmp_path / "environ", marker, campaign_id=DEV, capture=1)
    assert "free_disk_gb" not in off and off["nvidia-smi"] == dev["nvidia-smi"] and off["logs"] == dev["logs"]
    # no campaign: unchanged from before R1
    assert seam.linux_answers(tmp_path / "environ", marker)["nvidia-smi"] == mp.NVIDIA_SMI


def test_capture_count_is_per_campaign_and_persists_across_processes(tmp_path):
    assert seam.next_capture(tmp_path, DEV) == 1
    assert seam.next_capture(tmp_path, FINAL) == 1
    assert seam.next_capture(tmp_path, DEV) == 2
    rows = [json.loads(x) for x in (tmp_path / seam.CAPTURE_LOG_NAME).read_text().splitlines()]
    assert [r["campaign_id"] for r in rows] == [DEV, FINAL, DEV]


def test_the_rehearsal_seam_uses_the_campaign(monkeypatch, tmp_path):
    """``preflight-seam`` of the rehearsal driver answers with the campaign's per-capture values."""
    from tests.t3_fake_vllm import rehearsal_three_campaigns as rh

    seen = {}
    monkeypatch.setenv("FAKE_VLLM_RECORD_DIR", str(tmp_path))
    monkeypatch.setattr(rh.platform, "system", lambda: "Darwin")

    def fake_campaign_main(argv):
        import paper1.nvidia_qualification as q

        run = q.make_system_probe_runner()
        seen["smi"], seen["logs"], seen["argv"] = run("nvidia-smi"), run("logs"), argv
        return 0

    import paper1.nvidia_commands as cmds
    import paper1.nvidia_qualification as q

    monkeypatch.setattr(cmds, "campaign_main", fake_campaign_main)
    monkeypatch.setattr(q, "make_system_probe_runner", q.make_system_probe_runner)  # restored after the test
    assert rh.preflight_seam_main([str(tmp_path / "root"), str(tmp_path / "release.json"), FINAL]) == 0
    assert seen["smi"] == mp.per_capture_answers(FINAL, 1)["nvidia-smi"]
    assert seen["logs"] == mp.per_capture_answers(FINAL, 1)["logs"]
    assert seam.next_capture(Path(tmp_path), FINAL) == 2


def test_the_rehearsal_seam_on_linux_leaves_the_image_identity_to_the_real_probe(monkeypatch, tmp_path):
    """Container dry-run 2026-12-16: in the image under test (and on the T9 pod) the receipt at
    ``/workspace/release-build-receipt.json`` names that image, so a faked identity (``mac_probes.IMAGE_IDENTITY``,
    the 2d digest) refused ``CONTAINER_RUNTIME_IDENTITY_MISMATCH``. On Linux the seam answers no identity probe."""
    import paper1.nvidia_commands as cmds
    import paper1.nvidia_qualification as q
    from tests.t3_fake_vllm import rehearsal_three_campaigns as rh

    seen = {}
    monkeypatch.setenv("FAKE_VLLM_RECORD_DIR", str(tmp_path))
    monkeypatch.delenv(seam.LOCAL_FAKE_HARDWARE_ENV, raising=False)
    monkeypatch.setattr(rh.platform, "system", lambda: "Linux")
    monkeypatch.setattr(q, "make_system_probe_runner", lambda **kw: (lambda cmd: f"REAL:{cmd}"))

    def fake_campaign_main(argv):
        run = q.make_system_probe_runner()
        seen.update({k: run(k) for k in (*mp.IMAGE_IDENTITY, "nvidia-smi")})
        return 0

    monkeypatch.setattr(cmds, "campaign_main", fake_campaign_main)
    assert rh.preflight_seam_main([str(tmp_path / "root"), str(tmp_path / "release.json"), FINAL]) == 0
    assert {k: seen[k] for k in mp.IMAGE_IDENTITY} == {k: f"REAL:{k}" for k in mp.IMAGE_IDENTITY}
    assert seen["nvidia-smi"] == mp.per_capture_answers(FINAL, 1)["nvidia-smi"]  # the GPU stays faked
