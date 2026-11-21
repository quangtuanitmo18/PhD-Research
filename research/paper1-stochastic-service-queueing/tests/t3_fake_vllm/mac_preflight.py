"""T3 on the Mac: run production ``preflight`` with the Mac probe seam (``mac_probes``) installed.

Usage: python -m tests.t3_fake_vllm.mac_preflight <campaign_root> <release.json>
Only ``make_system_probe_runner`` is wrapped; every probe not in ``FAKED_ON_MAC`` keeps its real answer.
"""

from __future__ import annotations

import sys
from pathlib import Path

import paper1.nvidia_qualification as q
from paper1 import nvidia_commands as cmds
from tests.t3_fake_vllm.mac_probes import IMAGE_IDENTITY, VLLM_HELP, faked_answers, mac_probe_runner


def main(argv: list[str]) -> int:
    root, release = Path(argv[0]), argv[1]
    real_make = q.make_system_probe_runner

    def make(**kw):
        return mac_probe_runner(real_make(**kw), faked_answers(IMAGE_IDENTITY), VLLM_HELP)

    q.make_system_probe_runner = make
    return cmds.campaign_main(["preflight", "--campaign", "nvidia-campaign-v4-pilot", "--root", str(root),
                               "--release", release])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
