"""R2 run 3 step 3, continued after the Mac resolve seam: the rest of the driver's DEV order on the probe tree
(resolve at the stop, L4 checks, ALREADY_RESOLVED probe, resume, post-resume probe, loss-check, stop-owned/verify)."""
import sys
from pathlib import Path

from tests.t3_fake_vllm import rehearsal_three_campaigns as drv

scratch, out = Path(sys.argv[1]), Path(sys.argv[2])
r = drv.Rehearsal(scratch, out)
drv.apply_service_profile(r, ["--service-profile", "scenario"])
r.set_resolve_seam(not r.chain.ON_LINUX)
r.set_options(lose_open_dev_selection_run=True, loss_request_infix="measurement")
lost = drv.first_replaceable_dev_run()
runs = r.run_ids_for(drv.DEV, [("OPEN-DEV", None), ("CL-MIX1", "K04")])
runs = runs if lost in runs else [*runs, lost]
ok = True
if r._dev_unconfirmed_stop_open():
    ok = r.resolve_dev_stop()
if ok:
    if r._dev_pending_runs():
        r.collect(drv.DEV, runs, step=f"{drv.DEV}.collect-resume")
    if r._dev_resolution_count():
        r.probe_after_resume()
    ok = r.py_step(f"{drv.DEV}.loss-check", drv.DEV, lambda: r._dev_loss_check(lost))
    r.stop_verify(drv.DEV)
r.record("probe-dev-result-2", None, None, 0 if ok else 1, 0.0, "INFO", f"dev_ok={ok}")
