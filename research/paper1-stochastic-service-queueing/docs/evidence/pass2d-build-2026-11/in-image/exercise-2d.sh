#!/usr/bin/env bash
# Pass-2d in-image exercise on the Mac: user-defined Docker network, /workspace bind-mounted, no GPU,
# no weights, no network beyond the Docker network. Run inside the container.
set -u
cd /opt/paper1 && source environment/nvidia/session.env
export PAPER1_CAMPAIGN_ID=nvidia-campaign-v4-pilot
echo "== env: python $(${PAPER1_HARNESS_VENV:-/opt/paper1-harness-venv}/bin/python -V 2>&1); /workspace: $(stat -fc %T /workspace) mount=$(mountpoint -q /workspace && echo yes || echo no)"

echo "== O06 init-campaign"
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" init-campaign --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" \
  --workload-root "${PAPER1_WORKLOAD_ASSET_ROOT_V2}" --release "${PAPER1_RELEASE_MANIFEST}" > /tmp/init.json 2>/tmp/init.err
echo "rc=$?"; python3 -c 'import json;d=json.load(open("/tmp/init.json"));print({k:d.get(k) for k in ("schema_version","campaign_id")})'
python3 -c 'import json;c=json.load(open("/workspace/campaigns/nvidia-campaign-v4-pilot/manifest/runtime-config.json"));print("runtime-config timeouts:",c.get("startup_timeout_s"),c.get("health_timeout_s"),"rehearsal flag:",c.get("rehearsal"))'

echo "== O06 preflight (no weights here: must refuse at the assets step and write the failure report)"
paperctl=paper1ctl
${paperctl} preflight --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --release "${PAPER1_RELEASE_MANIFEST}"; echo "rc=$?"
python3 -c 'import json;d=json.load(open("/workspace/campaigns/nvidia-campaign-v4-pilot/qualification/preflight-failure.json"));print({k:d[k] for k in ("schema_version","status","reasons")})'

echo "== every preflight probe for real (the runner preflight uses), assets step skipped"
/opt/paper1-harness-venv/bin/python - <<'PY'
import hashlib, json, os
from pathlib import Path
from paper1 import nvidia_qualification as q
from paper1 import nvidia_commands as C
rel = Path(os.environ["PAPER1_RELEASE_MANIFEST"]); cd = Path("/workspace/campaigns/nvidia-campaign-v4-pilot")
rt = C._load_production_runtime_config(cd)
exp = q.release_expectation_from_dict(json.loads(rel.read_text()), release_descriptor_sha256=hashlib.sha256(rel.read_bytes()).hexdigest())
runner = q.make_system_probe_runner(campaign_dir=cd, runtime_cfg=rt, release=exp)
print("system runner marked:", getattr(runner, "paper1_system_probe_runner", False))
ev = q.capture_runtime(probe_runner=runner, campaign_dir=cd, runtime_cfg=rt, release=exp)
rep = q.check_runtime(exp, ev, runtime_cfg=rt)
print("probe_status:")
for k, v in sorted(ev.probe_status.items()):
    print(f"  {k}: {v}")
print("probe_errors:", list(ev.probe_errors))
print("vcpu:", ev.vcpu_count, "ram_gb:", ev.ram_total_gb, "workspace_free_gb:", ev.workspace_free_disk_gb)
print("listening_ports:", ev.listening_ports)
for s in ev.listening_sockets:
    print("  socket:", {k: s.get(k) for k in ("address", "port", "owner_known", "exempt", "exempt_reason")}, "owners:", [o.get("cmd") for o in s.get("owners", [])])
print("check_runtime errors:", list(rep.errors))
PY

echo "== audit 3: the KV gauge of the pinned vLLM 0.25.0 and request logging defaults (in-image source)"
"${PAPER1_UPSTREAM_PYTHON}" - <<'PY'
import importlib.util, pathlib
r = pathlib.Path(importlib.util.find_spec("vllm").origin).parent
t = (r / "v1" / "metrics" / "loggers.py").read_text()
print('"vllm:kv_cache_usage_perc" present:', '"vllm:kv_cache_usage_perc"' in t, '| "vllm:gpu_cache_usage_perc" present:', '"vllm:gpu_cache_usage_perc"' in t)
print("enable_log_requests default False:", "enable_log_requests: bool = False" in (r / "engine" / "arg_utils.py").read_text())
print("enable_log_outputs default False:", "enable_log_outputs: bool = False" in (r / "entrypoints" / "openai" / "cli_args.py").read_text())
PY
/opt/paper1-harness-venv/bin/python -c 'from paper1 import nvidia_commands as C, nvidia_runtime as R; print("sampler reads:", C.VLLM_KV_CACHE_USAGE_METRIC, "| request-logging flags forbidden:", {"--enable-log-requests","--enable-log-outputs"} <= R.FORBIDDEN_SERVING_FLAGS)'

echo "== cpu-accounting (cgroup of this container)"
/opt/paper1-harness-venv/bin/python -c 'import json; from paper1 import nvidia_runtime as R; a=R._read_cgroup_cpu_accounting(); print(json.dumps({k:a[k] for k in ("cgroup_version","quota_raw","quota_cpus","error")}), "stat keys:", sorted(a["stat"])[:6])'

echo "== rehearsal: init-campaign --rehearsal --from-frozen on a campaign that is not frozen"
mkdir -p /workspace/rehearsal
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" init-campaign --campaign "${PAPER1_CAMPAIGN_ID}" --root /workspace/rehearsal \
  --rehearsal --from-frozen /workspace/campaigns/nvidia-campaign-v4-pilot; echo "rc=$?"
echo "== rehearsal flag without --from-frozen"
python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" init-campaign --campaign "${PAPER1_CAMPAIGN_ID}" --root /workspace/rehearsal --rehearsal; echo "rc=$?"
echo "== a real v4 campaign with a target override is refused (collect)"
python3 - <<'PY'
import json
p = "/workspace/campaigns/nvidia-campaign-v4-pilot/manifest/runtime-config.json"
c = json.load(open(p)); c["completion_target_override"] = 5; json.dump(c, open(p, "w"))
PY
paper1ctl collect --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --manifest /tmp/none.json; echo "rc=$?"
echo "== done"
