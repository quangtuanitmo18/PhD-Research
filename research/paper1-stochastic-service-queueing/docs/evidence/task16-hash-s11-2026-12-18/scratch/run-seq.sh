#!/bin/zsh
# Task 16 full suite at bdacd38 (G1 worktree): G1's parts 1-4 + serial, plus part5 = 11 tracked test files missing from G1's lists; one at a time; basetemp deleted after each.
set -u
P=/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-g1-gate/research/paper1-stochastic-service-queueing
S=/private/tmp/claude-502/-Users-quangtuan-Workspace-University-PhD/d3cff82f-d1da-4c4b-8e5e-13da993e8b54/scratchpad/r36
PY=/Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/pytest
export T3_HARNESS_VENV=/private/tmp/claude-502/-Users-quangtuan-Workspace-University-PhD/d3cff82f-d1da-4c4b-8e5e-13da993e8b54/scratchpad/t3-harness-venv-g1
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src:.:tests
OUT=$S/out; mkdir -p $OUT
cd $P
free() { df -g / | awk 'NR==2{print $4}'; }
port_busy() { lsof -nP -iTCP:8000 -sTCP:LISTEN >/dev/null 2>&1; }
log() { echo "$(date '+%F %T') $*" >> $OUT/runner.log; }
log "start HEAD=$(git rev-parse --short HEAD) free=$(free)G"
for i in 5 1 2 3 4 serial; do
  f=$S/parts/part$i.txt; [ "$i" = serial ] && f=$S/parts/serial.txt
  if port_busy; then log "STOP port 8000 busy before $i"; exit 3; fi
  if [ "$(free)" -lt 6 ]; then log "STOP free < 6G before $i"; exit 1; fi
  df -h / >> $OUT/df.log
  BT=/private/tmp/p1-pytest-r36s$i-$(date +%s)
  log "$i begin basetemp=$BT"
  $PY -q --tb=short -p no:cacheprovider --basetemp=$BT -rfEs --junitxml=$OUT/$i.xml $(cat $f) > $OUT/$i.log 2>&1; echo $? > $OUT/$i.rc
  find $BT -type d -exec chmod u+rwx {} + 2>/dev/null; rm -rf $BT
  log "$i rc=$(cat $OUT/$i.rc) free=$(free)G $(tail -1 $OUT/$i.log)"
done
log done
