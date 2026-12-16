#!/bin/bash
# Local container dry-run (Mac, 2026-12-16), round-23 C.1: S5 of run-t9.sh only (no S3/S4/S9: ruling B.3).
# Lines 1-2 below: run-t9.sh's own preamble (faked-hardware switch, env, stamp); then the S5 block copied verbatim
# by sed from the r20 run-t9.sh. Only addition: T3_ASSET_ROOT, the Mac's prepared asset root of release b248208d
# mounted read-only at its own path (no 20 GB re-materialization on a 27 GB-free disk; p4 not run).
if [ -e /paper1-local-runner ] && [ -e /workspace/T9_LOCAL_DRYRUN ]; then
  export T3_LOCAL_FAKE_HARDWARE=1
else
  unset T3_LOCAL_FAKE_HARDWARE
fi
EV=/workspace/t3-evidence; mkdir -p "$EV/r2"
cd /workspace/t3 || exit 2
export T3_PROJECT_ROOT=/opt/paper1 PYTHONPATH=/workspace/t3 PYTHONDONTWRITEBYTECODE=1
export T3_ASSET_ROOT=/Users/quangtuan/paper1-builds/assets-b248208d
stamp() { date -u +%FT%TZ > "$EV/$1_utc"; }
env | grep "^T3_" > "$EV/t3-env.txt"; echo "T3_LOCAL_FAKE_HARDWARE=${T3_LOCAL_FAKE_HARDWARE:-<unset>}" >> "$EV/t3-env.txt"
command -v nvidia-smi > "$EV/nvidia-smi-on-path.txt" 2>&1 || echo "no nvidia-smi on PATH" > "$EV/nvidia-smi-on-path.txt"
stamp s5_started
# S5 + S5a. The R2 three-campaign chain on the fake engine to FINAL export (sheet S5 command, gap G-c). At the
# forced DEV stall the driver runs stop-owned, the negative GPU probe WITHOUT the stub (must refuse
# GPU_COMPUTE_PROCESS_OR_PROBE_FAILED, no record), then resolve-unconfirmed-stop WITH tests/t9/fake_nvidia_smi on PATH
# (a FAKE GPU answer; gap G-e). Nothing else sees the stub. --rehearse-dev (round-20 ruling C.0 (a) 4): between DEV
# freeze and DEV collect, the DEV rehearsal of the operator sheet (section D.1) under /workspace/rehearsal, with the
# C8R check (PASS -> DEV goes on; INCONCLUSIVE or NO_GO -> DEV stops, as the operator would stop and ask).
mkdir -p /workspace/r2-out
/workspace/t3-venv/bin/python -m tests.t3_fake_vllm.rehearsal_three_campaigns run /workspace/r2 /workspace/r2-out --all-planned-runs --lose-open-dev-selection-run --loss-request-infix measurement --topup OPEN-DEV/RHO092 --service-profile scenario --nvidia-smi-stub --rehearse-dev > "$EV/s5-driver.log" 2>&1
echo "rc=$?" > "$EV/rc-s5"
cp -p /workspace/r2/campaigns/nvidia-campaign-v4-dev/manifest/unconfirmed-stop-resolutions/*.json "$EV/r2/" 2>/dev/null
stamp s5_ended
