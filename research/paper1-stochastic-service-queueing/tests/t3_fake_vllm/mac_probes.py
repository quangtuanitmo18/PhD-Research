"""T3 on the Mac only: the preflight probe seam (``make_system_probe_runner``), wrapping the real runner.

Real probes keep their real answers. These are read from this machine and this campaign, and mean the
same as on the pod: model revisions, serving config, installed vLLM source (through the wrapper), free
disk, mounts. Only probes tied to Linux or GPU hardware the Mac does not have are answered with the
values the A100 pod reported (stage C attempt 3): uname, CPU and RAM, nvidia-smi and the driver,
listening sockets, foreign GPU processes, ``vllm --help=all``, the CUDA/torch versions and the
container image identity (there is no image on the Mac). Every faked command is listed in
``FAKED_ON_MAC``, so the evidence can name them. In the image, T3 fakes only ``nvidia-smi`` and
``vllm_cli_flags``.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping
from typing import Any

# A100 SXM pod of stage C attempt 3 (docs/evidence/stage-c-attempt3-2026-11/raw/.../preflight-report.json).
NVIDIA_SMI = (
    "driver_version=595.112.07\n"
    "gpu_count=1\n"
    "gpu_name=NVIDIA A100-SXM4-80GB\n"
    "gpu_uuid=GPU-t3-fake-a100\n"
    "memory_total_mib=81920\n"
    "mig_mode=Disabled\n"
    "temperature_c=33.0\n"
)


# The serving flags ``vllm --help=all`` lists on the pod (the preflight checks each is accepted).
VLLM_HELP = (
    "--served-model-name --dtype --tensor-parallel-size --pipeline-parallel-size --max-model-len "
    "--max-num-seqs --max-num-batched-tokens --gpu-memory-utilization --kv-cache-dtype "
    "--scheduling-policy --no-async-scheduling --async-scheduling --enable-chunked-prefill "
    "--no-enable-prefix-caching --enable-prefix-caching --generation-config --seed --enable-per-request-metrics "
    "--enable-log-requests --enable-log-outputs --host --port --model"
)

# Image 2d (pushed 2026-11-20) on the pinned vLLM 0.25.0 base: there is no image on the Mac.
IMAGE_IDENTITY = {
    "image_digest": "sha256:33814d2155de79635a9fee667e078bd3142a186423bd5ff7f545671bf222595b",
    "base_image_digest": "sha256:e1c1ff1af9a15921bfa11d1d95047258c1797392cdbfa296e7639da446b23f97",
    "built_image_digest": "sha256:33814d2155de79635a9fee667e078bd3142a186423bd5ff7f545671bf222595b",
    "image_identity_source": "verified_receipt_and_baked_release",
}


# Batch plan (iii) R1 (reviewer requirement (b)): the per-capture probes of the config-digest note §6.2 (GPU
# temperature in nvidia-smi, free disk, the log tail) vary with the campaign and the capture count, so that the
# preflights of DEV, DEV-3B, FINAL (and replacement / top-up) on one host have different runtime_sha256 while the
# STABLE fields stay equal, as on a real pod. Synthetic test answers, not hardware evidence.
PER_CAPTURE_PROBES: tuple[str, ...] = ("nvidia-smi", "free_disk_gb", "logs", "log-excerpt")


def per_capture_answers(campaign_id: str, capture: int) -> dict[str, str]:
    """Deterministic per-capture answers for ``campaign_id``'s ``capture``-th preflight (1-based)."""
    h = int(hashlib.sha256(campaign_id.encode("utf-8")).hexdigest()[:12], 16)
    k = max(int(capture), 1) - 1
    temperature = 30.0 + (h % 120) / 10.0 + 0.7 * (k % 20)  # 30.0 .. 55.2 C
    free_disk = 150.0 + ((h >> 16) % 400) / 10.0 - 0.3 * (k % 100)  # 120.3 .. 189.9 GB, above the 100 GB minimum
    smi = "".join(f"temperature_c={temperature:.1f}\n" if ln.startswith("temperature_c=") else f"{ln}\n"
                  for ln in NVIDIA_SMI.splitlines())
    log = f"t3 fake vllm log tail: campaign {campaign_id} capture {k + 1}"
    return {"nvidia-smi": smi, "free_disk_gb": f"{free_disk:.1f}", "logs": log, "log-excerpt": log}


def faked_answers(expected: Mapping[str, Any], *, campaign_id: str | None = None, capture: int = 1) -> dict[str, str]:
    """Answers for the hardware/image probes; ``expected`` carries the release's image identity. With
    ``campaign_id``, the per-capture probes vary with the campaign and the capture count (R1)."""
    per_capture = per_capture_answers(campaign_id, capture) if campaign_id is not None else {}
    return {
        "uname": "Linux", "uname -s": "Linux", "uname -m": "x86_64",
        "vcpu": "27", "ram_gb": "251.0",
        "ports": "22", "listening_ports": "22", "listening_sockets": "[]",
        "foreign_gpu_pids": "", "foreign-gpu-pids": "",
        "torch": "2.9.0+cu129", "torch-version": "2.9.0+cu129",
        "cuda": "12.9", "cuda-runtime": "12.9",
        "driver": "595.112.07", "driver_version": "595.112.07",
        "free_disk_gb": "190.0",  # /workspace mount of the pod; the Mac has none (real in the image)
        "vllm": "0.25.0", "vllm-version": "0.25.0",  # the Mac's fake installed tree has no metadata
        "nvidia-smi": NVIDIA_SMI,
        **{k: str(v) for k, v in expected.items()},
        **per_capture,
    }


FAKED_ON_MAC: tuple[str, ...] = (
    "uname", "vcpu", "ram_gb", "listening_ports", "listening_sockets", "foreign_gpu_pids", "torch",
    "cuda", "driver", "free_disk_gb", "vllm-version", "nvidia-smi", "vllm --help=all", "image_digest", "base_image_digest",
    "built_image_digest", "image_identity_source",
)


def mac_probe_runner(real: Callable[[str], str], answers: Mapping[str, str], help_text: str) -> Callable[[str], str]:
    def run(cmd: str) -> str:
        if cmd in {"vllm --help=all", "vllm_help", "vllm-help"}:
            return help_text
        if cmd in answers:
            return answers[cmd]
        return real(cmd)

    run.paper1_system_probe_runner = True  # type: ignore[attr-defined]  # as the real runner is marked
    return run
