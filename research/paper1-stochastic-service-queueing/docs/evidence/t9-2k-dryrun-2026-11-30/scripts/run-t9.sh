#!/bin/bash
# T9 on the D4 image (sheet §16), on the pod, from tmux. No ulimit here: the harness raises its own soft limit.
# Order: step 1 benchmarks on both disks (D4 note §9 items 1-2), then the D4/D3 tests on Linux (R3 sweep
# first, so it is covered even if the chain reaches the cap), then the T3 chain and the estimate scenarios.
# Writes /workspace/t3-evidence/rc last; after-t9.sh waits for it.
#
# Real hardware only (A4). The only way faked hardware is set is the local dry-run in the image container
# on the Mac: it needs both the /paper1-local-runner mount and /workspace/T9_LOCAL_DRYRUN, neither of which
# exists on a pod, and the seam refuses the switch on a pod anyway (tests/test_local_fake_hardware_guard.py).
if [ -e /paper1-local-runner ] && [ -e /workspace/T9_LOCAL_DRYRUN ]; then
  export T3_LOCAL_FAKE_HARDWARE=1
else
  unset T3_LOCAL_FAKE_HARDWARE
fi
sleep 30  # F1: let the launching SSH session close before any preflight probes the listeners
EV=/workspace/t3-evidence; mkdir -p "$EV"
S=/workspace/t3/docs/evidence/t9-2k-dryrun-2026-11-30/scripts
cd /workspace/t3 || exit 2
export T3_PROJECT_ROOT=/opt/paper1 PYTHONPATH=/workspace/t3 PYTHONDONTWRITEBYTECODE=1
echo "shell nofile soft $(ulimit -Sn) hard $(ulimit -Hn)" > "$EV/shell-ulimit.txt"
env | grep '^T3_' > "$EV/t3-env.txt"; echo "T3_LOCAL_FAKE_HARDWARE=${T3_LOCAL_FAKE_HARDWARE:-<unset>}" >> "$EV/t3-env.txt"
date -u +%FT%TZ > "$EV/started_utc"

# 1. Benchmarks (about 8 min on the T9b pod)
"$S/step1-bench.sh" "$EV/step1" /workspace/t3 /workspace/t3-venv/bin/python
date -u +%FT%TZ > "$EV/step1_ended_utc"

# 2. D4 and D3 tests on Linux: the R3 sweep (all 8 send paths) and every T-D4 file (note §9; reviewer 2026-11-30)
/workspace/t3-venv/bin/pytest -q --tb=long -p no:cacheprovider -rfEs --junitxml="$EV/d4-junit.xml" --basetemp=/workspace/t3-tmp-d4 tests/test_d4_r3_sweep.py tests/test_d4_budget_writer.py tests/test_d4_watchdog_persist.py tests/test_d4_crash_resume.py tests/test_d4_send_path.py tests/test_d4_o4_confirmed_timeout.py tests/test_d4_signals.py tests/test_d4_readers.py tests/test_d4_interrupt_race.py tests/test_d4_closed_loop_stop.py tests/test_d3_capacity_reason_order.py > "$EV/d4-pytest.log" 2>&1
echo "rc=$?" > "$EV/rc-d4"
date -u +%FT%TZ > "$EV/d4_ended_utc"

# 3. The T3 chain and the three estimate scenarios, under --gate, campaigns on /workspace (sheet §15.1)
/workspace/t3-venv/bin/pytest -q --tb=long -p no:cacheprovider -rfEs --gate --junitxml="$EV/junit.xml" --basetemp=/workspace/t3-tmp tests/test_t3_rental_day_chain.py tests/t3_fake_vllm/test_estimate_v4_chain_scenarios.py > "$EV/pytest.log" 2>&1
echo "rc=$?" > "$EV/rc-main"
date -u +%FT%TZ > "$EV/ended_utc"
echo "d4 $(cat "$EV/rc-d4") main $(cat "$EV/rc-main")" > "$EV/rc"
