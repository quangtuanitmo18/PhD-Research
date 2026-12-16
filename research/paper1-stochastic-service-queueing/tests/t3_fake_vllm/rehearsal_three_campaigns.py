"""Condition 7 of the config-digest note (option A', signed 2026-12-07): the three-campaign rehearsal.

Signed pod order (sample-size record 2026-12-04 §6A.1, decision (e)) on one host, three separate campaign
directories, tiny run counts, the T3 fake engine:

    DEV  (nvidia-campaign-v4-dev):    init -> preflight -> qualify -> estimate (7B) -> freeze -> collect
    DEV-3B (nvidia-campaign-v4-dev-3b): init -> preflight -> qualify -> estimate (3B) -> 7B calibration
                                       copied verbatim from DEV -> source-preflights -> freeze -> collect
    DEV export (both)                 -> [pre-FINAL gate: Mac side, needs plan D's model receipt]
    FINAL (nvidia-campaign-v4-final): init -> preflight -> qualify -> calibration copied verbatim from
                                       DEV-3B -> source-preflights -> DEV scenario freezes copied and named
                                       -> freeze -> per model block (record 1 §9.5, ruling 2026-12-08 Q19):
                                       7B: qualify --model main7b -> sealed collect --model main7b (E3, E6);
                                       3B: qualify --model external3b -> sealed collect --model external3b (E5)
                                       -> S6 closing-check -> export
                                       (each command starts its own vLLM server: that start is the restart)

Sheet: ``docs/plans/2026-12-07-paper1-three-campaign-rehearsal-sheet-plan.md``.

Contingent stages (post-signature batch plan I3, I4/I4b, F11; reviewer Round-6 ruling Q38: the replacement
always self-qualifies under the top-up rule), driven only when asked; without the options below the order above
is unchanged:

    --lose-open-dev-selection-run   fake-hardware switch: the first measured request of the first replaceable
                                    DEV OPEN-DEV SELECTION run (DEV run-table order) stalls past the client timeout,
                                    so that run ends PARTIAL CLIENT_TIMEOUT_CONFIRMED_STOP; after DEV and DEV-3B are
                                    exported, the replacement campaign (nvidia-campaign-v4-dev-replacement) runs:
                                    name-replacement (once per lost run, the tool picks the order) -> init ->
                                    preflight -> qualify (A/B/C) -> DEV calibration, source preflights and DEV
                                    freezes seated -> freeze -> qualify --model main7b -> collect --model main7b ->
                                    stop-owned -> verify -> replacement-report -> export; all before the gate.
                                    With the measured ids (--loss-request-infix measurement) the stall ends as an
                                    unconfirmed stop (D6, ruling 2026-12-11 item 50): the driver then runs the
                                    operator procedure (stop-owned, resolve-unconfirmed-stop --operator, the L4
                                    checks of its record, a probe that a second resolve refuses ALREADY_RESOLVED)
                                    and resumes; the run stays PARTIAL and is not replaced (item 50 (b))
    --nvidia-smi-stub               T9 CPU pod only (reviewer round-19 ruling B.1, gap G-e): at that stop, first a
                                    negative probe (the same resolve, without the stub) that must refuse
                                    GPU_COMPUTE_PROCESS_OR_PROBE_FAILED and write no record; then every
                                    resolve-unconfirmed-stop of S5a runs with tests/t9/fake_nvidia_smi first on
                                    PATH (a FAKE nvidia-smi: no compute process, 0 MiB used), so the production GPU
                                    probe runs its real code path on a faked answer. No other step sees the stub.
                                    Off Linux the resolve-seam fakes the GPU answer already: the option is noted
                                    and not used
    --topup STAGE/CELL (repeatable) the cells the (Mac-side) pre-FINAL gate failed: after the gate, the top-up
                                    (nvidia-campaign-v4-dev-topup): manifest/topup-selection.json -> init ->
                                    preflight -> qualify (A/B/C) -> seated as the replacement -> freeze -> per model
                                    with topped-up cells: qualify --model -> collect --model -> stop-owned -> verify
                                    -> export; then FINAL as above

The Mac part's 7B ``fit-dev`` sees the replacement through ``--replacement-campaign-dir/--replacement-config``
(``fit_dev_argv``; mode ``mac-fit-dev``, which takes the replacement directory beside the DEV copy when it holds a
replacement selection).

Every step is the production command in its own process (``chain._run``), like ``tests/t3_fake_vllm/chain.py``.
The seams are the ones the T3 chain already uses, parameterized by campaign:

- preflight's probe runner (``preflight_seam``). On the Mac the container-image identity probe is answered
  from ``mac_probes.IMAGE_IDENTITY``; on Linux (the image container, the T9 pod) it is the real probe (build
  receipt at ``/workspace/release-build-receipt.json`` against the image's baked release), as in
  ``preflight_seam.main`` (container dry-run 2026-12-16: the faked 2d digest refused
  ``CONTAINER_RUNTIME_IDENTITY_MISMATCH`` against the receipt of the image under test); the GPU probes and,
  with ``T3_LOCAL_FAKE_HARDWARE=1`` and the local-runner marker, vCPU/RAM/disk are faked as in the T9 dry-runs;
- collect's target-override test hook (``reduced_collect``): ``run_ids`` plus the attempt budget and
  completion target overrides, in-process, never written to a file.

Nothing else is changed: no config under ``configs/`` is edited, no step is skipped silently. Each step's
outcome (rc, wall time, refusal line) is appended to ``<out>/outcomes.jsonl``. A refused step stops the
campaign it belongs to; the driver then goes on only where the signed order allows it.

FINAL is sealed: this driver never reads ``sealed-final/`` content and never copies FINAL collect output
into the evidence; it keeps rc and the ``refused`` lines only.

Usage (inside the container, from the code root; see the sheet):
    python -m tests.t3_fake_vllm.rehearsal_three_campaigns run <scratch> <out> [--only STEP,...]
        [--lose-open-dev-selection-run [--loss-request-infix measurement]] [--topup STAGE/CELL ...] [--all-planned-runs]
        [--resume-after-dev] [--service-profile {estimate,scenario}] [--nvidia-smi-stub] [--rehearse-dev]
    python -m tests.t3_fake_vllm.rehearsal_three_campaigns mac-fit-dev <dev campaign copy> <asset root> <out>
    python -m tests.t3_fake_vllm.rehearsal_three_campaigns preflight-seam <root> <release> <campaign>
    python -m tests.t3_fake_vllm.rehearsal_three_campaigns collect-tiny <root> <manifest> <release> <campaign>
        <run_id,...> <budget> <target> <spool_dir> [<model>]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import sys
import time
import tomllib
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

DEV = "nvidia-campaign-v4-dev"
DEV_3B = "nvidia-campaign-v4-dev-3b"
FINAL = "nvidia-campaign-v4-final"
CAMPAIGNS = (DEV, DEV_3B, FINAL)
# contingent DEV campaigns (record 1 of 2026-12-07 §6.1 a/b; batch plan I3, I4/I4b)
REPLACEMENT = "nvidia-campaign-v4-dev-replacement"
TOPUP = "nvidia-campaign-v4-dev-topup"
MODELS = ("main7b", "external3b")
# the forced loss stalls one request this long past the signed client timeout ([limits] request_timeout_s)
LOSS_STALL_MARGIN_S = 30.0
TINY_BUDGET = 22
TINY_TARGET = 20
# Generous cost approvals so the candidate ETA (fake engine at about 3 rps) never decides the outcome.
COST_MAX_SECONDS = 400_000.0
COST_MAX_USD = 260.0
# --all-planned-runs (batch plan (iii) R2): one collect names every planned run, so its timeout grows with the count
COLLECT_TIMEOUT_PER_RUN_S = 900.0
# R2 run 3, D6 (d) (reviewer ruling 2026-12-11 item 50 (d)): the operator name the driver gives
# ``resolve-unconfirmed-stop`` at the forced unconfirmed stop (a rehearsal stand-in, never the researcher's name)
REHEARSAL_OPERATOR = "REHEARSAL_DRIVER (three-campaign rehearsal; not an operator signature)"
# reviewer round-19 ruling B.1 (gap G-e): the FAKE nvidia-smi the T9 CPU pod puts on PATH for step S5a only
NVIDIA_SMI_STUB_DIR = Path(__file__).resolve().parents[1] / "t9" / "fake_nvidia_smi"
NVIDIA_SMI_STUB_LOG = "fake-nvidia-smi-calls.log"  # under <out>: one line per stub call
NEGATIVE_GPU_PROBE_REFUSAL = "GPU_COMPUTE_PROCESS_OR_PROBE_FAILED"
# reviewer ruling 2026-12-14 item 53: the post-resume probe's answer when resolve wrote a new record
PROBE_WROTE_A_RECORD = "PROBE_WROTE_A_RECORD"
# Reviewer round-20 ruling C.0 (a) points 2, 4, 5: ``--rehearse-dev`` runs the DEV rehearsal of the operator sheet
# (section D.1) between DEV freeze and DEV collect, on Linux only (the rehearsal root is code-fixed under /workspace).
# Pass criterion as pilot 2's C8R: PASS -> DEV goes on without asking; INCONCLUSIVE (cap stop) or NO_GO -> DEV stops
# (stop and ask). The cap is the code's (signed rehearsal-cap record 2026-12-15, option (b): 18 600 s / 11.5 USD).
DEV_REHEARSAL_EXPORT = "dev-rehearsal-001"
DEV_REHEARSAL_STEPS = ("rehearsal-hash-before", "rehearsal-init", "rehearsal-collect", "rehearsal-stop-owned",
                       "rehearsal-verify", "rehearsal-export", "rehearsal-verify-copy", "rehearsal-check")
DEV_REHEARSAL_COLLECT_TIMEOUT_S = 19_200.0  # the code cap (18 600 s, signed record 2026-12-15) + 600 s start/stop
# Reviewer round-24 ruling B.4: DEV ``candidate-main`` and ``freeze`` carry the pilot-2 timing prior, as the main
# rental's do (run-limits operator addendum 2026-11-25 §3: the same file for both; operator sheet section F). Test side
# only: the file is the ``timing-prior`` output of the pilot-2 export (byte-identical to
# ~/paper1-results/nvidia-campaign-v4-pilot-pilot2/timing-prior-001.json), never edited, its SHA-256 checked before use.
# With it the DEV freeze writes per-run warm-up timeouts (L2), binds the L6 feasibility report, and the DEV rehearsal
# adds the L7 runs (6-run set). Its gpu_name equals the seam's fake nvidia-smi answer (mac_probes.NVIDIA_SMI).
DEV_TIMING_PRIOR = Path(__file__).resolve().parents[1] / "data" / "pilot2-timing-prior.json"
DEV_TIMING_PRIOR_SHA256 = "e5a7d6b65e993cd1fbaa17cd4328def198ea6808a95f74b78d18c200cd616ad7"
TIMING_PRIOR_CAMPAIGNS = (DEV, DEV_3B)  # round-30 D(4): DEV-3B too, as on the main-rental sheet


def timing_prior_args(cid: str, prior: Path = DEV_TIMING_PRIOR) -> list[str]:
    """``["--timing-prior", <file>]`` for a campaign in ``TIMING_PRIOR_CAMPAIGNS``, else ``[]``. Refuses (ValueError) a
    file whose SHA-256 is not the pilot-2 prior's."""
    if cid not in TIMING_PRIOR_CAMPAIGNS:
        return []
    digest = hashlib.sha256(Path(prior).read_bytes()).hexdigest()
    if digest != DEV_TIMING_PRIOR_SHA256:
        raise ValueError(f"TIMING_PRIOR_DIGEST_MISMATCH: {prior} has {digest}, expected {DEV_TIMING_PRIOR_SHA256}")
    return ["--timing-prior", str(prior)]


# the lost run's ledger shape at the unconfirmed stop of item 50 (D6): not the replaceable CLIENT_TIMEOUT_CONFIRMED_STOP
UNCONFIRMED_LOSS_REASON = "BUDGET_CEILING_EXCEEDED"


# ---- the two in-process seams (run as their own processes by the driver) -----------------------

def preflight_seam_main(argv: list[str]) -> int:
    """``paper1ctl preflight`` for ``campaign`` with the T3 probe seam (see the module docstring)."""
    import paper1.nvidia_qualification as q
    from paper1 import nvidia_commands as cmds
    from tests.t3_fake_vllm.mac_probes import (
        IMAGE_IDENTITY,
        VLLM_HELP,
        faked_answers,
        mac_probe_runner,
    )
    from tests.t3_fake_vllm.preflight_seam import linux_answers, next_capture

    root, release, campaign = argv
    real_make = q.make_system_probe_runner
    # R1 (batch plan (iii)): per-capture answers from the campaign id and its capture count
    record_dir = Path(os.environ.get("FAKE_VLLM_RECORD_DIR") or Path(root).parent / "record")
    capture = next_capture(record_dir, campaign)
    if platform.system() == "Darwin":
        answers = faked_answers(IMAGE_IDENTITY, campaign_id=campaign, capture=capture)
    else:  # the real image-identity probe (module docstring; container dry-run 2026-12-16)
        answers = linux_answers(campaign_id=campaign, capture=capture)

    def make(**kw: Any) -> Callable[[str], str]:
        return mac_probe_runner(real_make(**kw), answers, VLLM_HELP)

    q.make_system_probe_runner = make
    return cmds.campaign_main(["preflight", "--campaign", campaign, "--root", root, "--release", release])


# R2 run 3 tiny loss probe (2026-12-14): on the Mac host the production ``resolve-unconfirmed-stop`` refuses
# PROC_SCAN_UNAVAILABLE (no /proc; nor /proc/net/tcp, ``ss`` or ``nvidia-smi``). The pod is Linux and is not affected.
# ``resolve-seam`` runs the production command with Mac stand-ins for the three system probes (module docstring of
# tests/test_rehearsal_mac_resolve_seam.py); ``main`` uses it only off Linux.
MAC_GPU_PROBE_ANSWER = ""  # FAKED_ON_MAC: no NVIDIA GPU, so no foreign GPU compute process


def parse_ps_rows(text: str) -> list[tuple[int, int, list[str]]]:
    """``ps -axww -o pid=,ppid=,command=`` lines -> (pid, ppid, argv split on white space)."""
    rows = []
    for line in text.splitlines():
        toks = line.split()
        if len(toks) >= 3 and toks[0].isdigit() and toks[1].isdigit():
            rows.append((int(toks[0]), int(toks[1]), toks[2:]))
    return rows


def mac_ps_rows() -> list[tuple[int, int, list[str]]]:
    import subprocess

    done = subprocess.run(["ps", "-axww", "-o", "pid=,ppid=,command="], capture_output=True, text=True, check=True)
    return parse_ps_rows(done.stdout)


def mac_proc_snapshot(proc_root: Path, rows: Sequence[tuple[int, int, list[str]]]) -> Path:
    """A ``/proc``-shaped directory of ``rows``: ``<pid>/cmdline`` (argv NUL-separated) and ``<pid>/stat`` (ppid in
    field 4), the two files the production scan and ``own_ancestor_pids`` read."""
    proc_root.mkdir(parents=True, exist_ok=False)
    for pid, ppid, args in rows:
        d = proc_root / str(pid)
        d.mkdir()
        (d / "cmdline").write_bytes(b"\0".join(a.encode("utf-8") for a in args) + b"\0")
        comm = Path(args[0]).name if args else "?"
        (d / "stat").write_text(f"{pid} ({comm}) S {ppid} 0 0\n", encoding="utf-8")
    return proc_root


def parse_lsof_listening_ports(text: str) -> str:
    """``lsof -nP -iTCP -sTCP:LISTEN`` -> the listening ports, space-separated and sorted (the format of
    ``nvidia_qualification._probe_listening_ports``)."""
    ports = set()
    for line in text.splitlines()[1:]:
        m = re.search(r":(\d+) \(LISTEN\)\s*$", line)
        if m:
            ports.add(int(m.group(1)))
    return " ".join(str(p) for p in sorted(ports))


def mac_listening_ports() -> str:
    import subprocess

    done = subprocess.run(["lsof", "-nP", "-iTCP", "-sTCP:LISTEN"], capture_output=True, text=True, check=False)
    if done.returncode not in (0, 1):  # 1: nothing listens
        return "ERROR:LISTENING_PORTS_PROBE_FAILED"
    return parse_lsof_listening_ports(done.stdout)


def resolve_seam_main(argv: list[str]) -> int:
    """``paper1ctl resolve-unconfirmed-stop --campaign <cid> --root <root> --operator <op>`` (the production command,
    ``nvidia_commands.campaign_main``) with the Mac stand-ins for /proc, the port probe and the GPU probe."""
    import functools
    import tempfile

    import paper1.nvidia_campaign as camp
    import paper1.nvidia_qualification as q
    from paper1 import nvidia_commands as cmds

    root, campaign, operator = argv
    tmp = Path(tempfile.mkdtemp(prefix="p1-r2-mac-proc-"))
    saved = (camp.resolve_unconfirmed_stop, q._probe_foreign_gpu_pids, q._probe_listening_ports)
    try:
        proc = mac_proc_snapshot(tmp / "proc", mac_ps_rows())
        camp.resolve_unconfirmed_stop = functools.partial(saved[0], proc_root=proc)
        q._probe_foreign_gpu_pids = lambda *_a, **_k: MAC_GPU_PROBE_ANSWER
        q._probe_listening_ports = lambda *_a, **_k: mac_listening_ports()
        return cmds.campaign_main(["resolve-unconfirmed-stop", "--campaign", campaign, "--root", root,
                                   "--operator", operator])
    finally:
        camp.resolve_unconfirmed_stop, q._probe_foreign_gpu_pids, q._probe_listening_ports = saved
        shutil.rmtree(tmp, ignore_errors=True)


def collect_tiny_main(argv: list[str]) -> int:
    """Production ``collect`` with the target-override test hook only (as ``reduced_collect``)."""
    from paper1 import nvidia_commands as cmds

    root, manifest, release, campaign, run_ids, budget, target, spool, *model = argv
    hooks = {
        "test_allow_target_overrides": True,
        "runtime_config": {
            "run_ids": run_ids.split(","),
            "attempt_budget_override": int(budget),
            "completion_target_override": int(target),
        },
    }
    block = ["--model", model[0]] if model else []  # FINAL v4: one model's block per collect (ruling Q19)
    return cmds.campaign_main(
        ["collect", "--campaign", campaign, "--root", root, "--manifest", manifest, "--release", release,
         "--spool-dir", spool, *block],
        runtime_hooks=hooks,
    )


# ---- contingent stages: pure helpers ---------------------------------------------------------------

def first_replaceable_dev_run() -> str:
    """The DEV OPEN-DEV SELECTION run the loss switch loses: the first replaceable run in DEV's run-table order
    (the order the replacement tool names lost runs in; reviewer ruling 2026-12-09 Q35)."""
    from paper1 import nvidia_commands as cmds

    order = cmds._dev_run_table_order()
    return min(cmds.replaceable_dev_runs(), key=order.__getitem__)


def client_timeout_loss_env(run_id: str, request_timeout_s: float, *, request_infix: str = "req") -> dict[str, str]:
    """Fake-engine fault that loses ``run_id`` to a client timeout: its first measured request (ids
    ``<run_id>-<request_infix>-<k>``; v4 measured ids use ``measurement``, see ``split_loss_infix_option``; warm-up ids
    ``warmup-<run_id>-a<k>`` / ``<run_id>-warmup-<k>`` do not match) stops after its first chunk for longer
    than the signed request timeout, once. The client times out, the engine is confirmed quiescent, and the run ends
    PARTIAL CLIENT_TIMEOUT_CONFIRMED_STOP (the loss record 1 §6.1 a replaces)."""
    return {"FAKE_VLLM_STALL_MID_STREAM_MATCH": f"{run_id}-{request_infix}-", "FAKE_VLLM_STALL_MID_STREAM_COUNT": "1",
            "FAKE_VLLM_STALL_MID_STREAM_S": str(float(request_timeout_s) + LOSS_STALL_MARGIN_S)}


# R2 run 2 (2026-12-10): a v4 DEV run's measured requests carry the workload inventory's ids
# ``<run_id>-measurement-<00000>`` (nvidia_workload), not ``<run_id>-req-<k>``; the default is kept (pinned) and
# ``--loss-request-infix measurement`` names the measured ids (tests/test_rehearsal_loss_request_ids.py).
LOSS_REQUEST_INFIX_DEFAULT = "req"


def split_loss_infix_option(argv: Sequence[str]) -> tuple[dict[str, Any], list[str]]:
    """``--loss-request-infix INFIX`` (default ``req``): the middle part of the lost run's measured request ids the
    fake engine stalls. Returns the option and the remaining ``run`` options."""
    rest: list[str] = []
    infix = LOSS_REQUEST_INFIX_DEFAULT
    it = iter(argv)
    for a in it:
        if a == "--loss-request-infix":
            infix = next(it)
        else:
            rest.append(a)
    return {"loss_request_infix": infix}, rest


# R2 run 3 addendum (researcher approval in chat 2026-12-14): the fake engine's service profile for every step that
# took ``chain.SERVICE_TIME_ESTIMATE_ENV`` (estimate, ``qualify --model``, collect, closing-check). ``estimate`` (the
# default) keeps every step as before; ``scenario`` is ``chain.scenario_service_time_env`` (1 000 ms + 0.4 ms/token,
# lengthened when the measured load-generator ceiling is too low). R2 run 2: about 88 % of the DEV and DEV-3B collect
# time was the signed 200-completion warm-up per run at about 5.3 s per request. Test harness only; the warm-up count,
# configs and signed values are unchanged (tests/test_rehearsal_service_profile.py).
SERVICE_PROFILES = ("estimate", "scenario")
SERVICE_PROFILE_DEFAULT = "estimate"


def split_closing_auth_option(argv: Sequence[str]) -> tuple[dict[str, Any], list[str]]:
    """``--closing-auth`` (R2 run 4 finding, ``tests/test_rehearsal_closing_authorization.py``): S6 is staged,
    installed and signed like qualify (``Rehearsal.stage_auth``), so ``closing-check`` gets the sheet's
    ``--authorization <FINAL>/manifest/closing-authorization.json``. Default ON since reviewer round-17 ruling item 62
    (F1; pinned order updated); ``--closing-auth`` is still accepted, ``--no-closing-auth`` turns it off (only to
    reproduce the run 2-3 AUTH_IS_NONE refusal)."""
    rest = [a for a in argv if a not in ("--closing-auth", "--no-closing-auth")]
    return {"closing_auth": "--no-closing-auth" not in argv}, rest


def split_gpu_stub_option(argv: Sequence[str]) -> tuple[dict[str, Any], list[str]]:
    """``--nvidia-smi-stub`` (T9 CPU pod, reviewer round-19 ruling B.1): returns the option and the other options."""
    rest = [a for a in argv if a != "--nvidia-smi-stub"]
    return {"nvidia_smi_stub": len(rest) != len(argv)}, rest


def split_dev_rehearsal_option(argv: Sequence[str]) -> tuple[dict[str, Any], list[str]]:
    """``--rehearse-dev`` (round-20 ruling C.0 (a) point 4; T9 S5): returns the option and the other options."""
    rest = [a for a in argv if a != "--rehearse-dev"]
    return {"rehearse_dev": len(rest) != len(argv)}, rest


def dev_rehearsal_verdict(facts: dict[str, Any]) -> tuple[str, list[str]]:
    """Pilot 2's C8R reading (guide C8R8 reading rule; round-20 ruling C.0 (a) point 5), pod side and verify-copy:
    a collect stopped by its cap (``BUDGET_CEILING_EXCEEDED``) is INCONCLUSIVE (never rerun); any command not as
    required, an unconfirmed stop, a missing marker or export, or a changed DEV directory is NO_GO; else PASS.
    PASS: the operator continues without asking. INCONCLUSIVE or NO_GO: stop and ask."""
    bad = [name for name in ("init", "stop_owned", "verify", "export", "verify_copy") if not facts.get(name)]
    if not facts.get("marker"):
        bad.append("marker REHEARSAL_NOT_EVIDENCE or init JSON rehearsal:true missing")
    if not facts.get("archive"):
        bad.append("no -REHEARSAL.tar in the export")
    if not facts.get("copy_verified"):
        bad.append("verify-copy did not print COPY_VERIFIED")
    if facts.get("unsafe_unconfirmed_stop"):
        bad.append("unconfirmed stop in the rehearsal ledger")
    if not facts.get("dev_unchanged"):
        bad.append("the DEV campaign directory changed")
    if bad:
        return "NO_GO", bad
    if facts.get("cap_stop"):
        return "INCONCLUSIVE", ["rehearsal collect stopped by its cap (BUDGET_CEILING_EXCEEDED); never rerun"]
    if not facts.get("collect"):
        return "NO_GO", ["rehearsal collect rc != 0 without a cap stop"]
    return "PASS", []


def split_service_profile_option(argv: Sequence[str]) -> tuple[dict[str, Any], list[str]]:
    """``--service-profile {estimate,scenario}`` (default ``estimate``). Returns the option and the remaining
    ``run`` options; an unknown profile raises ``ValueError`` (SERVICE_PROFILE_UNKNOWN)."""
    rest: list[str] = []
    profile = SERVICE_PROFILE_DEFAULT
    it = iter(argv)
    for a in it:
        if a == "--service-profile":
            profile = next(it)
        else:
            rest.append(a)
    if profile not in SERVICE_PROFILES:
        raise ValueError(f"SERVICE_PROFILE_UNKNOWN: {profile!r} (one of {SERVICE_PROFILES})")
    return {"service_profile": profile}, rest


def service_profile_env(profile: str, measure: Callable[[], dict[str, Any]]) -> tuple[dict[str, str], dict[str, Any]]:
    """The fake-engine env of ``profile`` and a record of how it was chosen. ``scenario`` measures the load-generator
    ceiling (``measure``, e.g. ``client_ceiling.measured_ceiling_rps``) and sizes the service time from it;
    ``estimate`` measures nothing."""
    from tests.t3_fake_vllm import chain

    if profile == "estimate":
        env = dict(chain.SERVICE_TIME_ESTIMATE_ENV)
        return env, {"profile": profile, "env": env}
    if profile != "scenario":
        raise ValueError(f"SERVICE_PROFILE_UNKNOWN: {profile!r}")
    ceiling = measure()
    rps = float(ceiling["ceiling_requests_per_s"])
    env = chain.scenario_service_time_env(rps)
    return env, {"profile": profile, "env": env, "ceiling_requests_per_s": rps, "ceiling": ceiling}


def config_request_timeout_s(config: Path) -> float:
    with config.open("rb") as fh:
        return float(tomllib.load(fh)["limits"]["request_timeout_s"])


def topup_selection_body(cells: Sequence[tuple[str, str]]) -> dict[str, Any]:
    """``manifest/topup-selection.json`` for the cells a failed gate names (schema of
    ``nvidia_commands.v4_topup_selection``; each cell's gate from ``V4_TOPUP_GATE_BY_STAGE``, unknown stage -> the
    stage itself, so that the collect-side check refuses it by name)."""
    from paper1 import nvidia_commands as cmds
    from paper1.nvidia_contract import V4_TOPUP_GATE_BY_STAGE

    return {"schema": cmds.TOPUP_SELECTION_SCHEMA,
            "cells": [{"stage": st, "cell_id": cell, "gate": V4_TOPUP_GATE_BY_STAGE.get(st, st)} for st, cell in cells]}


def fit_dev_argv(python: str, campaign_dir: Path, asset_root: Path, out: Path, *,
                 replacement_campaign_dir: Path | None = None, rehearsal: bool = True,
                 topup_campaign_dir: Path | None = None) -> list[str]:
    """``python -m analysis.main.pipeline_v4 fit-dev`` for main7b on an exported DEV copy; with a replacement
    campaign, its directory and its config (the campaign's own ``manifest/<id>.toml`` copy) are passed, so the
    COMPLETE replacement runs take the lost runs' places (batch plan I3, analysis side; signed note of 2026-12-08
    line 1) and FEWER_SELECTION_RUNS is read from the same chain (F13). With a top-up campaign, its directory and its
    config copy are passed too (reviewer ruling 2026-12-09 Q41: the COMPLETE top-up TRAIN runs join the TRAIN rows;
    q41-report point 4, batch plan (iii) R2)."""
    argv = [python, "-m", "analysis.main.pipeline_v4", "fit-dev", "--model-id", "main7b", "--out", str(out),
            "--campaign-dir", str(campaign_dir), "--asset-root", str(asset_root),
            "--config", str(Path(campaign_dir) / "manifest" / f"{DEV}.toml")]
    if rehearsal:
        argv.append("--rehearsal")
    if replacement_campaign_dir is not None:
        d = Path(replacement_campaign_dir)
        argv += ["--replacement-campaign-dir", str(d), "--replacement-config", str(d / "manifest" / f"{REPLACEMENT}.toml")]
    if topup_campaign_dir is not None:
        t = Path(topup_campaign_dir)
        argv += ["--topup-campaign-dir", str(t), "--topup-config", str(t / "manifest" / f"{TOPUP}.toml")]
    return argv


def replacement_dir_beside(campaign_dir: Path) -> Path | None:
    """The replacement campaign directory next to the DEV copy, when it holds a replacement selection."""
    from paper1 import nvidia_commands as cmds

    d = Path(campaign_dir).parent / REPLACEMENT
    return d if (d / cmds.REPLACEMENT_SELECTION_NAME).is_file() else None


def topup_dir_beside(campaign_dir: Path) -> Path | None:
    """The top-up campaign directory next to the DEV copy, when it holds a top-up selection."""
    from paper1 import nvidia_commands as cmds

    d = Path(campaign_dir).parent / TOPUP
    return d if (d / cmds.TOPUP_SELECTION_NAME).is_file() else None


def mac_fit_dev_main(argv: list[str]) -> int:
    """Mac part: the 7B ``fit-dev`` on the exported DEV copy (output under ``~/paper1-results/rehearsal/``)."""
    campaign_dir, asset_root, out = (Path(a) for a in argv)
    cmd = fit_dev_argv(sys.executable, campaign_dir, asset_root, out,
                       replacement_campaign_dir=replacement_dir_beside(campaign_dir),
                       topup_campaign_dir=topup_dir_beside(campaign_dir))
    print("$ " + " ".join(cmd), flush=True)
    import subprocess

    return subprocess.run(cmd, cwd=Path(__file__).resolve().parents[2], check=False).returncode


def split_size_options(argv: Sequence[str]) -> tuple[dict[str, Any], list[str]]:
    """``--all-planned-runs`` (batch plan (iii) R2): every planned run of DEV, DEV-3B and FINAL at the tiny size,
    so that the Mac side reaches fit-dev (nine OPEN-DEV SELECTION runs), G2 and S6 closing-check (every planned
    FINAL run terminal). Returns the option and the remaining ``run`` options."""
    rest = [a for a in argv if a != "--all-planned-runs"]
    return {"all_planned_runs": len(rest) != len(argv)}, rest


def parse_run_options(argv: Sequence[str]) -> dict[str, Any]:
    """The contingent-stage options of ``run`` (see the module docstring)."""

    def cell(text: str) -> tuple[str, str]:
        stage, sep, cell_id = text.partition("/")
        if not sep or not stage or not cell_id:
            raise argparse.ArgumentTypeError(f"{text!r} is not STAGE/CELL")
        return stage, cell_id

    p = argparse.ArgumentParser(prog="rehearsal_three_campaigns run <scratch> <out>")
    p.add_argument("--lose-open-dev-selection-run", action="store_true")
    p.add_argument("--topup", type=cell, action="append", default=[], metavar="STAGE/CELL")
    ns = p.parse_args(list(argv))
    return {"lose_open_dev_selection_run": bool(ns.lose_open_dev_selection_run), "topup_cells": tuple(ns.topup)}


def release_root_env(paper1_file: str, project: Path, env: dict[str, str]) -> dict[str, str]:
    """Q44 installed layout (reviewer ruling 2026-12-10 Q44; batch plan (iii) R2 run 2): when the harness venv's
    ``paper1`` is not this tree's ``src`` (a non-editable install, as in the image), the release root is named the way
    the image's ``session.env`` names it, ``PAPER1_RELEASE_ROOT`` = the code root the driver runs (``chain.PROJECT``).
    ``chain.chain_env`` drops the caller's ``PAPER1_*`` and sources no ``session.env`` on the Mac. A value already set
    (Linux: ``session.env``) is never overridden; the editable layout gets nothing."""
    from paper1.nvidia_release import RELEASE_ROOT_ENV

    if env.get(RELEASE_ROOT_ENV):
        return {}
    if Path(paper1_file).resolve().is_relative_to((Path(project) / "src").resolve()):
        return {}
    return {RELEASE_ROOT_ENV: str(project)}


def adopt_release_root(env: dict[str, str], environ: Any = None) -> str | None:
    """The driver's own process reads the release root too (``first_replaceable_dev_run``, the replacement and top-up
    selections call ``nvidia_release.release_root`` in-process), so it takes ``PAPER1_RELEASE_ROOT`` from the steps'
    env (``session.env`` on Linux, ``release_root_env`` in the installed layout) when its own environment lacks it.
    Container dry-run 2026-12-16: ``run-t9.sh`` runs from an SSH-started shell that has not sourced ``session.env``,
    and the driver stopped at DEV collect with ``RELEASE_ROOT_NOT_FOUND``. A value already set is never overridden.
    Returns the value adopted, or None."""
    from paper1.nvidia_release import RELEASE_ROOT_ENV

    environ = os.environ if environ is None else environ
    value = env.get(RELEASE_ROOT_ENV)
    if not value or environ.get(RELEASE_ROOT_ENV):
        return None
    environ[RELEASE_ROOT_ENV] = value
    return value


# ---- the driver ------------------------------------------------------------------------------

class Rehearsal:
    def __init__(self, scratch: Path, out: Path) -> None:
        from tests.t3_fake_vllm import chain

        self.chain = chain
        self.scratch = scratch
        self.out = out
        out.mkdir(parents=True, exist_ok=True)
        self.root = chain.prepare_scratch(scratch, build_tree=not chain.ON_LINUX)
        self.logs = scratch / "logs"
        self.env = chain.chain_env(scratch)
        self.env.update(release_root_env(chain.venv_paper1_file(self.env), chain.PROJECT, self.env))
        adopt_release_root(self.env)
        self.py = str(chain.HARNESS_VENV / "bin" / "python")
        self.ctl = str(chain.HARNESS_VENV / "bin" / "paper1ctl")
        self.outcomes = out / "outcomes.jsonl"
        self.stopped: set[str] = set()
        self.set_options()
        self.set_closing_auth(True)  # reviewer round-17 ruling item 62 (F1)
        self.set_sizes()

    def set_options(self, *, lose_open_dev_selection_run: bool = False,
                    topup_cells: Sequence[tuple[str, str]] = (),
                    loss_request_infix: str = LOSS_REQUEST_INFIX_DEFAULT) -> None:
        """Contingent stages (module docstring); the defaults keep the 2026-12-07 order."""
        self.lose_run = bool(lose_open_dev_selection_run)
        self.loss_request_infix = str(loss_request_infix)
        self.topup_cells = tuple((str(a), str(b)) for a, b in topup_cells)

    def set_closing_auth(self, on: bool) -> None:
        """``--closing-auth`` (``split_closing_auth_option``; default on, reviewer round-17 ruling item 62)."""
        self._closing_auth = bool(on)

    def set_service_env(self, env: dict[str, str] | None) -> None:
        """``--service-profile`` (``service_profile_env``): None keeps ``chain.SERVICE_TIME_ESTIMATE_ENV``."""
        self._service_env = dict(env) if env else None

    def service_env(self) -> dict[str, str]:
        """The fake-engine env of every step that took ``chain.SERVICE_TIME_ESTIMATE_ENV``."""
        env = getattr(self, "_service_env", None)
        return dict(env) if env else dict(self.chain.SERVICE_TIME_ESTIMATE_ENV)

    def set_resolve_seam(self, on: bool) -> None:
        """``resolve-seam`` for every ``resolve-unconfirmed-stop`` (the Mac host; see ``resolve_seam_main``)."""
        self._resolve_seam = bool(on)

    def resolve_argv(self) -> tuple[list[str], dict[str, str] | None]:
        """The operator's ``resolve-unconfirmed-stop`` for DEV, or its Mac seam."""
        if not getattr(self, "_resolve_seam", False):
            return [self.ctl, "resolve-unconfirmed-stop", "--campaign", DEV, "--root", str(self.root), "--operator",
                    REHEARSAL_OPERATOR], None
        env = {"PYTHONPATH": os.pathsep.join([str(self.chain.TESTS_ROOT), *[p for p in [self.env.get("PYTHONPATH")] if p]])}
        return [self.py, "-m", "tests.t3_fake_vllm.rehearsal_three_campaigns", "resolve-seam", str(self.root), DEV,
                REHEARSAL_OPERATOR], env

    def set_dev_rehearsal(self, on: bool) -> None:
        """``--rehearse-dev`` (``split_dev_rehearsal_option``): the DEV rehearsal between DEV freeze and collect."""
        self._dev_rehearsal = bool(on)

    def set_gpu_probe_stub(self, on: bool) -> None:
        """``--nvidia-smi-stub`` (``split_gpu_stub_option``): the negative probe, then the stub on PATH for S5a."""
        self._gpu_probe_stub = bool(on)

    def gpu_probe_stub_env(self) -> dict[str, str]:
        """PATH with ``NVIDIA_SMI_STUB_DIR`` first, and the stub's call log under ``<out>``."""
        base = self.env.get("PATH", os.environ.get("PATH", ""))
        return {"PATH": os.pathsep.join([str(NVIDIA_SMI_STUB_DIR), *([base] if base else [])]),
                "T9_FAKE_NVIDIA_SMI_LOG": str(self.out / NVIDIA_SMI_STUB_LOG)}

    def _stub_in_use(self) -> bool:
        return bool(getattr(self, "_gpu_probe_stub", False)) and not getattr(self, "_resolve_seam", False)

    def resolve_env(self, seam_env: dict[str, str] | None) -> dict[str, str] | None:
        """The env of a resolve call of S5a: the seam's (Mac) or, with the stub in use, the stub's PATH."""
        if not self._stub_in_use():
            return seam_env
        return {**(seam_env or {}), **self.gpu_probe_stub_env()}

    def set_sizes(self, *, all_planned_runs: bool = False) -> None:
        """``--all-planned-runs`` (``split_size_options``); the default keeps the 2026-12-07 tiny picks."""
        self.all_planned_runs = bool(all_planned_runs)

    def run_ids_for(self, cid: str, picks: list[tuple[str, str | None]]) -> list[str]:
        """The tiny picks, or every planned run of ``cid`` (config run-table order) with ``--all-planned-runs``."""
        if not getattr(self, "all_planned_runs", False):
            return self.tiny_run_ids(cid, picks)
        from paper1.nvidia_contract import expand_runs, load_campaign

        return [str(r.run_id) for r in expand_runs(load_campaign(self.chain.PROJECT / "configs" / f"{cid}.toml"))]

    # -- bookkeeping
    def camp(self, cid: str) -> Path:
        return self.root / cid

    def record(self, step: str, campaign: str | None, argv: list[str] | None, rc: int | None, wall_s: float,
               status: str, reason: str = "", **extra: Any) -> None:
        row = {"step": step, "campaign": campaign, "rc": rc, "status": status, "wall_s": round(wall_s, 1),
               "ended_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "reason": reason[:1500],
               "argv": [str(a) for a in argv] if argv else None, **extra}
        with self.outcomes.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, sort_keys=True) + "\n")
        print(f"[{row['ended_utc']}] {step}: {status} rc={rc} {wall_s:.0f}s {reason[:300]}".rstrip(), flush=True)

    @staticmethod
    def refusal_lines(text: str) -> str:
        keep = [ln.strip() for ln in text.splitlines()
                if "refused" in ln or "REFUSED" in ln or '"error"' in ln or "Error" in ln or "FAILED" in ln]
        return " | ".join(keep[-4:])

    def run(self, step: str, campaign: str | None, argv: list[str], *, extra_env: dict[str, str] | None = None,
            timeout: float = 7200, sealed: bool = False, stdout_to: Path | None = None) -> bool:
        env = {**self.env, **(extra_env or {})}
        log = self.logs / f"{step}.log"
        t0 = time.monotonic()
        try:
            proc = self.chain._run(argv, env, log, timeout)
        except Exception as exc:  # noqa: BLE001 - a timeout or spawn failure is an outcome too
            self.record(step, campaign, argv, None, time.monotonic() - t0, "ERROR", f"{type(exc).__name__}: {exc}")
            return False
        wall = time.monotonic() - t0
        if stdout_to is not None and not sealed:  # a tool's JSON answer kept as evidence (never FINAL content)
            stdout_to.parent.mkdir(parents=True, exist_ok=True)
            stdout_to.write_text(proc.stdout, encoding="utf-8")
        reason = self.refusal_lines(proc.stderr + "\n" + proc.stdout)
        if sealed:  # FINAL collect: keep rc and refusal lines only; the log stays in the scratch tree
            log.write_text(f"$ {' '.join(argv)}\nrc={proc.returncode}\n--- refusal lines only (sealed FINAL)\n"
                           f"{reason}\n", encoding="utf-8")
        ok = proc.returncode == 0
        self.record(step, campaign, argv, proc.returncode, wall, "PASS" if ok else "REFUSED", "" if ok else reason)
        return ok

    def py_step(self, step: str, campaign: str | None, fn: Callable[[], dict[str, Any] | None]) -> bool:
        t0 = time.monotonic()
        try:
            extra = fn() or {}
        except Exception as exc:  # noqa: BLE001
            self.record(step, campaign, None, None, time.monotonic() - t0, "REFUSED", f"{type(exc).__name__}: {exc}")
            return False
        self.record(step, campaign, None, 0, time.monotonic() - t0, "PASS", **extra)
        return True

    # -- generic campaign steps
    def init(self, cid: str) -> bool:
        c = self.chain
        return self.run(f"{cid}.init", cid, [self.py, str(c.PREPARE), "init-campaign", "--campaign", cid,
                                             "--root", str(self.root), "--workload-root", str(c.WORKLOAD_ROOT),
                                             "--release", str(c.RELEASE), "--receipt", str(c.ASSETS_RECEIPT)],
                        timeout=1200)

    def preflight(self, cid: str) -> bool:
        env = {"PYTHONPATH": os.pathsep.join([str(self.chain.TESTS_ROOT), *[p for p in [self.env.get("PYTHONPATH")] if p]])}
        return self.run(f"{cid}.preflight", cid, [self.py, "-m", "tests.t3_fake_vllm.rehearsal_three_campaigns",
                                                  "preflight-seam", str(self.root), str(self.chain.RELEASE), cid],
                        extra_env=env, timeout=1200)

    def stage_auth(self, cid: str, scope: str) -> Path | None:
        c = self.chain
        camp = self.camp(cid)
        out = camp / "manifest" / f"prepared-{scope}"
        max_s, max_usd = c.STAGE_LIMITS.get(scope, ("14400", "10.0"))
        if not self.run(f"{cid}.stage-{scope}", cid,
                        [self.py, str(c.PREPARE), "stage", "--campaign", cid, "--root", str(self.root), "--scope",
                         scope, "--release", str(c.RELEASE), "--max-seconds", max_s, "--max-usd", max_usd,
                         "--hourly-rate-usd", str(c.HOURLY_RATE_USD), "--output-dir", str(out)], timeout=600):
            return None
        install = (
            "import importlib.util, pathlib, sys\n"
            "spec = importlib.util.spec_from_file_location('prep', sys.argv[1])\n"
            "mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)\n"
            "mod.install_active_stage_manifest(pathlib.Path(sys.argv[2]), campaign_id=sys.argv[3], stage_scope=sys.argv[5],\n"
            "    candidate_stage_manifest=pathlib.Path(sys.argv[4]))\n"
        )
        if not self.run(f"{cid}.install-{scope}", cid,
                        [self.py, "-c", install, str(c.PREPARE), str(camp), cid, str(out / "stage-manifest.json"), scope],
                        timeout=120):
            return None
        auth = camp / "manifest" / f"{scope}-authorization.json"
        if not self.run(f"{cid}.sign-{scope}", cid,
                        ["bash", "-c", 'source "$0"; p1_sign_auth "$@"', str(c.SIGN_HELPERS),
                         str(out / "authorization.request.json"), str(auth), c.TEST_SIGNER], timeout=120):
            return None
        return auth

    def qualify(self, cid: str) -> bool:
        auth = self.stage_auth(cid, "qualify")
        if auth is None:
            return False
        return self.run(f"{cid}.qualify", cid, [self.ctl, "qualify", "--campaign", cid, "--root", str(self.root),
                                                "--authorization", str(auth)], timeout=5400)

    def qualify_model(self, cid: str, model_id: str) -> bool:
        """Record 1 §9.5, ruling 2026-12-08 (second) Q17/Q19: ``qualify --model`` right before that model's
        block, with the qualify stage authorization of the campaign (its two DEV-opening replicates)."""
        auth = self.camp(cid) / "manifest" / "qualify-authorization.json"
        c = self.chain
        return self.run(f"{cid}.qualify-{model_id}", cid,
                        [self.ctl, "qualify", "--campaign", cid, "--root", str(self.root), "--authorization",
                         str(auth), "--model", model_id, "--release", str(c.RELEASE)],
                        extra_env=self.service_env(), timeout=5400)

    def estimate(self, cid: str) -> bool:
        auth = self.stage_auth(cid, "estimate")
        if auth is None:
            return False
        c = self.chain
        return self.run(f"{cid}.estimate", cid, [self.ctl, "estimate", "--campaign", cid, "--root", str(self.root),
                                                 "--authorization", str(auth), "--release", str(c.RELEASE)],
                        extra_env=self.service_env(), timeout=c.ESTIMATE_COMMAND_TIMEOUT_S)

    def freeze(self, cid: str) -> bool:
        c = self.chain
        camp = self.camp(cid)
        cost = camp / "manifest" / "operator-cost-approval.json"
        if not cost.exists():
            cost.write_text(json.dumps({
                "schema_version": "paper1-nvidia-cost-approval-v1", "campaign_id": cid, "max_seconds": COST_MAX_SECONDS,
                "max_usd": COST_MAX_USD, "hourly_rate_usd": c.HOURLY_RATE_USD, "operator_cost_approved": True,
                "approved_by": c.TEST_SIGNER,
            }, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        out = camp / "manifest" / "prepared-main"
        if not self.run(f"{cid}.candidate-main", cid, self.candidate_main_argv(cid, cost, out), timeout=1800):
            return False
        approvals = camp / "manifest" / "human-approvals.json"
        if not self.run(f"{cid}.sign-approvals", cid,
                        ["bash", "-c", 'source "$0"; p1_sign_approvals "$@"', str(c.SIGN_HELPERS),
                         str(out / "approvals.request.json"), str(approvals), c.TEST_SIGNER,
                         c.TEST_SUPERVISOR_STATEMENT], timeout=120):
            return False
        if not self.run(f"{cid}.sign-main", cid,
                        ["bash", "-c", 'source "$0"; p1_sign_auth "$@"', str(c.SIGN_HELPERS),
                         str(out / "main-authorization.request.json"), str(camp / "manifest" / "main-authorization.json"),
                         c.TEST_SIGNER], timeout=120):
            return False
        return self.run(f"{cid}.freeze", cid, self.freeze_argv(cid, approvals), timeout=1800)

    def candidate_main_argv(self, cid: str, cost: Path, out: Path) -> list[str]:
        """``candidate-main`` of ``cid``; DEV adds the pilot-2 timing prior (round-24 ruling B.4)."""
        return [self.py, str(self.chain.PREPARE), "candidate-main", "--campaign", cid, "--root", str(self.root),
                "--cost-approval", str(cost), "--output-dir", str(out), *timing_prior_args(cid)]

    def freeze_argv(self, cid: str, approvals: Path) -> list[str]:
        """``freeze`` of ``cid``; DEV adds the same timing prior as its ``candidate-main`` (round-24 ruling B.4)."""
        return [self.ctl, "freeze", "--campaign", cid, "--root", str(self.root), "--approvals", str(approvals),
                *timing_prior_args(cid)]

    def tiny_run_ids(self, cid: str, picks: list[tuple[str, str | None]]) -> list[str]:
        """One run per (stage, cell_id or None) pick, seed 11 where it exists, lowest rho first."""
        from paper1.nvidia_contract import expand_runs, load_campaign

        cfg = load_campaign(self.camp(cid) / "manifest" / f"{cid}.toml")
        runs = list(expand_runs(cfg))
        chosen: list[str] = []
        for stage, cell in picks:
            cands = [r for r in runs if str(r.stage) == stage and (cell is None or str(getattr(r, "cell_id", "")) == cell)]
            cands.sort(key=lambda r: (int(getattr(r, "seed", 0)) != 11, float(getattr(r, "rho_nominal", 0) or 0),
                                      str(r.run_id)))
            if cands:
                chosen.append(str(cands[0].run_id))
        return chosen

    def collect(self, cid: str, run_ids: list[str], *, step: str | None = None, sealed: bool = False,
                model_id: str | None = None, fault_env: dict[str, str] | None = None) -> bool:
        c = self.chain
        camp = self.camp(cid)
        spool = self.scratch / "spool" / cid
        spool.parent.mkdir(parents=True, exist_ok=True)
        env = {**self.service_env(),
               "PYTHONPATH": os.pathsep.join([str(c.TESTS_ROOT), *[p for p in [self.env.get("PYTHONPATH")] if p]]),
               **(fault_env or {})}
        argv = [self.py, "-m", "tests.t3_fake_vllm.rehearsal_three_campaigns", "collect-tiny", str(self.root),
                str(camp / "manifest" / "main-authorization.json"), str(c.RELEASE), cid, ",".join(run_ids),
                str(TINY_BUDGET), str(TINY_TARGET), str(spool), *([model_id] if model_id else [])]
        timeout = max(7200.0, COLLECT_TIMEOUT_PER_RUN_S * len(run_ids))
        return self.run(step or f"{cid}.collect", cid, argv, extra_env=env, timeout=timeout, sealed=sealed)

    def stop_verify(self, cid: str, *, verify: bool = True) -> None:
        self.run(f"{cid}.stop-owned", cid, [self.ctl, "stop-owned", "--campaign", cid, "--root", str(self.root)],
                 timeout=600)
        self.session_status(cid, after_step=f"{cid}.stop-owned")
        if verify:
            self.run(f"{cid}.verify", cid, [self.ctl, "verify", "--campaign", cid, "--root", str(self.root),
                                            "--measurement-only"], timeout=1800)

    def session_status(self, cid: str, *, after_step: str) -> None:
        """Reviewer ruling 2026-12-14 item 54 (3): every run's session status, counted per status
        (``t9_post_checks.run_session_statuses``), printed and appended to ``session-status.jsonl``; not an
        outcomes row (the step order stays as pinned) and never a stop."""
        from tests.t3_fake_vllm.t9_post_checks import print_session_statuses, run_session_statuses

        try:
            rec = run_session_statuses(self.camp(cid))
        except Exception as exc:  # noqa: BLE001 - a print, never a stop
            rec = {"campaign_id": cid, "runs": {}, "counts": {}, "problem": f"{type(exc).__name__}: {exc}"}
        print_session_statuses(rec)
        with (self.out / "session-status.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"campaign": cid, "after_step": after_step, **rec}, sort_keys=True) + "\n")

    def export(self, cid: str, *, reuse_existing: bool = False) -> bool:
        dest = self.scratch / "exports" / cid
        if reuse_existing and sorted(dest.glob("*.tar")):
            self.record(f"{cid}.export", cid, None, None, 0.0, "INFO", "export of the first pass reused (not rerun)")
        elif not self.run(f"{cid}.export", cid, [self.ctl, "export", "--campaign", cid, "--root", str(self.root),
                                                 "--destination", str(dest)], timeout=1800):
            return False
        tars = sorted(dest.glob("*.tar"))
        sums = sorted(dest.glob("*.SHA256SUMS"))
        if not tars or not sums:
            self.record(f"{cid}.verify-copy", cid, None, None, 0.0, "REFUSED", f"no archive under {dest}")
            return False
        copy_dir = self.scratch / "copies" / cid
        copy_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(tars[0], copy_dir / tars[0].name)
        shutil.copy2(sums[0], copy_dir / sums[0].name)
        archive_sha = hashlib.sha256((copy_dir / tars[0].name).read_bytes()).hexdigest()
        # verify-copy refuses a receipt inside the archive's directory (found in the first pass)
        receipts = self.scratch / "receipts" / cid
        receipts.mkdir(parents=True, exist_ok=True)
        ok = self.run(f"{cid}.verify-copy", cid,
                      [self.py, "-m", "paper1.nvidia_commands", "verify-copy", "--archive", str(copy_dir / tars[0].name),
                       "--sums", str(copy_dir / sums[0].name), "--receipt-out", str(receipts / "copy-receipt.json")],
                      timeout=1800)
        with self.outcomes.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"step": f"{cid}.archive", "archive": tars[0].name, "archive_sha256": archive_sha,
                                 "bytes": (copy_dir / tars[0].name).stat().st_size}, sort_keys=True) + "\n")
        return ok

    # -- operator copy steps: the tool subcommands of batch plan I5 (reviewer requirement (a)), which copy by
    # digest, verify, write a receipt, refuse to overwrite and print only paths and SHA-256 values
    def receipt(self, step: str) -> Path:
        d = self.scratch / "operator-receipts"
        d.mkdir(parents=True, exist_ok=True)
        return d / f"{step}.json"

    def copy_calibration(self, src: str, dst: str, models: tuple[str, ...]) -> bool:
        step = f"{dst}.copy-calibration-from-{src.rsplit('-v4-', 1)[-1]}"
        argv = [self.py, str(self.chain.PREPARE), "copy-calibration", "--campaign", dst, "--root", str(self.root),
                "--source", str(self.camp(src)), "--receipt-out", str(self.receipt(step))]
        for m in models:
            argv += ["--model", m]
        return self.run(step, dst, argv, timeout=600)

    def source_preflights(self, cid: str, sources: tuple[str, ...]) -> bool:
        argv = [self.py, str(self.chain.PREPARE), "source-preflights", "--campaign", cid, "--root", str(self.root)]
        for s in sources:
            argv += ["--source", str(self.camp(s))]
        return self.run(f"{cid}.source-preflights", cid, argv, timeout=600)

    def name_dev_freezes(self, target: str = FINAL) -> bool:
        """FINAL, the top-up or the replacement: copy both DEV scenario freezes into manifest/ and name them in the
        runtime config."""
        step = f"{target}.name-dev-scenario-freezes"
        return self.run(step, target, [self.py, str(self.chain.PREPARE), "name-dev-scenario-freezes",
                                       "--campaign", target, "--root", str(self.root),
                                       "--source", str(self.camp(DEV)), "--source", str(self.camp(DEV_3B)),
                                       "--receipt-out", str(self.receipt(step))], timeout=600)

    def copy_sizes_record(self) -> bool:
        """FINAL: the signed E3 sizes record into ``manifest/`` (``require_final_executable``: the pod has
        no ``docs/``; the record is re-hashed against ``[final_sample_size] record_sha256``)."""
        step = f"{FINAL}.copy-e3-sizes-record"
        return self.run(step, FINAL, [self.py, str(self.chain.PREPARE), "install-e3-sizes",
                                      "--campaign", FINAL, "--root", str(self.root),
                                      "--record", str(self.chain.PROJECT / "configs" / "nvidia-campaign-v4-e3-final-sizes.json"),
                                      "--campaign-config", str(self.chain.PROJECT / "configs" / f"{FINAL}.toml"),
                                      "--receipt-out", str(self.receipt(step))], timeout=600)

    def not_run(self, step: str, campaign: str | None, why: str) -> None:
        self.record(step, campaign, None, None, 0.0, "NOT_RUN", why)

    # -- the order
    def campaign_front(self, cid: str) -> bool:
        return self.init(cid) and self.preflight(cid) and self.qualify(cid)

    def dev(self) -> bool:
        if not (self.campaign_front(DEV) and self.estimate(DEV) and self.freeze(DEV)):
            return False
        if getattr(self, "_dev_rehearsal", False) and not self.dev_rehearsal():
            return False  # C8R criterion not met: DEV stops (stop and ask)
        runs = self.run_ids_for(DEV, [("OPEN-DEV", None), ("CL-MIX1", "K04")])
        if not self.lose_run:
            ok = self.collect(DEV, runs)
            self.stop_verify(DEV)
            return ok
        # fake-hardware switch: one OPEN-DEV SELECTION run is lost to a client timeout (record 1 §6.1 a)
        lost = first_replaceable_dev_run()
        if lost not in runs:
            runs = [*runs, lost]
        fault = client_timeout_loss_env(lost, config_request_timeout_s(self.chain.PROJECT / "configs" / f"{DEV}.toml"),
                                        request_infix=getattr(self, "loss_request_infix", LOSS_REQUEST_INFIX_DEFAULT))
        self.collect(DEV, runs, fault_env=fault)  # rc 2 expected: a PARTIAL run leaves the campaign incomplete
        if self._dev_unconfirmed_stop_open() and not self.resolve_dev_stop():
            return False  # the operator stops and reports (run-limits operator addendum §8); DEV did not pass
        if self._dev_pending_runs():  # the stop halted the campaign before its other runs: resume once, no fault
            self.collect(DEV, runs, step=f"{DEV}.collect-resume")
        if self._dev_resolution_count():
            self.probe_after_resume()
        ok = self.py_step(f"{DEV}.loss-check", DEV, lambda: self._dev_loss_check(lost))
        self.stop_verify(DEV)
        return ok

    # -- round-20 ruling C.0 (a) points 2, 4, 5: the DEV rehearsal (operator sheet section D.1)
    def dev_rehearsal_root(self) -> Path:
        from paper1.nvidia_rehearsal import REHEARSAL_ROOT

        return REHEARSAL_ROOT

    def dev_rehearsal(self) -> bool:
        """Sheet D.1 on the frozen DEV campaign: hash DEV, ``init-campaign --rehearsal --from-frozen``, the rehearsal
        ``collect`` (no ``--spool-dir``: a rehearsal is exempt and must not write into DEV's spool), ``stop-owned``,
        ``verify --measurement-only``, ``export``, ``verify-copy`` under ``~/paper1-results/rehearsal/``, then the C8R
        check (``dev_rehearsal_verdict``). Off Linux every step is NOT_RUN (the rehearsal root is code-fixed under
        ``/workspace``) and DEV goes on. Returns False when the check is not PASS."""
        root = self.dev_rehearsal_root()
        if not self.chain.ON_LINUX or not root.parent.is_dir():
            for name in DEV_REHEARSAL_STEPS:
                self.not_run(f"{DEV}.{name}", DEV, f"the rehearsal root {root} is code-fixed; Linux pod only (T9 S5)")
            return True
        c = self.chain
        dev_dir = self.camp(DEV)
        reh = root / DEV
        before: dict[str, str] = {}

        def hash_before() -> dict[str, Any]:
            before.update(c.tree_digest(dev_dir))
            return {"files": len(before)}

        facts: dict[str, Any] = {}
        self.py_step(f"{DEV}.rehearsal-hash-before", DEV, hash_before)
        init_json = self.out / "dev-rehearsal-init.json"
        facts["init"] = self.run(f"{DEV}.rehearsal-init", DEV,
                                 [self.py, str(c.PREPARE), "init-campaign", "--campaign", DEV, "--root", str(root),
                                  "--rehearsal", "--from-frozen", str(dev_dir)], timeout=600, stdout_to=init_json)
        try:
            init_ok = json.loads(init_json.read_text(encoding="utf-8")).get("rehearsal") is True
        except (OSError, ValueError):
            init_ok = False
        from paper1.nvidia_rehearsal import REHEARSAL_MARKER

        facts["marker"] = init_ok and (reh / REHEARSAL_MARKER).is_file()
        if facts["init"]:
            facts["collect"] = self.run(f"{DEV}.rehearsal-collect", DEV,
                                        [self.ctl, "collect", "--campaign", DEV, "--root", str(root), "--manifest",
                                         str(reh / "manifest" / "main-authorization.json"), "--release", str(c.RELEASE)],
                                        extra_env=self.service_env(), timeout=DEV_REHEARSAL_COLLECT_TIMEOUT_S)
            log = self.logs / f"{DEV}.rehearsal-collect.log"
            facts["cap_stop"] = log.is_file() and "BUDGET_CEILING_EXCEEDED" in log.read_text(encoding="utf-8",
                                                                                               errors="replace")
            facts["stop_owned"] = self.run(f"{DEV}.rehearsal-stop-owned", DEV,
                                           [self.ctl, "stop-owned", "--campaign", DEV, "--root", str(root)], timeout=600)
            try:
                ledger = json.loads((reh / "manifest" / "campaign-ledger.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                ledger = {}
            facts["unsafe_unconfirmed_stop"] = bool(ledger.get("unsafe_unconfirmed_stop"))
            facts["verify"] = self.run(f"{DEV}.rehearsal-verify", DEV,
                                       [self.ctl, "verify", "--campaign", DEV, "--root", str(root), "--measurement-only"],
                                       timeout=1800)
            dest = root / "exports" / DEV_REHEARSAL_EXPORT
            facts["export"] = self.run(f"{DEV}.rehearsal-export", DEV,
                                       [self.ctl, "export", "--campaign", DEV, "--root", str(root), "--destination",
                                        str(dest)], timeout=1800)
            tars = sorted(dest.glob("*-REHEARSAL.tar"))
            sums = sorted(dest.glob("*-REHEARSAL.SHA256SUMS"))
            facts["archive"] = bool(tars and sums)
            if facts["archive"]:
                # production refuses a REHEARSAL archive and receipt outside ~/paper1-results/rehearsal/ (guide C8R6)
                home = Path(self.env.get("HOME") or Path.home()) / "paper1-results" / "rehearsal"
                copy_dir, receipts = home / DEV_REHEARSAL_EXPORT, home / "receipts"
                copy_dir.mkdir(parents=True, exist_ok=True)
                receipts.mkdir(parents=True, exist_ok=True)
                shutil.copy2(tars[0], copy_dir / tars[0].name)
                shutil.copy2(sums[0], copy_dir / sums[0].name)
                vc_out = self.out / "dev-rehearsal-verify-copy.json"
                facts["verify_copy"] = self.run(
                    f"{DEV}.rehearsal-verify-copy", DEV,
                    [self.py, "-m", "paper1.nvidia_commands", "verify-copy", "--archive", str(copy_dir / tars[0].name),
                     "--sums", str(copy_dir / sums[0].name), "--receipt-out",
                     str(receipts / f"copy-receipt-{DEV_REHEARSAL_EXPORT}.json")], timeout=1800, stdout_to=vc_out)
                text = vc_out.read_text(encoding="utf-8") if vc_out.is_file() else ""
                facts["copy_verified"] = "COPY_VERIFIED" in text
        facts["dev_unchanged"] = bool(before) and c.tree_digest(dev_dir) == before

        def check() -> dict[str, Any]:
            verdict, why = dev_rehearsal_verdict(facts)
            if verdict != "PASS":
                raise RuntimeError(f"DEV_REHEARSAL_{verdict}: stop and ask the researcher ({'; '.join(why)})")
            return {"verdict": verdict, "facts": facts}

        return self.py_step(f"{DEV}.rehearsal-check", DEV, check)

    # -- R2 run 3, D6 (d): the production procedure at the forced unconfirmed stop (ruling 2026-12-11 item 50 (d))
    def resolve_dev_stop(self) -> bool:
        """What the operator does after an unconfirmed stop (run-limits operator addendum §6, §8; note U1-U7):
        ``stop-owned``, then ``resolve-unconfirmed-stop --operator`` (it runs the four L4 checks with no lock held,
        U2; there is no separate check command), the L4 checks read back from the record it wrote, and a probe that
        resolving the same stop again refuses ``ALREADY_RESOLVED`` (round 13, L9 correction). The resume is the
        caller's next collect. False when the resolution is refused (stop and report)."""
        self.py_step(f"{DEV}.unconfirmed-stop", DEV, self._dev_unconfirmed_stop_state)
        root = str(self.root)
        self.run(f"{DEV}.stop-owned-at-stop", DEV, [self.ctl, "stop-owned", "--campaign", DEV, "--root", root],
                 timeout=600)
        resolve, seam_env = self.resolve_argv()
        if getattr(self, "_gpu_probe_stub", False) and not self._stub_in_use():
            self.not_run(f"{DEV}.negative-gpu-probe", DEV, "--nvidia-smi-stub: the Mac resolve-seam fakes the GPU "
                                                          "answer already; the stub is for the Linux pod only")
        if self._stub_in_use() and not self.negative_gpu_probe(resolve):
            return False  # the probe did not refuse as designed: stop and report (ruling B.1)
        if not self.run(f"{DEV}.resolve-unconfirmed-stop", DEV, resolve, extra_env=self.resolve_env(seam_env),
                        timeout=600):
            return False
        if not self.py_step(f"{DEV}.l4-checks", DEV, self._dev_l4_checks):
            return False
        self.run(f"{DEV}.probe-resolve-again", DEV, resolve, extra_env=self.resolve_env(seam_env),
                 timeout=600)  # refused by design
        self.py_step(f"{DEV}.probe-already-resolved", DEV, self._probe_already_resolved)
        return True

    def probe_after_resume(self) -> None:
        """Reviewer ruling 2026-12-14 item 53 (2): after the resume, the same ``resolve-unconfirmed-stop`` again; the
        answer is recorded as the code gives it (refusal code, or ``PROBE_WROTE_A_RECORD`` when it wrote a new record),
        with no expectation and without stopping the order. From reading the code (not run): the resume's
        ``accept_unconfirmed_stop_resolution`` clears the watchdog's stop flags and every later ledger write carries
        ``unsafe_unconfirmed_stop`` False, ``stop_confirmed`` True and ``unconfirmed_stop_id`` None, so
        ``valid_unconfirmed_stop_resolution`` no longer matches (stop id, runs' statuses) and
        ``ledger_records_unconfirmed_stop`` is False: ``NOTHING_TO_RESOLVE``."""
        resolve, seam_env = self.resolve_argv()
        self.run(f"{DEV}.probe-resolve-after-resume", DEV, resolve, extra_env=self.resolve_env(seam_env),
                 timeout=600)  # any answer
        self.py_step(f"{DEV}.probe-after-resume-recorded", DEV, self._probe_after_resume_answer)

    def negative_gpu_probe(self, resolve: list[str]) -> bool:
        """Reviewer round-19 ruling B.1: before the stub is used, the same ``resolve-unconfirmed-stop`` without it must
        refuse ``GPU_COMPUTE_PROCESS_OR_PROBE_FAILED`` (the three checks before the GPU check pass on the pod: lock
        released, no process references the campaign, real /proc) and write no resolution record."""
        import shutil as _shutil

        before = self._dev_resolution_count()
        base = self.env.get("PATH", os.environ.get("PATH", ""))
        found = _shutil.which("nvidia-smi", path=base)
        self.run(f"{DEV}.negative-gpu-probe", DEV, resolve, timeout=600)  # refused by design
        return self.py_step(f"{DEV}.negative-gpu-probe-check", DEV,
                            lambda: self._negative_probe_answer(before, found))

    def _negative_probe_answer(self, before: int, nvidia_smi_on_path: str | None) -> dict[str, Any]:
        rows = [json.loads(x) for x in self.outcomes.read_text(encoding="utf-8").splitlines()]
        (probe,) = [r for r in rows if r["step"] == f"{DEV}.negative-gpu-probe"][-1:]
        after = self._dev_resolution_count()
        refused = probe["status"] == "REFUSED" and f"refused: {NEGATIVE_GPU_PROBE_REFUSAL}" in str(probe.get("reason"))
        if not refused or after != before:
            raise ValueError(f"NEGATIVE_GPU_PROBE_NOT_AS_DESIGNED: {probe['status']} {probe.get('reason')!r}; "
                             f"resolution records {before} -> {after}; nvidia-smi on PATH: {nvidia_smi_on_path!r}")
        return {"refusal": NEGATIVE_GPU_PROBE_REFUSAL, "resolution_records": after,
                "nvidia_smi_on_path": nvidia_smi_on_path}

    def _probe_after_resume_answer(self) -> dict[str, Any]:
        rows = [json.loads(x) for x in self.outcomes.read_text(encoding="utf-8").splitlines()]
        (probe,) = [r for r in rows if r["step"] == f"{DEV}.probe-resolve-after-resume"][-1:]
        if probe["rc"] == 0:
            answer = PROBE_WROTE_A_RECORD
        else:
            m = re.search(r"resolve-unconfirmed-stop refused: ([A-Z][A-Z0-9_]*)", str(probe.get("reason")))
            answer = m.group(1) if m else f"UNPARSED: {str(probe.get('reason'))[:200]}"
        return {"probe_rc": probe["rc"], "answer": answer, "resolution_records": self._dev_resolution_count()}

    def _dev_resolution_count(self) -> int:
        """The campaign's resolution records (``manifest/unconfirmed-stop-resolutions/<n>.json``)."""
        from paper1.nvidia_campaign import UNCONFIRMED_STOP_RESOLUTIONS_DIR

        d = self.camp(DEV) / UNCONFIRMED_STOP_RESOLUTIONS_DIR
        return len([p for p in d.glob("*.json") if p.stem.isdigit()]) if d.is_dir() else 0

    def _dev_ledger(self) -> dict[str, Any]:
        path = self.camp(DEV) / "manifest" / "campaign-ledger.json"
        ledger = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
        return ledger if isinstance(ledger, dict) else {}

    def _dev_unconfirmed_stop_open(self) -> bool:
        from paper1.nvidia_campaign import ledger_records_unconfirmed_stop

        return ledger_records_unconfirmed_stop(self._dev_ledger())

    def _dev_unconfirmed_stop_state(self) -> dict[str, Any]:
        """The stop as the ledger records it (statuses and the stop fields only; no row content)."""
        ledger = self._dev_ledger()
        budget = ledger.get("budget_usage") if isinstance(ledger.get("budget_usage"), dict) else {}
        runs = ledger.get("runs") if isinstance(ledger.get("runs"), dict) else {}
        return {"stop_reason": ledger.get("unconfirmed_stop_reason") or budget.get("unconfirmed_stop_reason"),
                "unconfirmed_stop_id": ledger.get("unconfirmed_stop_id") or budget.get("unconfirmed_stop_id"),
                "partial_runs": {k: [e.get("status"), e.get("reason")] for k, e in sorted(runs.items())
                                 if isinstance(e, dict) and e.get("status") == "PARTIAL"}}

    def _dev_l4_checks(self) -> dict[str, Any]:
        """The four L4 checks of the record ``resolve-unconfirmed-stop`` wrote (U2, U3): each must have passed."""
        from paper1.nvidia_campaign import UNCONFIRMED_STOP_RESOLUTION_CHECKS

        ref = self._dev_ledger().get("unconfirmed_stop_resolved")
        if not isinstance(ref, dict) or not ref.get("path"):
            raise ValueError("L4_CHECKS_NO_RECORD: the ledger names no resolution record")
        record = json.loads((self.camp(DEV) / str(ref["path"])).read_text(encoding="utf-8"))
        checks = record.get("checks") if isinstance(record.get("checks"), dict) else {}
        passed = {n: bool(isinstance(checks.get(n), dict) and checks[n].get("passed") is True)
                  for n in UNCONFIRMED_STOP_RESOLUTION_CHECKS}
        if not all(passed.values()):
            raise ValueError(f"L4_CHECKS_NOT_PASSED: {passed}")
        return {"record": str(ref["path"]), "unconfirmed_stop_id": record.get("unconfirmed_stop_id"),
                "stop_reason": record.get("stop_reason"), "checks": passed}

    def _probe_already_resolved(self) -> dict[str, Any]:
        rows = [json.loads(x) for x in self.outcomes.read_text(encoding="utf-8").splitlines()]
        (probe,) = [r for r in rows if r["step"] == f"{DEV}.probe-resolve-again"][-1:]
        if probe["status"] != "REFUSED" or "ALREADY_RESOLVED" not in str(probe.get("reason")):
            raise ValueError(f"PROBE_NOT_ALREADY_RESOLVED: {probe['status']} {probe.get('reason')!r}")
        return {"refusal": "ALREADY_RESOLVED"}

    def _dev_ledger_runs(self) -> dict[str, Any]:
        runs = self._dev_ledger().get("runs")
        return runs if isinstance(runs, dict) else {}

    def _dev_pending_runs(self) -> list[str]:
        return sorted(k for k, e in self._dev_ledger_runs().items()
                      if not isinstance(e, dict) or e.get("status") in {"PLANNED_NOT_STARTED", "STARTED"})

    def _resolution_record_names(self, lost: str) -> bool:
        """The ledger names a resolution record whose stop was in ``lost`` and whose four L4 checks passed."""
        from paper1.nvidia_campaign import UNCONFIRMED_STOP_RESOLUTION_CHECKS

        ref = self._dev_ledger().get("unconfirmed_stop_resolved")
        if not isinstance(ref, dict) or not ref.get("path"):
            return False
        path = self.camp(DEV) / str(ref["path"])
        if not path.is_file():
            return False
        record = json.loads(path.read_text(encoding="utf-8"))
        checks = record.get("checks") if isinstance(record.get("checks"), dict) else {}
        return record.get("run_id") == lost and all(
            isinstance(checks.get(n), dict) and checks[n].get("passed") is True for n in UNCONFIRMED_STOP_RESOLUTION_CHECKS)

    def _dev_loss_check(self, lost: str) -> dict[str, Any]:
        """DEV ended as the switch asked: ``lost`` PARTIAL, every other run COMPLETE, DEV complete in the replacement
        tool's sense. Statuses only (no row content is read). Two shapes: CLIENT_TIMEOUT_CONFIRMED_STOP (the
        replaceable loss of record 1 §6.1 a) or, as the harness gives it (D6, ruling 2026-12-11 item 50),
        BUDGET_CEILING_EXCEEDED with an unconfirmed stop the ledger records and a resolution names: not replaced
        (item 50 (b)); the Mac side takes the FEWER_SELECTION_RUNS path."""
        from paper1 import nvidia_commands as cmds

        runs = self._dev_ledger_runs()
        status = {k: (e.get("status"), e.get("reason")) if isinstance(e, dict) else (None, None) for k, e in runs.items()}
        unconfirmed = ("PARTIAL", UNCONFIRMED_LOSS_REASON)
        if status.get(lost) == ("PARTIAL", cmds.REPLACEMENT_LOSS_REASON):
            kind = "CLIENT_TIMEOUT_CONFIRMED_STOP"
        elif status.get(lost) == unconfirmed and self._resolution_record_names(lost):
            # R2 run 3 attempt 1: the resume clears the stop flags (item 53), so the loss is bound to the resolution
            # record the ledger names (its run and its passed L4 checks), not to an open stop
            kind = "UNCONFIRMED_STOP_NOT_REPLACEABLE"
        else:
            raise ValueError(f"LOSS_NOT_AS_FORCED: {lost} is {status.get(lost)}, not "
                             f"('PARTIAL', '{cmds.REPLACEMENT_LOSS_REASON}') nor a resolved {unconfirmed}")
        others = {k: v for k, v in status.items() if k != lost and v[0] != "COMPLETE"}
        if others:
            raise ValueError(f"LOSS_CHECK_OTHER_RUNS_NOT_COMPLETE: {others}")
        refusal = cmds.v4_dev_complete_refusal(runs)
        if refusal is not None:
            raise ValueError(refusal)
        return {"lost_run_id": lost, "loss_kind": kind, "dev_statuses": {k: list(v) for k, v in sorted(status.items())}}

    # -- contingent campaigns (record 1 of 2026-12-07 §6.1 a/b; batch plan I3, I4/I4b; ruling 2026-12-09 Q38)
    def seat_contingent(self, cid: str) -> bool:
        """Own preflight and A/B/C qualify, then the DEV calibration of both models, both DEV preflights and both
        DEV scenario freezes, then the freeze (the top-up rule; replacement: reviewer ruling 2026-12-09 Q38)."""
        return (self.campaign_front(cid) and self.copy_calibration(DEV_3B, cid, MODELS)
                and self.source_preflights(cid, (DEV, DEV_3B)) and self.name_dev_freezes(cid) and self.freeze(cid))

    def replacement(self) -> bool:
        """The replacement campaign, after DEV is complete and before the pre-FINAL gate. The tool names every
        lost run (first three in DEV run-table order); the driver only counts them."""
        from paper1 import nvidia_commands as cmds
        from paper1.nvidia_contract import V4_REPLACEMENT_SEEDS

        to_replace, not_replaced = cmds.replacement_plan(self._dev_ledger_runs())
        if not to_replace:
            self.not_run(f"{REPLACEMENT}.*", REPLACEMENT, "no DEV OPEN-DEV SELECTION run lost to a client timeout")
            return True
        for k in range(1, len(to_replace) + 1):
            if not self.run(f"{REPLACEMENT}.name-replacement-{k}", REPLACEMENT,
                            [self.py, str(self.chain.PREPARE), "name-replacement", "--root", str(self.root)],
                            timeout=600):
                return False
        if not self.seat_contingent(REPLACEMENT):
            return False
        replaceable = cmds.replaceable_dev_runs()
        run_ids = [cmds._replacement_run_id(replaceable[lost][0], seed)
                   for lost, seed in zip(to_replace, V4_REPLACEMENT_SEEDS, strict=False)]
        ok = self.qualify_model(REPLACEMENT, "main7b")
        if ok:
            ok = self.collect(REPLACEMENT, run_ids, step=f"{REPLACEMENT}.collect-main7b", model_id="main7b")
        else:
            self.not_run(f"{REPLACEMENT}.collect-main7b", REPLACEMENT,
                         "qualify --model main7b did not pass: no replacement is collected; each lost run stays lost, "
                         "its cell accepted with fewer runs and reported (record 1 §6.1 a, §9.4)")
        self.stop_verify(REPLACEMENT)
        self.run(f"{REPLACEMENT}.replacement-report", REPLACEMENT,
                 [self.py, str(self.chain.PREPARE), "replacement-report", "--root", str(self.root)],
                 timeout=600, stdout_to=self.out / "replacement-report.json")
        if not_replaced:
            self.record(f"{REPLACEMENT}.not-replaced", REPLACEMENT, None, None, 0.0, "INFO",
                        cmds.REPLACEMENT_NOT_REPLACED_REASON, lost_run_ids=not_replaced)
        return self.export(REPLACEMENT) and ok

    def write_topup_selection(self) -> dict[str, Any]:
        """``manifest/topup-selection.json`` for the cells the gate failed (an operator file; no tool writes
        it), checked with the collect-side rules against the top-up config before anything runs."""
        from paper1 import nvidia_commands as cmds
        from paper1.nvidia_contract import expand_runs, load_campaign

        camp = self.camp(TOPUP)
        path = camp / cmds.TOPUP_SELECTION_NAME
        if path.exists():
            raise ValueError(f"TARGET_EXISTS: {path}")
        body = topup_selection_body(self.topup_cells)
        cfg = load_campaign(self.chain.PROJECT / "configs" / f"{TOPUP}.toml")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(body, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        refusal, selected = cmds.v4_topup_selection(camp, list(expand_runs(cfg)), None)
        if refusal is not None:
            path.unlink()
            raise ValueError(refusal)
        return {"selected_run_ids": [str(r.run_id) for r in selected]}

    def topup(self) -> bool:
        """The top-up, after the pre-FINAL gate and before FINAL: per model with topped-up cells, qualify --model
        right before that model's block (reviewer ruling 2026-12-08 Q22 d)."""
        from paper1 import nvidia_commands as cmds
        from paper1.nvidia_contract import expand_runs, load_campaign

        if not self.py_step(f"{TOPUP}.topup-selection", TOPUP, self.write_topup_selection):
            return False
        if not self.seat_contingent(TOPUP):
            return False
        cfg = load_campaign(self.chain.PROJECT / "configs" / f"{TOPUP}.toml")
        _refusal, selected = cmds.v4_topup_selection(self.camp(TOPUP), list(expand_runs(cfg)), None)
        ok = True
        for model_id in MODELS:
            run_ids = [str(r.run_id) for r in selected if str(r.model_id) == model_id]
            if not run_ids:
                continue
            if not self.qualify_model(TOPUP, model_id):
                self.not_run(f"{TOPUP}.collect-{model_id}", TOPUP,
                             f"qualify --model {model_id} did not pass: no top-up of {model_id} is collected, the gate "
                             "stays failed, reported (ruling 2026-12-08 Q22 d)")
                ok = False
                continue
            ok = self.collect(TOPUP, run_ids, step=f"{TOPUP}.collect-{model_id}", model_id=model_id) and ok
        self.stop_verify(TOPUP)
        return self.export(TOPUP) and ok

    def dev3b(self) -> bool:
        return self.campaign_front(DEV_3B) and self.dev3b_rest()

    def dev3b_rest(self) -> bool:
        if not self.estimate(DEV_3B):
            return False
        if not (self.copy_calibration(DEV, DEV_3B, ("main7b",)) and self.source_preflights(DEV_3B, (DEV,))
                and self.freeze(DEV_3B)):
            return False
        runs = self.run_ids_for(DEV_3B, [("OPEN-DEV-3B", None), ("CL-MIX1-3B", "K04")])
        ok = self.collect(DEV_3B, runs)
        self.stop_verify(DEV_3B)
        return ok

    def final(self) -> bool:
        if not self.campaign_front(FINAL):
            return False
        if not (self.copy_calibration(DEV_3B, FINAL, ("main7b", "external3b"))
                and self.source_preflights(FINAL, (DEV, DEV_3B)) and self.name_dev_freezes()
                and self.copy_sizes_record() and self.freeze(FINAL)):
            return False
        runs = self.run_ids_for(FINAL, [("E3", None), ("E6", None), ("E5", None)])
        # Record 1 §9.5 (ruling 2026-12-08 Q19): 7B restart -> qualify -> E3, E6; 3B restart -> qualify -> E5.
        # Every tiny run is named in both collects (the ledger registers them all); --model runs one block.
        ok = True
        for model_id in ("main7b", "external3b"):
            if not self.qualify_model(FINAL, model_id):
                self.not_run(f"{FINAL}.collect-sealed-{model_id}", FINAL,
                             f"qualify --model {model_id} did not pass: the block is not collected (record 1 §9.4)")
                ok = False
                continue
            ok = self.collect(FINAL, runs, step=f"{FINAL}.collect-sealed-{model_id}", sealed=True,
                              model_id=model_id) and ok
        self.stop_verify(FINAL, verify=False)
        return ok

    def closing(self) -> bool:
        c = self.chain
        if getattr(self, "_closing_auth", True):  # stage -> install -> sign, as the sheet's closing-check needs
            auth_path = self.stage_auth(FINAL, "closing")
            argv = [self.ctl, "closing-check", "--campaign", FINAL, "--root", str(self.root), "--release",
                    str(c.RELEASE)]
            if auth_path is not None:
                argv += ["--authorization", str(auth_path)]
            return self.run(f"{FINAL}.closing-check", FINAL, argv, extra_env=self.service_env(), timeout=7200)
        out = self.camp(FINAL) / "manifest" / "prepared-closing"
        ok = self.run(f"{FINAL}.stage-closing", FINAL,
                      [self.py, str(c.PREPARE), "stage", "--campaign", FINAL, "--root", str(self.root), "--scope",
                       "closing", "--release", str(c.RELEASE), "--max-seconds", "14400", "--max-usd", "10.0",
                       "--hourly-rate-usd", str(c.HOURLY_RATE_USD), "--output-dir", str(out)], timeout=600)
        auth = self.camp(FINAL) / "manifest" / "closing-authorization.json"
        argv = [self.ctl, "closing-check", "--campaign", FINAL, "--root", str(self.root), "--release", str(c.RELEASE)]
        if ok and auth.is_file():
            argv += ["--authorization", str(auth)]
        return self.run(f"{FINAL}.closing-check", FINAL, argv, extra_env=self.service_env(), timeout=7200)

    def closing_resume(self) -> None:
        """``run <scratch> <out> --closing-resume``: S6 on a finished tree whose ``closing-check`` refused
        AUTH_IS_NONE (R2 run 4). The unsigned stage output and the FINAL export, copy and receipt of that tree are
        renamed ``*.unauthorized-<n>`` / ``<FINAL>.before-closing-<n>`` (never deleted); then stage -> install ->
        sign -> closing-check -> stop-owned -> export -> verify-copy, the sheet's C.4 order."""
        start = time.monotonic()
        n = 1
        while (self.scratch / "exports" / f"{FINAL}.before-closing-{n}").exists():
            n += 1
        moved = []
        prepared = self.camp(FINAL) / "manifest" / "prepared-closing"
        if prepared.exists():
            prepared.rename(prepared.with_name(f"prepared-closing.unauthorized-{n}"))
            moved.append(str(prepared))
        for sub in ("exports", "copies", "receipts"):
            d = self.scratch / sub / FINAL
            if d.exists():
                d.rename(d.with_name(f"{FINAL}.before-closing-{n}"))
                moved.append(str(d))
        self.record(f"{FINAL}.closing-resume-set-aside", FINAL, None, 0, 0.0, "INFO", f"renamed, suffix {n}",
                    moved=moved)
        self.set_closing_auth(True)
        self.closing()
        self.stop_verify(FINAL, verify=False)
        ok = self.export(FINAL)
        self.record("total-closing-resume", None, None, None, time.monotonic() - start, "INFO", f"export_ok={ok}")

    def resume_after_dev3b_qualify(self) -> None:
        """Second pass after the first pass's DEV-3B qualify refusal: the operator reruns ``qualify`` with
        the same stage authorization (one retry), then the order continues. DEV is not rerun; its export
        is reused and only verify-copy is repeated."""
        start = time.monotonic()
        auth = self.camp(DEV_3B) / "manifest" / "qualify-authorization.json"
        dev3b_ok = self.run(f"{DEV_3B}.qualify-retry1", DEV_3B,
                            [self.ctl, "qualify", "--campaign", DEV_3B, "--root", str(self.root),
                             "--authorization", str(auth)], timeout=5400)
        dev3b_ok = dev3b_ok and self.dev3b_rest()
        self.export(DEV, reuse_existing=True)
        if dev3b_ok:
            self.export(DEV_3B)
        self.not_run("pre-FINAL-gate", None, "Mac-side analysis (sample-size record §6A.4); see the Mac part of the sheet")
        if dev3b_ok:
            self.final()
            self.closing()
            self.export(FINAL)
        else:
            self.not_run(f"{FINAL}.*", FINAL, "DEV-3B did not pass (FINAL copies both DEV calibrations)")
        self.record("total-pass2", None, None, None, time.monotonic() - start, "INFO", "")

    def final_probe_reuse_path(self) -> None:
        """Exploratory probe, NOT the signed order: FINAL qualify refuses in the FINAL directory (its
        workload holds FINAL prompts only), so FINAL has no qualification report of its own. This probe
        initializes FINAL in a second root with the legacy ``init-campaign --reuse-calibration-from
        <DEV-3B>`` (which copies DEV-3B's preflight and qualification reports and both models' calibration
        files) and runs no FINAL preflight, to find the next refusal after the freeze. Its outcomes are
        labelled ``probe.*`` and are not rehearsal results."""
        c = self.chain
        alt = self.scratch / "campaigns-probe"
        alt.mkdir(parents=True, exist_ok=True)
        main_root = self.root
        self.root = alt
        try:
            ok = self.run(f"probe.{FINAL}.init-reuse", FINAL,
                          [self.py, str(c.PREPARE), "init-campaign", "--campaign", FINAL, "--root", str(alt),
                           "--workload-root", str(c.WORKLOAD_ROOT), "--release", str(c.RELEASE), "--receipt",
                           str(c.ASSETS_RECEIPT), "--reuse-calibration-from", str(main_root / DEV_3B)], timeout=1200)
            if not ok:
                return
            # the A' copies, from the real DEV and DEV-3B directories
            for src in (DEV, DEV_3B):
                name = f"source-preflight-report-{src}.json"
                shutil.copy2(main_root / src / "qualification" / "preflight-report.json",
                             alt / FINAL / "qualification" / name)
            self.record(f"probe.{FINAL}.source-preflight-copies", FINAL, None, 0, 0.0, "PASS",
                        "verbatim cp (source-preflights reads --root for the target only)")
            # preflight writes manifest/release.json; no FINAL preflight runs here, so the DEV-3B copy
            shutil.copy2(main_root / DEV_3B / "manifest" / "release.json", alt / FINAL / "manifest" / "release.json")
            self.record(f"probe.{FINAL}.release-descriptor-copy", FINAL, None, 0, 0.0, "PASS",
                        "verbatim cp of DEV-3B manifest/release.json")
            saved = self.camp
            self.camp = lambda cid: (alt if cid == FINAL else main_root) / cid  # type: ignore[method-assign]
            try:
                if not (self.name_dev_freezes() and self.copy_sizes_record() and self.freeze(FINAL)):
                    return
                runs = self.tiny_run_ids(FINAL, [("E3", None), ("E6", None), ("E5", None)])
                ok = self.collect(FINAL, runs, step=f"probe.{FINAL}.collect-sealed", sealed=True)
                if not ok:
                    self.collect(FINAL, [r for r in runs if "-E5-" not in r],
                                 step=f"probe.{FINAL}.collect-sealed-no-e5", sealed=True)
                self.run(f"probe.{FINAL}.stop-owned", FINAL,
                         [self.ctl, "stop-owned", "--campaign", FINAL, "--root", str(alt)], timeout=600)
            finally:
                self.camp = saved  # type: ignore[method-assign]
        finally:
            self.root = main_root

    def _environment_row(self) -> None:
        self.record("environment", None, None, 0, 0.0, "INFO", "",
                    paper1_file=self.chain.venv_paper1_file(self.env),
                    release_sha256=hashlib.sha256(self.chain.RELEASE.read_bytes()).hexdigest(),
                    asset_receipt=str(self.chain.ASSETS_RECEIPT), on_linux=self.chain.ON_LINUX,
                    paper1_release_root=self.env.get("PAPER1_RELEASE_ROOT"))

    def _dev_reuse_check(self) -> dict[str, Any]:
        """A finished DEV tree the rest of the order may build on (``resume_after_dev``): its preflight copy of the
        release descriptor is the code root's, every planned DEV run is COMPLETE in its ledger, and DEV is complete in
        the replacement tool's sense. Statuses and digests only."""
        from paper1 import nvidia_commands as cmds
        from paper1.nvidia_contract import expand_runs, load_campaign

        copy = self.camp(DEV) / "manifest" / "release.json"
        if not copy.is_file() or copy.read_bytes() != self.chain.RELEASE.read_bytes():
            raise ValueError(f"DEV_REUSE_RELEASE_DIFFERS: {copy} is not the code root's release descriptor")
        planned = [str(r.run_id) for r in expand_runs(load_campaign(self.chain.PROJECT / "configs" / f"{DEV}.toml"))]
        runs = self._dev_ledger_runs()
        bad = {k: (runs.get(k) or {}).get("status") for k in planned
               if not isinstance(runs.get(k), dict) or runs[k].get("status") != "COMPLETE"}
        if bad:
            raise ValueError(f"DEV_REUSE_NOT_COMPLETE: {dict(sorted(bad.items())[:5])}")
        refusal = cmds.v4_dev_complete_refusal(runs)
        if refusal is not None:
            raise ValueError(refusal)
        return {"complete_runs": len(planned),
                "release_sha256": hashlib.sha256(copy.read_bytes()).hexdigest()}

    def resume_after_dev(self) -> None:
        """``run ... --resume-after-dev``: the order of ``all`` after a DEV that already ran to the end in this
        scratch tree (DEV collect, stop-owned and verify passed), checked by ``_dev_reuse_check``; nothing after DEV
        is skipped (R2 run 2, batch plan (iii))."""
        start = time.monotonic()
        self._environment_row()
        self._after_dev(self.py_step(f"{DEV}.reuse-check", DEV, self._dev_reuse_check), start)

    def all(self) -> None:
        start = time.monotonic()
        self._environment_row()
        self._after_dev(self.dev(), start)

    def _after_dev(self, dev_ok: bool, start: float) -> None:
        dev3b_ok = self.dev3b() if dev_ok else False
        if not dev_ok:
            self.not_run(f"{DEV_3B}.*", DEV_3B, "DEV did not pass (DEV-3B copies DEV's frozen 7B calibration)")
        exports_ok = False
        if dev_ok:
            exports_ok = self.export(DEV)
            exports_ok = (self.export(DEV_3B) if dev3b_ok else False) and exports_ok
        if self.lose_run:  # record 1 §6.1 (a): during DEV, before the pre-FINAL gate
            if dev_ok and dev3b_ok:
                self.replacement()
            else:
                self.not_run(f"{REPLACEMENT}.*", REPLACEMENT, "DEV or DEV-3B did not pass (the replacement copies both "
                             "DEV calibrations)")
        self.not_run("pre-FINAL-gate", None, "Mac-side analysis (sample-size record §6A.4); see the Mac part of the sheet")
        if self.topup_cells:  # sample-size record §6A.4: top-ups follow the gate, before FINAL collection
            if dev_ok and dev3b_ok:
                self.topup()
            else:
                self.not_run(f"{TOPUP}.*", TOPUP, "DEV or DEV-3B did not pass (the top-up copies both DEV calibrations)")
        if dev_ok and dev3b_ok:
            self.final()
            self.closing()
            self.export(FINAL)
        else:
            self.not_run(f"{FINAL}.*", FINAL, "DEV or DEV-3B did not pass (FINAL copies both DEV calibrations)")
        self.record("total", None, None, None, time.monotonic() - start, "INFO", f"exports_ok={exports_ok}")


def apply_service_profile(r: Rehearsal, opts: Sequence[str]) -> list[str]:
    """``--service-profile``: with ``scenario``, measure the ceiling under ``<out>/ceiling`` (a free port, never 8000),
    set the driver's service env, write ``<out>/service-profile.json`` and an INFO row ``service-profile``. The default
    changes nothing (no row, no file)."""
    prof, rest = split_service_profile_option(opts)
    if prof["service_profile"] == SERVICE_PROFILE_DEFAULT:
        return rest
    from tests.t3_fake_vllm.client_ceiling import measured_ceiling_rps

    work = r.out / "ceiling"
    work.mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic()
    env, info = service_profile_env(prof["service_profile"],
                                    lambda: measured_ceiling_rps(r.scratch / "ceiling-probe", workdir=work))
    r.set_service_env(env)
    (r.out / "service-profile.json").write_text(json.dumps(info, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    r.record("service-profile", None, None, 0, time.monotonic() - t0, "INFO", "", profile=info["profile"],
             env=info["env"], ceiling_requests_per_s=info.get("ceiling_requests_per_s"))
    return rest


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__, file=sys.stderr)
        return 2
    mode, rest = argv[0], argv[1:]
    if mode == "preflight-seam":
        return preflight_seam_main(rest)
    if mode == "collect-tiny":
        return collect_tiny_main(rest)
    if mode == "resolve-seam":
        return resolve_seam_main(rest)
    if mode == "mac-fit-dev":
        return mac_fit_dev_main(rest)
    if mode == "run":
        scratch, out = Path(rest[0]), Path(rest[1])
        r = Rehearsal(scratch, out)
        r.set_resolve_seam(not r.chain.ON_LINUX)  # the Mac host has no /proc (resolve_seam_main)
        stub, rest = split_gpu_stub_option(rest)
        r.set_gpu_probe_stub(stub["nvidia_smi_stub"])
        rehearse, rest = split_dev_rehearsal_option(rest)
        r.set_dev_rehearsal(rehearse["rehearse_dev"])
        if len(rest) > 2 and rest[2] == "--probe-final-reuse":
            r.final_probe_reuse_path()
            return 0
        if "--closing-resume" in rest[2:]:
            apply_service_profile(r, [a for a in rest[2:] if a != "--closing-resume"])
            r.closing_resume()
            return 0
        if len(rest) > 2 and rest[2] == "--resume-after-dev3b-qualify":
            r.resume_after_dev3b_qualify()
            return 0
        if "--resume-after-dev" in rest[2:]:
            sizes, opts = split_size_options([a for a in rest[2:] if a != "--resume-after-dev"])
            infix, opts = split_loss_infix_option(opts)
            opts = apply_service_profile(r, opts)
            r.set_sizes(**sizes)
            r.set_options(**parse_run_options(opts), **infix)
            r.resume_after_dev()
            return 0
        only = rest[3].split(",") if len(rest) > 3 and rest[2] == "--only" else None
        if only is None:
            sizes, opts = split_size_options(rest[2:])
            infix, opts = split_loss_infix_option(opts)
            closing, opts = split_closing_auth_option(opts)
            r.set_closing_auth(closing["closing_auth"])
            opts = apply_service_profile(r, opts)
            r.set_sizes(**sizes)
            r.set_options(**parse_run_options(opts), **infix)
            r.all()
        else:
            for name in only:  # e.g. "front:nvidia-campaign-v4-dev" (Mac part)
                kind, _, cid = name.partition(":")
                {"front": r.campaign_front}[kind](cid)
        return 0
    print(f"unknown mode {mode!r}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
