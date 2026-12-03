#!/bin/bash
# C3 [Pod] host checks (GUIDE C3; run table rev. 2 §8 row 2). Present. A failure -> terminate (C13), create another pod.
# Pass: GPU name contains A100-SXM4-80GB, driver >= 550, probe_vcpu >= 16, ram_gb >= 64, /workspace about 200 GB,
# nofile hard >= 2304 (or unlimited). Also records cpu.max and the release.json SHA in the image.
source "$(dirname "$0")/p2-lib.sh"
p2_start c3-host
p2_session
bad=()
gpu=$(nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv 2>&1); echo "$gpu"
free -g | head -2; df -h /workspace | tail -1
vr=$(/opt/paper1-harness-venv/bin/python -c 'from paper1 import nvidia_qualification as q; print("probe_vcpu", q._probe_linux_vcpu(), "ram_gb", q._probe_linux_ram_gb())' 2>&1 | grep -v PyTorch); echo "$vr"
echo "nofile soft $(ulimit -Sn) hard $(ulimit -Hn)"
echo "cpu.max: $(cat /sys/fs/cgroup/cpu.max 2>/dev/null || echo "v1 quota $(cat /sys/fs/cgroup/cpu/cpu.cfs_quota_us 2>/dev/null) period $(cat /sys/fs/cgroup/cpu/cpu.cfs_period_us 2>/dev/null)")"
sha256sum "${PAPER1_RELEASE_MANIFEST}"
[ "$(sha256sum < "${PAPER1_RELEASE_MANIFEST}" | cut -c1-64)" = "$P2_RELEASE_SHA" ] || bad+=("release.json is not ${P2_RELEASE_SHA:0:8}")
echo "$gpu" | grep -q 'A100-SXM4-80GB' || bad+=("GPU name has no A100-SXM4-80GB")
drv=$(echo "$gpu" | awk -F', ' 'NR==2{split($2,a,"."); print a[1]}'); [ "${drv:-0}" -ge 550 ] 2>/dev/null || bad+=("driver '${drv}' < 550")
vcpu=$(echo "$vr" | awk '{print $2}'); ram=$(echo "$vr" | awk '{print $4}')
/usr/bin/python3 -c "import sys; sys.exit(0 if float('${vcpu:-0}') >= 16 else 1)" 2>/dev/null || bad+=("probe_vcpu '${vcpu}' < 16")
/usr/bin/python3 -c "import sys; sys.exit(0 if float('${ram:-0}') >= 64 else 1)" 2>/dev/null || bad+=("ram_gb '${ram}' < 64")
h=$(ulimit -Hn); { [ "$h" = unlimited ] || [ "$h" -ge 2304 ]; } || bad+=("nofile hard $h < 2304")
if [ "$P2_DRYRUN" = 1 ]; then
  echo "dry-run: no GPU and a 10 vCPU / 8 GB Docker VM; the GPU, vCPU and RAM rows are not exercisable locally (expected STOP rows below)"
fi
[ ${#bad[@]} -eq 0 ] || p2_stop "$(IFS=';'; echo "${bad[*]}"); terminate the pod (C13) and create another; paste /workspace/p2-logs/c3-host.log"
p2_ok "A100-SXM4-80GB, driver $drv, probe_vcpu $vcpu, ram_gb $ram, nofile hard $h, release ${P2_RELEASE_SHA:0:8}"
