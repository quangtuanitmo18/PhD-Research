#!/bin/bash
# T9b on image 2j (sheet 15). Real hardware only (A4). Step 1: benchmarks + N7 tool on both disks. Step 2: the
# three scenarios + the in-process forced-error test, basetemp on the container disk.
unset T3_LOCAL_FAKE_HARDWARE
sleep 30  # F1: let the launching SSH session close before any preflight probes the listeners
EV=/workspace/t3-evidence; mkdir -p $EV
export T3_PROJECT_ROOT=/opt/paper1 PYTHONDONTWRITEBYTECODE=1
echo "shell nofile soft $(ulimit -Sn) hard $(ulimit -Hn)" > $EV/shell-ulimit.txt
echo "T3_LOCAL_FAKE_HARDWARE=${T3_LOCAL_FAKE_HARDWARE:-<unset>}" > $EV/t3-env.txt
date -u +%FT%TZ > $EV/started_utc
/workspace/step1-bench.sh $EV/step1 /workspace/t3 /workspace/t3-venv/bin/python
date -u +%FT%TZ > $EV/step1_ended_utc
cd /workspace/t3
PYTHONPATH=/workspace/t3 /workspace/t3-venv/bin/pytest -q --tb=long -p no:cacheprovider -rfEs --gate --junitxml=$EV/junit.xml --basetemp=/root/t3-tmp tests/t3_fake_vllm/test_estimate_v4_chain_scenarios.py > $EV/pytest.log 2>&1
echo "rc=$?" > $EV/rc
date -u +%FT%TZ > $EV/ended_utc
