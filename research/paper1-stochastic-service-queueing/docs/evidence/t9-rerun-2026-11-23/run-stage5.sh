#!/bin/bash
cd /workspace/t3
export T3_PROJECT_ROOT=/opt/paper1 PYTHONPATH=/workspace/t3 PYTHONDONTWRITEBYTECODE=1 PAPER1_TEST_GATE=1
date -u +%FT%TZ > /workspace/stage5/started_utc
timeout 6900 /workspace/t3-venv/bin/python /workspace/stage5_diag.py > /workspace/stage5/result.json 2> /workspace/stage5/stderr.log
echo "rc=$?" > /workspace/stage5/rc
date -u +%FT%TZ > /workspace/stage5/ended_utc
