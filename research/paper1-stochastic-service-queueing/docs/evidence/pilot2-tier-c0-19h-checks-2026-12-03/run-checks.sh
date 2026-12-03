#!/bin/bash
PY=/Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/python
O=$1; : > "$O"
chk() { local exp=$1; shift; local out rc v; out=$($PY p2_checks.py "$@" 2>&1); rc=$?; [ "$rc" = "$exp" ] && v=AS-EXPECTED || v=UNEXPECTED; echo "[$v] rc=$rc (expect $exp)  p2_checks.py $*  -> $(echo "$out" | tail -1)" | tee -a "$O"; }
C1=1796000000
echo "== rate 2.19 (Secure, read 2026-12-03)" | tee -a "$O"
chk 3 balance c0 41.60 2.19; chk 0 balance c0 41.61 2.19; chk 0 balance c0 41.80 2.19
chk 3 balance sign4 41.60 2.19; chk 0 balance sign4 41.61 2.19
chk 3 balance any 10.07 2.19; chk 0 balance any 10.08 2.19
chk 0 spend 2.19 $C1 $((C1+98639)); chk 3 spend 2.19 $C1 $((C1+98640))
echo "== rate 1.39 (Community, read 2026-12-03)" | tee -a "$O"
chk 3 balance c0 26.40 1.39; chk 0 balance c0 26.41 1.39
chk 0 balance c0 41.80 1.39
chk 3 balance sign4 26.40 1.39; chk 0 balance sign4 26.41 1.39
chk 3 balance any 6.39 1.39; chk 0 balance any 6.40 1.39
chk 0 spend 1.39 $C1 $((C1+98639)); chk 3 spend 1.39 $C1 $((C1+98640))
echo "== bad input" | tee -a "$O"
chk 3 balance c0 abc 1.39; chk 3 balance c0 "" 1.39
echo "UNEXPECTED count: $(grep -c UNEXPECTED "$O")" | tee -a "$O"
