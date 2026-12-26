#!/bin/bash
# C4 [Pod] preparation (GUIDE C4 = B1, B2, B3, B4, B4b, B5, B7; run table rev. 2 §8 row 3). Unattended (tmux c4),
# about 40 min on the A100 pod (weights). The receipt, the sign helpers and the tests bundle were copied by
# p2-mac.sh c2 (GUIDE B6). Also builds /workspace/t3-venv (pytest), which the L1 tools need (as T9 step 1).
source "$(dirname "$0")/p2-lib.sh"
p2_start c4-prepare
p2_session
echo "== B1"; echo "${PAPER1_CAMPAIGN_ID} ${PAPER1_RELEASE_MANIFEST} ${PAPER1_MODEL_ASSET_ROOT}"
echo "== B2"; nproc; free -g | head -2; df -h /workspace | tail -1; which paper1ctl hf
echo "== B3"; p2_run paper1ctl release-check --release "${PAPER1_RELEASE_MANIFEST}" --descriptor-only --offline > "$P2_LOGS/c4-b3.json"; rc=$?
cat "$P2_LOGS/c4-b3.json"; grep -q '"descriptor_verified": true' "$P2_LOGS/c4-b3.json" && grep -q '"verified_file_count": 99' "$P2_LOGS/c4-b3.json" \
  || p2_stop "B3 release-check rc=$rc not verified/99; paste c4-b3.json"
echo "== B4 weights"
if [ "$P2_DRYRUN" = 1 ]; then  # dry-run substitution: the HF cache is an APFS clone of the Mac's; prove nothing is downloaded
  for spec in "Qwen/Qwen2.5-7B-Instruct $REV7B" "Qwen/Qwen2.5-3B-Instruct $REV3B"; do
    set -- $spec
    HF_HUB_OFFLINE=0 TRANSFORMERS_OFFLINE=0 hf download "$1" --revision "$2" --cache-dir "${PAPER1_REMOTE_HF_HOME}" --dry-run > "$P2_LOGS/c4-hf-dry-run-${1##*/}.txt" 2>&1
    grep -h "Will download" "$P2_LOGS/c4-hf-dry-run-${1##*/}.txt"
    grep -q "Will download 0 files" "$P2_LOGS/c4-hf-dry-run-${1##*/}.txt" || p2_stop "dry-run: hf download would fetch files for $1 (no download allowed)"
  done
fi
t0=$(date +%s)
p2_run env HF_HUB_OFFLINE=0 TRANSFORMERS_OFFLINE=0 hf download Qwen/Qwen2.5-7B-Instruct --revision $REV7B --cache-dir "${PAPER1_REMOTE_HF_HOME}" > "$P2_LOGS/c4-hf7b.log" 2>&1; r7=$?
p2_run env HF_HUB_OFFLINE=0 TRANSFORMERS_OFFLINE=0 hf download Qwen/Qwen2.5-3B-Instruct --revision $REV3B --cache-dir "${PAPER1_REMOTE_HF_HOME}" > "$P2_LOGS/c4-hf3b.log" 2>&1; r3=$?
echo "hf download 7b rc=$r7 3b rc=$r3 seconds=$(( $(date +%s) - t0 ))"; du -sh "${PAPER1_REMOTE_HF_HOME}"; ls "${PAPER1_REMOTE_HF_HOME}"
[ "$r7" = 0 ] && [ "$r3" = 0 ] || p2_stop "hf download failed (7b rc=$r7, 3b rc=$r3); if it stalled, GUIDE B4 retry with HF_HUB_DISABLE_XET=1; paste c4-hf7b.log c4-hf3b.log"
echo "== B4b REVISION files"
printf '%s\n' $REV7B > "${PAPER1_REMOTE_HF_HOME}/models--Qwen--Qwen2.5-7B-Instruct/snapshots/$REV7B/REVISION"
printf '%s\n' $REV3B > "${PAPER1_REMOTE_HF_HOME}/models--Qwen--Qwen2.5-3B-Instruct/snapshots/$REV3B/REVISION"
sha256sum "${PAPER1_REMOTE_HF_HOME}"/models--Qwen--Qwen2.5-*/snapshots/*/REVISION | tee "$P2_LOGS/c4-revision.txt"
grep -q '^0ea063dd' "$P2_LOGS/c4-revision.txt" && grep -q '^702c40b8' "$P2_LOGS/c4-revision.txt" || p2_stop "B4b REVISION digests are not 0ea063dd/702c40b8"
echo "== B5 O04 prepare-assets"; t1=$(date +%s)
p2_run paper1ctl prepare-assets --release "${PAPER1_RELEASE_MANIFEST}" --asset-root "${PAPER1_MODEL_ASSET_ROOT}" --hf-cache "${PAPER1_REMOTE_HF_HOME}" --require-full-weights > "$P2_LOGS/c4-b5.json" 2> "$P2_LOGS/c4-b5.err"; rc=$?
echo "prepare-assets rc=$rc seconds=$(( $(date +%s) - t1 ))"
/usr/bin/python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print({k: d.get(k) for k in ("verified","full_weights_ready","execution_ready","errors")})' "$P2_LOGS/c4-b5.json"
grep -q '"verified": true' "$P2_LOGS/c4-b5.json" && grep -q '"full_weights_ready": true' "$P2_LOGS/c4-b5.json" || p2_stop "B5 prepare-assets rc=$rc not verified/full_weights_ready; paste c4-b5.json c4-b5.err"
echo "== B7 O05 and the sign helpers"
p2_run paper1ctl release-check --release "${PAPER1_RELEASE_MANIFEST}" --receipt /workspace/release-build-receipt.json --require-full-weights --asset-root "${PAPER1_MODEL_ASSET_ROOT}" --offline > "$P2_LOGS/c4-b7.json"; rc=$?
grep -E '"release_ready"|"errors"|"pending_gates"' "$P2_LOGS/c4-b7.json"
grep -q '"release_ready": true' "$P2_LOGS/c4-b7.json" || p2_stop "B7 release-check rc=$rc not release_ready; paste c4-b7.json"
p2_helpers
echo "== tests venv for L1 (as T9 p3)"
uv venv --python /opt/paper1-harness-venv/bin/python /workspace/t3-venv 2>&1 | tail -1
SP=$(/opt/paper1-harness-venv/bin/python -c "import site;print(site.getsitepackages()[0])"); TSP=$(/workspace/t3-venv/bin/python -c "import site;print(site.getsitepackages()[0])")
echo "$SP" > "$TSP/paper1-harness.pth"
uv pip install --python /workspace/t3-venv/bin/python pytest==9.1.1 2>&1 | grep -E "^ \+|error"
/workspace/t3-venv/bin/python -c "import pytest, paper1; print('pytest', pytest.__version__)" 2>&1 | grep -v PyTorch | grep -q "pytest 9.1.1" || p2_stop "t3-venv has no pytest 9.1.1"
p2_ok "B3, B4 (rc 0/0), B4b, B5 verified, B7 release_ready, sign helpers ${P2_HELPERS_SHA:0:8}, t3-venv with pytest"
