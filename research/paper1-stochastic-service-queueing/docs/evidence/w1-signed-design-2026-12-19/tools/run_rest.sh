#!/bin/zsh
# Round 38 item 2(a): world seeds 102-110, 3 in parallel; refuses to start a run when free disk < 5 GB.
S=/private/tmp/claude-502/-Users-quangtuan-Workspace-University-PhD/d3cff82f-d1da-4c4b-8e5e-13da993e8b54/scratchpad/r38
R=/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-main-campaign-code/research/paper1-stochastic-service-queueing
PY=/Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/python
cd $R
one() {
  f=$(df -k / | tail -1 | awk '{print $4}')
  if [ $f -lt 5000000 ]; then echo "SKIP $1 low disk free_kb=$f $(date '+%F %T')"; return; fi
  echo "START $1 $(date '+%F %T')"
  HOME=$S/home PYTHONDONTWRITEBYTECODE=1 $PY -I -B $S/tools/w1_signed_run.py . $1 $S/out > $S/logs/w1-$1.log 2>&1
  echo "END $1 rc=$? $(date '+%F %T')"
}
for s in 102 103 104 105 106 107 108 109 110; do
  while [ $(jobs -r | wc -l) -ge 3 ]; do sleep 5; done
  one $s &
  sleep 2
done
wait
echo ALL DONE $(date '+%F %T')
