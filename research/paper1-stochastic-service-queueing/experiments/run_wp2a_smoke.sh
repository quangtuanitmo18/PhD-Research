#!/usr/bin/env bash
# Engineering-only, 12-attempt smoke. Run from the Paper 1 project root.
set -euo pipefail

fail() { printf '%s\n' "$1" >&2; exit 2; }
project_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
[[ "$(pwd -P)" == "$project_root" && -f pyproject.toml && -f configs/protocol-v1.toml ]] \
  || fail "Run this script from the Paper 1 project root."
[[ -x .venv/bin/paper1 && -x .venv-mlx/bin/python && -x .venv-mlx/bin/mlx_lm.server ]] \
  || fail "The existing harness and pinned MLX runtimes are required; nothing is installed."
command -v lsof >/dev/null || fail "lsof is required to check port 8080."
command -v curl >/dev/null || fail "curl is required for the local readiness check."
[[ -n "${PAPER1_MODEL_SNAPSHOT:-}" && -d "$PAPER1_MODEL_SNAPSHOT" \
   && "${PAPER1_MODEL_SNAPSHOT##*/}" == 4f83f8f146fdf28b512a06562b671d7af4fab457 ]] \
  || fail "Set PAPER1_MODEL_SNAPSHOT to the existing pinned local snapshot."
[[ -n "${PAPER1_ENVIRONMENT_MANIFEST:-}" && -f "$PAPER1_ENVIRONMENT_MANIFEST" ]] \
  || fail "Set PAPER1_ENVIRONMENT_MANIFEST to a fresh canonical pilot capture (not E0 evidence)."
prepared="${PAPER1_PREPARED_DIR:-data/interim/wp2a-prepared-v1}"
smoke_root="${PAPER1_SMOKE_ROOT:-data/interim/wp2a-smoke-$(date -u +%Y%m%dT%H%M%SZ)}"
[[ ! -e "$smoke_root" && ! -L "$smoke_root" ]] || fail "Choose a new PAPER1_SMOKE_ROOT."

export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1
export PYTHONDONTWRITEBYTECODE=1
.venv-mlx/bin/python -c 'from importlib.metadata import version; import sys; sys.exit(0 if version("mlx-lm") == "0.31.3" and version("mlx") == "0.32.2" and version("transformers") == "5.17.0" else 2)' \
  >/dev/null 2>&1 || fail "The installed MLX/tokenizer runtime does not match the pinned versions."
.venv/bin/paper1 pilot-inventory --pilot-config "$prepared/pilot-config.toml" \
  --prompt-bank "$prepared/seed-11/smoke-prompts.json" \
  --planned-workload "$prepared/seed-11/smoke-plan.json" --seed 11 --smoke
port_status=0
lsof -nP -iTCP:8080 -sTCP:LISTEN >/dev/null 2>&1 || port_status=$?
[[ "$port_status" != 0 ]] || fail "Port 8080 is already in use; no existing process was stopped."
[[ "$port_status" == 1 ]] || fail "Could not verify that port 8080 is unused; no server was started."
mkdir -p "$(dirname "$smoke_root")"
mkdir "$smoke_root" || fail "Could not exclusively create the smoke output directory."
server_pid=""
cleanup() {
  status=$?
  trap - EXIT
  if [[ -n "$server_pid" ]] && kill -0 "$server_pid" 2>/dev/null; then
    kill "$server_pid" 2>/dev/null || true
  fi
  if [[ -n "$server_pid" ]]; then wait "$server_pid" 2>/dev/null || true; fi
  exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
.venv-mlx/bin/mlx_lm.server \
  --model "$PAPER1_MODEL_SNAPSHOT" --host 127.0.0.1 --port 8080 \
  --allowed-origins http://127.0.0.1 --temp 0 --max-tokens 512 \
  --decode-concurrency 4 --prompt-concurrency 1 --prefill-step-size 512 --prompt-cache-size 0 \
  >"$smoke_root/server.log" 2>&1 &
server_pid=$!
ready=0
for ((attempt=0; attempt<60; attempt++)); do
  kill -0 "$server_pid" 2>/dev/null || fail "The captured MLX server exited before readiness."
  if curl --silent --fail --max-time 1 http://127.0.0.1:8080/v1/models >/dev/null; then
    ready=1
    break
  fi
  sleep 1
done
[[ "$ready" == 1 ]] || fail "The local models endpoint did not become ready within the bounded wait."
smoke_status=0
.venv/bin/paper1 pilot-smoke --base-url http://127.0.0.1:8080/v1 \
  --model "$PAPER1_MODEL_SNAPSHOT" --protocol "$prepared/protocol.toml" \
  --pilot-config "$prepared/pilot-config.toml" \
  --prompt-bank "$prepared/seed-11/smoke-prompts.json" \
  --planned-workload "$prepared/seed-11/smoke-plan.json" \
  --environment-manifest "$PAPER1_ENVIRONMENT_MANIFEST" --seed 11 \
  --output-root "$smoke_root/raw" || smoke_status=$?
bundles=("$smoke_root"/raw/wp2a-*)
[[ ${#bundles[@]} == 1 && -d "${bundles[0]}" ]] \
  || fail "No unique new raw smoke bundle was published; inspect the bounded CLI status."
validation_status=0
.venv/bin/paper1 validate-pilot --run-dir "${bundles[0]}" \
  --report-root "$smoke_root/independent-reports" || validation_status=$?
[[ "$smoke_status" == 0 && "$validation_status" == 0 ]] || exit 2
