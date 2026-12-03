#!/bin/bash
# C8S [Pod] pre-collect safety snapshot (reviewer ruling 2026-12-03, A1). Between Sign 4 and C9; present.
# The pod has no network volume and nothing leaves it for 9-10 h of collect, so the qualification, estimate and
# freeze outputs are copied to the Mac first. Read-only on the campaign directory: with no paper1 process running,
# tar it to /workspace/snapshots/ (outside it; no weights), print the SHA-256 and the size. p2-mac.sh c8s-snapshot
# copies it and compares SHA-256. It is a SAFETY COPY, NOT AN EXPORT: it replaces nothing in C10-C12.
source "$(dirname "$0")/p2-lib.sh"
p2_start c8s-snapshot
p2_session
echo "== paper1 processes (there must be none)"
procs=$(ps -eo pid,args | grep -E 'paper1ctl|prepare-operator-inputs|nvidia_commands|reduced_collect|vllm\.entrypoints|api_server' | grep -vE 'grep -E|c8s-snapshot')
if [ -n "$procs" ]; then echo "$procs"; p2_stop "a paper1 process is running (above): wait for it or stop it (stop-owned); then run c8s-snapshot again"; fi
echo "none"; tmux ls 2>&1 | head -5
w=$(find "${PAPER1_CAMPAIGN_DIR}" -name '*.safetensors' -print -quit)
[ -z "$w" ] || p2_stop "weights found inside the campaign directory ($w): not expected; paste this log"
UTC=$(date -u +%Y%m%dT%H%M%SZ); mkdir -p /workspace/snapshots; T="/workspace/snapshots/pre-collect-${UTC}.tar"
p2_run tar -cf "$T" -C "${PAPER1_REMOTE_CAMPAIGN_ROOT}" "${PAPER1_CAMPAIGN_ID}" || p2_stop "tar failed; paste this log"
echo "$T" > "$P2_LOGS/c8s-snapshot.path"
sha256sum "$T" | tee "$P2_LOGS/c8s-snapshot.sha256"
echo "files: $(tar -tf "$T" | grep -vc '/$'); tar size: $(du -h "$T" | cut -f1); campaign dir: $(du -sh "${PAPER1_CAMPAIGN_DIR}" | cut -f1)"
df -h /workspace | tail -1
p2_ok "safety copy (not an export) at $T; next p2-mac.sh copies it and compares SHA-256"
