#!/bin/bash
# K4 runner: each case in its own pytest process, with its own slowfs log and thread map.
cd /workspace/t3 || exit 2
mkdir -p /fast /slow
for c in trace_fast_campaign_fast trace_fast_campaign_slow trace_slow_campaign_fast trace_slow_campaign_slow buffered_trace_slow_campaign_slow; do
  O=/out/k4/$c; mkdir -p "$O"
  env T3_PROJECT_ROOT=/opt/paper1 PYTHONPATH=/workspace/t3:/shim/py PYTHONDONTWRITEBYTECODE=1 \
    SLOWFS_LOG="$O/slowfs.log" SLOWFS_THREADS="$O/threads.log" LD_PRELOAD=/shim/slowfs.so \
    /workspace/t3-venv/bin/pytest -q -s -p no:cacheprovider --basetemp=/fast/bt-$c "tests/k4_attribution_scratch.py::test_k4_case[$c]" > "$O/pytest.log" 2>&1
  echo "$c rc=$?" >> /out/k4/rc.log
done
echo done >> /out/k4/rc.log
