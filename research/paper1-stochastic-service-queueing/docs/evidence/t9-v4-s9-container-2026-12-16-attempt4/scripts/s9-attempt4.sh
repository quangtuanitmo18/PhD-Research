#!/bin/bash
# S9 attempt 4 (2026-12-16, coordinator task; researcher "Run attempt 4"; same file as attempt 3): this file is s9-container.sh of the round-26
# set with ONLY the pytest target narrowed to the chain test (the two estimate scenarios passed in attempts 1 and 2).
# Everything else (preamble, --gate, basetemp, post-checks, tally, pack, rc-s9) is unchanged. Copied into the
# container at /workspace/s9-attempt3.sh.
# T9 step S9 in the image container on the Mac (sheet docs/plans/2026-12-15-paper1-t9-v4-sheet-plan.md §3; round 26,
# researcher's approval of 2026-12-16, "oke duyệt"). Not billed. Started by `t9-mac.sh s9` (tmux in the container,
# reached through the local ssh shim); must pass before Task 16. The S9 command is the line of the round-20 run-t9.sh
# (docs/evidence/t9-v4-dryrun-2026-12-15-r20/scripts/run-t9.sh), unchanged: same --gate, same basetemp. After it, the
# read-only checks of S9's output that after-t9.sh ran on the pod in round 20 (pilot post-checks, T6 server-stop
# tally, replicate diffs, D4 extraction), then the S9 evidence pack. Writes /workspace/t3-evidence/rc-s9 last.
#
# Container, not pod: amd64 emulated on an arm64 Mac, and the faked-hardware switch below is on (the container has
# /paper1-local-runner and /workspace/T9_LOCAL_DRYRUN); vCPU/RAM/disk answers are faked, /proc and ports are real.
# T3_ASSET_ROOT: the Mac's prepared asset root of the release, mounted read-only at its own path (p4 is not run in the
# container), passed by t9-mac.sh s9.
if [ -e /paper1-local-runner ] && [ -e /workspace/T9_LOCAL_DRYRUN ]; then
  export T3_LOCAL_FAKE_HARDWARE=1
else
  unset T3_LOCAL_FAKE_HARDWARE
fi
sleep 30  # F1: let the launching session close before any preflight probes the listeners
EV=/workspace/t3-evidence; mkdir -p "$EV"
S=/workspace/t3/docs/plans/2026-12-16-paper1-t9-v4-r26-scripts
H=/opt/paper1-harness-venv/bin/python
cd /workspace/t3 || exit 2
export T3_PROJECT_ROOT=/opt/paper1 PYTHONPATH=/workspace/t3 PYTHONDONTWRITEBYTECODE=1
stamp() { date -u +%FT%TZ > "$EV/$1_utc"; }
echo "shell nofile soft $(ulimit -Sn) hard $(ulimit -Hn)" > "$EV/s9-shell-ulimit.txt"
env | grep '^T3_' > "$EV/s9-t3-env.txt"; echo "T3_LOCAL_FAKE_HARDWARE=${T3_LOCAL_FAKE_HARDWARE:-<unset>}" >> "$EV/s9-t3-env.txt"
stamp s9_started
{ echo "basetemp /workspace/t3-tmp (tests/test_t3_rental_day_chain.py::test_full_rental_day_chain_on_linux)"
  findmnt -T /workspace -o TARGET,SOURCE,FSTYPE 2>&1; df -h /workspace 2>&1 | tail -1; } > "$EV/s9-basetemp.log"

# S9. The 2k chain and the three estimate scenarios under --gate, campaigns on /workspace (sheet §15.1 of 2k)
/workspace/t3-venv/bin/pytest -q --tb=long -p no:cacheprovider -rfEs --gate --junitxml="$EV/junit.xml" --basetemp=/workspace/t3-tmp tests/test_t3_rental_day_chain.py::test_full_rental_day_chain_on_linux > "$EV/pytest.log" 2>&1
echo "rc=$?" > "$EV/rc-main"
stamp s9_ended

# Read-only checks of S9's output (were after-t9.sh S10 on the pod in round 20)
log() { echo "$(date -u +%FT%TZ) $*" >> "$EV/s9-after.log"; }
PATH=/opt/paper1-harness-venv/bin:$PATH PYTHONPATH=/workspace/t3 $H -m tests.t3_fake_vllm.t9_post_checks --basetemp /workspace/t3-tmp --rehearsal-root /workspace/rehearsal --out "$EV/post-checks.json" > "$EV/post-checks.log" 2>&1; log "post-checks (pilot) rc=$?"
PYTHONPATH=/workspace/t3 $H -m tests.t3_fake_vllm.server_stop_tally /workspace/t3-tmp /workspace/rehearsal > "$EV/server-stop-tally.json" 2>&1; log "T6 tally rc=$?"
find /workspace/t3-tmp -path '*/qualification/capacity-*.json' ! -path '*/capacity-cl/*' ! -name 'capacity-workload-*' -print0 | xargs -0 -r $H -c 'import json,sys; [print(p, json.load(open(p)).get("status"), json.load(open(p)).get("lambda_cap_hat_rps"), json.load(open(p)).get("replicate_relative_diff")) for p in sys.argv[1:]]' > "$EV/replicate-diffs.txt" 2>&1
$H "$S/t9_d4_extract.py" /workspace/t3-tmp /workspace/rehearsal > "$EV/d4-extract.json" 2> "$EV/d4-extract.err"; log "D4 extract rc=$?"
cd /workspace || exit 2
find t3-tmp rehearsal \( -path "*/logs/*" -o -path "*/qualification/*.json" -o -path "*/qualification/capacity-cl/*/rep*/*.json" -o -name "campaign-ledger.json" -o -name "budget-usage.json" -o -name "run-timings.json" -o -name "generation-params.json" -o -name "cap-on-the-wire.json" -o -name "server-events.jsonl" -o -name "launch-*.json" -o -name "server-*.pid" -o -name "wrapper-calls.jsonl" -o -name "startup-events.jsonl" -o -name "scenario-ceiling.json" -o -name "injected-*.jsonl" -o -name "post-checks*" \) -type f -not -path "*/raw/*" -not -path "*/admission/*" -not -name "*prompt*" 2>/dev/null > /tmp/s9-evlist.txt
grep -l -E '"(prompt|prompt_text)": *"' $(cat /tmp/s9-evlist.txt) 2>/dev/null | head -3 > "$EV/s9-prompt-scan.txt"
tar -czf /workspace/s9-evidence.tgz t3-evidence -T /tmp/s9-evlist.txt 2>/dev/null
sha256sum /workspace/s9-evidence.tgz > /workspace/s9.sha256
log "packed evidence files=$(wc -l < /tmp/s9-evlist.txt)"
{ for f in rc-main; do printf '%s %s\n' "$f" "$(cat "$EV/$f" 2>/dev/null || echo missing)"; done
  grep -h " rc=" "$EV/s9-after.log"; } > "$EV/rc-s9"
