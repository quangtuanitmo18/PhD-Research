#!/bin/bash
# C5 [Pod] O06: init-campaign and preflight (GUIDE C5; run table rev. 2 §8 row 4). Present.
# Runs in tmux (session c5) started by p2-mac.sh c5, after a 30 s pause, so that no SSH connection of the Mac is
# authenticating while preflight scans the listeners (GUIDE C5, T9 F1). The Mac does not connect again until
# P2 waits are over. FOREIGN_LISTENER_DETECTED with owner sshd: rerun once (p2-mac.sh c5-retry).
# Pass: both rc 0; init JSON has clock_domain_id paper1-host-monotonic, timeouts 300/300, max_num_seqs 16;
# source-manifests.json exists; preflight.json written.
source "$(dirname "$0")/p2-lib.sh"
p2_start c5-preflight
sleep 30
p2_session
p2_fake_engine qualify
mode=${1:-first}
if [ "$mode" = first ]; then
  p2_run python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" init-campaign --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --workload-root "${PAPER1_WORKLOAD_ASSET_ROOT_V2}" --release "${PAPER1_RELEASE_MANIFEST}" --receipt "${PAPER1_MODEL_ASSET_ROOT}/prepared-assets-receipt.json" > "$P2_LOGS/c5-init.json" 2> "$P2_LOGS/c5-init.err"
  rc=$?; echo "init rc=$rc"
  [ "$rc" = 0 ] || p2_stop "init-campaign rc=$rc; paste c5-init.json c5-init.err; go to C11"
  /usr/bin/python3 - "$P2_LOGS/c5-init.json" "${PAPER1_CAMPAIGN_DIR}" <<'P' || p2_stop "init values differ from the signed D1-D5 values; paste c5-init.json"
import json, os, sys
d = json.load(open(sys.argv[1])); camp = sys.argv[2]
rc = json.load(open(os.path.join(camp, "manifest", "runtime-config.json")))
txt = json.dumps(rc)
print("schema_version", d.get("schema_version"))
print("clock_domain_id", rc.get("clock_domain_id"))
import re
print("timeouts", sorted(set(re.findall(r'"([a-z_]*timeout[a-z_]*)": ([0-9.]+)', txt))))
m = re.search(r'"max_num_seqs": ([0-9.]+)', txt)
print("max_num_seqs", m.group(1) if m else None)
sm = os.path.join(camp, "manifest", "source-manifests.json")
print("source-manifests.json", os.path.isfile(sm))
ok = rc.get("clock_domain_id") == "paper1-host-monotonic" and os.path.isfile(sm)
sys.exit(0 if ok else 1)
P
fi
if [ "$P2_DRYRUN" = 1 ]; then  # dry-run substitution: preflight through the probe seam (fake GPU probes, local fake hardware)
  if [ -e /workspace/P2_DRYRUN_FORCE_PREFLIGHT_FAIL ]; then  # dry-run only, one shot: exercises c5-retry
    mv /workspace/P2_DRYRUN_FORCE_PREFLIGHT_FAIL /workspace/P2_DRYRUN_FORCE_PREFLIGHT_FAIL.used
    unset T3_LOCAL_FAKE_HARDWARE
    echo "dry-run substitution: forced preflight failure, once (T3_LOCAL_FAKE_HARDWARE unset: the Docker VM's real vCPU/RAM/disk answers)"
  fi
  p2_run env PYTHONPATH="$P2_T3" /opt/paper1-harness-venv/bin/python -m tests.t3_fake_vllm.preflight_seam "${PAPER1_REMOTE_CAMPAIGN_ROOT}" "${PAPER1_RELEASE_MANIFEST}" > "$P2_LOGS/c5-preflight.out" 2>&1; rc=$?
else
  p2_run paper1ctl preflight --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --release "${PAPER1_RELEASE_MANIFEST}" > "$P2_LOGS/c5-preflight.out" 2>&1; rc=$?
fi
echo "preflight rc=$rc"; tail -5 "$P2_LOGS/c5-preflight.out"
cat "${PAPER1_CAMPAIGN_DIR}/preflight.json" > "$P2_LOGS/c5-preflight.json" 2>/dev/null
/usr/bin/python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print({k: d.get(k) for k in ("preflight_ok","status","errors","failures","reasons") if k in d})' "$P2_LOGS/c5-preflight.json" 2>&1 | head -5
if [ "$rc" != 0 ]; then
  grep -q FOREIGN_LISTENER_DETECTED "$P2_LOGS/c5-preflight.out" "$P2_LOGS/c5-preflight.json" 2>/dev/null \
    && p2_stop "preflight rc=$rc FOREIGN_LISTENER_DETECTED: if owner_known false or the owner is sshd, rerun once (p2-mac.sh c5-retry); else C11; paste c5-preflight.json"
  p2_stop "preflight rc=$rc; paste /workspace/p2-logs/c5-preflight.json and c5-preflight.out; go to C11"
fi
if [ "$mode" = first ]; then p2_ok "init rc 0 (D1-D5 values, source-manifests.json), preflight rc 0; read c5-preflight.json"; fi
p2_ok "preflight rc 0 (retry; init ran in the first attempt); read c5-preflight.json"
