#!/bin/bash
# R2 run 4 (copy of run 3). Item 54 (1), sheet E.1 item 6: per campaign after export, the admission-defect check on its archive (the sheet's
# python3 -c line, run with the installed-layout harness venv Python as /opt/paper1 would).
S=$1; PY=$2; OUT=$3
: > "$OUT"
for d in "$S"/exports/*/; do
  cid=$(basename "$d")
  for tar in "$d"*.tar; do
    [ -f "$tar" ] || continue
    res=$("$PY" -c 'import sys; from paper1.nvidia_campaign import read_export_admission_defects as r; d = r(sys.argv[1]); print(f"admission_evidence_defects: {len(d)}"); print(*d, sep="\n"); sys.exit(1 if d else 0)' "$tar" 2>&1); rc=$?
    printf '{"campaign": "%s", "archive": "%s", "rc": %d, "output": %s}\n' "$cid" "$(basename "$tar")" "$rc" "$(printf '%s' "$res" | python3 -c 'import json,sys;print(json.dumps(sys.stdin.read()))')" >> "$OUT"
  done
done
cat "$OUT"
