#!/bin/bash
# T9 step 1 (sheet §15, §16; D4 note §9 items 1-2; reviewer M1, M2 and M6 of 2026-11-30).
# - The N7 send-path tool once on each disk: the network volume (/workspace) and the container disk (/root).
# - client_ceiling (closed loop at 32 and 1 024 tokens, open loop, persist() statistics) THREE times per
#   disk, interleaved (network, container, network, container, network, container); ceiling_compare.py
#   then compares the medians per token count and reports the spread (M2: fixed 2026-11-30, after the
#   dry-run's single emulated runs and before any pod data).
# Usage: step1-bench.sh <out-dir> <t3-root> <python-with-pytest>
O=$1; T3=$2; PY=$3; mkdir -p "$O"
HERE=$(cd "$(dirname "$0")" && pwd)
DISKS="network-volume:/workspace/t9-disk container-disk:/root/t9-disk"
for spec in $DISKS; do
  name=${spec%%:*}; dir=${spec#*:}; mkdir -p "$dir"
  { findmnt -T "$dir" -o TARGET,SOURCE,FSTYPE,OPTIONS; df -h "$dir"; } > "$O/fs-$name.txt" 2>&1
  (cd "$T3" && PYTHONPATH="$T3:$T3/tests" PYTHONDONTWRITEBYTECODE=1 "$PY" docs/evidence/n7-persist-send-path-2026-11-28/n7_persist_on_send_path.py --root "$dir/n7" 0 > "$O/n7-$name.jsonl" 2> "$O/n7-$name.err"); echo "n7 $name rc=$?" >> "$O/step1.log"
done
for i in 1 2 3; do
  for spec in $DISKS; do
    name=${spec%%:*}; dir=${spec#*:}; mkdir -p "$dir"
    (cd "$T3" && PYTHONPATH="$T3" PYTHONDONTWRITEBYTECODE=1 /opt/paper1-harness-venv/bin/python -m tests.t3_fake_vllm.client_ceiling --workdir "/tmp/cw-$name-$i" --campaign-dir "$dir/ceiling-$i" --tokens 32 1024 --python /usr/bin/python3 > "$O/ceiling-$name-$i.json" 2> "$O/ceiling-$name-$i.err"); echo "ceiling $name run $i rc=$? $(date -u +%FT%TZ)" >> "$O/step1.log"
  done
done
/usr/bin/python3 "$HERE/ceiling_compare.py" "$O" > "$O/ceiling-compare.json" 2> "$O/ceiling-compare.err"; echo "compare rc=$?" >> "$O/step1.log"
for spec in $DISKS; do dir=${spec#*:}; rm -rf "${dir:?}"; done
