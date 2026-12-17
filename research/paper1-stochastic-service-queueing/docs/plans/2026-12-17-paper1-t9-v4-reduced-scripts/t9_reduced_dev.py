"""Reduced T9 (reviewer round 35 A.3), pod side: the DEV chain of the R2 three-campaign driver only.

init -> preflight -> qualify (12 blocks) -> estimate -> candidate-main and freeze with the pilot-2 timing prior ->
S5r (the DEV rehearsal, 6-run set) -> rehearsal-check. No DEV collect, DEV-3B, top-up or FINAL. The driver is set up
exactly as its ``run`` mode is with the full T9's S5 options (sheet S5 row, ``run-t9.sh``), so every step below is
the full T9's step with the same code; only the steps after ``rehearsal-check`` are left out. Same shape as the
container dry-run runner ``docs/evidence/t9-v4-container-dryrun-2026-12-17-12blocks/scripts/s5r_6run.py``.

Usage (pod, PYTHONPATH=/workspace/t3): python t9_reduced_dev.py <scratch> <out> <the sheet's S5 options>
Exit 0 when every step passed and rehearsal-check is PASS, 1 otherwise, 2 on other options.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

from tests.t3_fake_vllm import rehearsal_three_campaigns as d

# The full T9's S5 options (run-t9.sh S5 line); tests/test_t9_v4_scripts.py pins both.
SHEET_S5_OPTIONS = ("--all-planned-runs", "--lose-open-dev-selection-run", "--loss-request-infix", "measurement",
                    "--topup", "OPEN-DEV/RHO092", "--service-profile", "scenario", "--nvidia-smi-stub",
                    "--rehearse-dev")


def build(argv: list[str]) -> d.Rehearsal:
    """The driver's ``run`` set-up (rehearsal_three_campaigns.main, mode ``run``), unchanged."""
    rest = argv
    r = d.Rehearsal(Path(rest[0]), Path(rest[1]))
    r.set_resolve_seam(not r.chain.ON_LINUX)
    stub, rest = d.split_gpu_stub_option(rest)
    r.set_gpu_probe_stub(stub["nvidia_smi_stub"])
    rehearse, rest = d.split_dev_rehearsal_option(rest)
    r.set_dev_rehearsal(rehearse["rehearse_dev"])
    sizes, opts = d.split_size_options(rest[2:])
    infix, opts = d.split_loss_infix_option(opts)
    closing, opts = d.split_closing_auth_option(opts)
    r.set_closing_auth(closing["closing_auth"])
    opts = d.apply_service_profile(r, opts)
    r.set_sizes(**sizes)
    r.set_options(**d.parse_run_options(opts), **infix)
    return r


def main(argv: list[str]) -> int:
    if len(argv) != 2 + len(SHEET_S5_OPTIONS) or tuple(argv[2:]) != SHEET_S5_OPTIONS:
        print(f"STOP: usage <scratch> <out> {' '.join(SHEET_S5_OPTIONS)}", file=sys.stderr)
        return 2
    r = build(argv)
    t0 = time.monotonic()
    r._environment_row()
    ok = r.campaign_front(d.DEV) and r.estimate(d.DEV) and r.freeze(d.DEV)
    t_freeze = time.monotonic()
    ok = ok and r.dev_rehearsal()
    t_end = time.monotonic()
    print(f"T9_REDUCED_DEV ok={ok} front_to_freeze_s={t_freeze - t0:.1f} s5r_s={t_end - t_freeze:.1f}", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
