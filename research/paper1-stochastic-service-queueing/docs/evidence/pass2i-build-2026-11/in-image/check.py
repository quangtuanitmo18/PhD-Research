"""In-image check for image 2i (release 83dd821e). Run with --network none --read-only."""
import hashlib, json, resource, subprocess, sys
from pathlib import Path

R = Path("/opt/paper1")
rel = R / "environment/nvidia/release.json"
print("release:", hashlib.sha256(rel.read_bytes()).hexdigest(), " environment/nvidia/release.json")
import paper1
pkg = Path(paper1.__file__).parent
print("paper1:", paper1.__file__)
p = subprocess.run(["paper1ctl", "release-check", "--descriptor-only", "--release", str(rel)],
                   capture_output=True, text=True, cwd=R)
print("paper1ctl release-check --descriptor-only: rc=%d" % p.returncode, p.stdout.strip()[-500:], p.stderr.strip()[-300:])
print("uv:", subprocess.run(["uv", "--version"], capture_output=True, text=True).stdout.strip())

# Every installed paper1 module against the build commit's src/paper1 (mounted read-only at /ref).
ref = Path("/ref/src/paper1")
mine = {f.relative_to(pkg).as_posix(): hashlib.sha256(f.read_bytes()).hexdigest() for f in pkg.rglob("*.py")}
theirs = {f.relative_to(ref).as_posix(): hashlib.sha256(f.read_bytes()).hexdigest() for f in ref.rglob("*.py")}
diff = sorted(k for k in set(mine) | set(theirs) if mine.get(k) != theirs.get(k))
print(f"installed paper1 modules: {len(mine)}; build-commit src/paper1: {len(theirs)}; differing: {diff}")

from paper1 import nvidia_capacity_qualification as q, nvidia_campaign as ncp, nvidia_calibration as cal
from paper1 import nvidia_contract as nct, nvidia_capacity_cl as ccl, nvidia_runtime as nr
print("amendment B2 (capacity):", q.CAPACITY_METHOD, "K", q.QUALIFICATION_K, "skip", q.QUALIFICATION_SKIP_COMPLETIONS,
      "dir", q.QUALIFICATION_DIRNAME, "completions", nct.CAPACITY_QUALIFICATION_COMPLETIONS,
      "replicates", nct.CAPACITY_QUALIFICATION_REPLICATES, "budget factor", q.CAPACITY_QUALIFICATION_BUDGET_FACTOR,
      "mu16_from_trace:", hasattr(ccl, "mu16_from_trace"))
print("amendment X1 (check probe):", "rate fraction", cal.CHECK_PROBE_RATE_FRACTION, "window", cal.CHECK_PROBE_WINDOW_S,
      "subwindow", cal.CHECK_PROBE_SUBWINDOW_S)
print("amendment B3 / run limits:", "warm-up watchdog margin", ncp.WARMUP_WATCHDOG_MARGIN_S,
      "quiescence wait", ncp.QUIESCENCE_PROBE_WAIT_S, "consecutive-failure limit", ncp.CONSECUTIVE_FAILURE_LIMIT,
      "resolve_unconfirmed_stop:", hasattr(ncp, "resolve_unconfirmed_stop"),
      "local failure reasons:", sorted(nr.LOCAL_RUN_FAILURE_REASONS))
cfgs = sorted((R / "configs").glob("nvidia-campaign-v4-*.toml"))
print("v4 configs:", [c.name for c in cfgs])
for c in cfgs:
    caps = sorted({ln.split("=", 1)[1].strip() for ln in c.read_text().splitlines()
                   if ln.strip().startswith(("max_tokens", "output_cap", "max_output_tokens"))})
    print("  ", c.name, "output-cap lines:", caps)
s, h = resource.getrlimit(resource.RLIMIT_NOFILE)
print("ulimit (Docker Desktop container) soft", s, "hard", h)
