"""T3: the rental-day chain (init -> preflight -> qualify -> estimate -> freeze -> rehearsal -> pilot).

Every step runs the production command as an operator would, in its own process. vLLM is the fake
server (``PAPER1_UPSTREAM_PYTHON`` wrapper). The signatures are test signatures, not the researcher's.

- On the Mac (decision of 2026-11-21) the chain stops after qualify. It uses the T3 harness venv
  (``~/paper1-builds/t3-harness-venv``, ``paper1`` editable from this worktree) and the fake installed
  vLLM tree.
- On Linux (the CPU pod, inside the pass-2e image; sheet
  ``docs/plans/2026-11-21-paper1-pass2e-t3-cpu-pod-sheet-plan.md``) the whole chain runs. It uses the
  image's harness venv ``/opt/paper1-harness-venv``, its code under ``/opt/paper1`` (``T3_PROJECT_ROOT``),
  and its real patched vLLM on the upstream Python.

The only seams are preflight's probe runner (``preflight_seam``) and the reduced pilot collect's
target-override hook (``reduced_collect``; T3 plan §6 Q2(a)).
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

from tests.t3_fake_vllm import SERVER_PKG, WRAPPER

ON_LINUX = platform.system() == "Linux"
CAMPAIGN_ID = "nvidia-campaign-v4-pilot"
# The tree holding tests/ (and the sign helpers): this worktree, or the tarball extracted on the pod.
TESTS_ROOT = Path(__file__).resolve().parents[2]
# The code under test: the worktree on the Mac, the image's /opt/paper1 on the pod.
PROJECT = Path(os.environ.get("T3_PROJECT_ROOT", str(TESTS_ROOT)))
_IMAGE_VENV = Path("/opt/paper1-harness-venv")
_DEFAULT_VENV = _IMAGE_VENV if ON_LINUX and _IMAGE_VENV.is_dir() else Path.home() / "paper1-builds" / "t3-harness-venv"
HARNESS_VENV = Path(os.environ.get("T3_HARNESS_VENV", str(_DEFAULT_VENV)))
# The Python that has vLLM: the image's upstream Python on Linux; on the Mac, the harness venv's
# Python with the fake installed tree on its path.
UPSTREAM_PYTHON = (
    os.environ.get("PAPER1_UPSTREAM_PYTHON", "/usr/bin/python3") if ON_LINUX else str(HARNESS_VENV / "bin" / "python")
)
PREPARE = PROJECT / "environment" / "nvidia" / "prepare-operator-inputs.py"
RELEASE = PROJECT / "environment" / "nvidia" / "release.json"
_BUILDS = Path("/workspace") if ON_LINUX else Path.home() / "paper1-builds"
HF_CACHE = Path(os.environ.get("T3_HF_CACHE", str(_BUILDS / "hf-weights")))
# The prepared-assets receipt binds the release descriptor's digest, so every release change needs a
# fresh real prepare-assets (about 30 s). One asset root per release digest.
_RELEASE_SHA8 = hashlib.sha256(RELEASE.read_bytes()).hexdigest()[:8]
ASSET_ROOT = Path(os.environ.get("T3_ASSET_ROOT", str(_BUILDS / f"assets-{_RELEASE_SHA8}")))
ASSETS_RECEIPT = ASSET_ROOT / "prepared-assets-receipt.json"
# The release's workload tree (INTERIM (Q9) re-point to the I6 tree; follows nvidia_release).
WORKLOAD_ROOT = PROJECT / "environment" / "nvidia" / "release-assets-v2-i6"
HOURLY_RATE_USD = 2.19
SIGN_HELPERS = TESTS_ROOT / "docs" / "plans" / "2026-11-17-paper1-pilot-v4-stage-c-sign-helpers.sh"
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
    if ON_LINUX and not POD_BUILD_RECEIPT.is_file():
        missing.append(f"build receipt at {POD_BUILD_RECEIPT} (guide B6: copy "
                       "docs/evidence/pass2f-build-2026-11/release-build-receipt.json)")
    if not ASSETS_RECEIPT.is_file():
        missing.append(
            f"prepared assets receipt for release {_RELEASE_SHA8} at {ASSETS_RECEIPT}; run: HF_HUB_OFFLINE=1 "
            f"{HARNESS_VENV}/bin/paper1ctl prepare-assets --release {RELEASE} --asset-root {ASSET_ROOT} "
            f"--hf-cache {HF_CACHE} --require-full-weights"
        )
    return missing


# Guide B6: the build receipt the image-identity probe reads on the pod.
POD_BUILD_RECEIPT = Path("/workspace/release-build-receipt.json")


def _session_env() -> dict[str, str]:
    """The PAPER1_* variables of the image's session.env, as the operator sources it (guide C4)."""
    script = PROJECT / "environment" / "nvidia" / "session.env"
    proc = subprocess.run(["bash", "-c", 'source "$0" >/dev/null 2>&1; env -0', str(script)], cwd=PROJECT,
                          capture_output=True, check=True)
    pairs = (item.split("=", 1) for item in proc.stdout.decode().split("\0") if "=" in item)
    return {k: v for k, v in pairs if k.startswith("PAPER1_") and k != "PAPER1_UPSTREAM_PYTHON"}


def chain_env(scratch: Path, extra: dict[str, str] | None = None, installed_tree: Path | None = None) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("FAKE_VLLM_", "PAPER1_"))}
    if ON_LINUX:  # in the image, every operator shell has sourced session.env (guide C4)
        env.update(_session_env())
    env.pop("PYTHONPATH", None)  # paper1 comes from the venv's editable install, nothing else
    env.update({
        "PYTHONDONTWRITEBYTECODE": "1",
        "PAPER1_UPSTREAM_PYTHON": str(WRAPPER),
        "FAKE_VLLM_REAL_PYTHON": UPSTREAM_PYTHON,
        "FAKE_VLLM_SERVER_PKG": str(SERVER_PKG),
        "FAKE_VLLM_RECORD_DIR": str(scratch / "record"),
        "FAKE_VLLM_WRAPPER_LOG": str(scratch / "record" / "wrapper-calls.jsonl"),
        **SERVICE_TIME_ENV,
    })
    if ON_LINUX:
        # No wrapper (a script shows two tokens in /proc/<pid>/cmdline until it execs): the real upstream
        # Python, with tests/t3_fake_vllm/site on PYTHONPATH (sitecustomize loads the fake server only
        # for the lifecycle's launch).
        env["PAPER1_UPSTREAM_PYTHON"] = UPSTREAM_PYTHON
        env["PYTHONPATH"] = str(Path(__file__).resolve().parent / "site")
    else:  # the Mac has no vLLM: D5 hashes the fake installed tree (24 pinned files)
        env["FAKE_VLLM_INSTALLED_TREE"] = str(installed_tree or scratch / "installed-vllm")
    env.update(extra or {})
    return env


def _run(argv: list[str], env: dict[str, str], log: Path, timeout: float) -> subprocess.CompletedProcess:
    proc = subprocess.run(argv, cwd=PROJECT, env=env, capture_output=True, text=True, timeout=timeout, check=False)
    log.write_text(f"$ {' '.join(argv)}\nrc={proc.returncode}\n--- stdout\n{proc.stdout}\n--- stderr\n{proc.stderr}",
                   encoding="utf-8")
    return proc


def prepare_scratch(scratch: Path, *, build_tree: bool = not ON_LINUX) -> Path:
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
    return _run([py, "-m", "tests.t3_fake_vllm.preflight_seam", str(root), str(RELEASE)],
                {**env, "PYTHONPATH": str(TESTS_ROOT)}, logs / "preflight.log", 600)


STAGE_LIMITS = {"qualify": ("7200", "5.0"), "estimate": ("14400", "10.0")}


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


# Reviewer review of image 2i (2026-11-27), P2: the chain's estimate command took about 75-80 min against a
# 7 200 s subprocess timeout (more than 60 % used). Test code only, outside the release; the stage's own
# authorization limit (STAGE_LIMITS["estimate"], 14 400 s / 10 USD) is unchanged.
ESTIMATE_COMMAND_TIMEOUT_S = 10800


def run_estimate(root: Path, auth: Path, env: dict[str, str], logs: Path, *,
                 extra: dict[str, str] | None = None, log_name: str = "estimate.log") -> subprocess.CompletedProcess:
    """``paper1ctl estimate``; ``extra`` replaces the fake engine's service time or adds a fault knob
    (the v4 failure scenarios)."""
    return _run([str(HARNESS_VENV / "bin" / "paper1ctl"), "estimate", "--campaign", CAMPAIGN_ID, "--root", str(root),
                 "--authorization", str(auth), "--release", str(RELEASE)],  # --release: X1 (2026-11-27), as collect
                {**env, **SERVICE_TIME_ESTIMATE_ENV, **(extra or {})},
                logs / log_name, ESTIMATE_COMMAND_TIMEOUT_S)


# ---- v4 estimate failure scenarios (reviewer R4, signed uniform-cap amendment B2 / X1) -----------

# Service time of the three failure scenarios: about 1.2 s per request (1 000 ms + 0.4 ms x a
# NATURAL_EOS output uniform on 1..1 024), so mu_hat(16) is about 13 rps, inside the A100-like
# 10-15 rps range of the 2026-11-21 decision. The base dominates, so two replicates of the same
# engine agree to about 0.3 % and the 8 % slowdown of the disagreement scenario is far from the
# 5 % threshold. (SERVICE_TIME_ESTIMATE_ENV, 200 ms + 10 ms/token, gives about 5.3 s per request
# at M* = 1 024, about 3 rps, and replicate noise near 2 %: an 8 % slowdown would then fall
# below 5 % in about 6 % of runs.) The main chain keeps SERVICE_TIME_ESTIMATE_ENV.
SCENARIO_SERVICE_TIME_ENV = {"FAKE_VLLM_BASE_MS": "1000", "FAKE_VLLM_PER_TOKEN_MS": "0.4"}
SCENARIO_MEAN_TOKEN_MS = 0.4 * 512  # NATURAL_EOS uniform on 1..1 024: about 205 ms of the service time


def scenario_service_time_env(ceiling_rps: float) -> dict[str, str]:
    """N3 (reviewer 2026-11-28): the scenarios need at most half the load-generator ceiling measured on
    the machine they run on. T9 on 2j: on a network volume the ceiling was about 8 rps (persist()),
    below the ~13 rps of the 1 000 ms design, so k = 16 was never held. Keeps 1 000 ms when the ceiling
    allows it (the Mac, local disks); otherwise lengthens the base so that 16 / service <= ceiling / 2.
    The base still dominates the service time, so the replicate noise and the 8 % slowdown margin of
    the disagreement scenario keep their meaning."""
    from tests.t3_fake_vllm.client_ceiling import service_s_for_half_ceiling

    service_s = service_s_for_half_ceiling(ceiling_rps, floor_s=1.0 + SCENARIO_MEAN_TOKEN_MS / 1000.0)
    base_ms = max(1000, round(service_s * 1000.0 - SCENARIO_MEAN_TOKEN_MS))
    return {"FAKE_VLLM_BASE_MS": str(base_ms), "FAKE_VLLM_PER_TOKEN_MS": "0.4"}
# UNRESOLVED: every 20th request of the closed-loop qualification answers HTTP 500, so each
# replicate's completion ratio is about 0.95 < 0.99 (COMPLETION_RATIO_BELOW_099).
ERROR_EVERY = 20
UNRESOLVED_ENV = {"FAKE_VLLM_ERROR_MATCH": "-CAP-QUAL-rep", "FAKE_VLLM_ERROR_EVERY": str(ERROR_EVERY)}
# CAPACITY_REPLICATES_DISAGREE: replicate 2 is 8 % slower (relative difference about 0.077 > 0.05).
SLOWDOWN_FACTOR = 1.08
DISAGREE_ENV = {"FAKE_VLLM_SLOWDOWN_MATCH": "-CAP-QUAL-rep2-", "FAKE_VLLM_SLOWDOWN_FACTOR": str(SLOWDOWN_FACTOR)}
# CHECK_PROBE_HARD_OVERLOAD: the first check-probe request of main7b (ids "cap-main7b-<rate>-<idx>";
# the qualification's ids contain "-main7b-CAP-QUAL-") stops after its first chunk for longer than
# the signed request timeout, so the client times out (TIMED_OUT -> MODEL_OR_SERVER_ERROR).
PROBE_TIMEOUT_MATCH = "cap-main7b-"
SCENARIO_FAULT_KEYS = frozenset({
    "FAKE_VLLM_ERROR_MATCH", "FAKE_VLLM_ERROR_EVERY", "FAKE_VLLM_SLOWDOWN_MATCH", "FAKE_VLLM_SLOWDOWN_FACTOR",
    "FAKE_VLLM_STALL_MID_STREAM_MATCH", "FAKE_VLLM_STALL_MID_STREAM_S", "FAKE_VLLM_STALL_MID_STREAM_COUNT",
})


def pilot_request_timeout_s() -> float:
    """``[limits] request_timeout_s`` of the signed pilot TOML (the check probe's client timeout)."""
    import tomllib

    with (PROJECT / "configs" / f"{CAMPAIGN_ID}.toml").open("rb") as fh:
        return float(tomllib.load(fh)["limits"]["request_timeout_s"])


def probe_timeout_env() -> dict[str, str]:
    return {"FAKE_VLLM_STALL_MID_STREAM_MATCH": PROBE_TIMEOUT_MATCH, "FAKE_VLLM_STALL_MID_STREAM_COUNT": "1",
            "FAKE_VLLM_STALL_MID_STREAM_S": str(pilot_request_timeout_s() + 30.0)}


def injected_faults(record: Path) -> list[dict]:
    """Every fault the fake servers injected (``injected-<pid>.jsonl``)."""
    return [json.loads(line) for path in sorted(record.glob("injected-*.jsonl"))
            for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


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


# ---- stages 4 and 5 (Linux only: collect dispatches with sleep and has the lag gate) ------------

REHEARSAL_ROOT = Path("/workspace/rehearsal")  # nvidia_rehearsal.REHEARSAL_ROOT (code-fixed)
# Reduced pilot (T3 plan §6 Q2(a)): OPEN-DEV with the KV sampler, CL-MIX1 on 7B, and a 3B run (the model
# switch). The target override is the only deviation from production.
PILOT_RUN_SUFFIXES = (
    "main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed11",
    "main7b-CL-MIX1-K04-NATURAL_EOS-seed11",
    "external3b-OPEN-DEV-3B-RHO075-NATURAL_EOS-seed11",
)
PILOT_COMPLETION_TARGET = 20
PILOT_ATTEMPT_BUDGET = 22
# C2: one request's first token is delayed 35 s; it must complete (TIMED_OUT 0). The old 30 s
# inactivity limit would have cut it.
TTFT_DELAY_ENV = {"FAKE_VLLM_DELAY_FIRST_TOKEN_MATCH": "OPEN-DEV-RHO040", "FAKE_VLLM_DELAY_FIRST_TOKEN_S": "35",
                  # T9 rerun: the delay hit warm-up request 0; it must hit a measured request
                  "FAKE_VLLM_DELAY_FIRST_TOKEN_EXCLUDE": "-warmup-"}


def paper1ctl(args: list[str], env: dict[str, str], log: Path, timeout: float = 7200,
              extra: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    return _run([str(HARNESS_VENV / "bin" / "paper1ctl"), *args], {**env, **(extra or {})}, log, timeout)


def lifecycle_port_free(port: int = 8000) -> bool:
    """The lifecycle's port (the signed default 8000) is not bound."""
    from paper1.nvidia_runtime import port_is_free

    return port_is_free(port)


def tree_digest(directory: Path) -> dict[str, str]:
    """Every file under ``directory`` with its SHA-256 (guide C8R1/C8R5: the pilot must not change)."""
    return {
        str(p.relative_to(directory)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(directory.rglob("*")) if p.is_file()
    }


def rehearsal(pilot_root: Path, env: dict[str, str], logs: Path, results: Path) -> dict:
    """Guide C8R1–C8R7 on the frozen pilot: init --rehearsal, collect, stop-owned, verify, export, the
    pilot unchanged, then verify-copy and the report/diagnostics with --rehearsal (and refused without)."""
    py = str(HARNESS_VENV / "bin" / "python")
    pilot = pilot_root / CAMPAIGN_ID
    before = tree_digest(pilot)
    out: dict = {}
    reh = REHEARSAL_ROOT / CAMPAIGN_ID
    if reh.exists():
        raise AssertionError(f"{reh} exists: T3 never deletes a rehearsal tree (use a fresh pod)")
    init = _run([py, str(PREPARE), "init-campaign", "--campaign", CAMPAIGN_ID, "--root", str(REHEARSAL_ROOT),
                 "--rehearsal", "--from-frozen", str(pilot)], env, logs / "rehearsal-init.log", 600)
    out["init_rc"] = init.returncode
    if init.returncode != 0:
        return out
    collect = paper1ctl(["collect", "--campaign", CAMPAIGN_ID, "--root", str(REHEARSAL_ROOT), "--manifest",
                         str(reh / "manifest" / "main-authorization.json"), "--release", str(RELEASE)],
                        env, logs / "rehearsal-collect.log", 4000, SERVICE_TIME_ESTIMATE_ENV)
    out["collect_rc"] = collect.returncode
    out["stop_rc"] = paper1ctl(["stop-owned", "--campaign", CAMPAIGN_ID, "--root", str(REHEARSAL_ROOT)],
                               env, logs / "rehearsal-stop.log", 600).returncode
    out["verify_rc"] = paper1ctl(["verify", "--campaign", CAMPAIGN_ID, "--root", str(REHEARSAL_ROOT),
                                  "--measurement-only"], env, logs / "rehearsal-verify.log", 1200).returncode
    dest = REHEARSAL_ROOT / "exports" / "rehearsal-001"
    out["export_rc"] = paper1ctl(["export", "--campaign", CAMPAIGN_ID, "--root", str(REHEARSAL_ROOT),
                                  "--destination", str(dest)], env, logs / "rehearsal-export.log", 1200).returncode
    out["pilot_unchanged"] = tree_digest(pilot) == before
    tar = dest / f"{CAMPAIGN_ID}-REHEARSAL.tar"
    sums = dest / f"{CAMPAIGN_ID}-REHEARSAL.SHA256SUMS"
    results.mkdir(parents=True, exist_ok=True)
    # C1 (T9 rerun): as the guide does, the copy goes under ~/paper1-results/rehearsal/ (production
    # refuses any other place for a REHEARSAL archive and its receipt).
    home_results = Path.home() / "paper1-results" / "rehearsal"
    copy_dir = home_results / "rehearsal-001"
    receipts = home_results / "receipts"
    copy_dir.mkdir(parents=True, exist_ok=True)
    receipts.mkdir(parents=True, exist_ok=True)
    out["export_archive"] = str(tar)
    if tar.is_file() and sums.is_file():
        shutil.copy2(tar, copy_dir / tar.name)
        shutil.copy2(sums, copy_dir / sums.name)
    vc = _run([py, "-m", "paper1.nvidia_commands", "verify-copy", "--archive", str(copy_dir / tar.name),
               "--sums", str(copy_dir / sums.name), "--receipt-out", str(receipts / "copy-receipt.json")],
              env, logs / "rehearsal-verify-copy.log", 1200)
    out["verify_copy_rc"] = vc.returncode
    out["verify_copy_stdout"] = vc.stdout[-2000:]
    # C2 (T9 rerun): report and diagnostics run on the Mac with the repo code, as in the guide
    # (C8R6-C8R7); the image ships no analysis/preregistered. The T9 procedure copies this archive to
    # the Mac and runs them there; their result is part of the T9 evidence, not of this test.
    return out


def pilot_run_ids() -> list[str]:
    return [f"{CAMPAIGN_ID}-{suffix}" for suffix in PILOT_RUN_SUFFIXES]


# D-1 (2026-11-23): two further pilot runs for the SIGKILL -> stop-owned -> resume check.
SIGKILL_RUN_SUFFIXES = (
    "main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed47",
    "main7b-OPEN-DEV-RHO075-NATURAL_EOS-seed11",
)


def sigkill_run_ids() -> list[str]:
    return [f"{CAMPAIGN_ID}-{suffix}" for suffix in SIGKILL_RUN_SUFFIXES]


# R3 (2026-11-25): two E1 runs, so that the cap-on-the-wire check sees fixed-length requests: P02
# (unchanged pair) and P05 (amended to (4 096, 1 024), A4). Collected with SERVICE_TIME_ENV: at
# the estimate service time a 1 024-token P05 request takes about 10 s and its sequential
# warm-up alone would take longer than the rest of the pilot stage.
E1_RUN_SUFFIXES = (
    "main7b-E1-P02-FIXED_LENGTH-seed11",
    "main7b-E1-P05-FIXED_LENGTH-seed11",
)


def e1_run_ids() -> list[str]:
    return [f"{CAMPAIGN_ID}-{suffix}" for suffix in E1_RUN_SUFFIXES]


def reduced_pilot_collect_argv(root: Path) -> list[str]:
    camp = root / CAMPAIGN_ID
    return [str(HARNESS_VENV / "bin" / "python"), "-m", "tests.t3_fake_vllm.reduced_collect", str(root),
            str(camp / "manifest" / "main-authorization.json"), str(RELEASE), ",".join(pilot_run_ids()),
            str(PILOT_ATTEMPT_BUDGET), str(PILOT_COMPLETION_TARGET), str(root.parent / "spool" / CAMPAIGN_ID)]


def with_run_ids(argv: list[str], run_ids: list[str]) -> list[str]:
    """The reduced-collect argv of ``reduced_pilot_collect_argv`` with other run ids; budget, target and spool kept.

    S9 in the image container (2026-12-16): the chain test sliced ``argv[:-3]``, written before the spool argument was
    appended (24204df, 2026-12-05); with it the run ids went into the attempt-budget slot (ValueError, rc 1).
    """
    at = argv.index("tests.t3_fake_vllm.reduced_collect") + 4  # <root> <manifest> <release> <run_ids>
    return [*argv[:at], ",".join(run_ids), *argv[at + 1:]]


def reduced_pilot_env(env: dict[str, str]) -> dict[str, str]:
    # Keep the Linux site directory (fake-server loader) after the tests root.
    paths = [str(TESTS_ROOT), *[p for p in [env.get("PYTHONPATH", "")] if p]]
    return {**env, **SERVICE_TIME_ESTIMATE_ENV, **TTFT_DELAY_ENV, "PYTHONPATH": os.pathsep.join(paths)}


def ledger(root: Path) -> dict:
    return json.loads((root / CAMPAIGN_ID / "manifest" / "campaign-ledger.json").read_text(encoding="utf-8"))


def venv_paper1_file(env: dict[str, str]) -> str:
    proc = subprocess.run([str(HARNESS_VENV / "bin" / "python"), "-c", "import paper1; print(paper1.__file__)"],
                          cwd="/", env=env, capture_output=True, text=True, check=True)
    return proc.stdout.strip()


if __name__ == "__main__":  # pragma: no cover - manual use
    print(missing_prerequisites() or "ok", file=sys.stderr)
