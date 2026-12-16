#!/bin/bash
# T9 v4, step S8 (sheet §3; must-show item 4; batch plan item 54 (3)). Copy of R2 run 4's
# docs/evidence/three-campaign-rehearsal-2026-12-15/scripts/admission_check.sh (only these comment lines differ):
# per campaign export of the driver run, the admission-defect check on its archive with the image's harness Python.
# Usage: admission_check.sh <driver scratch> <python> <out.jsonl>; rc 0 when every archive has 0 defects.
S=$1; PY=$2; OUT=$3
: > "$OUT"
worst=0
for d in "$S"/exports/*/; do
  cid=$(basename "$d")
  for tar in "$d"*.tar; do
    [ -f "$tar" ] || continue
    res=$("$PY" -c 'import sys; from paper1.nvidia_campaign import read_export_admission_defects as r; d = r(sys.argv[1]); print(f"admission_evidence_defects: {len(d)}"); print(*d, sep="\n"); sys.exit(1 if d else 0)' "$tar" 2>&1); rc=$?
    [ "$rc" = 0 ] || worst=1
    printf '{"campaign": "%s", "archive": "%s", "rc": %d, "output": %s}\n' "$cid" "$(basename "$tar")" "$rc" "$(printf '%s' "$res" | "$PY" -c 'import json,sys;print(json.dumps(sys.stdin.read()))')" >> "$OUT"
  done
done
cat "$OUT"
[ -s "$OUT" ] || { echo "no export archive under $S/exports"; exit 1; }
exit "$worst"
