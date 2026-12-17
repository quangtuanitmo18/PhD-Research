"""Round-24 B.5 (container dry-run, Mac): DEV init -> preflight -> qualify -> estimate -> freeze -> S5r with the
6-run set. The R2 driver's own steps, set up exactly as its ``run`` mode does with the T9 S5 options (run-t9.sh S5
command), then stopped after ``rehearsal-check`` (no DEV collect, DEV-3B, FINAL). Test-side runner, not run-t9.sh."""
import sys
import time
from pathlib import Path

from tests.t3_fake_vllm import rehearsal_three_campaigns as d

ARGV = ["/workspace/r2", "/workspace/r2-out", "--all-planned-runs", "--lose-open-dev-selection-run",
        "--loss-request-infix", "measurement", "--topup", "OPEN-DEV/RHO092", "--service-profile", "scenario",
        "--nvidia-smi-stub", "--rehearse-dev"]
rest = ARGV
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
t0 = time.monotonic()
r._environment_row()
ok = r.campaign_front(d.DEV) and r.estimate(d.DEV) and r.freeze(d.DEV)
t_freeze = time.monotonic()
ok = ok and r.dev_rehearsal()
t_end = time.monotonic()
print(f"S5R_6RUN ok={ok} front_to_freeze_s={t_freeze - t0:.1f} s5r_s={t_end - t_freeze:.1f}", flush=True)
sys.exit(0 if ok else 1)
