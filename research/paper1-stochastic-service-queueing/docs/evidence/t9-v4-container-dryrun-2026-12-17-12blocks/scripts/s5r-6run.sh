#!/bin/bash
# Round-33 C (2026-12-17): as round-24 B.5 (2026-12-16-6run), new image and release 67d562f3 (12-block qualify).
if [ -e /paper1-local-runner ] && [ -e /workspace/T9_LOCAL_DRYRUN ]; then
  export T3_LOCAL_FAKE_HARDWARE=1
else
  unset T3_LOCAL_FAKE_HARDWARE
fi
EV=/workspace/t3-evidence; mkdir -p "$EV/r2"
cd /workspace/t3 || exit 2
export T3_PROJECT_ROOT=/opt/paper1 PYTHONPATH=/workspace/t3 PYTHONDONTWRITEBYTECODE=1
export T3_ASSET_ROOT=/Users/quangtuan/paper1-builds/assets-67d562f3
env | grep "^T3_" > "$EV/t3-env.txt"; echo "T3_LOCAL_FAKE_HARDWARE=${T3_LOCAL_FAKE_HARDWARE:-<unset>}" >> "$EV/t3-env.txt"
date -u +%FT%TZ > "$EV/s5r6_started_utc"
mkdir -p /workspace/r2-out
/workspace/t3-venv/bin/python /workspace/s5r_6run.py > "$EV/s5r6-driver.log" 2>&1
echo "rc=$?" > "$EV/rc-s5r6"
date -u +%FT%TZ > "$EV/s5r6_ended_utc"
