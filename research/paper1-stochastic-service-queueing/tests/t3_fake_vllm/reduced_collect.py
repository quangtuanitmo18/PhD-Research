"""T3 stage 5: the reduced pilot collect (T3 plan §6 Q2(a)).

Usage: python -m tests.t3_fake_vllm.reduced_collect <root> <main-authorization.json> <release.json>
       <run_id,run_id,...> <attempt_budget> <completion_target> [spool_dir]

Production ``collect`` on the real (frozen) pilot campaign, in-process with exactly one hook set: the
target-override test hook (``test_allow_target_overrides`` with ``run_ids`` and the two overrides).
This is the only deviation from production that the review allowed. It is never written into a file;
a real v4 runtime-config carrying these keys is refused (TARGET_OVERRIDE_IN_REAL_CAMPAIGN).
"""

from __future__ import annotations

import sys

from paper1 import nvidia_commands as cmds


def main(argv: list[str]) -> int:
    root, manifest, release, run_ids, budget, target, *rest = argv
    spool = ["--spool-dir", rest[0]] if rest else []
    hooks = {
        "test_allow_target_overrides": True,
        "runtime_config": {
            "run_ids": run_ids.split(","),
            "attempt_budget_override": int(budget),
            "completion_target_override": int(target),
        },
    }
    return cmds.campaign_main(
        ["collect", "--campaign", "nvidia-campaign-v4-pilot", "--root", root, "--manifest", manifest,
         "--release", release, *spool],
        runtime_hooks=hooks,
    )


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
