#!/bin/bash
# Round-24 B.6: tests/test_t3_final_qualify_v4.py in the container (host port 8000 is held by another app on the Mac)
if [ -e /paper1-local-runner ] && [ -e /workspace/T9_LOCAL_DRYRUN ]; then export T3_LOCAL_FAKE_HARDWARE=1; fi
cd /workspace/t3 || exit 2
export T3_PROJECT_ROOT=/opt/paper1 PYTHONDONTWRITEBYTECODE=1 T3_ASSET_ROOT=/Users/quangtuan/paper1-builds/assets-b248208d
PYTHONPATH=/workspace/t3:/workspace/t3/tests /workspace/t3-venv/bin/pytest -q --tb=long -p no:cacheprovider -rfEs --basetemp=/root/t3-tmp-b6 tests/test_t3_final_qualify_v4.py > /workspace/t3-evidence/b6-final-qualify.log 2>&1
echo "rc=$?" > /workspace/t3-evidence/rc-b6
