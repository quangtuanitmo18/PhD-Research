#!/bin/bash
# Resume plan approved in chat 2026-11-24 ("Resume, accept P05 loss"): resume 1; a second resume only if
# the only new FAILED run is E1-P05 seed47 with WARMUP_CONVERGENCE_FAILED and the U2-equivalent checks pass.
source /workspace/p1env.sh
L="${PAPER1_CAMPAIGN_DIR}/manifest/campaign-ledger.json"
collect() { paper1ctl collect --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --manifest "${PAPER1_CAMPAIGN_DIR}/manifest/main-authorization.json" --release "${PAPER1_RELEASE_MANIFEST}"; }
counts() { python3 -c "
import json,collections; l=json.load(open('$L')); print(l['state'], dict(collections.Counter(e['status'] for e in l['runs'].values())))
for r,e in sorted(l['runs'].items()):
    if e['status'] in ('FAILED','PARTIAL','STARTED'): print('  ', r, e['status'], e.get('reason'))"; }
echo "== resume 1 $(date -u +%FT%TZ)"; counts
collect; rc=$?; echo "resume 1 collect rc=$rc $(date -u +%FT%TZ)"; counts
echo $rc > /workspace/c-logs/c9b-resume1.rc
if [ $rc -eq 0 ]; then echo 0 > /workspace/c-logs/c9b.rc; exit 0; fi
ok=$(python3 -c "
import json; l=json.load(open('$L'))
bad=[(r,e['status'],e.get('reason')) for r,e in l['runs'].items() if e['status'] in ('FAILED','PARTIAL','STARTED')]
exp={('nvidia-campaign-v4-pilot-main7b-E1-P05-FIXED_LENGTH-seed11','FAILED','WARMUP_CONVERGENCE_FAILED'),('nvidia-campaign-v4-pilot-main7b-E1-P05-FIXED_LENGTH-seed47','FAILED','WARMUP_CONVERGENCE_FAILED')}
left=sum(1 for e in l['runs'].values() if e['status']=='PLANNED_NOT_STARTED')
print('yes' if set(bad)==exp and l['state']=='PARTIAL' and left>0 else 'no')")
echo "second-resume condition: $ok"
if [ "$ok" != yes ]; then echo "STOP: not the expected P05-seed47 warmup failure"; echo 3 > /workspace/c-logs/c9b.rc; exit 0; fi
paper1ctl stop-owned --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}"; src=$?
python3 - "$src" <<'P' > /workspace/c-logs/c11-second-resume-checks.json
import json, os, subprocess, sys, datetime
cdir = os.environ["PAPER1_CAMPAIGN_DIR"]
from paper1.nvidia_runtime import port_is_free
locks = [p for p in (cdir + "/manifest/launcher.lock.json", cdir + "/manifest/stop-in-progress.json") if os.path.lexists(p)]
gpu = subprocess.run(["nvidia-smi", "--query-compute-apps=pid", "--format=csv,noheader"], capture_output=True, text=True).stdout.strip()
procs = []
for pid in os.listdir("/proc"):
    if not pid.isdigit() or int(pid) in (os.getpid(), os.getppid()): continue
    try: cmd = open(f"/proc/{pid}/cmdline", "rb").read().decode(errors="replace").replace("\0", " ")
    except OSError: continue
    if cdir in cmd and "c9b.sh" not in cmd: procs.append({"pid": int(pid), "cmd": cmd[:200]})
checks = {"stop_owned_rc": int(sys.argv[1]), "lock_released": not locks, "locks": locks, "no_gpu_compute_process": gpu == "",
          "gpu_probe": gpu, "vllm_port_closed": bool(port_is_free(8000)), "no_process_references_campaign": not procs, "procs": procs}
checks["all_passed"] = checks["stop_owned_rc"] == 0 and checks["lock_released"] and checks["no_gpu_compute_process"] and checks["vllm_port_closed"] and checks["no_process_references_campaign"]
checks["utc"] = datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds")
checks["note"] = "U2-equivalent manual checks before the second resume; resolve-unconfirmed-stop is one-shot per campaign"
print(json.dumps(checks, indent=2, sort_keys=True))
P
cat /workspace/c-logs/c11-second-resume-checks.json
grep -q '"all_passed": true' /workspace/c-logs/c11-second-resume-checks.json || { echo "STOP: checks failed"; echo 4 > /workspace/c-logs/c9b.rc; exit 0; }
echo "== resume 2 $(date -u +%FT%TZ)"
collect; rc=$?; echo "resume 2 collect rc=$rc $(date -u +%FT%TZ)"; counts
echo $rc > /workspace/c-logs/c9b.rc
