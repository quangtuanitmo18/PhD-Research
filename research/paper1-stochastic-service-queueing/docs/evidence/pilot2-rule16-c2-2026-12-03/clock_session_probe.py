"""C2 probe (dry-run only): open the production BudgetWatchdog on a COPY of the campaign after the host reboot.
Read-only on the real campaign directory; the copy is deleted afterwards."""
import json, sys, time
from pathlib import Path
from paper1.nvidia_runtime import BudgetWatchdog
copy = Path(sys.argv[1]); cid = sys.argv[2]
cdir = copy / cid
usage = json.loads((cdir / "manifest" / "budget-usage.json").read_text())
auth = usage.get("authorization_sha256")
print("persisted clock_session_id:", usage.get("clock_session_id"))
print("current btime line:", [l for l in open("/proc/stat") if l.startswith("btime")][0].strip())
try:
    w = BudgetWatchdog(campaign_id=cid, campaign_dir=cdir, authorization_sha256=auth,
                       max_seconds=56000.0, max_usd=35.0, clock=time.monotonic)
    print("PROBE: watchdog opened (no refusal); elapsed", w.cumulative_elapsed_seconds)
    sys.exit(0)
except Exception as e:  # the refusal expected after a reboot
    print(f"PROBE: refused: {type(e).__name__}: {e}")
    sys.exit(4)
