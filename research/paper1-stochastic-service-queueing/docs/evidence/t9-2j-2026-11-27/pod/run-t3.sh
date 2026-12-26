#!/bin/bash
# T9 on image 2j. No ulimit here: the harness must raise its own soft limit. Real hardware only (A4).
unset T3_LOCAL_FAKE_HARDWARE
sleep 30  # F1: let the launching SSH session close before the qualify preflight probes the listeners
cd /workspace/t3
export T3_PROJECT_ROOT=/opt/paper1 PYTHONPATH=/workspace/t3 PYTHONDONTWRITEBYTECODE=1
echo "shell nofile soft $(ulimit -Sn) hard $(ulimit -Hn)" > /workspace/t3-evidence/shell-ulimit.txt
env | grep '^T3_' > /workspace/t3-evidence/t3-env.txt; echo "T3_LOCAL_FAKE_HARDWARE=${T3_LOCAL_FAKE_HARDWARE:-<unset>}" >> /workspace/t3-evidence/t3-env.txt
date -u +%FT%TZ > /workspace/t3-evidence/started_utc
/workspace/t3-venv/bin/pytest -q --tb=long -p no:cacheprovider -rfEs --gate --junitxml=/workspace/t3-evidence/junit.xml --basetemp=/workspace/t3-tmp tests/test_t3_rental_day_chain.py tests/t3_fake_vllm/test_estimate_v4_chain_scenarios.py > /workspace/t3-evidence/pytest.log 2>&1
echo "rc=$?" > /workspace/t3-evidence/rc
date -u +%FT%TZ > /workspace/t3-evidence/ended_utc
cat /sys/fs/cgroup/cpu.stat > /workspace/t3-evidence/cpu.stat.after
/opt/paper1-harness-venv/bin/python -m tests.t3_fake_vllm.server_stop_tally /workspace/t3-tmp /workspace/rehearsal > /workspace/t3-evidence/server-stop-tally.json 2>&1
