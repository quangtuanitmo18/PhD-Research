#!/bin/bash
# Approved in chat 2026-11-24 ("Resume again"): resume; repeat only while every non-COMPLETE run is one of
# the two known failures (E1-P05 warmup timeout; external3b warmup with immediate request failures, the
# model-name 404), at most 4 collects, with U2-equivalent checks before each.
source /workspace/p1env.sh
L="${PAPER1_CAMPAIGN_DIR}/manifest/campaign-ledger.json"
collect() { paper1ctl collect --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --manifest "${PAPER1_CAMPAIGN_DIR}/manifest/main-authorization.json" --release "${PAPER1_RELEASE_MANIFEST}"; }
counts() { python3 -c "
import json,collections; l=json.load(open('$L')); print(l['state'], dict(collections.Counter(e['status'] for e in l['runs'].values())), 'stop_confirmed', l.get('stop_confirmed'))
for r,e in sorted(l['runs'].items()):
    if e['status'] in ('FAILED','PARTIAL','STARTED'): print('  ', r, e['status'], e.get('reason'))"; }
known_ok() { python3 - <<'P'
import json, os
cdir = os.environ["PAPER1_CAMPAIGN_DIR"]; l = json.load(open(cdir + "/manifest/campaign-ledger.json"))
P = "nvidia-campaign-v4-pilot-"
p05 = {P + "main7b-E1-P05-FIXED_LENGTH-seed11", P + "main7b-E1-P05-FIXED_LENGTH-seed47"}
b3 = {P + "external3b-CL-MIX1-3B-K04-NATURAL_EOS-seed11", P + "external3b-OPEN-DEV-3B-RHO075-NATURAL_EOS-seed11"}
ok = l["state"] == "PARTIAL" and any(e["status"] == "PLANNED_NOT_STARTED" for e in l["runs"].values())
for r, e in l["runs"].items():
    if e["status"] in ("COMPLETE", "PLANNED_NOT_STARTED"): continue
    if e["status"] != "FAILED" or e.get("reason") != "WARMUP_CONVERGENCE_FAILED": ok = False; continue
    if r in p05: continue
    if r in b3:
        d = json.load(open(f"{cdir}/raw/{r}/failure-artifact.json"))["detail"]
        c = d.get("counts", {})
        if not ("failed (failed=" in str(d.get("error")) and c.get("completed_count") == 0 and c.get("failed_count", 0) > 0): ok = False
        continue
    ok = False
print("yes" if ok else "no")
P
}
for n in 1 2 3 4; do
  if [ $n -gt 1 ]; then
    k=$(known_ok); echo "known-failures-only before collect $n: $k"
    if [ "$k" != yes ]; then echo "STOP: unexpected state"; echo 3 > /workspace/c-logs/c9c.rc; exit 0; fi
  fi
  paper1ctl stop-owned --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}"; src=$?
  python3 - "$src" "$n" <<'P' > /workspace/c-logs/c11-resume-checks-c9c-$n.json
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
    if cdir in cmd and "c9c.sh" not in cmd: procs.append({"pid": int(pid), "cmd": cmd[:200]})
c = {"collect_number": int(sys.argv[2]), "stop_owned_rc": int(sys.argv[1]), "lock_released": not locks, "locks": locks,
     "no_gpu_compute_process": gpu == "", "gpu_probe": gpu, "vllm_port_closed": bool(port_is_free(8000)),
     "no_process_references_campaign": not procs, "procs": procs}
c["all_passed"] = c["stop_owned_rc"] == 0 and c["lock_released"] and c["no_gpu_compute_process"] and c["vllm_port_closed"] and c["no_process_references_campaign"]
c["utc"] = datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds")
print(json.dumps(c, indent=2, sort_keys=True))
P
  grep -q '"all_passed": true' /workspace/c-logs/c11-resume-checks-c9c-$n.json || { echo "STOP: checks failed before collect $n"; cat /workspace/c-logs/c11-resume-checks-c9c-$n.json; echo 4 > /workspace/c-logs/c9c.rc; exit 0; }
  echo "== collect $n $(date -u +%FT%TZ)"; counts
  collect; rc=$?; echo "collect $n rc=$rc $(date -u +%FT%TZ)"; counts
  if [ $rc -eq 0 ]; then echo 0 > /workspace/c-logs/c9c.rc; exit 0; fi
  left=$(python3 -c "import json; l=json.load(open('$L')); print(sum(1 for e in l['runs'].values() if e['status']=='PLANNED_NOT_STARTED'))")
  if [ "$left" = 0 ]; then echo "no runs left"; echo 2 > /workspace/c-logs/c9c.rc; exit 0; fi
done
echo "STOP: 4 collects used"; echo 5 > /workspace/c-logs/c9c.rc
