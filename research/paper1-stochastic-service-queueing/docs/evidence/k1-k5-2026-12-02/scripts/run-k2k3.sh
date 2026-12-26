#!/bin/bash
# K2/K3 runner. Profile from docker -e. Every case its own pytest process and slowfs log.
cd /workspace/t3 || exit 2
mkdir -p /fast /slow
one() {  # label basetemp-root envs... -- node
  local L=$1 R=$2; shift 2; local E=(); while [ "$1" != "--" ]; do E+=("$1"); shift; done; shift
  local O=/out/k2k3/$L; mkdir -p "$O"
  env "${E[@]}" T3_PROJECT_ROOT=/opt/paper1 PYTHONPATH=/workspace/t3 PYTHONDONTWRITEBYTECODE=1 \
    SLOWFS_LOG="$O/slowfs.log" LD_PRELOAD=/shim/slowfs.so \
    /workspace/t3-venv/bin/pytest -q -p no:cacheprovider -rfEsP --tb=short --basetemp="$R/bt-$L" "$@" > "$O/pytest.log" 2>&1
  echo "$L rc=$? $(tail -1 "$O/pytest.log")" >> /out/k2k3/rc.log
}
CEIL='tests/k3_ceiling_scratch.py::test_execute_run_genuine_ceiling_during_await_still_records_budget_ceiling_exceeded'
S12=tests/k2_o4_scratch.py::test_late_stop_owned_s1_s2_repeated
one k2-fast-default /fast K2_X=1 -- "$S12"
one k2-slow-default /slow K2_X=1 -- "$S12"
one k2-slow-latewait30 /slow K2_LATE_WAIT_S=30 -- "$S12"
one k2-slow-x2 /slow K2_BUDGET_S=0.6 K2_GRACE_S=0.6 K2_DISPATCH_S=0.8 K2_LATE_WAIT_S=30 -- "$S12"
one k2-slow-x3 /slow K2_BUDGET_S=0.9 K2_GRACE_S=0.9 K2_DISPATCH_S=1.2 K2_LATE_WAIT_S=30 -- "$S12"
echo done >> /out/k2k3/rc.log
