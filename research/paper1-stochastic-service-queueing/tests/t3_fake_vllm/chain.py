"""T3 stage 2: the rental-day chain on the Mac (init -> preflight -> stage -> sign -> qualify).

Every step runs the production command as an operator would, in its own process, with the
T3 harness venv (``~/paper1-builds/t3-harness-venv``, ``paper1`` installed editable from this
worktree). vLLM is the fake server (``PAPER1_UPSTREAM_PYTHON`` wrapper). The only seam is preflight's
system-probe runner on the Mac (``mac_probes``); qualify runs ``paper1ctl qualify`` with no hook.
The signature is a test signature, not the researcher's.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from tests.t3_fake_vllm import SERVER_PKG, WRAPPER

CAMPAIGN_ID = "nvidia-campaign-v4-pilot"
HARNESS_VENV = Path(os.environ.get("T3_HARNESS_VENV", str(Path.home() / "paper1-builds" / "t3-harness-venv")))
ASSETS_RECEIPT = Path(os.environ.get(
    "T3_ASSETS_RECEIPT", str(Path.home() / "paper1-builds" / "assets-qwen2.5-v1" / "prepared-assets-receipt.json")))
PROJECT = Path(__file__).resolve().parents[2]
PREPARE = PROJECT / "environment" / "nvidia" / "prepare-operator-inputs.py"
RELEASE = PROJECT / "environment" / "nvidia" / "release.json"
WORKLOAD_ROOT = PROJECT / "environment" / "nvidia" / "release-assets-v2"
HOURLY_RATE_USD = 2.19

# Fake engine service time for the chain (signed qualify gate unchanged: C/B upper < 1.05). The
# defaults of the server (5 ms + 0.2 ms/token) make a burst-32 makespan a few hundred ms, where the
# admission patch's fixed per-request cost and Mac scheduling jitter are a large share; a longer
# service time is closer to the A100 (seconds per request) and keeps C/B well below the gate.
SERVICE_TIME_ENV = {"FAKE_VLLM_BASE_MS": "20", "FAKE_VLLM_PER_TOKEN_MS": "1"}


def missing_prerequisites() -> list[str]:
    missing = []
    if not (HARNESS_VENV / "bin" / "paper1ctl").is_file():
        missing.append(f"T3 harness venv with paper1ctl at {HARNESS_VENV}")
    if not ASSETS_RECEIPT.is_file():
        missing.append(f"prepared assets receipt (real weights) at {ASSETS_RECEIPT}")
    return missing


def chain_env(scratch: Path, extra: dict[str, str] | None = None, installed_tree: Path | None = None) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("FAKE_VLLM_", "PAPER1_"))}
    env.pop("PYTHONPATH", None)  # paper1 comes from the venv's editable install, nothing else
    env.update({
        "PYTHONDONTWRITEBYTECODE": "1",
        "PAPER1_UPSTREAM_PYTHON": str(WRAPPER),
        "FAKE_VLLM_REAL_PYTHON": str(HARNESS_VENV / "bin" / "python"),
        "FAKE_VLLM_INSTALLED_TREE": str(installed_tree or scratch / "installed-vllm"),
        "FAKE_VLLM_SERVER_PKG": str(SERVER_PKG),
        "FAKE_VLLM_RECORD_DIR": str(scratch / "record"),
        "FAKE_VLLM_WRAPPER_LOG": str(scratch / "record" / "wrapper-calls.jsonl"),
        **SERVICE_TIME_ENV,
    })
    env.update(extra or {})
    return env


def _run(argv: list[str], env: dict[str, str], log: Path, timeout: float) -> subprocess.CompletedProcess:
    proc = subprocess.run(argv, cwd=PROJECT, env=env, capture_output=True, text=True, timeout=timeout, check=False)
    log.write_text(f"$ {' '.join(argv)}\nrc={proc.returncode}\n--- stdout\n{proc.stdout}\n--- stderr\n{proc.stderr}",
                   encoding="utf-8")
    return proc


def prepare_scratch(scratch: Path, *, build_tree: bool = True) -> Path:
    (scratch / "record").mkdir(parents=True, exist_ok=True)
    (scratch / "logs").mkdir(parents=True, exist_ok=True)
    if build_tree:  # needs pytest importable (the patch helper lives in a test module)
        from tests.t3_fake_vllm import build_fake_installed_tree

        build_fake_installed_tree(scratch / "installed-vllm")
    root = scratch / "campaigns"
    root.mkdir(parents=True, exist_ok=True)
    return root


def run_init(root: Path, env: dict[str, str], logs: Path) -> subprocess.CompletedProcess:
    py = str(HARNESS_VENV / "bin" / "python")
    return _run([py, str(PREPARE), "init-campaign", "--campaign", CAMPAIGN_ID, "--root", str(root),
                 "--workload-root", str(WORKLOAD_ROOT), "--release", str(RELEASE), "--receipt", str(ASSETS_RECEIPT)],
                env, logs / "init.log", 600)


def run_preflight(root: Path, env: dict[str, str], logs: Path) -> subprocess.CompletedProcess:
    py = str(HARNESS_VENV / "bin" / "python")
    return _run([py, "-m", "tests.t3_fake_vllm.mac_preflight", str(root), str(RELEASE)],
                {**env, "PYTHONPATH": str(PROJECT)}, logs / "preflight.log", 600)


def stage_install_sign(root: Path, env: dict[str, str], logs: Path, tag: str = "qualify") -> Path:
    """``stage`` (rate declared), install the active stage manifest, write the test signature."""
    py = str(HARNESS_VENV / "bin" / "python")
    camp = root / CAMPAIGN_ID
    out = camp / "manifest" / f"prepared-{tag}"
    proc = _run([py, str(PREPARE), "stage", "--campaign", CAMPAIGN_ID, "--root", str(root), "--scope", "qualify",
                 "--release", str(RELEASE), "--max-seconds", "7200", "--max-usd", "5.0",
                 "--hourly-rate-usd", str(HOURLY_RATE_USD), "--output-dir", str(out)], env, logs / "stage.log", 600)
    if proc.returncode != 0:
        raise AssertionError(f"stage rc={proc.returncode}: {proc.stderr[-2000:]}")
    install = (
        "import importlib.util, pathlib, sys\n"
        "spec = importlib.util.spec_from_file_location('prep', sys.argv[1])\n"
        "mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)\n"
        "mod.install_active_stage_manifest(pathlib.Path(sys.argv[2]), campaign_id=sys.argv[3], stage_scope='qualify',\n"
        "    candidate_stage_manifest=pathlib.Path(sys.argv[4]))\n"
    )
    proc = _run([py, "-c", install, str(PREPARE), str(camp), CAMPAIGN_ID, str(out / "stage-manifest.json")],
                env, logs / "install.log", 120)
    if proc.returncode != 0:
        raise AssertionError(f"install rc={proc.returncode}: {proc.stderr[-2000:]}")
    req = json.loads((out / "authorization.request.json").read_text(encoding="utf-8"))
    signed = dict(req)
    signed["schema_version"] = signed.pop("target_schema_version")
    signed["request_status"] = "HUMAN_APPROVED"
    signed["authorized_by"] = "T3 chain test (not a researcher signature)"
    auth = camp / "manifest" / "qualify-authorization.json"
    auth.write_text(json.dumps(signed, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return auth


def run_qualify(root: Path, auth: Path, env: dict[str, str], logs: Path) -> subprocess.CompletedProcess:
    return _run([str(HARNESS_VENV / "bin" / "paper1ctl"), "qualify", "--campaign", CAMPAIGN_ID, "--root", str(root),
                 "--authorization", str(auth)], env, logs / "qualify.log", 3600)


def venv_paper1_file(env: dict[str, str]) -> str:
    proc = subprocess.run([str(HARNESS_VENV / "bin" / "python"), "-c", "import paper1; print(paper1.__file__)"],
                          cwd="/", env=env, capture_output=True, text=True, check=True)
    return proc.stdout.strip()


if __name__ == "__main__":  # pragma: no cover - manual use
    print(missing_prerequisites() or "ok", file=sys.stderr)
