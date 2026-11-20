#!/usr/bin/env bash
# C4 on the A100 pod: B1, O03, B4 download, B4b REVISION, B5 (O04). Logs in /workspace/c4-logs.
set -u
source /etc/profile.d/paper1-env.sh
export PAPER1_CAMPAIGN_ID=nvidia-campaign-v4-pilot
cd /opt/paper1 && source environment/nvidia/session.env
L=/workspace/c4-logs; mkdir -p "$L"
step() { echo "== $1 $(date -u +%FT%TZ)" >> "$L/progress.txt"; }

step B1
echo "${PAPER1_CAMPAIGN_ID} ${PAPER1_RELEASE_MANIFEST} ${PAPER1_MODEL_ASSET_ROOT} ${PAPER1_REMOTE_HF_HOME}" > "$L/b1.txt"

step O03
paper1ctl release-check --release "${PAPER1_RELEASE_MANIFEST}" --descriptor-only --offline > "$L/o03.json" 2> "$L/o03.err"; echo "rc=$?" >> "$L/o03.json.rc"

step B4-7B
HF_HUB_OFFLINE=0 TRANSFORMERS_OFFLINE=0 hf download Qwen/Qwen2.5-7B-Instruct --revision a09a35458c702b33eeacc393d103063234e8bc28 --cache-dir "${PAPER1_REMOTE_HF_HOME}" > "$L/b4-7b.log" 2>&1; echo "rc=$?" > "$L/b4-7b.rc"
step B4-3B
HF_HUB_OFFLINE=0 TRANSFORMERS_OFFLINE=0 hf download Qwen/Qwen2.5-3B-Instruct --revision aa8e72537993ba99e69dfaafa59ed015b17504d1 --cache-dir "${PAPER1_REMOTE_HF_HOME}" > "$L/b4-3b.log" 2>&1; echo "rc=$?" > "$L/b4-3b.rc"
du -sh "${PAPER1_REMOTE_HF_HOME}" > "$L/b4-du.txt"

step B4b
printf '%s\n' a09a35458c702b33eeacc393d103063234e8bc28 > "${PAPER1_REMOTE_HF_HOME}/models--Qwen--Qwen2.5-7B-Instruct/snapshots/a09a35458c702b33eeacc393d103063234e8bc28/REVISION"
printf '%s\n' aa8e72537993ba99e69dfaafa59ed015b17504d1 > "${PAPER1_REMOTE_HF_HOME}/models--Qwen--Qwen2.5-3B-Instruct/snapshots/aa8e72537993ba99e69dfaafa59ed015b17504d1/REVISION"
sha256sum "${PAPER1_REMOTE_HF_HOME}"/models--Qwen--Qwen2.5-*/snapshots/*/REVISION > "$L/b4b-revision.sha256"

step B5
paper1ctl prepare-assets --release "${PAPER1_RELEASE_MANIFEST}" --asset-root "${PAPER1_MODEL_ASSET_ROOT}" --hf-cache "${PAPER1_REMOTE_HF_HOME}" --require-full-weights > "$L/b5.json" 2> "$L/b5.err"; echo "rc=$?" > "$L/b5.rc"
step DONE
