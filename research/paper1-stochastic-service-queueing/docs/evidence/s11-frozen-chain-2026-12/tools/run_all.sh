#!/bin/zsh
# Plan D Task 16 S11 full run (round 37): four worlds in parallel, fake HOME, progress logs.
S=/private/tmp/claude-502/-Users-quangtuan-Workspace-University-PhD/d3cff82f-d1da-4c4b-8e5e-13da993e8b54/scratchpad/r37
R=/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-main-campaign-code/research/paper1-stochastic-service-queueing
PY=/Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/python
cd $R
export HOME=$S/home PYTHONDONTWRITEBYTECODE=1
WP5_MODE=gates $PY -I -B $S/tools/s11_world_run.py $R W1 reference w1-reference-gates $S/logs/w1.progress.log > $S/logs/w1.out 2>&1 &
echo "W1 $!" >> $S/logs/pids.txt
$PY -I -B $S/tools/s11_world_run.py $R W2 reference w2-reference $S/logs/w2.progress.log > $S/logs/w2.out 2>&1 &
echo "W2 $!" >> $S/logs/pids.txt
$PY -I -B $S/tools/s11_world_run.py $R W3 reference w3-reference $S/logs/w3.progress.log > $S/logs/w3.out 2>&1 &
echo "W3 $!" >> $S/logs/pids.txt
$PY -I -B $S/tools/s11_world_run.py $R WP signed wp-signed $S/logs/wp.progress.log > $S/logs/wp.out 2>&1 &
echo "WP $!" >> $S/logs/pids.txt
wait
echo "ALL DONE $(date)" >> $S/logs/pids.txt
