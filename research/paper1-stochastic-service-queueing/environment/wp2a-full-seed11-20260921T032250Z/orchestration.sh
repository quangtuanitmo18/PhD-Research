#!/usr/bin/env bash
# One authorized WP2-A full seed 11 run; no retry or additional seed.
set -euo pipefail

project_root=/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/research/paper1-stochastic-service-queueing
model_snapshot=/Users/quangtuan/.cache/huggingface/hub/models--mlx-community--Qwen2.5-3B-Instruct-4bit/snapshots/4f83f8f146fdf28b512a06562b671d7af4fab457
prepared=data/interim/wp2a-prepared-v1
environment_dir=environment/wp2a-full-seed11-20260921T032250Z
run_root=data/interim/wp2a-full-seed11-20260921T032250Z
independent_reports=results/reports/wp2a-full-seed11-20260921T032250Z-independent

cd "$project_root"
fail() { printf '%s\n' "$1" >&2; exit 2; }
[[ -x .venv/bin/paper1 && -x .venv-mlx/bin/mlx_lm.server ]] || fail "pinned runtimes unavailable"
[[ -d "$model_snapshot" && "${model_snapshot##*/}" == 4f83f8f146fdf28b512a06562b671d7af4fab457 ]] \
  || fail "pinned model snapshot unavailable"
[[ -f "$environment_dir/environment.json" && -f "$environment_dir/pre-run-power-thermal.json" ]] \
  || fail "fresh environment evidence unavailable"
[[ ! -e "$run_root" && ! -L "$run_root" ]] || fail "run output root already exists"
[[ ! -e "$independent_reports" && ! -L "$independent_reports" ]] \
  || fail "independent report root already exists"
.venv-mlx/bin/python -c 'from importlib.metadata import version; import sys; sys.exit(0 if version("mlx-lm") == "0.31.3" and version("mlx") == "0.32.2" and version("mlx-metal") == "0.32.2" and version("transformers") == "5.17.0" else 2)' \
  || fail "pinned runtime versions changed"
PYTHONDONTWRITEBYTECODE=1 .venv/bin/paper1 pilot-inventory \
  --pilot-config "$prepared/pilot-config.toml" \
  --prompt-bank "$prepared/seed-11/measurement-prompts.json" \
  --planned-workload "$prepared/seed-11/measurement-plan.json" --seed 11 \
  >"$environment_dir/full-inventory.txt"
.venv/bin/python -c 'import json,sys; d=json.load(open(sys.argv[1])); p=json.loads(d["power_thermal_settings_json"]); sys.exit(2 if p.get("thermal_warning") is True else 0)' \
  "$environment_dir/environment.json" || fail "positive captured thermal warning forbids dispatch"
current_thermal=$(/usr/bin/pmset -g therm 2>&1) || true
if printf '%s\n' "$current_thermal" | /usr/bin/grep -Eivq '^Note: No (thermal warning|performance warning|CPU power status) level has been recorded$|^Note: No CPU power status has been recorded$|^[[:space:]]*$'; then
  fail "current thermal output requires operator review before dispatch"
fi
port_status=0
lsof -nP -iTCP:8080 -sTCP:LISTEN >/dev/null 2>&1 || port_status=$?
[[ "$port_status" == 1 ]] || fail "port 8080 is not safely unused"
mkdir "$run_root" || fail "could not exclusively create run root"
cp /tmp/run_wp2a_seed11_once.sh "$environment_dir/orchestration.sh"

export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1
export PYTHONDONTWRITEBYTECODE=1
server_pid=""
server_stopped=0
stop_server() {
  if [[ "$server_stopped" == 1 ]]; then return; fi
  server_stopped=1
  if [[ -n "$server_pid" ]] && kill -0 "$server_pid" 2>/dev/null; then
    kill "$server_pid" 2>/dev/null || true
  fi
  if [[ -n "$server_pid" ]]; then wait "$server_pid" 2>/dev/null || true; fi
}
cleanup() {
  status=$?
  trap - EXIT
  stop_server
  exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

.venv-mlx/bin/mlx_lm.server \
  --model "$model_snapshot" --host 127.0.0.1 --port 8080 \
  --allowed-origins http://127.0.0.1 --temp 0 --max-tokens 512 \
  --decode-concurrency 4 --prompt-concurrency 1 --prefill-step-size 512 --prompt-cache-size 0 \
  >"$run_root/server.log" 2>&1 &
server_pid=$!
printf '%s\n' "$server_pid" >"$run_root/server.pid"
ready=0
for ((attempt=0; attempt<60; attempt++)); do
  kill -0 "$server_pid" 2>/dev/null || fail "captured MLX server exited before readiness"
  if curl --silent --fail --max-time 1 http://127.0.0.1:8080/v1/models >/dev/null; then
    ready=1
    break
  fi
  sleep 1
done
[[ "$ready" == 1 ]] || fail "local models endpoint not ready within 60 seconds"

pilot_status=0
.venv/bin/paper1 pilot-run --base-url http://127.0.0.1:8080/v1 \
  --model "$model_snapshot" --protocol "$prepared/protocol.toml" \
  --pilot-config "$prepared/pilot-config.toml" \
  --prompt-bank "$prepared/seed-11/measurement-prompts.json" \
  --warmup-prompt "$prepared/seed-11/warmup-prompt.json" \
  --planned-workload "$prepared/seed-11/measurement-plan.json" \
  --environment-manifest "$environment_dir/environment.json" --seed 11 \
  --output-root "$run_root/raw" --confirm-full-pilot \
  >"$run_root/pilot.log" 2>&1 || pilot_status=$?
printf '%s\n' "$pilot_status" >"$run_root/pilot-exit-status.txt"

stop_server
.venv/bin/python /tmp/capture_wp2a_seed11_post.py \
  "$environment_dir/post-run-power-thermal.json" >"$run_root/post-capture.log" 2>&1 || true
post_port_status=0
lsof -nP -iTCP:8080 -sTCP:LISTEN >/dev/null 2>&1 || post_port_status=$?
printf '%s\n' "$post_port_status" >"$run_root/post-port-status.txt"

shopt -s nullglob
bundles=("$run_root"/raw/wp2a-*)
independent_status=2
if [[ ${#bundles[@]} == 1 && -d "${bundles[0]}" ]]; then
  independent_status=0
  .venv/bin/paper1 validate-pilot --run-dir "${bundles[0]}" \
    --report-root "$independent_reports" \
    >"$run_root/independent-validation.log" 2>&1 || independent_status=$?
fi
printf '%s\n' "$independent_status" >"$run_root/independent-validation-exit-status.txt"
printf 'pilot_status=%s independent_status=%s post_port_status=%s bundles=%s\n' \
  "$pilot_status" "$independent_status" "$post_port_status" "${#bundles[@]}"
[[ "$post_port_status" == 1 ]] || exit 2
exit "$pilot_status"
