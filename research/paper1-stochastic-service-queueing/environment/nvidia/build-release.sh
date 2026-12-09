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

# G2 (decision of 2026-11-16): both external images are pulled by their pinned digests before
# the build (which runs with --pull=false); a failed pull stops here with exit 6. The record
# goes into the build receipt.
DIGEST_PULLS_JSON="${OUT_DIR}/digest-pulls.json"
: > "${OUT_DIR}/digest-pulls.tsv"
while IFS=$'\t' read -r pull_name pull_ref; do
  if ! docker pull --platform linux/amd64 "${pull_ref}"; then
    echo "ERROR: by-digest pull of ${pull_name} failed: ${pull_ref}" >&2
    exit 6
  fi
  printf '%s\t%s\t%s\n' "${pull_name}" "${pull_ref}" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" >> "${OUT_DIR}/digest-pulls.tsv"
done < <("${PYTHON_BIN}" -c 'from paper1.nvidia_release import expected_digest_pull_refs
for name, ref in expected_digest_pull_refs().items():
    print(name, ref, sep="\t")')
"${PYTHON_BIN}" -c 'import json, sys
rows = [line.rstrip("\n").split("\t") for line in open(sys.argv[1], encoding="utf-8") if line.strip()]
json.dump({n: {"ref": r, "pulled": True, "pulled_at_utc": t} for n, r, t in rows}, open(sys.argv[2], "w", encoding="utf-8"), indent=2, sort_keys=True)' "${OUT_DIR}/digest-pulls.tsv" "${DIGEST_PULLS_JSON}"

docker buildx build \
  --platform linux/amd64 \
  --pull=false \
  --file "${STAGE_DIR}/environment/nvidia/Dockerfile" \
  --tag "${IMAGE_TAG}" \
  --iidfile "${OUT_DIR}/image.iid" \
  --metadata-file "${OUT_DIR}/build-metadata.json" \
  --output "type=oci,dest=${OUT_DIR}/paper1-nvidia-harness-oci.tar" \
  "${STAGE_DIR}"

# Tokenizer gate R0-R4 (docs/decisions/2026-11-11-paper1-tokenizer-gate-before-slice.md):
# recount the shipped prompt bank v2 inside the built image, CPU only, before any pod rental.
# Skipped while release-assets-v2 is the AWAITING_SLICE placeholder. Any non-zero recount exit
# stops the build: 2 = STOP_R5 (go to R5), 4 = refused input, 3 = REBUILD_REQUIRED (rulings R22: rebuild the assets
# locally with `paper1ctl build-assets-v3 ... --dropped-from <recount-manifest.json>`).
# INTERIM (Q9) - not for any image: the tree is release-assets-v2-i6 (batch plan I6); G1 redoes it.
RECOUNT_SHA256=""
RECOUNT_IMAGE_ID=""
ASSETS_V2_STATUS="$("${PYTHON_BIN}" -c 'import sys; from paper1.nvidia_release import workload_assets_v2_status; print(workload_assets_v2_status(sys.argv[1]))' "${STAGE_DIR}/environment/nvidia/release-assets-v2-i6/manifest.json")"
if [[ "${ASSETS_V2_STATUS}" != "AWAITING_SLICE" ]]; then
  # The OCI export above does not load the image into the daemon; load the cached build to run it
  # and require the loaded image to be the exported one (ruling R24).
  docker buildx build \
    --platform linux/amd64 \
    --pull=false \
    --file "${STAGE_DIR}/environment/nvidia/Dockerfile" \
    --tag "${IMAGE_TAG}" \
    --iidfile "${OUT_DIR}/image-loaded.iid" \
    --load \
    "${STAGE_DIR}"
  # R24, like for like (fixed 2026-11-16): the two --iidfile values are not comparable. The
  # exported build writes the config digest; a --load build under the containerd image store
  # writes an index digest that includes a fresh attestation manifest and changes on every
  # load. The loaded image is identified by `docker image inspect` for linux/amd64, which is
  # the config digest under the classic image store and the manifest digest under the
  # containerd store; it must equal the exported build's config digest or manifest digest
  # (build-metadata.json). Either equality means the same image. The recount then runs in the
  # image just loaded (addressed by its id), and the receipt records the exported config digest.
  EXPORTED_CONFIG_DIGEST="$(cat "${OUT_DIR}/image.iid")"
  EXPORTED_MANIFEST_DIGEST="$("${PYTHON_BIN}" -c 'import json, sys; print(json.load(open(sys.argv[1], encoding="utf-8")).get("containerimage.digest", ""))' "${OUT_DIR}/build-metadata.json")"
  # Inspect by the id that the --load build wrote, not by the short tag: under Docker Desktop
  # `docker image inspect <short tag>` was seen to answer "No such image" for an image that
  # `docker image ls` listed and `docker run` started (2026-11-16).
  LOADED_REF="$(cat "${OUT_DIR}/image-loaded.iid")"
  LOADED_IMAGE_ID="$(docker image inspect --platform linux/amd64 --format '{{.Id}}' "${LOADED_REF}" 2>/dev/null || docker image inspect --format '{{.Id}}' "${LOADED_REF}" 2>/dev/null || true)"
  printf '%s\n' "${LOADED_IMAGE_ID}" > "${OUT_DIR}/image-loaded.inspect-id"
  if [[ -z "${LOADED_IMAGE_ID}" || ( "${LOADED_IMAGE_ID}" != "${EXPORTED_CONFIG_DIGEST}" && "${LOADED_IMAGE_ID}" != "${EXPORTED_MANIFEST_DIGEST}" ) ]]; then
    echo "ERROR: loaded image ${LOADED_IMAGE_ID} is neither the exported config ${EXPORTED_CONFIG_DIGEST} nor the exported manifest ${EXPORTED_MANIFEST_DIGEST}" >&2
    exit 5  # review M1: distinct from 2 (STOP_R5); no recount ran
  fi
  RECOUNT_IMAGE_ID="${EXPORTED_CONFIG_DIGEST}"
  # PAPER1_UPSTREAM_PYTHON is expanded inside the container (single quotes), never on the host.
  RECOUNT_RC=0
  docker run --rm --network none \
    -e TRANSFORMERS_OFFLINE=1 -e HF_HUB_OFFLINE=1 \
    -v "${OUT_DIR}:/out" \
    "${LOADED_REF}" \
    sh -c '"${PAPER1_UPSTREAM_PYTHON}" -m paper1.nvidia_commands recount-slice --assets /opt/paper1/environment/nvidia/release-assets-v2-i6 --snapshot /opt/paper1/inputs/upstream/qwen2.5-7b-instruct-a09a3545-tokenizer --out /out/recount-manifest.json --image-id "$1"' \
    sh "${RECOUNT_IMAGE_ID}" || RECOUNT_RC=$?
  if [[ "${RECOUNT_RC}" -ne 0 ]]; then
    case "${RECOUNT_RC}" in
      2) RECOUNT_WHY="STOP_R5: the tokenizer gate failed, go to R5 (redraw)" ;;
      3) RECOUNT_WHY="REBUILD_REQUIRED: rebuild with build-assets-v3 --dropped-from ${OUT_DIR}/recount-manifest.json" ;;
      4) RECOUNT_WHY="refused input: no recount manifest written, see the message above" ;;
      *) RECOUNT_WHY="unexpected failure" ;;
    esac
    echo "ERROR: recount-slice exited ${RECOUNT_RC} (${RECOUNT_WHY})" >&2
    exit "${RECOUNT_RC}"
  fi
  RECOUNT_SHA256="$(shasum -a 256 "${OUT_DIR}/recount-manifest.json" | cut -d ' ' -f 1)"
fi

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
    recount_manifest_sha256=sys.argv[7] or None,
    recount_image_id=sys.argv[8] or None,
    digest_pulls=json.loads(pathlib.Path(sys.argv[9]).read_text(encoding="utf-8")),
)
' "${REPO_ROOT}" "${RELEASE_JSON}" "${OUT_DIR}/image.iid" "${OUT_DIR}/paper1-nvidia-harness-oci.tar.zst" "${RECEIPT_OUT}" "${OUT_DIR}/build-metadata.json" "${RECOUNT_SHA256}" "${RECOUNT_IMAGE_ID}" "${DIGEST_PULLS_JSON}"
