"""R2 run 4 step 3: quick tiny probe of the forced loss (DEV only, tiny picks + the lost run), scenario profile,
with the Mac resolve seam (c7a54d1) on from the start. Runs the driver's own DEV order; nothing after DEV."""
import sys
from pathlib import Path

from tests.t3_fake_vllm import rehearsal_three_campaigns as drv

scratch, out = Path(sys.argv[1]), Path(sys.argv[2])
r = drv.Rehearsal(scratch, out)
r.set_resolve_seam(not r.chain.ON_LINUX)
rest = drv.apply_service_profile(r, ["--service-profile", "scenario"])
assert rest == []
r.set_options(lose_open_dev_selection_run=True, loss_request_infix="measurement")
r._environment_row()
ok = r.dev()
r.record("probe-dev-result", None, None, 0 if ok else 1, 0.0, "INFO", f"dev_ok={ok}")
