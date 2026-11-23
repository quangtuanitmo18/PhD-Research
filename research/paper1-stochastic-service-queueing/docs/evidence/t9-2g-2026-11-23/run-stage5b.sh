#!/bin/bash
cd /workspace/t3
export T3_PROJECT_ROOT=/opt/paper1 PYTHONPATH=/workspace/t3 PYTHONDONTWRITEBYTECODE=1
date -u +%FT%TZ > /workspace/stage5b/started_utc
/workspace/t3-venv/bin/python /workspace/stage5b/stage5b_diag.py > /workspace/stage5b/stdout.txt 2> /workspace/stage5b/stderr.txt
echo "rc=$?" > /workspace/stage5b/rc
date -u +%FT%TZ > /workspace/stage5b/ended_utc
