#!/bin/bash
# T9 rerun: the qualify test alone, after its first run lost preflight to an SSH pre-auth child.
sleep 30  # let the launching SSH session close before preflight probes the listeners
cd /workspace/t3
export T3_PROJECT_ROOT=/opt/paper1 PYTHONPATH=/workspace/t3 PYTHONDONTWRITEBYTECODE=1
E=/workspace/t3-evidence-qualify-rerun
echo "shell nofile soft $(ulimit -Sn) hard $(ulimit -Hn)" > $E/shell-ulimit.txt
date -u +%FT%TZ > $E/started_utc
/workspace/t3-venv/bin/pytest -q --tb=long -p no:cacheprovider -rfEs --gate --junitxml=$E/junit.xml --basetemp=/workspace/t3-tmp-qualify tests/test_t3_rental_day_chain.py -k production_qualify > $E/pytest.log 2>&1
echo "rc=$?" > $E/rc
date -u +%FT%TZ > $E/ended_utc
