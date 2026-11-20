#!/usr/bin/env bash
# Rental 1, pass 2d: C4 (B1, O03, B4 download, B5/O04 with REVISION written by prepare-assets, O05)
# and C5 (O06 init-campaign + preflight). Logs in /workspace/c-logs. Needs /workspace/release-build-receipt.json.
set -u
source /etc/profile.d/paper1-env.sh 2>/dev/null
cd /opt/paper1 && source environment/nvidia/session.env
export PAPER1_CAMPAIGN_ID=nvidia-campaign-v4-pilot
export PAPER1_CAMPAIGN_DIR="${PAPER1_REMOTE_CAMPAIGN_ROOT}/${PAPER1_CAMPAIGN_ID}"
L=/workspace/c-logs; mkdir -p "$L"
step() { echo "== $1 $(date -u +%FT%TZ)" >> "$L/progress.txt"; }

step B1
echo "${PAPER1_CAMPAIGN_ID} ${PAPER1_RELEASE_MANIFEST} ${PAPER1_MODEL_ASSET_ROOT} ${PAPER1_REMOTE_HF_HOME}" > "$L/b1.txt"
sha256sum "${PAPER1_RELEASE_MANIFEST}" > "$L/release-json.sha256"

step O03
paper1ctl release-check --release "${PAPER1_RELEASE_MANIFEST}" --descriptor-only --offline > "$L/o03.json" 2> "$L/o03.err"; echo "rc=$?" > "$L/o03.rc"

step B4-7B
HF_HUB_OFFLINE=0 TRANSFORMERS_OFFLINE=0 hf download Qwen/Qwen2.5-7B-Instruct --revision a09a35458c702b33eeacc393d103063234e8bc28 --cache-dir "${PAPER1_REMOTE_HF_HOME}" > "$L/b4-7b.log" 2>&1; echo "rc=$?" > "$L/b4-7b.rc"
step B4-3B
HF_HUB_OFFLINE=0 TRANSFORMERS_OFFLINE=0 hf download Qwen/Qwen2.5-3B-Instruct --revision aa8e72537993ba99e69dfaafa59ed015b17504d1 --cache-dir "${PAPER1_REMOTE_HF_HOME}" > "$L/b4-3b.log" 2>&1; echo "rc=$?" > "$L/b4-3b.rc"
du -sh "${PAPER1_REMOTE_HF_HOME}" > "$L/b4-du.txt"

step B5
paper1ctl prepare-assets --release "${PAPER1_RELEASE_MANIFEST}" --asset-root "${PAPER1_MODEL_ASSET_ROOT}" --hf-cache "${PAPER1_REMOTE_HF_HOME}" --require-full-weights > "$L/b5.json" 2> "$L/b5.err"; echo "rc=$?" > "$L/b5.rc"
sha256sum "${PAPER1_MODEL_ASSET_ROOT}"/*/REVISION > "$L/b5-revision.sha256" 2>&1

step O05
paper1ctl release-check --release "${PAPER1_RELEASE_MANIFEST}" --receipt /workspace/release-build-receipt.json --require-full-weights --asset-root "${PAPER1_MODEL_ASSET_ROOT}" --offline > "$L/o05.json" 2> "$L/o05.err"; echo "rc=$?" > "$L/o05.rc"
sha256sum /workspace/p1-sign-helpers.sh > "$L/sign-helpers.sha256"

step O06-init
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" init-campaign --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --workload-root "${PAPER1_WORKLOAD_ASSET_ROOT_V2}" --release "${PAPER1_RELEASE_MANIFEST}" > "$L/c5-init.json" 2> "$L/c5-init.err"; echo "rc=$?" > "$L/c5-init.rc"

step O06-preflight
paper1ctl preflight --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --release "${PAPER1_RELEASE_MANIFEST}" > "$L/c5-preflight.out" 2> "$L/c5-preflight.err"; echo "rc=$?" > "$L/c5-preflight.rc"
step DONE
