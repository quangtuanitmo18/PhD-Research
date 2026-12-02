#!/bin/bash
cd /workspace/t3 || exit 2; mkdir -p /fast /slow /out/k5
SEL=(tests/test_basetemp_disk.py "tests/test_d4_o4_confirmed_timeout.py::test_late_stop_owned_s1_s2_repeated" "tests/test_d4_interrupt_race.py::test_execute_run_genuine_ceiling_during_await_still_records_budget_ceiling_exceeded" "tests/test_d4_closed_loop_stop.py::test_the_stop_fires_late_by_at_most_the_interval")
for d in slow fast; do
  env T3_PROJECT_ROOT=/opt/paper1 PYTHONPATH=/workspace/t3 PYTHONDONTWRITEBYTECODE=1 LD_PRELOAD=/shim/slowfs.so \
    /workspace/t3-venv/bin/pytest -q -p no:cacheprovider -rfEs --tb=short --basetemp=/$d/bt-k5 "${SEL[@]}" > /out/k5/$d.log 2>&1
  echo "$d rc=$? $(tail -1 /out/k5/$d.log)" >> /out/k5/rc.log
done; echo done >> /out/k5/rc.log
