#!/bin/bash
# T9 pod-side wrap-up (sheet §16), from tmux, so the run cannot keep billing if the Mac sleeps.
# Usage: after-t9.sh <hard cap, UTC, e.g. 2026-12-01T06:20:00Z>
# 1) wait for run-t9.sh's rc file or the hard cap; 2) unit tests, post-checks, T6 tally, replicate diffs,
# the D4 extraction; 3) pack the evidence and its SHA-256 onto /workspace and touch PACKED;
# 4) if the Mac has not touched /workspace/COPIED within 60 min, or at the hard cap, stop the container
# (kill PID 1) to end compute billing.
EV=/workspace/t3-evidence; mkdir -p "$EV"
S=/workspace/t3/docs/evidence/t9-2k-dryrun-2026-11-30/scripts
CAP=$(date -u -d "${1:?hard cap UTC required}" +%s) || exit 2
log() { echo "$(date -u +%FT%TZ) $*" >> "$EV/after-t9.log"; }
log "started; hard cap $1"
while [ ! -f "$EV/rc" ] && [ "$(date -u +%s)" -lt "$CAP" ]; do sleep 30; done
[ -f "$EV/rc" ] && log "run finished: $(cat "$EV/rc")" || log "HARD CAP reached before the run finished"
cd /workspace/t3 || exit 2
PYTHONPATH=/workspace/t3 PYTHONDONTWRITEBYTECODE=1 /workspace/t3-venv/bin/pytest -q -p no:cacheprovider -rA --basetemp=/workspace/t3-tmp-unit --junitxml="$EV/unit-junit.xml" tests/test_signal_controlled_stop.py tests/test_lifecycle_server_stop.py -k "signal_mid_command or sigkill or holding_the_port or handler_raises" > "$EV/unit-pytest.log" 2>&1; log "unit tests rc=$?"
PATH=/opt/paper1-harness-venv/bin:$PATH PYTHONPATH=/workspace/t3 /opt/paper1-harness-venv/bin/python -m tests.t3_fake_vllm.t9_post_checks --basetemp /workspace/t3-tmp --rehearsal-root /workspace/rehearsal --out "$EV/post-checks.json" > "$EV/post-checks.log" 2>&1; log "post-checks rc=$?"
PYTHONPATH=/workspace/t3 /opt/paper1-harness-venv/bin/python -m tests.t3_fake_vllm.server_stop_tally /workspace/t3-tmp /workspace/rehearsal > "$EV/server-stop-tally.json" 2>&1; log "T6 tally rc=$?"
find /workspace/t3-tmp -path '*/qualification/capacity-*.json' ! -path '*/capacity-cl/*' ! -name 'capacity-workload-*' -print0 | xargs -0 -r /opt/paper1-harness-venv/bin/python -c 'import json,sys; [print(p, json.load(open(p)).get("status"), json.load(open(p)).get("lambda_cap_hat_rps"), json.load(open(p)).get("replicate_relative_diff")) for p in sys.argv[1:]]' > "$EV/replicate-diffs.txt" 2>&1
/opt/paper1-harness-venv/bin/python "$S/t9_d4_extract.py" /workspace/t3-tmp /workspace/rehearsal > "$EV/d4-extract.json" 2> "$EV/d4-extract.err"; log "D4 extract rc=$?"
{ cat /sys/fs/cgroup/cpu.stat 2>/dev/null || cat /sys/fs/cgroup/cpu/cpu.stat; } > "$EV/cpu.stat.after" 2>&1
cd /workspace || exit 2
find t3-tmp rehearsal \( -path "*/logs/*" -o -path "*/qualification/*.json" -o -path "*/qualification/capacity-cl/*/rep*/*.json" -o -name "campaign-ledger.json" -o -name "budget-usage.json" -o -name "run-timings.json" -o -name "generation-params.json" -o -name "cap-on-the-wire.json" -o -name "server-events.jsonl" -o -name "launch-*.json" -o -name "server-*.pid" -o -name "wrapper-calls.jsonl" -o -name "startup-events.jsonl" -o -name "scenario-ceiling.json" -o -name "injected-*.jsonl" -o -name "post-checks*" \) -type f -not -path "*/raw/*" -not -path "*/admission/*" -not -name "*prompt*" 2>/dev/null > /tmp/evlist.txt
find t3-tmp -path "*capacity-cl*" \( -name "admission-trace.jsonl" -o -name "*.json" \) -not -path "*/raw/*" > /tmp/trlist.txt 2>/dev/null
grep -l -E '"(prompt|prompt_text)": *"' $(cat /tmp/evlist.txt /tmp/trlist.txt) 2>/dev/null | head -3 > "$EV/prompt-scan.txt"
tar -czf /workspace/t9-evidence.tgz t3-evidence pod -T /tmp/evlist.txt 2>/dev/null
tar -czf /workspace/t9-traces.tgz -T /tmp/trlist.txt 2>/dev/null
sha256sum /workspace/t9-evidence.tgz /workspace/t9-traces.tgz > /workspace/t9.sha256
log "packed evidence files=$(wc -l < /tmp/evlist.txt) trace files=$(wc -l < /tmp/trlist.txt)"
touch /workspace/PACKED
DEADLINE=$(( $(date -u +%s) + 3600 )); [ "$DEADLINE" -gt "$CAP" ] && DEADLINE=$CAP
while [ ! -f /workspace/COPIED ] && [ "$(date -u +%s)" -lt "$DEADLINE" ]; do sleep 30; done
if [ -f /workspace/COPIED ]; then log "Mac copied the evidence; leaving the pod to the Mac's delete"; exit 0; fi
log "no copy within 60 min (or hard cap): stopping the container (kill 1) to end compute billing"; sync; kill 1
