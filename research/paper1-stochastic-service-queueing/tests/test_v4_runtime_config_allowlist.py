"""A v4 production runtime-config carries only known keys (sweep of 2026-11-22).

The T2 regex guard missed a read pattern three times (a continued line, ``_cfg_lookup``, and in the
sweep: nested ``admission_config`` / ``hardware_overrides`` mappings, an ``rc`` alias and loop-variable
keys). ``validate_v4_runtime_config`` now refuses any key that init-campaign does not write and that
is not one of the classified optional keys, whatever pattern the code uses to read it. Preflight runs
the same check, because it reads the hardware keys.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from paper1 import nvidia_commands as cmds
from tests.test_nvidia_init_campaign_v4 import PILOT, _helper, _init, _v4_bundle
from tests.test_nvidia_pass2e_runtime_sources import _v4_runtime_config

# Keys the sweep found the code reading from the runtime-config with no refusal in v4. Values are
# what a divergent config could carry; each must now be refused.
ESCAPED = {
    "admission_config": {"max_num_seqs": 256, "parity_tolerance_ms": 1.0, "require_bc_source_identity": False},
    "hardware_expectations": {"min_driver_major": 535},
    "hardware_overrides": {"allow_h100": True, "allow_driver_535": True},
    "hardware_fingerprint": {"gpu": "H100"},
    "target_calibration_fingerprint": {"gpu": "H100"},
    "model_base_urls": {"main7b": "http://127.0.0.1:9000/v1"},
    "base_urls": {"main7b": "http://127.0.0.1:9000/v1"},
    "condition_urls": {"C": "http://127.0.0.1:9000/v1"},
    "a_source_manifest": {"core.py": "a" * 64},
    "b_source_manifest_path": "/tmp/b.json",
    "condition_a_source_dir": "/tmp/a-tree",
    "condition_c_source_dir": "/tmp/c-tree",
    "c_admission_log_path": "/tmp/c.jsonl",
    "c_admission_log_dir": "/tmp/logs",
    "b_admission_log_dir": "/tmp/logs",
    "admission_log_path": "/tmp/a.jsonl",
    "state_admission_log_path": "/tmp/s.jsonl",
    "c_admission_log_path_by_model": {"main7b": "/tmp/c.jsonl"},
    "admission_log_path_by_model": {"main7b": "/tmp/a.jsonl"},
    "workload_bundles": {},
    "workload_bundles_path": "/tmp/w.json",
    "asset_root": "/tmp/assets",
    "release_path": "/tmp/release.json",
    "calibration_amendment_receipt": "/tmp/r.json",
    "limits": {"request_timeout_s": 5.0},
}


@pytest.fixture(scope="module")
def initialized(tmp_path_factory):
    from tests.v4_installed_vllm_fixture import install_pinned_vllm_probe

    with pytest.MonkeyPatch.context() as mp:  # D5: init hashes the pinned installed vLLM (fixture)
        install_pinned_vllm_probe(mp)
        bundle, counts = _v4_bundle(tmp_path_factory.mktemp("allowlist"))
        _init(_helper(), bundle, counts, PILOT)
    camp = bundle / "campaigns" / PILOT
    return camp, json.loads((camp / "manifest" / "runtime-config.json").read_text(encoding="utf-8"))


def test_what_init_writes_passes_and_is_inside_the_allowlist(initialized) -> None:
    camp, cfg = initialized
    assert cfg["schema_version"] == "paper1-nvidia-runtime-config-v1"
    signed = set(cmds.signed_runtime_values(cmds._resolve_campaign_toml_and_config(camp, PILOT, rt_cfg=cfg)[0]))
    assert set(cfg) <= cmds.V4_INIT_WRITTEN_KEYS | signed, sorted(set(cfg) - cmds.V4_INIT_WRITTEN_KEYS - signed)
    cmds.validate_v4_runtime_config(cfg, camp)


def test_the_rehearsal_keys_are_allowed(initialized) -> None:
    camp, cfg = initialized
    cmds.validate_v4_runtime_config({**cfg, "rehearsal": True, "rehearsal_source_campaign_dir": str(camp)}, camp)


@pytest.mark.parametrize("key", sorted(ESCAPED))
def test_each_key_the_sweep_found_is_refused(tmp_path: Path, key: str) -> None:
    with pytest.raises(ValueError, match="RUNTIME_CONFIG_KEY_NOT_ALLOWED"):
        cmds.validate_v4_runtime_config(_v4_runtime_config(tmp_path, **{key: ESCAPED[key]}), tmp_path)


def test_an_unknown_key_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match=r"RUNTIME_CONFIG_KEY_NOT_ALLOWED: \['some_new_knob'\]"):
        cmds.validate_v4_runtime_config(_v4_runtime_config(tmp_path, some_new_knob=1), tmp_path)


def test_the_specific_reason_codes_keep_precedence(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="RUNTIME_CONFIG_DRAIN_OVERRIDE_REFUSED"):
        cmds.validate_v4_runtime_config(_v4_runtime_config(tmp_path, r0_drain_timeout_s=5.0), tmp_path)
    with pytest.raises(ValueError, match="RUNTIME_CONFIG_DIVERGES_FROM_SIGNED"):
        cmds.validate_v4_runtime_config(_v4_runtime_config(tmp_path, outstanding_cap=1024), tmp_path)


def test_preflight_runs_the_v4_check(initialized, capsys) -> None:
    camp, cfg = initialized
    path = camp / "manifest" / "runtime-config.json"
    original = path.read_text(encoding="utf-8")
    try:
        path.write_text(json.dumps({**cfg, "hardware_overrides": {"allow_h100": True}}), encoding="utf-8")
        release = Path(__file__).resolve().parents[1] / "environment" / "nvidia" / "release.json"
        rc = cmds.campaign_main(["preflight", "--campaign", PILOT, "--root", str(camp.parent), "--release", str(release)])
        err = capsys.readouterr().err
        assert rc == 2
        assert "PREFLIGHT_RUNTIME_CONFIG_REFUSED" in err or "PREFLIGHT_RELEASE" in err, err
        if "PREFLIGHT_RELEASE" in err:  # the bundle's release may not verify here; then check the order
            pytest.fail("the release check refused first; this test must reach the runtime-config check: " + err)
        assert "RUNTIME_CONFIG_KEY_NOT_ALLOWED: ['hardware_overrides']" in err
    finally:
        path.write_text(original, encoding="utf-8")


# Review of 7526678 (2026-11-22): GPU/driver-loosening environment variables are refused in a v4
# preflight, and every preflight record carries the PAPER1_* environment.
@pytest.mark.parametrize("var", list(cmds.V4_REFUSED_GPU_ENV))
def test_a_v4_preflight_refuses_gpu_loosening_environment(initialized, monkeypatch, capsys, var) -> None:
    camp, _cfg = initialized
    monkeypatch.setenv(var, "1")
    release = Path(__file__).resolve().parents[1] / "environment" / "nvidia" / "release.json"
    rc = cmds.campaign_main(["preflight", "--campaign", PILOT, "--root", str(camp.parent), "--release", str(release)])
    err = capsys.readouterr().err
    assert rc == 2 and "PREFLIGHT_V4_GPU_ENV_OVERRIDE" in err and var in err, err
    failure = json.loads((camp / "qualification" / cmds.PREFLIGHT_FAILURE_NAME).read_text(encoding="utf-8"))
    assert failure["reasons"] == ["PREFLIGHT_V4_GPU_ENV_OVERRIDE"]
    assert failure["paper1_environment"][var] == "1"


def test_a_non_v4_campaign_keeps_the_environment_overrides(initialized, tmp_path, monkeypatch, capsys) -> None:
    import shutil

    camp, cfg = initialized
    other = tmp_path / "campaigns" / "test-camp-01"
    shutil.copytree(camp, other)
    (other / "manifest" / "runtime-config.json").write_text(
        json.dumps({**cfg, "campaign_id": "test-camp-01"}), encoding="utf-8")
    monkeypatch.setenv("PAPER1_ALLOW_H100", "1")
    release = Path(__file__).resolve().parents[1] / "environment" / "nvidia" / "release.json"
    cmds.campaign_main(["preflight", "--campaign", "test-camp-01", "--root", str(other.parent), "--release", str(release)])
    assert "PREFLIGHT_V4_GPU_ENV_OVERRIDE" not in capsys.readouterr().err


def test_the_paper1_environment_record_masks_secret_names(monkeypatch) -> None:
    monkeypatch.setenv("PAPER1_RELEASE_ROOT", "/opt/paper1")
    monkeypatch.setenv("PAPER1_HF_TOKEN", "do-not-record")
    env = cmds.paper1_environment()
    assert env["PAPER1_RELEASE_ROOT"] == "/opt/paper1" and env["PAPER1_HF_TOKEN"] == "<masked>"
    assert all(k.startswith("PAPER1_") for k in env)


def test_the_ok_preflight_report_carries_the_environment() -> None:
    import inspect

    src = inspect.getsource(cmds._run_preflight_cmd)
    assert '"paper1_environment": paper1_environment()' in src


# Review of 30ed031 (2026-11-22): on the real CLI path a v4 runtime-config without schema v1 is
# refused; in-process callers (fixtures, with runtime_hooks) are not judged by this gate.
@pytest.mark.parametrize("cmd", ["preflight", "qualify", "estimate", "collect", "status", "export"])
def test_the_real_cli_refuses_a_v4_runtime_config_without_schema(initialized, tmp_path, cmd) -> None:
    import shutil
    import subprocess
    import sys

    camp, cfg = initialized
    root = tmp_path / "campaigns"
    shutil.copytree(camp, root / PILOT)
    (root / PILOT / "manifest" / "runtime-config.json").write_text(
        json.dumps({k: v for k, v in cfg.items() if k != "schema_version"}), encoding="utf-8")
    argv = {
        "preflight": ["--release", "x.json"], "qualify": ["--authorization", "a.json"],
        "estimate": ["--authorization", "a.json"], "collect": ["--manifest", "m.json"],
        "status": [], "export": ["--destination", str(tmp_path / "out")],
    }[cmd]
    code = (
        "import sys; from paper1 import nvidia_commands as c; "
        f"sys.exit(c.campaign_main({[cmd, '--campaign', PILOT, '--root', str(root), *argv]!r}))"
    )
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert proc.returncode == 2, proc.stderr[-2000:]
    assert f"{cmd} refused: RUNTIME_CONFIG_V4_SCHEMA_MISSING" in proc.stderr, proc.stderr[-2000:]


def test_in_process_callers_with_hooks_are_not_judged_by_the_schema_gate(initialized, tmp_path) -> None:
    import shutil

    camp, cfg = initialized
    root = tmp_path / "campaigns"
    shutil.copytree(camp, root / PILOT)
    (root / PILOT / "manifest" / "runtime-config.json").write_text(
        json.dumps({k: v for k, v in cfg.items() if k != "schema_version"}), encoding="utf-8")
    assert cmds._cli_v4_schema_gate("status", __import__("argparse").Namespace(campaign=PILOT, root=root)) == 2
    import inspect

    assert "if runtime_hooks is None:" in inspect.getsource(cmds.campaign_main)
