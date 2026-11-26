import hashlib, inspect, json, resource, subprocess, sys
from pathlib import Path
R = Path("/opt/paper1")
rel = R / "environment/nvidia/release.json"
print("release:", hashlib.sha256(rel.read_bytes()).hexdigest(), " environment/nvidia/release.json")
from paper1 import nvidia_commands as nc, nvidia_runtime as nr, nvidia_campaign as ncp, nvidia_rehearsal as rh
import paper1
print("paper1:", paper1.__file__)
p = subprocess.run(["paper1ctl", "release-check", "--descriptor-only", "--release", str(rel)], capture_output=True, text=True, cwd=R)
print("paper1ctl release-check --descriptor-only: rc=%d" % p.returncode, p.stdout.strip()[-400:], p.stderr.strip()[-300:])
print("uv:", subprocess.run(["uv", "--version"], capture_output=True, text=True).stdout.strip())
# 2f items still present
print("open-file gate required:", nc._signed_outstanding_cap.__name__, "raise_open_file_limit" in dir(nc))
print("refused GPU env:", nc.V4_REFUSED_GPU_ENV)
print("v4 init keys:", len(nc.V4_INIT_WRITTEN_KEYS), "signed optional:", sorted(nc.V4_SIGNED_OPTIONAL_KEYS))
# 2g items still present
src = inspect.getsource(nr)
print("W-e reason codes present:", "WARMUP_ENGINE_NOT_WARM" in src, "WARMUP_ENGINE_WARMTH_UNMEASURABLE" in src)
print("lifecycle stop:", all(hasattr(nr, n) for n in ("record_lifecycle_server", "forget_lifecycle_server", "stop_lifecycle_servers", "port_is_free")))
print("budget scope:", hasattr(nr.BudgetWatchdog, "authorization_elapsed_seconds"), "by_authorization" in src)
print("fresh rehearsal budget:", hasattr(rh, "_start_rehearsal_budget_fresh"), rh.PILOT_PROVENANCE_DIR)
# 2h items
print("D-1 signals:", [s.name for s in nr.TERMINATING_SIGNALS], nr.SIGNAL_TERMINATED,
      issubclass(nr.SignalTerminated, KeyboardInterrupt), hasattr(nr, "terminating_signals_raise"),
      hasattr(nr, "received_terminating_signal"), hasattr(nr.BudgetWatchdog, "interrupt_active_worker"))
csrc, ccsrc = inspect.getsource(nc), inspect.getsource(ncp)
print("D-1 commands wrap:", "_with_terminating_signals" in csrc, "stop-owned" in csrc,
      "campaign checks signal at run boundary:", "received_terminating_signal" in ccsrc,
      "ledger from persist():", "self.watchdog.persist()" in ccsrc)
print("G-1 export:", ncp.EXPORT_WORKLOAD_MANIFEST, list(ncp.EXPORT_WORKLOAD_INVENTORIES),
      all(hasattr(ncp, n) for n in ("_verify_export_workload_chain", "_frozen_workload_manifest_pin")))
print("W-1:", nr.WARMUP_RULE, "| max ratio", nr.WARMUP_ENGINE_WARMTH_MAX_RATIO, "| min per window", nr.WARMUP_MIN_PER_TOKEN_SAMPLES)
print("W-1 counts recorded:", "engine_warmth_window_counts" in src, "in failure detail:", "engine_warmth_window_counts" in ccsrc)
for rel_path in ("analysis/preregistered/campaign_rows.py", "analysis/preregistered/measurement_report_v4.py",
                 "tests/test_signal_controlled_stop.py", "tests/test_export_workload_inventory.py",
                 "tests/test_warmup_w1_measurability.py"):
    f = R / rel_path
    print("present:", rel_path, f.exists(), hashlib.sha256(f.read_bytes()).hexdigest()[:16] if f.exists() else "")
s, h = resource.getrlimit(resource.RLIMIT_NOFILE)
print("ulimit (Docker Desktop container) soft", s, "hard", h)
print("# installed module SHA-256 prefixes:")
for m in (nr, nc, ncp, rh):
    print(m.__name__.split(".")[-1], hashlib.sha256(Path(m.__file__).read_bytes()).hexdigest()[:16])
