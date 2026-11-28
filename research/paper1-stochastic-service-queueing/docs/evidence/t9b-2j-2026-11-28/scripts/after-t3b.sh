#!/bin/bash
# T9b pod-side wrap-up (cannot keep billing if the Mac sleeps): wait for rc or the hard cap (15:15Z),
# T6 tally, pack the checklist items onto the network volume, wait 60 min for the Mac's copy, else kill PID 1.
EV=/workspace/t3-evidence; CAP=$(date -u -d "2026-11-28T15:15:00Z" +%s)
log() { echo "$(date -u +%FT%TZ) $*" >> $EV/after-t3.log; }
log "started"
while [ ! -f $EV/rc ] && [ "$(date -u +%s)" -lt "$CAP" ]; do sleep 30; done
[ -f $EV/rc ] && log "run finished: $(cat $EV/rc)" || log "HARD CAP reached before the run finished"
cd /workspace/t3
PYTHONPATH=/workspace/t3 /opt/paper1-harness-venv/bin/python -m tests.t3_fake_vllm.server_stop_tally /root/t3-tmp > $EV/server-stop-tally.json 2>&1; log "T6 tally rc=$?"
find /root/t3-tmp -path '*/qualification/capacity-*.json' ! -name 'capacity-workload-*' -print0 | xargs -0 -r /opt/paper1-harness-venv/bin/python -c 'import json,sys; [print(p, json.load(open(p)).get("status"), json.load(open(p)).get("lambda_cap_hat_rps"), json.load(open(p)).get("replicate_relative_diff")) for p in sys.argv[1:]]' > $EV/replicate-diffs.txt 2>&1
cd /root
find t3-tmp \( -path "*/logs/*" -o -path "*/qualification/*.json" -o -path "*/qualification/capacity-cl/*" -o -name "campaign-ledger.json" -o -name "budget-usage.json" -o -name "server-events.jsonl" -o -name "launch-*.json" -o -name "injected-*.jsonl" -o -name "server-*.pid" -o -name "scenario-ceiling.json" \) -type f -not -path "*/raw/*" -not -name "*prompt*" 2>/dev/null > /tmp/evlist.txt
grep -l -E '"(prompt|text|prompt_text)": *"' $(cat /tmp/evlist.txt) 2>/dev/null | head -3 > $EV/prompt-scan.txt
tar -czf /workspace/t9b-root.tgz -T /tmp/evlist.txt; cd /workspace && tar -czf /workspace/t9b-evidence.tgz t3-evidence pod 2>/dev/null; sha256sum /workspace/t9b-evidence.tgz /workspace/t9b-root.tgz > /workspace/t9b.sha256; log "packed files=$(wc -l < /tmp/evlist.txt)"
touch /workspace/PACKED
DEADLINE=$(( $(date -u +%s) + 3600 )); [ "$DEADLINE" -gt "$CAP" ] && DEADLINE=$CAP
while [ ! -f /workspace/COPIED ] && [ "$(date -u +%s)" -lt "$DEADLINE" ]; do sleep 30; done
if [ -f /workspace/COPIED ]; then log "Mac copied the evidence; leaving the pod to the Mac's delete"; exit 0; fi
log "no copy within 60 min (or hard cap): stopping the container (kill 1) to end compute billing"; sync; kill 1
