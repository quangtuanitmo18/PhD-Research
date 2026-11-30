#!/bin/bash
# T9 step 1 (sheet §15, §16; D4 note §9 items 1-2): client ceiling + persist() and the N7 send-path tool,
# on the network volume (/workspace) and on the container disk (/root). Same commands as T9b (2026-11-28),
# with the directory names of this T9.
# Usage: step1-bench.sh <out-dir> <t3-root> <python-with-pytest>
O=$1; T3=$2; PY=$3; mkdir -p "$O"
for spec in "network-volume /workspace/t9-disk" "container-disk /root/t9-disk"; do
  set -- $spec; name=$1; dir=$2; mkdir -p "$dir"
  { findmnt -T "$dir" -o TARGET,SOURCE,FSTYPE,OPTIONS; df -h "$dir"; } > "$O/fs-$name.txt" 2>&1
  (cd "$T3" && PYTHONPATH="$T3" PYTHONDONTWRITEBYTECODE=1 /opt/paper1-harness-venv/bin/python -m tests.t3_fake_vllm.client_ceiling --workdir "/tmp/cw-$name" --campaign-dir "$dir/ceiling" --tokens 32 1024 --python /usr/bin/python3 > "$O/ceiling-$name.json" 2> "$O/ceiling-$name.err"); echo "ceiling $name rc=$?" >> "$O/step1.log"
  (cd "$T3" && PYTHONPATH="$T3:$T3/tests" PYTHONDONTWRITEBYTECODE=1 "$PY" docs/evidence/n7-persist-send-path-2026-11-28/n7_persist_on_send_path.py --root "$dir/n7" 0 > "$O/n7-$name.jsonl" 2> "$O/n7-$name.err"); echo "n7 $name rc=$?" >> "$O/step1.log"
  rm -rf "${dir:?}"
done
