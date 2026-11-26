"""T3: run production ``preflight`` with the probe seam (``make_system_probe_runner``) installed.

Usage: python -m tests.t3_fake_vllm.preflight_seam <campaign_root> <release.json>

- On the Mac: the probes in ``mac_probes.FAKED_ON_MAC`` are faked (no Linux, GPU or image there).
- On Linux (the CPU pod, in the image): only the GPU probes are faked, ``nvidia-smi`` (and its
  foreign-process query) and ``vllm --help=all``, which needs libcuda (T3 plan §7). Every other probe
  keeps its real answer.
"""

from __future__ import annotations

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
)

# On Linux: the nvidia-smi answers (the GPU query and the foreign compute-process query). The vLLM
# help is answered by mac_probe_runner's first branch.
FAKED_ON_LINUX: tuple[str, ...] = ("nvidia-smi", "foreign_gpu_pids", "vllm --help=all")


def linux_answers() -> dict[str, str]:
    return {"nvidia-smi": NVIDIA_SMI, "foreign_gpu_pids": "", "foreign-gpu-pids": ""}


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
