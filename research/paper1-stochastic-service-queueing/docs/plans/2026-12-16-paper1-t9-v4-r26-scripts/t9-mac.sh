#!/bin/bash
# T9 v4 driver on the Mac (sheet docs/plans/2026-12-15-paper1-t9-v4-sheet-plan.md). Every command the T9 sends to the
# pod is in this file or in run-t9.sh / after-t9.sh, so the dry-run in the image container on the Mac and the pod run
# execute the same text (renting rule of 2026-11-30). Nothing here creates or deletes a pod.
#
# Usage: t9-mac.sh <step>
#   go-check <usd/h> <balance usd>  just before "go" (ruling B item 10): expected cost and hard cap at the price of
#               the day (restated when it differs from 1.28 USD/h), and the balance left after the cap
#   bundle      S0: git archive of tests, analysis, configs, the sign helper, the N7 tool and these scripts at T9_COMMIT
#               (default HEAD); its SHA-256; the image's build receipt (T9_BUILD_RECEIPT, repo path at T9_COMMIT)
#   p2b         S1: C3 and the hardware probes (stop if nofile hard < 2304), release SHA vs the bundle's
#   p3          S2: copy the bundle and the receipt, SHA check on the pod, extract, /workspace/t3-venv with pytest
#   p4          S2: weights (the two pinned revisions) and prepare-assets --require-full-weights
#   p5          S2: cgroup counters and the lag probe (the probe tests moved to run-t9.sh S3)
#   p6          start run-t9.sh and after-t9.sh in tmux (T9_HARD_CAP_UTC required)
#   status      read-only progress (never during a preflight: F1)
#   s9          S9 in the image container on the Mac (not billed; round 26): start s9-container.sh in tmux there,
#               wait for its rc-s9, copy s9-evidence.tgz and match its SHA-256 (refuses anywhere but the local container)
#   s7          S7: wait for R2_DONE; copy the R2 exports; per campaign the real mr-mac.sh with a separate HOME
#               (collect-start, spool-pull, verify-spool against the export), a stop-after-run token on DEV's
#               finished spool and its read-back; touch S7_DONE on the pod
#   copy        S11: wait for PACKED; copy the evidence archives and the R2 exports (the pilot rehearsal is S9's, Mac);
#               SHA match; print the copied-file list; touch COPIED
#   mac-steps   S11: verify-copy of every R2 export; RELEASE-OK; descriptor files
#   delete-check  S12: the three deletion conditions (ruling B item 6) from the files of copy and mac-steps
#   s13         S13 (pod deleted): the Mac side to evaluate from the operator sheet's lines (mac_side_sheet.py)
# Env: T9_HOST, T9_PORT (ssh), T9_DIR (local folder of this T9), T9_NAME (results name, e.g. t9-v4-2026-12-20),
#      T9_KNOWN_HOSTS (default ~/.ssh/known_hosts), T9_COMMIT, T9_BUILD_RECEIPT, T9_HARD_CAP_UTC, T9_ASSET_ROOT (s9).
set -uo pipefail
STEP=${1:?step}
HERE=$(cd "$(dirname "$0")" && pwd)
P1=$(cd "$HERE/../../.." && pwd)                          # research/paper1-stochastic-service-queueing
SUB=docs/plans/2026-12-16-paper1-t9-v4-r26-scripts
MR="$P1/docs/plans/2026-12-05-paper1-main-rental-scripts/mr-mac.sh"   # the real script (ruling B item 5), never a copy
PY_MAC=/Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/python
REV7B=a09a35458c702b33eeacc393d103063234e8bc28
REV3B=aa8e72537993ba99e69dfaafa59ed015b17504d1
SHEET_RATE_USD_H=1.28; STORAGE_USD_H=0.03; CAP_H=14
# round 26 (researcher's approval of 2026-12-16): S9 (4.0 h) runs in the image container on the Mac, not on the pod.
# Expected = the sheet's pod steps other than S5 (S1-S4, S6-S8, S10-S11: 2.00 h; was 6.00 h with S9) + S5 (container
# dry-run 2026-12-16 without S5r, 16 531 s x 1.12 = 5.14 h) + S5r (6-run set, container dry-run 2026-12-16-6run,
# 1 096.6 s x 1.12 = 0.34 h) = 7.48 h (was 11.48 h); hard cap = 1.5 x 7.48 = 11.22, rounded up to the hour = 12 h
# (reviewer round-24 ruling D rule; was 18 h)
# round 33 C (2026-12-17, release 67d562f3, 12-block qualify; container dry-run 2026-12-17-12blocks): DEV qualify
# 1 884.1 s (was 959.6 s; ratio 1.963). S5 without S5r = 16 531 s + 0.963 x 5 043.4 s (all seven qualify steps of the
# 2026-12-16 S5) = 21 390 s x 1.12 = 6.65 h (was 5.14 h); S4 + (2 066.7 - 1 047.1) s x 1.12 (G1 serial
# test_t3_final_qualify_v4 at 12 vs 6 blocks) = 1.12 h, so the pod steps other than S5 are 2.32 h (was 2.00 h); S5r
# (6-run set) 1 095.2 s x 1.12 = 0.34 h; expected 9.31 h (was 7.48 h); hard cap = 1.5 x 9.31 = 13.97, rounded up to
# the hour = 14 h (was 12 h)
BASE_H=2.32; S5_H=6.65; S5R_H=0.34; EXPECTED_H=9.31
R2_CAMPAIGNS="nvidia-campaign-v4-dev nvidia-campaign-v4-dev-3b nvidia-campaign-v4-dev-topup nvidia-campaign-v4-final"
KNOWN=${T9_KNOWN_HOSTS:-$HOME/.ssh/known_hosts}

if [ "$STEP" = go-check ]; then
  price=${2:?usd per hour of the day}; balance=${3:?balance usd}
  awk -v p="$price" -v b="$balance" -v s="$SHEET_RATE_USD_H" -v st="$STORAGE_USD_H" -v e="$EXPECTED_H" -v c="$CAP_H" \
      -v base="$BASE_H" -v s5="$S5_H" -v s5r="$S5R_H" 'BEGIN {
    eff = p + st; exp_usd = e * eff; cap_usd = c * eff
    if (p != s) printf "PRICE DIFFERS FROM THE SHEET (%.2f USD/h): restated at %.2f USD/h compute\n", s, p
    printf "expected %.2f h (S1-S8, S10-S11 without S5 %.2f h + S5 %.2f h + S5r DEV rehearsal %.2f h; S9 on the Mac, not billed) x %.2f = %.2f USD; hard cap %d h x %.2f = %.2f USD\n", e, base, s5, s5r, eff, exp_usd, c, eff, cap_usd
    printf "balance needed: at least the hard cap, %.2f USD at %.2f USD/h; the go names the %d h cap\n", cap_usd, eff, c
    printf "balance %.2f USD; after the hard cap %.2f USD\n", b, b - cap_usd
    if (b < cap_usd) { print "STOP: balance below the hard cap"; exit 3 } }'
  exit $?
fi

: "${T9_DIR:?}"; mkdir -p "$T9_DIR/pod"
ssh_pod() {
  ssh -x -a -o ClearAllForwardings=yes -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile="$KNOWN" \
    -o ConnectTimeout=20 -o ServerAliveInterval=30 -o BatchMode=yes -p "${T9_PORT:?}" -i "$HOME/.ssh/id_rsa" \
    "root@${T9_HOST:?}" "$@"
}
scp_from_pod() {
  scp -q -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile="$KNOWN" -o BatchMode=yes -P "$T9_PORT" \
    -i "$HOME/.ssh/id_rsa" "root@$T9_HOST:$1" "$2"
}
rsync_from_pod() {
  rsync -a -e "ssh -o UserKnownHostsFile=$KNOWN -o BatchMode=yes -p $T9_PORT -i $HOME/.ssh/id_rsa" "root@$T9_HOST:$1" "$2"
}
# S13's input layout (tests/t3_fake_vllm/mac_side_sheet.py): <scratch>/copies/<cid>/*.tar and receipts/<cid>/
R2C="$T9_DIR/s13/copies"; R2R="$T9_DIR/s13/receipts"
copy_r2_exports() { mkdir -p "$R2C" && rsync_from_pod /workspace/r2/exports/ "$R2C/"; }

case "$STEP" in
bundle)
  C=${T9_COMMIT:-$(git -C "$P1" rev-parse HEAD)}
  : "${T9_BUILD_RECEIPT:?repo path of the image build receipt at T9_COMMIT (from the image build)}"
  TOP=$(git -C "$P1" rev-parse --show-toplevel)
  echo "$C" > "$T9_DIR/tests-commit.txt"
  git -C "$TOP" archive --prefix= "$C:research/paper1-stochastic-service-queueing" tests analysis configs \
    docs/plans/2026-11-17-paper1-pilot-v4-stage-c-sign-helpers.sh \
    docs/evidence/n7-persist-send-path-2026-11-28/n7_persist_on_send_path.py "$SUB" | gzip -n > "$T9_DIR/t3-tests.tgz" \
    || { echo "STOP: git archive failed"; exit 3; }
  git -C "$P1" show "$C:research/paper1-stochastic-service-queueing/$T9_BUILD_RECEIPT" > "$T9_DIR/release-build-receipt.json" \
    || { echo "STOP: no build receipt at $T9_BUILD_RECEIPT"; exit 3; }
  git -C "$P1" show "$C:research/paper1-stochastic-service-queueing/environment/nvidia/release.json" | shasum -a 256 | cut -c1-64 > "$T9_DIR/release-sha256.txt"
  grep -q '^67d562f3' "$T9_DIR/release-sha256.txt" || echo "STOP: release.json at $C is not 67d562f3..."
  (cd "$T9_DIR" && shasum -a 256 t3-tests.tgz release-build-receipt.json | tee bundle.sha256)
  tar -tzf "$T9_DIR/t3-tests.tgz" | awk -F/ '{print $1}' | sort -u
  tar -tvzf "$T9_DIR/t3-tests.tgz" tests/t9/fake_nvidia_smi/nvidia-smi
  ;;
p2b)
  ssh_pod 'echo "== C3 nofile soft $(ulimit -Sn) hard $(ulimit -Hn)"; [ "$(ulimit -Hn)" = unlimited ] || [ "$(ulimit -Hn)" -ge 2304 ] || echo "STOP: nofile hard below 2304"; echo "== nproc $(nproc)"; cat /sys/fs/cgroup/cpu.max 2>/dev/null || echo "v1 quota $(cat /sys/fs/cgroup/cpu/cpu.cfs_quota_us 2>/dev/null) period $(cat /sys/fs/cgroup/cpu/cpu.cfs_period_us 2>/dev/null)"; cat /sys/fs/cgroup/memory.max 2>/dev/null || cat /sys/fs/cgroup/memory/memory.limit_in_bytes 2>/dev/null; grep MemTotal /proc/meminfo; df -h /workspace /root | tail -2; findmnt -T /workspace -o TARGET,SOURCE,FSTYPE; findmnt -T /root -o TARGET,SOURCE,FSTYPE; uname -a; sha256sum /opt/paper1/environment/nvidia/release.json; echo "== nvidia-smi: $(command -v nvidia-smi || echo none)"; echo "== RUNPOD markers in PID1: $(tr "\0" "\n" < /proc/1/environ | grep -c ^RUNPOD_POD_ID=)"; ls -la /paper1-local-runner 2>&1 | head -1; ls /workspace; uptime' > "$T9_DIR/pod/p2b-c3-hardware.txt" 2>&1
  cat "$T9_DIR/pod/p2b-c3-hardware.txt"
  grep -q "^$(cat "$T9_DIR/release-sha256.txt")  /opt/paper1/environment/nvidia/release.json" "$T9_DIR/pod/p2b-c3-hardware.txt" \
    && echo "RELEASE MATCHES THE BUNDLE" || echo "STOP: the image's release.json differs from the bundle's"
  ;;
p3)
  for f in t3-tests.tgz release-build-receipt.json; do ssh_pod "cat > /workspace/$f" < "$T9_DIR/$f" || exit 3; done
  ssh_pod 'set -e; cd /workspace; sha256sum t3-tests.tgz release-build-receipt.json; mkdir -p t3 t3-evidence pod; tar -xzf t3-tests.tgz -C t3; ls t3; test -x t3/tests/t9/fake_nvidia_smi/nvidia-smi && echo "fake nvidia-smi executable"; uv venv --python /opt/paper1-harness-venv/bin/python /workspace/t3-venv 2>&1 | tail -1; SP=$(/opt/paper1-harness-venv/bin/python -c "import site;print(site.getsitepackages()[0])"); TSP=$(/workspace/t3-venv/bin/python -c "import site;print(site.getsitepackages()[0])"); echo "$SP" > "$TSP/paper1-harness.pth"; uv pip install --python /workspace/t3-venv/bin/python pytest==9.1.1 2>&1 | grep -E "^ \+|error"; /workspace/t3-venv/bin/python -c "import pytest,paper1;print(\"pytest\",pytest.__version__,\"paper1\",paper1.__file__)" 2>&1 | grep -v PyTorch; ls -l t3/docs/plans/2026-12-16-paper1-t9-v4-r26-scripts' > "$T9_DIR/pod/p3-copy-venv.txt" 2>&1
  cat "$T9_DIR/pod/p3-copy-venv.txt"
  for f in t3-tests.tgz release-build-receipt.json; do
    grep -q "^$(shasum -a 256 "$T9_DIR/$f" | cut -c1-64)  $f" "$T9_DIR/pod/p3-copy-venv.txt" && echo "SHA OK $f" || echo "STOP: SHA mismatch $f"
  done
  ;;
p4)
  ssh_pod "H=/workspace/hf-weights; mkdir -p \$H; t0=\$(date +%s); HF_HUB_OFFLINE=0 TRANSFORMERS_OFFLINE=0 hf download Qwen/Qwen2.5-7B-Instruct --revision $REV7B --cache-dir \$H >/workspace/hf7b.log 2>&1; echo \"7b=\$?\"; HF_HUB_OFFLINE=0 TRANSFORMERS_OFFLINE=0 hf download Qwen/Qwen2.5-3B-Instruct --revision $REV3B --cache-dir \$H >/workspace/hf3b.log 2>&1; echo \"3b=\$?\"; printf '%s\n' $REV7B > \$H/models--Qwen--Qwen2.5-7B-Instruct/snapshots/$REV7B/REVISION; printf '%s\n' $REV3B > \$H/models--Qwen--Qwen2.5-3B-Instruct/snapshots/$REV3B/REVISION; sha256sum \$H/models--Qwen--Qwen2.5-*/snapshots/*/REVISION; du -sh \$H; echo \"seconds=\$(( \$(date +%s)-t0 ))\"; R=\$(sha256sum /opt/paper1/environment/nvidia/release.json | cut -c1-8); cd /opt/paper1; t1=\$(date +%s); HF_HUB_OFFLINE=1 /opt/paper1-harness-venv/bin/paper1ctl prepare-assets --release /opt/paper1/environment/nvidia/release.json --asset-root /workspace/assets-\$R --hf-cache /workspace/hf-weights --require-full-weights > /workspace/prepare-assets.json 2>/workspace/prepare-assets.err; echo \"prepare rc=\$? seconds=\$(( \$(date +%s)-t1 ))\"; /opt/paper1-harness-venv/bin/python -c 'import json;d=json.load(open(\"/workspace/prepare-assets.json\"));print({k:d.get(k) for k in (\"release_descriptor_sha256\",\"verified\",\"full_weights_ready\",\"execution_ready\",\"errors\")})' 2>&1 | grep -v PyTorch" > "$T9_DIR/pod/p4.txt" 2>&1
  cat "$T9_DIR/pod/p4.txt"
  ;;
p5)
  ssh_pod 'cd /workspace; { cat /sys/fs/cgroup/cpu.max 2>/dev/null || echo "== cpu v1 quota $(cat /sys/fs/cgroup/cpu/cpu.cfs_quota_us 2>/dev/null) period $(cat /sys/fs/cgroup/cpu/cpu.cfs_period_us 2>/dev/null)"; }; echo "== cpu.stat (before)"; cat /sys/fs/cgroup/cpu.stat 2>/dev/null || cat /sys/fs/cgroup/cpu/cpu.stat 2>/dev/null; /opt/paper1-harness-venv/bin/python /workspace/t3/docs/plans/2026-12-16-paper1-t9-v4-r26-scripts/lag_probe.py 2>&1 | grep -v PyTorch' > "$T9_DIR/pod/p5-lag-before.txt" 2>&1
  cat "$T9_DIR/pod/p5-lag-before.txt"
  ;;
p6)
  : "${T9_HARD_CAP_UTC:?set T9_HARD_CAP_UTC (pod RUNNING + 14 h)}"
  ssh_pod "S=/workspace/t3/$SUB; chmod +x \$S/*.sh; sha256sum \$S/run-t9.sh \$S/after-t9.sh \$S/admission_check.sh \$S/t9_d4_extract.py \$S/lag_probe.py /workspace/t3/tests/t9/fake_nvidia_smi/nvidia-smi; tmux new-session -d -s t3 \$S/run-t9.sh; tmux new-session -d -s wrap \"\$S/after-t9.sh $T9_HARD_CAP_UTC\"; tmux ls; date -u +%FT%TZ" > "$T9_DIR/pod/p6-start.txt" 2>&1
  cat "$T9_DIR/pod/p6-start.txt"
  ;;
status)
  ssh_pod 'EV=/workspace/t3-evidence; ls $EV; for f in started_utc s3_ended_utc s4_ended_utc s5_ended_utc s8_ended_utc s7_wait_ended_utc ended_utc; do [ -f $EV/$f ] && echo "$f: $(cat $EV/$f)"; done; cat $EV/rc-* 2>/dev/null | tr "\n" " "; echo; tail -3 /workspace/r2-out/outcomes.jsonl 2>/dev/null | cut -c1-300; tail -3 $EV/after-t9.log 2>/dev/null; ls /workspace/R2_DONE /workspace/S7_DONE /workspace/PACKED 2>/dev/null'
  ;;
s9)
  # Round 26: S9 in the image container on the Mac (ssh_pod resolved by the local shim). Not on a pod.
  : "${T9_ASSET_ROOT:?the prepared asset root on the Mac of the release, mounted read-only at its own path in the container}"
  ssh_pod "test -e /paper1-local-runner && test -e /workspace/T9_LOCAL_DRYRUN || { echo 'STOP: s9 runs only in the local image container'; exit 3; }; S=/workspace/t3/$SUB; chmod +x \$S/*.sh; sha256sum \$S/s9-container.sh /workspace/t3/tests/test_t3_rental_day_chain.py /workspace/t3/tests/t3_fake_vllm/test_estimate_v4_chain_scenarios.py; tmux new-session -d -s s9 \"T3_ASSET_ROOT=$T9_ASSET_ROOT \$S/s9-container.sh\"; tmux ls; date -u +%FT%TZ" > "$T9_DIR/pod/s9-start.txt" 2>&1
  rc=$?; cat "$T9_DIR/pod/s9-start.txt"; [ "$rc" = 0 ] || exit 3
  until ssh_pod 'test -f /workspace/t3-evidence/rc-s9' 2>/dev/null; do sleep 300; done
  ssh_pod 'cat /workspace/t3-evidence/rc-s9; cat /workspace/s9.sha256; tail -5 /workspace/t3-evidence/pytest.log' 2>&1 | tee "$T9_DIR/s9.txt"
  ssh_pod 'cat /workspace/s9-evidence.tgz' > "$T9_DIR/s9-evidence.tgz"
  grep -q "^$(shasum -a 256 "$T9_DIR/s9-evidence.tgz" | cut -c1-64)  /workspace/s9-evidence.tgz" "$T9_DIR/s9.txt" \
    && echo "S9 EVIDENCE SHA MATCH" | tee -a "$T9_DIR/s9.txt" || echo "STOP: S9 evidence SHA mismatch" | tee -a "$T9_DIR/s9.txt"
  ;;
s7)
  until ssh_pod 'test -f /workspace/R2_DONE' 2>/dev/null; do sleep 60; done
  copy_r2_exports || echo "R2 EXPORT COPY FAILED"
  T9_HOME="$T9_DIR/s7-home"; mkdir -p "$T9_HOME/.ssh"; ln -sf "$HOME/.ssh/id_rsa" "$T9_HOME/.ssh/id_rsa"
  O="$T9_DIR/s7.txt"; : > "$O"
  for cid in $R2_CAMPAIGNS; do
    tar=$(ls "$R2C/$cid"/*.tar 2>/dev/null | head -1); sums=$(ls "$R2C/$cid"/*.SHA256SUMS 2>/dev/null | head -1)
    run() { HOME="$T9_HOME" MR_DIR="$T9_DIR/spool/$cid" MR_CAMPAIGN_ID="$cid" MR_HOST="$T9_HOST" MR_PORT="$T9_PORT" \
              MR_KNOWN_HOSTS="$KNOWN" bash "$MR" "$@"; }
    { echo "== $cid"; run collect-start; run spool-pull; echo "spool-pull rc=$?"
      if [ -n "$tar" ] && [ -n "$sums" ]; then run verify-spool "$tar" "$sums"; echo "verify-spool rc=$?"
      else echo "STOP: no export archive of $cid under $R2C"; fi; } 2>&1 | tee -a "$O"
  done
  { echo "== stop-after-run token on a finished campaign's spool (nvidia-campaign-v4-dev; no run is affected)"
    HOME="$T9_HOME" MR_DIR="$T9_DIR/spool/nvidia-campaign-v4-dev" MR_CAMPAIGN_ID=nvidia-campaign-v4-dev MR_HOST="$T9_HOST" \
      MR_PORT="$T9_PORT" MR_KNOWN_HOSTS="$KNOWN" bash "$MR" stop-after-run "T9 S7 token write test"
    echo "read-back:"; ssh_pod 'cat /workspace/spool/nvidia-campaign-v4-dev/STOP_AFTER_RUN'; } 2>&1 | tee -a "$O"
  ssh_pod 'touch /workspace/S7_DONE' && echo "S7_DONE touched" | tee -a "$O"
  ;;
copy)
  until ssh_pod 'test -f /workspace/PACKED' 2>/dev/null; do sleep 30; done
  ssh_pod 'cat /workspace/t9.sha256; cat /workspace/t3-evidence/after-t9.log; cat /workspace/t3-evidence/prompt-scan.txt' > "$T9_DIR/pod/packed.txt" 2>&1
  for f in t9-evidence.tgz t9-traces.tgz; do scp_from_pod "/workspace/$f" "$T9_DIR/$f" || echo "COPY FAILED $f"; done
  copy_r2_exports || echo "R2 EXPORT COPY FAILED"
  (cd "$T9_DIR" && shasum -a 256 t9-evidence.tgz t9-traces.tgz) | tee "$T9_DIR/sha256-mac.txt"
  ok=1; while read -r sha path; do grep -q "^$sha  $(basename "$path")" <(sed 's#/workspace/##' "$T9_DIR/pod/packed.txt") || ok=0; done < "$T9_DIR/sha256-mac.txt"
  { echo "== copied files"; ls -l "$T9_DIR"/t9-evidence.tgz "$T9_DIR"/t9-traces.tgz; find "$R2C" -type f -exec ls -l {} +; } | tee "$T9_DIR/copied-files.txt"
  if [ "$ok" = 1 ]; then ssh_pod 'touch /workspace/COPIED' && echo "SHA MATCH; COPIED touched" | tee "$T9_DIR/copy-sha-match.txt"
  else echo "STOP: SHA mismatch, COPIED not touched"; fi
  ;;
mac-steps)
  O=$T9_DIR/mac-steps.txt
  cd "$P1" || exit 2
  C0_RELEASE=$(cat "$T9_DIR/release-sha256.txt"); N=$(PYTHONPATH=src "$PY_MAC" -c 'from paper1.nvidia_release import REQUIRED_RELEASE_SOURCE_FILES as r; print(len(r))' 2>/dev/null)
  vc() {  # verify-copy <label> <archive> <sums> <receipt>
    mkdir -p "$(dirname "$4")"
    PYTHONPATH=src "$PY_MAC" -m paper1.nvidia_commands verify-copy --archive "$2" --sums "$3" --receipt-out "$4" > "$4.log" 2>&1
    echo "verify-copy $1 rc=$?"
  }
  {
  shasum -a 256 environment/nvidia/release.json | grep -q "^${C0_RELEASE} " && echo RELEASE-OK || echo "STOP: the Mac's release.json is not the rented release"
  PYTHONPATH=src "$PY_MAC" -m paper1.nvidia_commands release-check --release environment/nvidia/release.json --descriptor-only --offline 2>/dev/null | grep -E "\"descriptor_verified\": true|\"verified_file_count\": $N"
  for cid in $R2_CAMPAIGNS; do
    tar=$(ls "$R2C/$cid"/*.tar 2>/dev/null | head -1); sums=$(ls "$R2C/$cid"/*.SHA256SUMS 2>/dev/null | head -1)
    if [ -n "$tar" ]; then vc "$cid" "$tar" "$sums" "$R2R/$cid/copy-receipt.json"; else echo "verify-copy $cid rc=MISSING"; fi
  done
  } 2>&1 | tee "$O"
  ;;
delete-check)
  # Ruling B item 6 (pre-authorization pending the researcher's "dong y"): all three, else no deletion before the cap
  c1=0; c2=0; c3=0
  grep -q "SHA MATCH; COPIED touched" "$T9_DIR/copy-sha-match.txt" 2>/dev/null && c1=1
  n=$(grep -c "^verify-copy " "$T9_DIR/mac-steps.txt" 2>/dev/null); ok=$(grep -c "^verify-copy .* rc=0$" "$T9_DIR/mac-steps.txt" 2>/dev/null)
  [ "${n:-0}" = 4 ] && [ "$ok" = "$n" ] && c2=1  # the four R2 exports (round 26: the pilot rehearsal is S9's, Mac)
  [ -s "$T9_DIR/copied-files.txt" ] && cat "$T9_DIR/copied-files.txt" && c3=1
  echo "1 evidence bundle copied and SHA-256 matched: $c1"
  echo "2 every R2 export passed verify-copy: $c2 ($ok of $n)"
  echo "3 list of copied files printed: $c3"
  if [ "$c1$c2$c3" = 111 ]; then echo "DELETE CONDITIONS MET"; else echo "DELETE CONDITIONS NOT MET: keep the pod (hard cap rule still applies)"; exit 3; fi
  ;;
s13)
  cd "$P1" || exit 2
  HOME="$T9_DIR/s13-home" PYTHONPATH=src:. "$PY_MAC" -m tests.t3_fake_vllm.mac_side_sheet "$T9_DIR/s13" "${T9_NAME:?}" "$(cat "$T9_DIR/tests-commit.txt")" 2>&1 | tee "$T9_DIR/s13.txt"
  ;;
*) echo "unknown step $STEP" >&2; exit 2 ;;
esac
