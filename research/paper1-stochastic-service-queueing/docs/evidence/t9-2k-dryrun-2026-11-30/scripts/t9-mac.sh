#!/bin/bash
# T9 driver on the Mac (sheet §16). Every command the T9 sends to the pod is in this file, so the dry-run in
# the image container on the Mac and the pod run execute the same text (renting rule of 2026-11-30).
#
# Usage: t9-mac.sh <step>
#   bundle      git archive of tests, analysis, configs, the sign helper, the N7 tool and these scripts,
#               from T9_COMMIT (default HEAD); its SHA-256; the build receipt
#   p2b         C3 and the hardware probes (stop if nofile hard < 2304, or vCPU/RAM/disk below the release)
#   p3          copy the bundle and the receipt, SHA check on the pod, extract, /workspace/t3-venv with pytest
#   p4          weights (hf download of the two pinned revisions) and prepare-assets
#   p5          cgroup counters, lag probe, the Linux cgroup and mount probe tests
#   p6          start run-t9.sh and after-t9.sh in tmux (T9_HARD_CAP_UTC required)
#   status      read-only progress (never during a preflight: F1)
#   copy        wait for PACKED, copy both archives and the rehearsal export, SHA match, touch COPIED
#   mac-steps   C8R6 verify-copy and C8R7 report/diagnostics on the Mac, on the copied rehearsal export
# Env: T9_HOST, T9_PORT (ssh), T9_DIR (local folder for this T9), T9_NAME (results name, e.g. t9-2k-2026-12-01),
#      T9_KNOWN_HOSTS (default ~/.ssh/known_hosts), T9_COMMIT, T9_HARD_CAP_UTC.
set -uo pipefail
STEP=${1:?step}
HERE=$(cd "$(dirname "$0")" && pwd)
P1=$(cd "$HERE/../../../.." && pwd)                       # research/paper1-stochastic-service-queueing
SUB=docs/evidence/t9-2k-dryrun-2026-11-30/scripts
: "${T9_DIR:?}"; mkdir -p "$T9_DIR/pod"
PY_MAC=/Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/python
REV7B=a09a35458c702b33eeacc393d103063234e8bc28
REV3B=aa8e72537993ba99e69dfaafa59ed015b17504d1

ssh_pod() {
  ssh -x -a -o ClearAllForwardings=yes -o StrictHostKeyChecking=accept-new \
    -o UserKnownHostsFile="${T9_KNOWN_HOSTS:-$HOME/.ssh/known_hosts}" -o ConnectTimeout=20 \
    -o ServerAliveInterval=30 -o BatchMode=yes -p "${T9_PORT:?}" -i "$HOME/.ssh/id_rsa" "root@${T9_HOST:?}" "$@"
}
scp_from_pod() {
  scp -q -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile="${T9_KNOWN_HOSTS:-$HOME/.ssh/known_hosts}" \
    -o BatchMode=yes -P "$T9_PORT" -i "$HOME/.ssh/id_rsa" "root@$T9_HOST:$1" "$2"
}

case "$STEP" in
bundle)
  C=${T9_COMMIT:-$(git -C "$P1" rev-parse HEAD)}
  TOP=$(git -C "$P1" rev-parse --show-toplevel)   # pathspecs of "<commit>:<dir>" resolve from the top level
  echo "$C" > "$T9_DIR/tests-commit.txt"
  git -C "$TOP" archive --prefix= "$C:research/paper1-stochastic-service-queueing" tests analysis configs \
    docs/plans/2026-11-17-paper1-pilot-v4-stage-c-sign-helpers.sh \
    docs/evidence/n7-persist-send-path-2026-11-28/n7_persist_on_send_path.py "$SUB" | gzip -n > "$T9_DIR/t3-tests.tgz" \
    || { echo "STOP: git archive failed"; exit 3; }
  git -C "$P1" show "$C:research/paper1-stochastic-service-queueing/docs/evidence/pass2k-build-2026-11/release-build-receipt.json" > "$T9_DIR/release-build-receipt.json"
  git -C "$P1" show "$C:research/paper1-stochastic-service-queueing/environment/nvidia/release.json" | shasum -a 256 | cut -c1-64 > "$T9_DIR/release-sha256.txt"
  (cd "$T9_DIR" && shasum -a 256 t3-tests.tgz release-build-receipt.json | tee bundle.sha256)
  tar -tzf "$T9_DIR/t3-tests.tgz" | awk -F/ '{print $1}' | sort -u
  ;;
p2b)
  ssh_pod 'echo "== C3 nofile soft $(ulimit -Sn) hard $(ulimit -Hn)"; [ "$(ulimit -Hn)" = unlimited ] || [ "$(ulimit -Hn)" -ge 2304 ] || echo "STOP: nofile hard below 2304"; echo "== nproc $(nproc)"; cat /sys/fs/cgroup/cpu.max 2>/dev/null || echo "v1 quota $(cat /sys/fs/cgroup/cpu/cpu.cfs_quota_us 2>/dev/null) period $(cat /sys/fs/cgroup/cpu/cpu.cfs_period_us 2>/dev/null)"; cat /sys/fs/cgroup/memory.max 2>/dev/null || cat /sys/fs/cgroup/memory/memory.limit_in_bytes 2>/dev/null; grep MemTotal /proc/meminfo; df -h /workspace /root | tail -2; findmnt -T /workspace -o TARGET,SOURCE,FSTYPE; findmnt -T /root -o TARGET,SOURCE,FSTYPE; uname -a; sha256sum /opt/paper1/environment/nvidia/release.json; echo "== RUNPOD markers in PID1: $(tr "\0" "\n" < /proc/1/environ | grep -c ^RUNPOD_POD_ID=)"; ls -la /paper1-local-runner 2>&1 | head -1; ls /workspace; uptime' > "$T9_DIR/pod/p2b-c3-hardware.txt" 2>&1
  cat "$T9_DIR/pod/p2b-c3-hardware.txt"
  grep -q "^$(cat "$T9_DIR/release-sha256.txt")  /opt/paper1/environment/nvidia/release.json" "$T9_DIR/pod/p2b-c3-hardware.txt" \
    && echo "RELEASE MATCHES THE BUNDLE" || echo "STOP: the image's release.json differs from the bundle's"
  ;;
p3)
  for f in t3-tests.tgz release-build-receipt.json; do ssh_pod "cat > /workspace/$f" < "$T9_DIR/$f" || exit 3; done
  ssh_pod 'set -e; cd /workspace; sha256sum t3-tests.tgz release-build-receipt.json; mkdir -p t3 t3-evidence pod; tar -xzf t3-tests.tgz -C t3; ls t3; uv venv --python /opt/paper1-harness-venv/bin/python /workspace/t3-venv 2>&1 | tail -1; SP=$(/opt/paper1-harness-venv/bin/python -c "import site;print(site.getsitepackages()[0])"); TSP=$(/workspace/t3-venv/bin/python -c "import site;print(site.getsitepackages()[0])"); echo "$SP" > "$TSP/paper1-harness.pth"; uv pip install --python /workspace/t3-venv/bin/python pytest==9.1.1 2>&1 | grep -E "^ \+|error"; /workspace/t3-venv/bin/python -c "import pytest,paper1;print(\"pytest\",pytest.__version__,\"paper1\",paper1.__file__)" 2>&1 | grep -v PyTorch; /opt/paper1-harness-venv/bin/python -c "import importlib.util as u;print(\"pytest in harness venv:\",u.find_spec(\"pytest\") is not None)" 2>&1 | grep -v PyTorch; ls -l t3/docs/evidence/t9-2k-dryrun-2026-11-30/scripts' > "$T9_DIR/pod/p3-copy-venv.txt" 2>&1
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
  ssh_pod 'cd /workspace; { cat /sys/fs/cgroup/cpu.max 2>/dev/null || echo "== cpu v1 quota $(cat /sys/fs/cgroup/cpu/cpu.cfs_quota_us 2>/dev/null) period $(cat /sys/fs/cgroup/cpu/cpu.cfs_period_us 2>/dev/null)"; }; echo "== cpu.stat (before)"; cat /sys/fs/cgroup/cpu.stat 2>/dev/null || cat /sys/fs/cgroup/cpu/cpu.stat 2>/dev/null; /opt/paper1-harness-venv/bin/python /workspace/t3/docs/evidence/t9-2k-dryrun-2026-11-30/scripts/lag_probe.py 2>&1 | grep -v PyTorch; echo "== cgroup and mount probe tests"; cd /workspace/t3 && PYTHONPATH=/workspace/t3:/workspace/t3/tests T3_PROJECT_ROOT=/opt/paper1 PYTHONDONTWRITEBYTECODE=1 /workspace/t3-venv/bin/pytest -q -p no:cacheprovider -rsfE --basetemp=/workspace/t3-tmp-probe tests/test_nvidia_preflight_pass2d.py -k "cgroup_cpu_accounting or workspace_disk_probe or listening_sockets or default_mounts" 2>&1 | tail -6; rm -rf /workspace/t3-tmp-probe' > "$T9_DIR/pod/p5-lag-before.txt" 2>&1
  cat "$T9_DIR/pod/p5-lag-before.txt"
  ;;
p6)
  : "${T9_HARD_CAP_UTC:?set T9_HARD_CAP_UTC (pod RUNNING + the hard cap)}"
  ssh_pod "S=/workspace/t3/$SUB; chmod +x \$S/*.sh; sha256sum \$S/run-t9.sh \$S/after-t9.sh \$S/step1-bench.sh \$S/t9_d4_extract.py; tmux new-session -d -s t3 \$S/run-t9.sh; tmux new-session -d -s wrap \"\$S/after-t9.sh $T9_HARD_CAP_UTC\"; tmux ls; date -u +%FT%TZ" > "$T9_DIR/pod/p6-start.txt" 2>&1
  cat "$T9_DIR/pod/p6-start.txt"
  ;;
status)
  ssh_pod 'EV=/workspace/t3-evidence; ls $EV; for f in started_utc step1_ended_utc d4_ended_utc rc-d4 ended_utc rc-main rc; do [ -f $EV/$f ] && echo "$f: $(cat $EV/$f)"; done; tail -3 $EV/after-t9.log 2>/dev/null; tail -c 300 $EV/pytest.log 2>/dev/null; echo; ls /workspace/PACKED 2>/dev/null'
  ;;
copy)
  until ssh_pod 'test -f /workspace/PACKED' 2>/dev/null; do sleep 30; done
  ssh_pod 'cat /workspace/t9.sha256; cat /workspace/t3-evidence/after-t9.log; cat /workspace/t3-evidence/prompt-scan.txt' > "$T9_DIR/pod/packed.txt" 2>&1
  for f in t9-evidence.tgz t9-traces.tgz; do scp_from_pod "/workspace/$f" "$T9_DIR/$f" || echo "COPY FAILED $f"; done
  R=$HOME/paper1-results/rehearsal/${T9_NAME:?}; mkdir -p "$R/rehearsal-001" "$R/receipts"
  rsync -a -e "ssh -o UserKnownHostsFile=${T9_KNOWN_HOSTS:-$HOME/.ssh/known_hosts} -o BatchMode=yes -p $T9_PORT -i $HOME/.ssh/id_rsa" \
    "root@$T9_HOST:/workspace/rehearsal/exports/rehearsal-001/" "$R/rehearsal-001/" || echo "REHEARSAL COPY FAILED"
  (cd "$T9_DIR" && shasum -a 256 t9-evidence.tgz t9-traces.tgz) | tee "$T9_DIR/sha256-mac.txt"
  ok=1; while read -r sha path; do grep -q "^$sha  $(basename "$path")" <(sed 's#/workspace/##' "$T9_DIR/pod/packed.txt") || ok=0; done < "$T9_DIR/sha256-mac.txt"
  if [ "$ok" = 1 ]; then ssh_pod 'touch /workspace/COPIED' && echo "SHA MATCH; COPIED touched"; else echo "STOP: SHA mismatch, COPIED not touched"; fi
  ;;
mac-steps)
  R=$HOME/paper1-results/rehearsal/${T9_NAME:?}; O=$T9_DIR/mac-steps.txt
  cd "$P1" || exit 2
  C0_RELEASE=$(cat "$T9_DIR/release-sha256.txt"); N=$(PYTHONPATH=src "$PY_MAC" -c 'from paper1.nvidia_release import REQUIRED_RELEASE_SOURCE_FILES as r; print(len(r))' 2>/dev/null)
  {
  echo "== C8R6 verify-copy"; PYTHONPATH=src "$PY_MAC" -m paper1.nvidia_commands verify-copy --archive "$R/rehearsal-001/nvidia-campaign-v4-pilot-REHEARSAL.tar" --sums "$R/rehearsal-001/nvidia-campaign-v4-pilot-REHEARSAL.SHA256SUMS" --receipt-out "$R/receipts/copy-receipt-rehearsal-001.json" > "$R/verify-copy.log" 2>&1; echo "verify-copy rc=$?"
  mkdir -p "$R/extract" && tar -xf "$R/rehearsal-001/nvidia-campaign-v4-pilot-REHEARSAL.tar" -C "$R/extract"
  shasum -a 256 environment/nvidia/release.json | grep -q "^${C0_RELEASE} " && echo RELEASE-OK || echo "STOP: the Mac's release.json is not the rented release"
  PYTHONPATH=src "$PY_MAC" -m paper1.nvidia_commands release-check --release environment/nvidia/release.json --descriptor-only --offline 2>/dev/null | grep -E "\"descriptor_verified\": true|\"verified_file_count\": $N"
  ls "$R/extract/workload/manifest.json" "$R/extract/workload/workloads/measurement-closed-inventory.jsonl" "$R/extract/workload/workloads/measurement-open-skeleton.jsonl"
  PYTHONPATH=src:. "$PY_MAC" -m analysis.preregistered.measurement_report_v4 --campaign-dir "$R/extract" --asset-root "$R/extract/workload" --out "$R/report-noflag.json" > /dev/null 2>&1; echo "no-flag rc=$? (must be 2)"
  PYTHONPATH=src:. "$PY_MAC" -m analysis.preregistered.measurement_report_v4 --campaign-dir "$R/extract" --asset-root environment/nvidia/release-assets-v2 --out "$R/report-repo-root.json" --rehearsal 2>&1 | grep -o "ASSET_ROOT_NOT_CAMPAIGN_INVENTORY" | head -1; echo "repo-root rc=${PIPESTATUS[0]} (must be 2, ASSET_ROOT_NOT_CAMPAIGN_INVENTORY)"
  PYTHONPATH=src:. "$PY_MAC" -m analysis.preregistered.measurement_report_v4 --campaign-dir "$R/extract" --asset-root "$R/extract/workload" --out "$R/report.json" --rehearsal > "$R/report.log" 2>&1; echo "report rc=$?"
  PYTHONPATH=src:. "$PY_MAC" -m analysis.preregistered.diagnostics_v4 --campaign-dir "$R/extract" --asset-root "$R/extract/workload" --out "$R/diagnostics.json" --rehearsal > "$R/diagnostics.log" 2>&1; echo "diagnostics rc=$?"
  "$PY_MAC" -c 'import json,sys; d=json.load(open(sys.argv[1])); runs=d.get("runs") or {}; b={k: (v or {}).get("budget_record") for k, v in runs.items()}; print("report runs with budget_record:", sum(1 for x in b.values() if x), "of", len(b)); [print(" ", k, x) for k, x in sorted(b.items())]' "$R/report.json" 2>&1
  } 2>&1 | tee "$O"
  ;;
*) echo "unknown step $STEP" >&2; exit 2 ;;
esac
