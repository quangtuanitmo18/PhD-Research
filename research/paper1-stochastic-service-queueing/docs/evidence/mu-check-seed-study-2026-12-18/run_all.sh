#!/bin/zsh
S=/private/tmp/claude-502/-Users-quangtuan-Workspace-University-PhD/d3cff82f-d1da-4c4b-8e5e-13da993e8b54/scratchpad/r37mu
P=/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-main-campaign-code/research/paper1-stochastic-service-queueing
PY=/Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/python
cd $P
export HOME=$S/home PYTHONPATH=src:. PYTHONDONTWRITEBYTECODE=1
echo "start $(date '+%F %T')" > $S/logs/runner.log
cat $S/jobs.txt | xargs -P 4 -L 1 zsh -c '$0 -B docs/evidence/mu-check-seed-study-2026-12-18/mu_seed_run.py '$P' $1 $2 '$S'/out $3 > '$S'/logs/$1-$3-$2.log 2>&1; echo "$1 $2 $3 rc=$? $(date +%T)" >> '$S'/logs/runner.log' $PY
echo "done $(date '+%F %T')" >> $S/logs/runner.log
