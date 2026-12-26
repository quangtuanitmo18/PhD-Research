#!/bin/bash
# C4b [Pod] L1 a-e (ADD §11.6 a-d; AMD D3 lag_probe as e; run table rev. 2 §1 and §8 row 5). Present, before Sign 1.
# Acceptance (rev. 2 §1, applied by p2_checks.py l1): at 1 024 tokens the client closed loop and the highest OK
# open-loop rate are >= 10 req/s; in each of the 3 harness-path runs late_at_gate = 0 and lag p99 < 5 ms
# (p99 > 1 ms reported). persist() and harness_ceiling_requests_per_s are reported only. L1-a is recorded.
# Then l1-probe and l1-lag are deleted (ADD §11.6). A STOP means: no qualify (stop rule 1).
# The N7 tool imports pytest, so it runs with /workspace/t3-venv/bin/python (as T9 step 1), not the harness venv.
source "$(dirname "$0")/p2-lib.sh"
p2_start l1
p2_session
mkdir -p /workspace/l1
echo "== L1-a storage of the campaign directory (recorded as a condition of the measurement)"
findmnt -T "${PAPER1_REMOTE_CAMPAIGN_ROOT}" -o TARGET,SOURCE,FSTYPE,OPTIONS | tee /workspace/l1/findmnt.txt
df -h "${PAPER1_REMOTE_CAMPAIGN_ROOT}" | tee /workspace/l1/df.txt
echo "== L1-b, L1-c persist() and the client ceiling (32 and 1 024 tokens)"; t0=$(date +%s)
cd /workspace/t3 && p2_run env PYTHONPATH=/workspace/t3 /opt/paper1-harness-venv/bin/python -m tests.t3_fake_vllm.client_ceiling --workdir /tmp/l1 --campaign-dir "${PAPER1_REMOTE_CAMPAIGN_ROOT}/l1-probe" --tokens 32 1024 > /workspace/l1/ceiling.json 2> /workspace/l1/ceiling.err
echo "client_ceiling rc=$? seconds=$(( $(date +%s) - t0 ))"
echo "== L1-d dispatch lag through the harness send path (3 runs x 110 requests)"; t0=$(date +%s)
cd /workspace/t3 && p2_run env PYTHONPATH=/opt/paper1/src:/workspace/t3:/workspace/t3/tests /workspace/t3-venv/bin/python docs/evidence/n7-persist-send-path-2026-11-28/n7_persist_on_send_path.py --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}/l1-lag" 0 > /workspace/l1/lag.jsonl 2> /workspace/l1/lag.err
echo "n7 rc=$? seconds=$(( $(date +%s) - t0 ))"
echo "== L1-e lag_probe baseline (AMD D3), reported"
/opt/paper1-harness-venv/bin/python /workspace/t3/docs/evidence/t9-2k-dryrun-2026-11-30/scripts/lag_probe.py 2>&1 | grep -v PyTorch | tee /workspace/l1/lag-probe.txt
echo "== delete l1-probe and l1-lag (ADD §11.6)"
for d in l1-probe l1-lag; do rm -rf "${PAPER1_REMOTE_CAMPAIGN_ROOT:?}/${d:?}"; done
ls "${PAPER1_REMOTE_CAMPAIGN_ROOT}"
[ "$P2_DRYRUN" = 1 ] && echo "dry-run: amd64 under emulation on the Mac; an L1 miss here is an emulation effect, not a script defect"
/usr/bin/python3 "$P2_S/p2_checks.py" l1 /workspace/l1/ceiling.json /workspace/l1/lag.jsonl
rc=$?; [ "$rc" = 0 ] || exit "$rc"
