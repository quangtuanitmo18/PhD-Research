"""T3: run production ``preflight`` with the probe seam (``make_system_probe_runner``) installed.

Usage: python -m tests.t3_fake_vllm.preflight_seam <campaign_root> <release.json>

- On the Mac: the probes in ``mac_probes.FAKED_ON_MAC`` are faked (no Linux, GPU or image there).
- On Linux (the CPU pod, in the image): only the GPU probes are faked, ``nvidia-smi`` (and its
  foreign-process query) and ``vllm --help=all``, which needs libcuda (T3 plan §7). Every other probe
  keeps its real answer.
"""

from __future__ import annotations

import json
import os
import platform
import sys
from pathlib import Path

import paper1.nvidia_qualification as q
from paper1 import nvidia_commands as cmds
from tests.t3_fake_vllm.mac_probes import (
    IMAGE_IDENTITY,
    NVIDIA_SMI,
    VLLM_HELP,
    faked_answers,
    mac_probe_runner,
    per_capture_answers,
)

# On Linux: the nvidia-smi answers (the GPU query and the foreign compute-process query). The vLLM
# help is answered by mac_probe_runner's first branch.
FAKED_ON_LINUX: tuple[str, ...] = ("nvidia-smi", "foreign_gpu_pids", "vllm --help=all")


# Local in-image check only (reviewer ruling X4(b), 2026-11-27): the Mac's Docker VM has 10 vCPU and
# 8 GB, below the release minimum (16 vCPU, 64 GB), and its disk has less than the 100 GB free the
# release asks of /workspace. With T3_LOCAL_FAKE_HARDWARE=1 the vCPU, RAM and free-disk probes are
# answered as on a pod, so the chain can run in the image before a pod is rented. Never set
# on a pod: a T9 run must keep the real answers (the run script does not set it, and the evidence of a
# local run names it).
LOCAL_FAKE_HARDWARE_ENV = "T3_LOCAL_FAKE_HARDWARE"
LOCAL_FAKE_HARDWARE: dict[str, str] = {"vcpu": "32", "ram_gb": "125.0", "free_disk_gb": "190.0"}


POD_MARKERS: tuple[str, ...] = ("RUNPOD_POD_ID", "RUNPOD_POD_HOSTNAME")


def _pod_markers_present(proc1_environ: Path = Path("/proc/1/environ")) -> list[str]:
    """Runpod markers in this process's environment or in PID 1's. A non-interactive SSH command does
    not inherit the container's environment (found for PAPER1_* on image 2i), so PID 1 is read too."""
    found = [k for k in POD_MARKERS if os.environ.get(k)]
    try:
        raw = proc1_environ.read_bytes()
    except OSError:
        raw = b""
    found += [k for k in POD_MARKERS if (k + "=").encode() in raw and k not in found]
    return found


# Reviewer N6 (2026-11-28): "local" is detected positively. The local runner mounts this file into the
# container (``-v <file>:/paper1-local-runner:ro``); a pod never has it. On the T9 pod of 2j, PID 1 had no
# RUNPOD_* variable, so the negative check alone would not have refused the switch there.
LOCAL_RUNNER_MARKER = Path("/paper1-local-runner")


def linux_answers(proc1_environ: Path = Path("/proc/1/environ"), local_marker: Path = LOCAL_RUNNER_MARKER, *,
                  campaign_id: str | None = None, capture: int = 1) -> dict[str, str]:
    """The faked Linux answers. With ``campaign_id`` (batch plan (iii) R1): the fake nvidia-smi temperature and
    the log tail vary with the campaign and the capture count, and so does the faked free disk when the local
    fake-hardware switch is on (vCPU and RAM are stable fields and stay constant)."""
    per_capture = per_capture_answers(campaign_id, capture) if campaign_id is not None else {}
    answers = {"nvidia-smi": NVIDIA_SMI, "foreign_gpu_pids": "", "foreign-gpu-pids": ""}
    answers.update({k: v for k, v in per_capture.items() if k != "free_disk_gb"})
    if os.environ.get(LOCAL_FAKE_HARDWARE_ENV) == "1":
        if not local_marker.is_file():
            raise SystemExit(f"{LOCAL_FAKE_HARDWARE_ENV}=1 refused: no local-runner marker at {local_marker}")
        markers = _pod_markers_present(proc1_environ)
        if markers:  # reviewer A4 (2026-11-27), kept as a second check
            raise SystemExit(f"{LOCAL_FAKE_HARDWARE_ENV}=1 refused on a pod ({', '.join(markers)} present)")
        answers.update(LOCAL_FAKE_HARDWARE)
        if "free_disk_gb" in per_capture:
            answers["free_disk_gb"] = per_capture["free_disk_gb"]
    return answers


# R1: the capture count of each campaign, kept across the preflight processes of one rehearsal (one JSON line per
# capture) in the fake engine's record directory.
CAPTURE_LOG_NAME = "fake-hardware-captures.jsonl"


def next_capture(record_dir: Path, campaign_id: str) -> int:
    """Append one capture of ``campaign_id`` to ``record_dir/CAPTURE_LOG_NAME``; return its 1-based count."""
    record_dir = Path(record_dir)
    record_dir.mkdir(parents=True, exist_ok=True)
    log = record_dir / CAPTURE_LOG_NAME
    rows = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines() if x.strip()] if log.is_file() else []
    n = 1 + sum(1 for r in rows if r.get("campaign_id") == campaign_id)
    with log.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"campaign_id": campaign_id, "capture": n}, sort_keys=True) + "\n")
    return n


def main(argv: list[str]) -> int:
    root, release = Path(argv[0]), argv[1]
    real_make = q.make_system_probe_runner
    answers = faked_answers(IMAGE_IDENTITY) if platform.system() == "Darwin" else linux_answers()

    def make(**kw):
        return mac_probe_runner(real_make(**kw), answers, VLLM_HELP)

    q.make_system_probe_runner = make
    return cmds.campaign_main(["preflight", "--campaign", "nvidia-campaign-v4-pilot", "--root", str(root),
                               "--release", release])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
