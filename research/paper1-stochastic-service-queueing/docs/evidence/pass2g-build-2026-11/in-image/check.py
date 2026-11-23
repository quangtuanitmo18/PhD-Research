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
# 2g items
print("W-e:", nr.WARMUP_RULE, "max ratio", nr.WARMUP_ENGINE_WARMTH_MAX_RATIO, "min per-token samples", nr.WARMUP_MIN_PER_TOKEN_SAMPLES)
src = inspect.getsource(nr)
print("W-e reason codes present:", "WARMUP_ENGINE_NOT_WARM" in src, "WARMUP_ENGINE_WARMTH_UNMEASURABLE" in src)
print("warmup_failure_detail:", hasattr(ncp, "warmup_failure_detail"), "thresholds:", getattr(ncp, "WARMUP_CONVERGENCE_THRESHOLDS", None))
print("lifecycle stop:", all(hasattr(nr, n) for n in ("record_lifecycle_server", "forget_lifecycle_server", "stop_lifecycle_servers", "port_is_free")))
print("STOP_OWNED_INCOMPLETE in commands:", "STOP_OWNED_INCOMPLETE" in inspect.getsource(nc))
print("budget scope:", all(hasattr(nr.BudgetWatchdog, n) for n in ("authorization_elapsed_seconds",)), "by_authorization" in src)
print("fresh rehearsal budget:", hasattr(rh, "_start_rehearsal_budget_fresh"), rh.PILOT_PROVENANCE_DIR)
s, h = resource.getrlimit(resource.RLIMIT_NOFILE)
print("ulimit (Docker Desktop container) soft", s, "hard", h)
