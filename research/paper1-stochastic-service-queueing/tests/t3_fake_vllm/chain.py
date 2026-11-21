"""T3 stage 2: the rental-day chain on the Mac (init -> preflight -> stage -> sign -> qualify).

Every step runs the production command as an operator would, in its own process, with the
T3 harness venv (``~/paper1-builds/t3-harness-venv``, ``paper1`` installed editable from this
worktree). vLLM is the fake server (``PAPER1_UPSTREAM_PYTHON`` wrapper). The only seam is preflight's
system-probe runner on the Mac (``mac_probes``); qualify runs ``paper1ctl qualify`` with no hook.
The signature is a test signature, not the researcher's.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

from tests.t3_fake_vllm import SERVER_PKG, WRAPPER

CAMPAIGN_ID = "nvidia-campaign-v4-pilot"
HARNESS_VENV = Path(os.environ.get("T3_HARNESS_VENV", str(Path.home() / "paper1-builds" / "t3-harness-venv")))
PROJECT = Path(__file__).resolve().parents[2]
PREPARE = PROJECT / "environment" / "nvidia" / "prepare-operator-inputs.py"
RELEASE = PROJECT / "environment" / "nvidia" / "release.json"
HF_CACHE = Path.home() / "paper1-builds" / "hf-weights"
# The prepared-assets receipt binds the release descriptor's digest, so every release change needs a
# fresh real prepare-assets (about 30 s on the Mac). One asset root per release digest.
_RELEASE_SHA8 = hashlib.sha256(RELEASE.read_bytes()).hexdigest()[:8]
ASSET_ROOT = Path(os.environ.get("T3_ASSET_ROOT", str(Path.home() / "paper1-builds" / f"assets-{_RELEASE_SHA8}")))
ASSETS_RECEIPT = ASSET_ROOT / "prepared-assets-receipt.json"
WORKLOAD_ROOT = PROJECT / "environment" / "nvidia" / "release-assets-v2"
HOURLY_RATE_USD = 2.19
SIGN_HELPERS = PROJECT / "docs" / "plans" / "2026-11-17-paper1-pilot-v4-stage-c-sign-helpers.sh"
TEST_SIGNER = "T3 chain test (not a researcher signature)"
TEST_SUPERVISOR_STATEMENT = "T3 chain test (no supervisor approval exists for this test campaign)"

# Fake engine service time for the chain (signed qualify gate unchanged: C/B upper < 1.05). The
# defaults of the server (5 ms + 0.2 ms/token) make a burst-32 makespan a few hundred ms, where the
# admission patch's fixed per-request cost and Mac scheduling jitter are a large share; a longer
# service time is closer to the A100 (seconds per request) and keeps C/B well below the gate.
SERVICE_TIME_ENV = {"FAKE_VLLM_BASE_MS": "20", "FAKE_VLLM_PER_TOKEN_MS": "1"}
# Estimate and collect (decision of 2026-11-21): a slower engine, so capacity falls in an A100-like
# range (about 10-15 rps). At about 120 rps the signed dispatch-lag limit max(5 ms, 0.05/lambda) met
# Mac scheduling jitter. The limit is unchanged; only the fake engine's speed differs per command.
SERVICE_TIME_ESTIMATE_ENV = {"FAKE_VLLM_BASE_MS": "200", "FAKE_VLLM_PER_TOKEN_MS": "10"}


def missing_prerequisites() -> list[str]:
    missing = []
    if not (HARNESS_VENV / "bin" / "paper1ctl").is_file():
        missing.append(f"T3 harness venv with paper1ctl at {HARNESS_VENV}")
    if not ASSETS_RECEIPT.is_file():
        missing.append(
            f"prepared assets receipt for release {_RELEASE_SHA8} at {ASSETS_RECEIPT}; run: HF_HUB_OFFLINE=1 "
            f"{HARNESS_VENV}/bin/paper1ctl prepare-assets --release {RELEASE} --asset-root {ASSET_ROOT} "
            f"--hf-cache {HF_CACHE} --require-full-weights"
        )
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


# C1 overlay: the only runtime-config changes of the chain, a shorter R0 for estimate. Every key is in
# the T2 table's INTENDED_DEFAULT class; none is signed or has a second source. The Poisson window
# stays 120 s (decision of 2026-11-21: its number also lives in CalibrationConfig). Applied after init.
OVERLAY: dict[str, float] = {
    "r0_warmup_s": 5.0,
    "r0_window_s": 20.0,
}

STAGE_LIMITS = {"qualify": ("7200", "5.0"), "estimate": ("14400", "10.0")}


def apply_overlay(root: Path, logs: Path) -> dict:
    path = root / CAMPAIGN_ID / "manifest" / "runtime-config.json"
    cfg = json.loads(path.read_text(encoding="utf-8"))
    before = dict(cfg)
    cfg.update(OVERLAY)
    path.write_text(json.dumps(cfg, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (logs / "overlay.json").write_text(json.dumps(OVERLAY, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return before


def stage_install_sign(root: Path, env: dict[str, str], logs: Path, scope: str = "qualify") -> Path:
    """``stage`` (rate declared), install the active stage manifest, write the test signature."""
    py = str(HARNESS_VENV / "bin" / "python")
    camp = root / CAMPAIGN_ID
    out = camp / "manifest" / f"prepared-{scope}"
    max_s, max_usd = STAGE_LIMITS[scope]
    proc = _run([py, str(PREPARE), "stage", "--campaign", CAMPAIGN_ID, "--root", str(root), "--scope", scope,
                 "--release", str(RELEASE), "--max-seconds", max_s, "--max-usd", max_usd,
                 "--hourly-rate-usd", str(HOURLY_RATE_USD), "--output-dir", str(out)], env, logs / f"stage-{scope}.log", 600)
    if proc.returncode != 0:
        raise AssertionError(f"stage rc={proc.returncode}: {proc.stderr[-2000:]}")
    install = (
        "import importlib.util, pathlib, sys\n"
        "spec = importlib.util.spec_from_file_location('prep', sys.argv[1])\n"
        "mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)\n"
        "mod.install_active_stage_manifest(pathlib.Path(sys.argv[2]), campaign_id=sys.argv[3], stage_scope=sys.argv[5],\n"
        "    candidate_stage_manifest=pathlib.Path(sys.argv[4]))\n"
    )
    proc = _run([py, "-c", install, str(PREPARE), str(camp), CAMPAIGN_ID, str(out / "stage-manifest.json"), scope],
                env, logs / f"install-{scope}.log", 120)
    if proc.returncode != 0:
        raise AssertionError(f"install rc={proc.returncode}: {proc.stderr[-2000:]}")
    auth = camp / "manifest" / f"{scope}-authorization.json"
    sign_auth(out / "authorization.request.json", auth, env, logs / f"sign-{scope}.log")
    return auth


def _helper(func: str, args: list[str], env: dict[str, str], log: Path) -> None:
    """Run an operator sign helper exactly as the guide does (``source`` the sheet, call the function)."""
    script = f'source "$0"; {func} "$@"'
    proc = _run(["bash", "-c", script, str(SIGN_HELPERS), *args], env, log, 120)
    if proc.returncode != 0:
        raise AssertionError(f"{func} rc={proc.returncode}: {proc.stderr[-2000:]}")


def sign_auth(request: Path, signed: Path, env: dict[str, str], log: Path) -> None:
    _helper("p1_sign_auth", [str(request), str(signed), TEST_SIGNER], env, log)


def sign_approvals(request: Path, signed: Path, env: dict[str, str], log: Path) -> None:
    _helper("p1_sign_approvals", [str(request), str(signed), TEST_SIGNER, TEST_SUPERVISOR_STATEMENT], env, log)


def run_qualify(root: Path, auth: Path, env: dict[str, str], logs: Path) -> subprocess.CompletedProcess:
    return _run([str(HARNESS_VENV / "bin" / "paper1ctl"), "qualify", "--campaign", CAMPAIGN_ID, "--root", str(root),
                 "--authorization", str(auth)], env, logs / "qualify.log", 3600)


def run_estimate(root: Path, auth: Path, env: dict[str, str], logs: Path) -> subprocess.CompletedProcess:
    return _run([str(HARNESS_VENV / "bin" / "paper1ctl"), "estimate", "--campaign", CAMPAIGN_ID, "--root", str(root),
                 "--authorization", str(auth)], {**env, **SERVICE_TIME_ESTIMATE_ENV}, logs / "estimate.log", 7200)


def candidate_main_and_freeze(root: Path, env: dict[str, str], logs: Path) -> subprocess.CompletedProcess:
    """Guide C8: cost approval (with the hourly rate), candidate-main, sign approvals and the main
    authorization with the real helpers, then ``paper1ctl freeze``."""
    py = str(HARNESS_VENV / "bin" / "python")
    camp = root / CAMPAIGN_ID
    cost = camp / "manifest" / "operator-cost-approval.json"
    cost.write_text(json.dumps({
        "schema_version": "paper1-nvidia-cost-approval-v1", "campaign_id": CAMPAIGN_ID, "max_seconds": 86400.0,
        "max_usd": 50.0, "hourly_rate_usd": HOURLY_RATE_USD, "operator_cost_approved": True, "approved_by": TEST_SIGNER,
    }, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    out = camp / "manifest" / "prepared-main"
    proc = _run([py, str(PREPARE), "candidate-main", "--campaign", CAMPAIGN_ID, "--root", str(root),
                 "--cost-approval", str(cost), "--output-dir", str(out)], env, logs / "candidate-main.log", 600)
    if proc.returncode != 0:
        raise AssertionError(f"candidate-main rc={proc.returncode}: {proc.stderr[-2000:]}")
    approvals = camp / "manifest" / "human-approvals.json"
    sign_approvals(out / "approvals.request.json", approvals, env, logs / "sign-approvals.log")
    sign_auth(out / "main-authorization.request.json", camp / "manifest" / "main-authorization.json", env,
              logs / "sign-main.log")
    return _run([str(HARNESS_VENV / "bin" / "paper1ctl"), "freeze", "--campaign", CAMPAIGN_ID, "--root", str(root),
                 "--approvals", str(approvals)], env, logs / "freeze.log", 600)


def venv_paper1_file(env: dict[str, str]) -> str:
    proc = subprocess.run([str(HARNESS_VENV / "bin" / "python"), "-c", "import paper1; print(paper1.__file__)"],
                          cwd="/", env=env, capture_output=True, text=True, check=True)
    return proc.stdout.strip()


if __name__ == "__main__":  # pragma: no cover - manual use
    print(missing_prerequisites() or "ok", file=sys.stderr)
