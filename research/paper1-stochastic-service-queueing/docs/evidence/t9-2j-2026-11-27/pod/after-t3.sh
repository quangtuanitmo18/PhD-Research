#!/bin/bash
# T9 on 2j, pod-side wrap-up so the run cannot keep billing if the Mac sleeps (researcher, 2026-11-28).
# 1) wait for run-t3.sh to finish (rc file) or the hard cap (06:20Z); 2) unit tests, post-checks, T6 tally,
# replicate diffs; 3) pack evidence + SHA onto the network volume; 4) if the Mac has not copied it
# (/workspace/COPIED) within 60 min, or at the hard cap, stop the container (kill PID 1).
EV=/workspace/t3-evidence; CAP=$(date -u -d "2026-11-28T06:20:00Z" +%s)
log() { echo "$(date -u +%FT%TZ) $*" >> $EV/after-t3.log; }
log "started"
while [ ! -f $EV/rc ] && [ "$(date -u +%s)" -lt "$CAP" ]; do sleep 30; done
[ -f $EV/rc ] && log "run finished: $(cat $EV/rc)" || log "HARD CAP reached before the run finished"
cd /workspace/t3
PYTHONPATH=/workspace/t3 PYTHONDONTWRITEBYTECODE=1 /workspace/t3-venv/bin/pytest -q -p no:cacheprovider -rA --basetemp=/workspace/t3-tmp-unit --junitxml=$EV/unit-junit.xml tests/test_signal_controlled_stop.py tests/test_lifecycle_server_stop.py -k "signal_mid_command or sigkill or holding_the_port or handler_raises" > $EV/unit-pytest.log 2>&1; log "unit tests rc=$?"
PATH=/opt/paper1-harness-venv/bin:$PATH PYTHONPATH=/workspace/t3 /opt/paper1-harness-venv/bin/python -m tests.t3_fake_vllm.t9_post_checks --basetemp /workspace/t3-tmp --rehearsal-root /workspace/rehearsal --out $EV/post-checks.json > $EV/post-checks.log 2>&1; log "post-checks rc=$?"
PYTHONPATH=/workspace/t3 /opt/paper1-harness-venv/bin/python -m tests.t3_fake_vllm.server_stop_tally /workspace/t3-tmp /workspace/rehearsal > $EV/server-stop-tally.json 2>&1; log "T6 tally rc=$?"
find /workspace/t3-tmp -path '*/qualification/capacity-*.json' ! -name 'capacity-workload-*' -print0 | xargs -0 -r /opt/paper1-harness-venv/bin/python -c 'import json,sys; [print(p, json.load(open(p)).get("status"), json.load(open(p)).get("lambda_cap_hat_rps"), json.load(open(p)).get("replicate_relative_diff")) for p in sys.argv[1:]]' > $EV/replicate-diffs.txt 2>&1
cat /sys/fs/cgroup/cpu/cpu.stat > $EV/cpu.stat.after.v1 2>/dev/null
cd /workspace
find t3-tmp rehearsal \( -path "*/logs/*" -o -path "*/qualification/*.json" -o -path "*/qualification/capacity-cl/*/rep*/*.json" -o -name "campaign-ledger.json" -o -name "budget-usage.json" -o -name "generation-params.json" -o -name "cap-on-the-wire.json" -o -name "server-events.jsonl" -o -name "launch-*.json" -o -name "server-*.pid" -o -name "wrapper-calls.jsonl" -o -name "startup-events.jsonl" -o -name "post-checks*" \) -type f -not -path "*/raw/*" -not -path "*/admission/*" -not -name "*prompt*" 2>/dev/null > /tmp/evlist.txt
tar -czf /workspace/t9-2j-evidence.tgz t3-evidence -T /tmp/evlist.txt; sha256sum /workspace/t9-2j-evidence.tgz > /workspace/t9-2j-evidence.tgz.sha256; log "packed $(cut -c1-16 /workspace/t9-2j-evidence.tgz.sha256) files=$(wc -l < /tmp/evlist.txt)"
touch /workspace/PACKED
DEADLINE=$(( $(date -u +%s) + 3600 )); [ "$DEADLINE" -gt "$CAP" ] && DEADLINE=$CAP
while [ ! -f /workspace/COPIED ] && [ "$(date -u +%s)" -lt "$DEADLINE" ]; do sleep 30; done
if [ -f /workspace/COPIED ]; then log "Mac copied the evidence; leaving the pod to the Mac's delete"; exit 0; fi
log "no copy within 60 min (or hard cap): stopping the container (kill 1) to end compute billing"; sync; kill 1
