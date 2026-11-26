#!/usr/bin/env bash
# Image build with a timed by-digest pre-pull of the base images (decision of 2026-11-22).
#
# The pass-2d build timed out twice, and the pass-2e build hung 8.7 h, on the pull of the uv image
# from ghcr.io inside build-release.sh. This wrapper pulls both pinned base digests first, each attempt
# bounded in time and retried. Only when both are present does it run build-release.sh unchanged;
# build-release.sh is release-tracked, so it is not edited here.
#
# Usage: scripts/build_with_prepull.sh --out-dir <dir> [other build-release.sh arguments]
# Env:   PULL_TIMEOUT_S (default 300), PULL_ATTEMPTS (default 4)
set -euo pipefail

cd "$(dirname "$0")/.."
BASES=(
  "docker.io/vllm/vllm-openai@sha256:e1c1ff1af9a15921bfa11d1d95047258c1797392cdbfa296e7639da446b23f97"
  "ghcr.io/astral-sh/uv@sha256:031ddbc79275e351a43cbb66f64d8cd314cc78c3878898f4ab4f147b092e8e2d"
)
TIMEOUT_S="${PULL_TIMEOUT_S:-300}"
ATTEMPTS="${PULL_ATTEMPTS:-4}"

# These digests must stay equal to the ones build-release.sh and the Dockerfile pin.
for ref in "${BASES[@]}"; do
  digest="${ref##*@}"
  grep -q "${digest}" environment/nvidia/build-release.sh environment/nvidia/Dockerfile \
    || { echo "pre-pull: ${digest} is not pinned by build-release.sh or the Dockerfile" >&2; exit 2; }
done

pull_with_timeout() {  # macOS has no `timeout`: run the pull in the background and kill it at the limit
  local ref="$1" pid waited=0
  docker pull --platform linux/amd64 "${ref}" &
  pid=$!
  while kill -0 "${pid}" 2>/dev/null; do
    if (( waited >= TIMEOUT_S )); then
      kill "${pid}" 2>/dev/null || true
      wait "${pid}" 2>/dev/null || true
      return 124
    fi
    sleep 5
    waited=$((waited + 5))
  done
  wait "${pid}"
}

for ref in "${BASES[@]}"; do
  if docker image inspect "${ref}" >/dev/null 2>&1; then
    echo "pre-pull: ${ref} already present"
    continue
  fi
  ok=0
  for attempt in $(seq 1 "${ATTEMPTS}"); do
    echo "pre-pull: ${ref} attempt ${attempt}/${ATTEMPTS} (limit ${TIMEOUT_S} s)"
    if pull_with_timeout "${ref}"; then ok=1; break; fi
    echo "pre-pull: attempt ${attempt} failed or stalled; retrying" >&2
  done
  (( ok == 1 )) || { echo "pre-pull: ${ref} not pulled after ${ATTEMPTS} attempts; build not started" >&2; exit 3; }
done

exec environment/nvidia/build-release.sh "$@"
