#!/bin/bash
# K6 (ruling of 2026-12-03): the three test-side fixes on the slow disk (profile C), with the K5 marker lifted by
# a plugin (verification only), then the same selection on the fast disk with the marker in force.
cd /workspace/t3 || exit 2; mkdir -p /fast /slow /out/k6
SEL=("tests/test_d4_o4_confirmed_timeout.py::test_late_stop_owned_s1_s2_repeated" "tests/test_d4_interrupt_race.py::test_execute_run_genuine_ceiling_during_await_still_records_budget_ceiling_exceeded" "tests/test_d4_closed_loop_stop.py" tests/test_nvidia_capacity_closed_loop.py tests/test_d4_r3_sweep.py )
env | grep '^SLOWFS_' | sort > /out/k6/profile.txt
date -u +%FT%TZ > /out/k6/started_utc
env T3_PROJECT_ROOT=/opt/paper1 PYTHONPATH=/workspace/t3:/shim/k6 PYTHONDONTWRITEBYTECODE=1 LD_PRELOAD=/shim/slowfs.so SLOWFS_LOG=/out/k6/slowfs-slow.log \
  /workspace/t3-venv/bin/pytest -q -p no:cacheprovider -p k6_marker_off -rfEs --tb=long --junitxml=/out/k6/slow-junit.xml --basetemp=/slow/bt-k6 "${SEL[@]}" > /out/k6/slow.log 2>&1
echo "slow-marker-lifted rc=$? $(tail -1 /out/k6/slow.log)" >> /out/k6/rc.log
env T3_PROJECT_ROOT=/opt/paper1 PYTHONPATH=/workspace/t3 PYTHONDONTWRITEBYTECODE=1 LD_PRELOAD=/shim/slowfs.so \
  /workspace/t3-venv/bin/pytest -q -p no:cacheprovider -rfEs --tb=short --junitxml=/out/k6/fast-junit.xml --basetemp=/fast/bt-k6 "${SEL[@]}" > /out/k6/fast.log 2>&1
echo "fast rc=$? $(tail -1 /out/k6/fast.log)" >> /out/k6/rc.log
date -u +%FT%TZ > /out/k6/ended_utc; echo done >> /out/k6/rc.log
