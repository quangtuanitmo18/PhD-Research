#!/bin/zsh
# One W1 signed-design run for world seed $1; refuses to start when free disk < 7 GB (keeps >= 5 GB with a 2.2 GB tree).
S=/private/tmp/claude-502/-Users-quangtuan-Workspace-University-PhD/d3cff82f-d1da-4c4b-8e5e-13da993e8b54/scratchpad/r38
R=/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-main-campaign-code/research/paper1-stochastic-service-queueing
PY=/Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/python
cd $R
f=$(df -k / | tail -1 | awk '{print $4}')
if [ $f -lt 7000000 ]; then echo "SKIP $1 low disk free_kb=$f $(date '+%F %T')"; exit 3; fi
echo "START $1 $(date '+%F %T')"
HOME=$S/home PYTHONDONTWRITEBYTECODE=1 $PY -I -B $S/tools/w1_signed_run.py . $1 $S/out > $S/logs/w1-$1.log 2>&1
echo "END $1 rc=$? $(date '+%F %T')"
