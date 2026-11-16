"""The five serving flags are checked in two places (decision V5-c of 2026-11-16):

- at build time statically, on the two files of the installed vllm package that define them,
  pinned by SHA-256 (``vllm serve --help`` cannot run in a build: the CUDA platform needs
  ``libcuda.so.1``, which only a GPU driver provides at run time);
- on the GPU host, where ``preflight`` reads the real CLI help and a missing flag refuses the
  campaign.

``--enable-per-request-metrics`` is an upstream vLLM flag (``FrontendArgs`` in
``vllm/entrypoints/openai/cli_args.py``); the admission patch touches only
``vllm/v1/core/sched/scheduler.py`` and ``vllm/v1/request.py`` and adds no flag.
"""

from __future__ import annotations

from pathlib import Path

import paper1.nvidia_qualification as qual
from paper1.nvidia_qualification import capture_runtime, check_runtime
from paper1.nvidia_release import (
    PINNED_PATCH_RELPATH,
    PINNED_VLLM_FLAG_DEFINITION_FILES,
    REQUIRED_VLLM_CLI_FLAGS,
    verify_dockerfile_contract,
)
from tests.test_nvidia_qualification import release_fixture

ROOT = Path(__file__).resolve().parents[1]
DOCKERFILE = ROOT / "environment" / "nvidia" / "Dockerfile"
ALL_FLAGS_HELP = "usage: vllm serve " + " ".join(REQUIRED_VLLM_CLI_FLAGS)
BASE_OUTPUTS = {
    "uname -s": "Linux",
    "uname -m": "x86_64",
    "nvidia-smi": (
        "driver_version=550.54.15\ngpu_count=1\ngpu_name=NVIDIA A100-SXM4-80GB\n"
        "gpu_uuid=GPU-1\nmemory_total_mib=81920\nmig_mode=Disabled\n"
    ),
    "serving-config": "vllm serve --max-model-len 8192",
}


def test_dockerfile_checks_flags_statically_and_never_runs_the_cli(tmp_path: Path) -> None:
    text = DOCKERFILE.read_text(encoding="utf-8")
    ok, errors = verify_dockerfile_contract(DOCKERFILE)
    assert ok, errors
    assert "-m vllm.entrypoints.cli.main" not in text
    for flag in REQUIRED_VLLM_CLI_FLAGS:
        assert f'"{flag}": ("vllm/' in text, flag
    assert set(PINNED_VLLM_FLAG_DEFINITION_FILES) == {
        "vllm/engine/arg_utils.py", "vllm/entrypoints/openai/cli_args.py"
    }
    cases = {
        "DOCKERFILE_RUNS_VLLM_CLI_HELP_AT_BUILD_TIME": text
        + '\nRUN help_out="$(python -m vllm.entrypoints.cli.main serve --help=all)"\n',
        "DOCKERFILE_MISSING_PINNED_FLAG_DEFINITION_FILE:vllm/engine/arg_utils.py": text.replace(
            PINNED_VLLM_FLAG_DEFINITION_FILES["vllm/engine/arg_utils.py"], "0" * 64
        ),
    }
    for expected, body in cases.items():
        altered = tmp_path / expected.replace("/", "_").replace(":", "_")
        altered.write_text(body, encoding="utf-8")
        ok, errors = verify_dockerfile_contract(altered)
        assert not ok and expected in errors, expected


def test_the_admission_patch_adds_no_cli_flag() -> None:
    patch_text = (ROOT / PINNED_PATCH_RELPATH).read_text(encoding="utf-8")
    assert "per_request" not in patch_text and "add_argument" not in patch_text
    targets = [line[6:] for line in patch_text.splitlines() if line.startswith("+++ b/")]
    assert targets == ["vllm/v1/core/sched/scheduler.py", "vllm/v1/request.py"]


def _system_capture(monkeypatch, help_text: str):
    outputs = {**BASE_OUTPUTS, "vllm --help=all": help_text}
    monkeypatch.setattr(qual, "make_system_probe_runner", lambda **_kw: lambda cmd: outputs.get(cmd, ""))
    return capture_runtime()


def test_preflight_on_the_host_refuses_when_the_cli_lacks_a_required_flag(monkeypatch) -> None:
    present = _system_capture(monkeypatch, ALL_FLAGS_HELP)
    assert present.probe_status["vllm_cli_flags"] == "ok"
    assert not [e for e in present.probe_errors if e.startswith("VLLM_CLI_REQUIRED_FLAGS_MISSING")]

    partial = ALL_FLAGS_HELP.replace("--enable-per-request-metrics", "").replace("--scheduling-policy", "")
    lacking = _system_capture(monkeypatch, partial)
    assert lacking.probe_status["vllm_cli_flags"] == "error"
    code = "VLLM_CLI_REQUIRED_FLAGS_MISSING:--scheduling-policy,--enable-per-request-metrics"
    assert code in lacking.probe_errors
    report = check_runtime(release_fixture(), lacking)
    assert report.preflight_ok is False and code in report.errors

    # no help at all (the CLI did not start): every flag is missing, preflight fails
    silent = _system_capture(monkeypatch, "")
    assert silent.probe_status["vllm_cli_flags"] == "error"
    assert check_runtime(release_fixture(), silent).preflight_ok is False


def test_an_injected_probe_runner_keeps_its_previous_behaviour() -> None:
    """Unit tests inject a runner with a short help text; the flag check applies to real host
    inspection only (no ``probe_runner``), so those tests and their evidence are unchanged."""
    outputs = {**BASE_OUTPUTS, "vllm --help=all": "vLLM CLI help v0.25.0"}
    evidence = capture_runtime(probe_runner=lambda cmd: outputs.get(cmd, ""))
    assert "vllm_cli_flags" not in evidence.probe_status
    assert not [e for e in evidence.probe_errors if e.startswith("VLLM_CLI_REQUIRED_FLAGS_MISSING")]
