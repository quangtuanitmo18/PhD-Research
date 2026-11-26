#!/usr/bin/env bash
# Whole-file runs of tests/test_nvidia_raw_evidence.py, alternating HEAD and 3de5ceb, 5x each.
set -u
S=/private/tmp/claude-502/-Users-quangtuan-Workspace-University-PhD/4d5de379-1355-41f8-b2fe-e0a8a4a5a076/scratchpad
HEAD_DIR=/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-v14-b3/research/paper1-stochastic-service-queueing
OLD_DIR=$S/wt-3de5ceb/research/paper1-stochastic-service-queueing
PY=/Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/pytest
OUT=$S/flake-compare
mkdir -p "$OUT"
for i in 1 2 3 4 5; do
  for label in head old; do
    if [ "$label" = head ]; then D=$HEAD_DIR; else D=$OLD_DIR; fi
    BT=/private/tmp/p1-pytest-flk-$label-$i
    export P1_RC2_LOG=$OUT/$label-$i-estimate-returns.jsonl
    (cd "$D" && PYTHONPATH=src:tests:.:$S/flakeplug PYTHONDONTWRITEBYTECODE=1 "$PY" -q -rA --tb=short \
      -p no:cacheprovider -p rc2_trace_plugin --basetemp=$BT tests/test_nvidia_raw_evidence.py \
      > "$OUT/$label-$i.log" 2>&1)
    echo "$label run $i: $(tail -1 "$OUT/$label-$i.log")" >> "$OUT/summary.txt"
    chmod -R u+w "$BT" 2>/dev/null; rm -rf "$BT"
  done
done
echo DONE >> "$OUT/summary.txt"
