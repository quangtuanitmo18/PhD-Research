#!/bin/bash
# K1 runner inside the 2k image container. Usage: run-d4.sh <label> <basetemp> [pytest selection...]
# The delay profile comes from the SLOWFS_* env given to docker run; the shim is always preloaded.
L=$1; BT=$2; shift 2
O=/out/$L; mkdir -p "$O" "$(dirname "$BT")"
cd /workspace/t3 || exit 2
SEL=("$@")
[ ${#SEL[@]} -eq 0 ] && SEL=(tests/test_d4_r3_sweep.py tests/test_d4_budget_writer.py tests/test_d4_watchdog_persist.py tests/test_d4_crash_resume.py tests/test_d4_send_path.py tests/test_d4_o4_confirmed_timeout.py tests/test_d4_signals.py tests/test_d4_readers.py tests/test_d4_interrupt_race.py tests/test_d4_closed_loop_stop.py tests/test_d3_capacity_reason_order.py)
env | grep '^SLOWFS_' | sort > "$O/profile.txt"; echo "basetemp=$BT" >> "$O/profile.txt"
date -u +%FT%TZ > "$O/started_utc"
T3_PROJECT_ROOT=/opt/paper1 PYTHONPATH=/workspace/t3:/shim/py PYTHONDONTWRITEBYTECODE=1 \
  SLOWFS_LOG="$O/slowfs.log" LD_PRELOAD=/shim/slowfs.so \
  /workspace/t3-venv/bin/pytest -q --tb=long -p no:cacheprovider -rfEsP --junitxml="$O/junit.xml" --basetemp="$BT" "${SEL[@]}" > "$O/pytest.log" 2>&1
echo "rc=$?" > "$O/rc"; date -u +%FT%TZ > "$O/ended_utc"
