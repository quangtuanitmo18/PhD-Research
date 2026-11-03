#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
RELEASE_JSON="${SCRIPT_DIR}/release.json"
OUT_DIR="${REPO_ROOT}/dist/nvidia-release"
IMAGE_TAG="paper1-nvidia-harness:0.1.0"
RECEIPT_OUT="${OUT_DIR}/release-build-receipt.json"
STAGE_DIR=""
VERIFY_CONTEXT_ONLY=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --verify-context-only)
      VERIFY_CONTEXT_ONLY=1
      shift
      ;;
    --stage-only)
      STAGE_DIR="$2"
      shift 2
      ;;
    --release)
      RELEASE_JSON="$2"
      shift 2
      ;;
    --out-dir)
      OUT_DIR="$2"
      RECEIPT_OUT="${OUT_DIR}/release-build-receipt.json"
      shift 2
      ;;
    --receipt-out)
      RECEIPT_OUT="$2"
      shift 2
      ;;
    *)
      echo "Unknown argument: $1" >&2
      exit 2
      ;;
  esac
done

PYTHON_BIN="${REPO_ROOT}/.venv/bin/python"
if ! "${PYTHON_BIN}" -c "import sys" >/dev/null 2>&1; then
  PYTHON_BIN="python3"
fi
export PYTHONPATH="${REPO_ROOT}/src${PYTHONPATH:+:${PYTHONPATH}}"

if [[ "${VERIFY_CONTEXT_ONLY}" -eq 1 ]]; then
  "${PYTHON_BIN}" -m paper1.nvidia_commands release-check --release "${RELEASE_JSON}" --offline --descriptor-only
  exit 0
fi

cleanup_stage=""
if [[ -z "${STAGE_DIR}" ]]; then
  cleanup_stage="$(cd "$(mktemp -d)" && pwd -P)"
  STAGE_DIR="${cleanup_stage}/context"
  trap 'if [[ -n "${cleanup_stage}" ]]; then rm -rf "${cleanup_stage}"; fi' EXIT
fi

"${PYTHON_BIN}" -c '
import os, pathlib, sys
from paper1.nvidia_release import stage_docker_build_context, verify_release_descriptor

repo_root = pathlib.Path(os.path.abspath(sys.argv[1]))
release_json = pathlib.Path(os.path.abspath(sys.argv[2]))
stage_dir = pathlib.Path(os.path.abspath(sys.argv[3]))

report = verify_release_descriptor(release_json, repo_root=repo_root)
if not report.descriptor_verified:
    raise SystemExit("Release descriptor verification failed: " + ", ".join(report.errors))
stage_docker_build_context(repo_root=repo_root, stage_dir=stage_dir, release_json_path=release_json)
' "${REPO_ROOT}" "${RELEASE_JSON}" "${STAGE_DIR}"

if [[ -z "${cleanup_stage}" ]]; then
  echo "Staged clean Docker build context at ${STAGE_DIR}"
  exit 0
fi

mkdir -p "${OUT_DIR}"

docker buildx build \
  --platform linux/amd64 \
  --pull=false \
  --file "${STAGE_DIR}/environment/nvidia/Dockerfile" \
  --tag "${IMAGE_TAG}" \
  --iidfile "${OUT_DIR}/image.iid" \
  --metadata-file "${OUT_DIR}/build-metadata.json" \
  --output "type=oci,dest=${OUT_DIR}/paper1-nvidia-harness-oci.tar" \
  "${STAGE_DIR}"

zstd -f -19 "${OUT_DIR}/paper1-nvidia-harness-oci.tar" -o "${OUT_DIR}/paper1-nvidia-harness-oci.tar.zst"
shasum -a 256 "${OUT_DIR}/paper1-nvidia-harness-oci.tar.zst" > "${OUT_DIR}/paper1-nvidia-harness-oci.tar.zst.sha256"

"${PYTHON_BIN}" -c '
import json, os, pathlib, sys
from paper1.nvidia_release import write_build_delivery_receipt

repo_root = pathlib.Path(os.path.abspath(sys.argv[1]))
release_json = pathlib.Path(os.path.abspath(sys.argv[2]))
iid_path = pathlib.Path(os.path.abspath(sys.argv[3]))
oci_archive = pathlib.Path(os.path.abspath(sys.argv[4]))
receipt_out = pathlib.Path(os.path.abspath(sys.argv[5]))
metadata_path = pathlib.Path(os.path.abspath(sys.argv[6]))
iid_digest = iid_path.read_text(encoding="utf-8").strip()
write_build_delivery_receipt(
    release_json_path=release_json,
    receipt_path=receipt_out,
    repo_root=repo_root,
    built_image_digest=iid_digest,
    built_image_id=iid_digest,
    build_metadata_path=metadata_path,
    oci_archive_path=oci_archive,
)
' "${REPO_ROOT}" "${RELEASE_JSON}" "${OUT_DIR}/image.iid" "${OUT_DIR}/paper1-nvidia-harness-oci.tar.zst" "${RECEIPT_OUT}" "${OUT_DIR}/build-metadata.json"
