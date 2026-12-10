"""Paper 1 NVIDIA release verification, asset preparation, and runtime capture."""

from __future__ import annotations

import ctypes
import errno
import hashlib
import json
import math
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from enum import Enum
from pathlib import Path, PurePosixPath
from typing import Any

try:
    from paper1.engine_event_source import _open_directory, _read_regular
except ImportError:  # pragma: no cover

    def _open_directory(path: Path) -> int:
        path = Path(os.path.abspath(path)) if ".." not in Path(path).parts else Path(path)
        if ".." in path.parts:
            raise ValueError("parent traversal is not allowed")
        cur = Path(path.anchor) if path.is_absolute() else Path(".")
        fd: int | None = None
        try:
            fd = os.open(str(cur), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        except PermissionError:
            fd = None
        try:
            for part in path.parts[1:] if path.is_absolute() else path.parts:
                cur = cur / part
                try:
                    if fd is not None:
                        next_fd = os.open(
                            part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd
                        )
                    else:
                        st = os.lstat(cur)
                        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
                            raise OSError(
                                "directory is absent or is a symlink; no-follow required"
                            )
                        next_fd = os.open(
                            str(cur), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
                        )
                except PermissionError:
                    try:
                        st = os.lstat(cur)
                    except OSError as exc:
                        raise OSError(
                            "directory is absent or is a symlink; no-follow required"
                        ) from exc
                    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
                        raise OSError(
                            "directory is absent or is a symlink; no-follow required"
                        )
                    if fd is not None:
                        os.close(fd)
                        fd = None
                    continue
                except OSError as exc:
                    raise OSError(
                        "directory is absent or is a symlink; no-follow required"
                    ) from exc
                if fd is not None:
                    os.close(fd)
                fd = next_fd
            if fd is None:
                raise OSError("directory is absent or is a symlink; no-follow required")
            return fd
        except BaseException:
            if fd is not None:
                os.close(fd)
            raise

    def _read_regular(path: Path) -> bytes:
        parent_fd = _open_directory(path.parent)
        try:
            try:
                fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=parent_fd)
            except OSError as exc:
                raise OSError(
                    "input must be a regular file, not a symlink (no-follow)"
                ) from exc
            with os.fdopen(fd, "rb") as stream:
                before = os.fstat(stream.fileno())
                if not stat.S_ISREG(before.st_mode):
                    raise ValueError("input must be a regular file")
                contents = stream.read()
                after = os.fstat(stream.fileno())
                if (before.st_size, before.st_mtime_ns) != (
                    after.st_size,
                    after.st_mtime_ns,
                ):
                    raise ValueError("input changed while reading")
                return contents
        finally:
            os.close(parent_fd)


try:
    from paper1.nvidia_contract import ArrivalMode, RunPlan
except ImportError:  # pragma: no cover
    ArrivalMode = Any  # type: ignore[assignment,misc]
    RunPlan = Any  # type: ignore[assignment,misc]

try:
    from paper1.pilot_workload import canonical_json_bytes
except ImportError:  # pragma: no cover

    def canonical_json_bytes(value: object) -> bytes:
        return (
            json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
            + "\n"
        ).encode("utf-8")


try:
    from paper1.storage import _rename_no_replace
except ImportError:  # pragma: no cover

    def _rename_no_replace(source: Path, target: Path) -> None:
        libc = ctypes.CDLL(None, use_errno=True)
        if sys.platform == "darwin":
            rename = libc.renameatx_np
            source_directory_fd = target_directory_fd = -2
            no_replace_flag = 0x00000004
        elif sys.platform.startswith("linux"):
            rename = libc.renameat2
            source_directory_fd = target_directory_fd = -100
            no_replace_flag = 0x00000001
        else:
            raise OSError(
                errno.ENOTSUP, "atomic no-replace directory publication is unsupported"
            )
        rename.argtypes = [
            ctypes.c_int,
            ctypes.c_char_p,
            ctypes.c_int,
            ctypes.c_char_p,
            ctypes.c_uint,
        ]
        rename.restype = ctypes.c_int
        if (
            rename(
                source_directory_fd,
                os.fsencode(source),
                target_directory_fd,
                os.fsencode(target),
                no_replace_flag,
            )
            == 0
        ):
            return
        error_number = ctypes.get_errno()
        if error_number == errno.EEXIST:
            raise FileExistsError(error_number, os.strerror(error_number), target)
        raise OSError(error_number, os.strerror(error_number), target)

try:
    from enum import StrEnum
except ImportError:  # pragma: no cover

    class StrEnum(str, Enum):  # type: ignore[no-redef]
        pass

PINNED_VLLM_VERSION = "0.25.0"
PINNED_VLLM_COMMIT = "702f4814fe54fabff350d43cb753ae3e47c0c276"
PINNED_VLLM_MANIFEST_SHA256 = (
    "e3277fa307b2155c6925624b763783957b0003a807a2d07b8e360026d2339d4d"
)
PINNED_BASE_IMAGE_INDEX_DIGEST = (
    "sha256:fc56161ee42a011aeee78b65d0a81b6683c7d04402fd40503d14d4d6c98f07cb"
)
PINNED_BASE_IMAGE_DIGEST = (
    "sha256:e1c1ff1af9a15921bfa11d1d95047258c1797392cdbfa296e7639da446b23f97"
)
PINNED_BASE_IMAGE_LINUX_AMD64_DIGEST = PINNED_BASE_IMAGE_DIGEST
# The published vllm/vllm-openai:v0.25.0 image holds a wheel built from the PARENT of the tag
# commit (verified in the image on 2026-11-16: vllm/_version.py __commit_id__ "gdd10e03f9").
# The tag commit PINNED_VLLM_COMMIT differs from it by one docs commit (#48008): a docstring in
# vllm/model_executor/layers/fused_moe/layer.py and a type annotation in
# vllm/v1/kv_offload/tiering/p2p/manager.py; the 24 vllm/ files shipped in
# inputs/upstream/vllm-0.25.0-702f4814-source are byte-identical in both. The Dockerfile
# asserts both facts before patching; either mismatch stops the build.
PINNED_VLLM_IMAGE_BUILD_COMMIT = "dd10e03f95f94edbea1975c67ace3a35ec9a8a40"
PINNED_VLLM_IMAGE_COMMIT_ID = "gdd10e03f9"
PINNED_VLLM_SHIPPED_PACKAGE_FILES = 24
# The uv binary is copied from this image; pinned by its index digest like the vLLM base, so
# that two builds of the same sources cannot pick up different uv binaries (decision of
# 2026-11-16). linux/amd64 manifest of that index:
# sha256:155de41fe986842f4e792877d4ad8016a6def259cc53312c2b29b9be044c668a
PINNED_UV_IMAGE_REF = "ghcr.io/astral-sh/uv:0.6.6"
PINNED_UV_IMAGE_INDEX_DIGEST = (
    "sha256:031ddbc79275e351a43cbb66f64d8cd314cc78c3878898f4ab4f147b092e8e2d"
)
PINNED_BASE_IMAGE_REF = f"vllm/vllm-openai:v0.25.0@{PINNED_BASE_IMAGE_DIGEST}"

PINNED_PATCH_RELPATH = "experiments/patches/vllm-0.25.0-admission.patch"
PINNED_UPSTREAM_VLLM_RELPATH = "inputs/upstream/vllm-0.25.0-702f4814-source"

MODEL_REVISIONS: dict[str, str] = {
    "main7b": "a09a35458c702b33eeacc393d103063234e8bc28",
    "external3b": "aa8e72537993ba99e69dfaafa59ed015b17504d1",
}

MODEL_ROLE_ALIASES: dict[str, str] = {
    "main7b": "main7b",
    "primary": "main7b",
    "Qwen/Qwen2.5-7B-Instruct": "main7b",
    "external3b": "external3b",
    "secondary": "external3b",
    "Qwen/Qwen2.5-3B-Instruct": "external3b",
}

REQUIRED_VLLM_CLI_FLAGS: tuple[str, ...] = (
    "--scheduling-policy",
    "--no-async-scheduling",
    "--enable-chunked-prefill",
    "--no-enable-prefix-caching",
    "--enable-per-request-metrics",
)

# SHA-256 of the two vllm files after the admission patch is applied to the shipped source
# (GNU patch in the image and BSD patch on the host give these same bytes; checked 2026-11-16),
# and their upstream SHA-256. Preflight hashes the installed package on the host against
# pinned_installed_vllm_files() (the 22 unpatched shipped files at their manifest digest,
# the two patched files at the digests below); tests re-derive both from the repository files.
PINNED_VLLM_PATCHED_FILE_SHA256: dict[str, str] = {
    "vllm/v1/core/sched/scheduler.py": (
        "cdd78890a4942b3d40e23381ac38bdd1b2d63e310bcc59b865016d0a342cc3aa"
    ),
    "vllm/v1/request.py": "60c1572383d54b465ed9685d8c1398dbc902e91b0230ed2545bd85f33e7f9c7e",
}
PINNED_VLLM_UPSTREAM_SHA256_OF_PATCHED_FILES: dict[str, str] = {
    "vllm/v1/core/sched/scheduler.py": (
        "e25d4c9a95abdbe8e516714ed02574d929ca0d5e8c11c4cc73b84d3a3b905443"
    ),
    "vllm/v1/request.py": "06b1c6ad3cc0223c2036b4a2e317868fa4988391b4b024bc5e5f54672b7d2c80",
}


RELEASE_ROOT_ENV = "PAPER1_RELEASE_ROOT"


class VllmSourceManifestMissingError(ValueError):
    """The pinned vLLM source manifest cannot be read from the release root."""


class ReleaseRootNotFoundError(VllmSourceManifestMissingError):
    """RELEASE_ROOT_NOT_FOUND: neither ``PAPER1_RELEASE_ROOT`` nor a source checkout names the release tree."""


def release_root() -> Path:
    """The root of the release tree: ``PAPER1_RELEASE_ROOT`` when set (the image sets it to
    ``/opt/paper1`` in ``session.env``; the package itself is installed elsewhere), else the source
    checkout the module runs from (a directory with ``pyproject.toml``).

    T9 on image 2i (2026-11-27): in the installed layout the module's ``parents[2]`` is
    ``site-packages``' parent, not a release tree; a shell that has not sourced ``session.env`` (a
    non-interactive SSH command) then got that wrong path. It is refused instead, naming both paths
    tried (reviewer ruling X2/X3).
    """
    configured = os.environ.get(RELEASE_ROOT_ENV, "").strip()
    if configured:
        return Path(configured)
    checkout = Path(__file__).resolve().parents[2]
    if (checkout / "pyproject.toml").is_file():
        return checkout
    raise ReleaseRootNotFoundError(
        f"RELEASE_ROOT_NOT_FOUND: tried {RELEASE_ROOT_ENV} (unset) and {checkout} (no pyproject.toml); "
        f"source environment/nvidia/session.env (guide C4) or set {RELEASE_ROOT_ENV}"
    )


def pinned_installed_vllm_files() -> dict[str, str]:
    """Expected SHA-256 of the 24 installed vllm files: the 22 unpatched shipped files at their
    manifest digest and the two patched files at their pinned digest.

    Read when called (never at import: the installed package must import anywhere), from the
    source manifest under :func:`release_root`. A manifest that cannot be read raises
    :class:`VllmSourceManifestMissingError` naming the path and the variable.
    """
    try:
        manifest_path = release_root() / PINNED_UPSTREAM_VLLM_RELPATH / "manifest.json"
    except ReleaseRootNotFoundError as exc:
        raise VllmSourceManifestMissingError(
            f"vLLM source manifest {PINNED_UPSTREAM_VLLM_RELPATH}/manifest.json not readable: {exc}"
        ) from exc
    try:
        files = json.loads(manifest_path.read_text(encoding="utf-8"))["files"]
        digests = {f["path"]: f["sha256"] for f in files if f["path"].startswith("vllm/")}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise VllmSourceManifestMissingError(
            f"vLLM source manifest not readable at {manifest_path} "
            f"({RELEASE_ROOT_ENV}={os.environ.get(RELEASE_ROOT_ENV)!r}): {type(exc).__name__}"
        ) from exc
    digests.update(PINNED_VLLM_PATCHED_FILE_SHA256)
    return digests

# Files of the installed vllm package that define the five serving flags, with their SHA-256 in
# the pinned image (read in the image on 2026-11-16). They are not among the 24 shipped files;
# the build pins them by digest and checks that the definitions are present.
PINNED_VLLM_FLAG_DEFINITION_FILES: dict[str, str] = {
    "vllm/engine/arg_utils.py": "3b3ffa6b403d34188c6d2fe7a2dc36debcee7402a17fc6a6145e885130f3dacd",
    "vllm/entrypoints/openai/cli_args.py": (
        "c0deeb051627e1eb54d0b4bb00cf0f751d55729c3ff41377cef58d9c48d9d129"
    ),
}

REQUIRED_RELEASE_SOURCE_FILES: tuple[str, ...] = (
    "pyproject.toml",
    "uv.lock",
    "README.md",
    "analysis/__init__.py",
    "analysis/main/__init__.py",
    "analysis/main/evaluate.py",
    "analysis/main/length_model.py",
    "analysis/main/probability_scores.py",
    "analysis/main/queue_models.py",
    "analysis/main/service_model.py",
    "analysis/main/uncertainty.py",
    "src/paper1/__init__.py",
    "src/paper1/arrow_schemas.py",
    "src/paper1/artifacts.py",
    "src/paper1/backends/__init__.py",
    "src/paper1/backends/base.py",
    "src/paper1/backends/openai_stream.py",
    "src/paper1/budget_writer.py",
    "src/paper1/cli.py",
    "src/paper1/e0.py",
    "src/paper1/engine_event_artifacts.py",
    "src/paper1/engine_event_commands.py",
    "src/paper1/engine_event_runtime.py",
    "src/paper1/engine_event_smoke.py",
    "src/paper1/engine_event_source.py",
    "src/paper1/engine_event_validation.py",
    "src/paper1/engine_event_workers.py",
    "src/paper1/engine_event_workload.py",
    "src/paper1/engine_overhead_aggregate.py",
    "src/paper1/engine_overhead_analysis.py",
    "src/paper1/engine_overhead_artifacts.py",
    "src/paper1/engine_overhead_client_worker.py",
    "src/paper1/engine_overhead_collection.py",
    "src/paper1/engine_overhead_commands.py",
    "src/paper1/engine_overhead_condition_validation.py",
    "src/paper1/engine_overhead_environment.py",
    "src/paper1/engine_overhead_evidence.py",
    "src/paper1/engine_overhead_lifecycle.py",
    "src/paper1/engine_overhead_lifecycle_worker.py",
    "src/paper1/engine_overhead_prepare.py",
    "src/paper1/engine_overhead_reports.py",
    "src/paper1/engine_overhead_server_worker.py",
    "src/paper1/engine_overhead_source.py",
    "src/paper1/engine_overhead_workload.py",
    # release cut for the signed uniform-cap amendment (2026-11-25)
    "src/paper1/generation_evidence.py",
    "src/paper1/json_evidence.py",
    "src/paper1/latency.py",
    "src/paper1/mlx_instrumented_timing_export.py",
    "src/paper1/nvidia_calibration.py",
    "src/paper1/nvidia_campaign.py",
    # release cut for the signed uniform-cap amendment (2026-11-25)
    "src/paper1/nvidia_capacity_cl.py",
    # release cut for the signed uniform-cap amendment (2026-11-25)
    "src/paper1/nvidia_capacity_qualification.py",
    "src/paper1/nvidia_commands.py",
    "src/paper1/nvidia_contract.py",
    "src/paper1/nvidia_evidence.py",
    # release cut for the signed uniform-cap amendment (2026-11-25)
    "src/paper1/nvidia_feasibility.py",
    "src/paper1/nvidia_qualification.py",
    "src/paper1/nvidia_raw_evidence.py",
    "src/paper1/nvidia_rehearsal.py",
    "src/paper1/nvidia_release.py",
    # INTERIM (Q9) 2026-12-09, batch plan Q43 finding 1: the replacement rule module (6ffbb1e)
    "src/paper1/nvidia_replacement.py",
    "src/paper1/nvidia_runtime.py",
    # INTERIM (Q9) 2026-12-09, batch plan Q43 finding 1: imported by tracked modules, was untracked
    "src/paper1/nvidia_spool.py",
    # release cut for the signed uniform-cap amendment (2026-11-25)
    "src/paper1/nvidia_timing_prior.py",
    "src/paper1/nvidia_workload.py",
    "src/paper1/pilot.py",
    "src/paper1/pilot_config.py",
    "src/paper1/pilot_report.py",
    "src/paper1/pilot_validation.py",
    "src/paper1/pilot_workload.py",
    "src/paper1/protocol.py",
    "src/paper1/readiness.py",
    "src/paper1/records.py",
    "src/paper1/runner.py",
    "src/paper1/storage.py",
    "src/paper1/telemetry.py",
    "src/paper1/tokenization.py",
    "src/paper1/vllm_admission.py",
    "src/paper1/workload.py",
    "configs/nvidia-campaign-v1.toml",
    "configs/nvidia-campaign-v2-dev.toml",
    "configs/nvidia-campaign-v2-final.toml",
    "configs/nvidia-campaign-v2-main.toml",
    "configs/nvidia-campaign-v2-pilot.toml",
    "configs/nvidia-campaign-v3-dev.toml",
    "configs/nvidia-campaign-v3-final.toml",
    "configs/nvidia-campaign-v3-main.toml",
    "configs/nvidia-campaign-v3-pilot.toml",
    # Campaign v4 (schema 1.3.0), P5 of the release / pod reading: tracked and shipped.
    "configs/nvidia-campaign-v4-dev-3b.toml",
    # replacement runs of lost OPEN-DEV SELECTION runs (record 1 of 2026-12-07 §6.1 a; batch plan I3)
    "configs/nvidia-campaign-v4-dev-replacement.toml",
    # DR-4 §5 top-up campaign and the signed E3 sizes record (Plan A1 Task 9)
    "configs/nvidia-campaign-v4-dev-topup.toml",
    "configs/nvidia-campaign-v4-dev.toml",
    "configs/nvidia-campaign-v4-e3-final-sizes.json",
    "configs/nvidia-campaign-v4-final.toml",
    "configs/nvidia-campaign-v4-main.toml",
    "configs/nvidia-campaign-v4-pilot.toml",
    "experiments/patches/vllm-0.25.0-admission.patch",
    "environment/nvidia/Dockerfile",
    "environment/nvidia/OPERATOR_HANDOFF.md",
    "environment/nvidia/build-release.sh",
    "environment/nvidia/entrypoint.sh",
    "environment/nvidia/prepare-operator-inputs.py",
    "environment/nvidia/session.env",
    # Release assets v2 manifest: also bound by the workload_assets_v2 block; tracked here so every
    # repo/bundle copy carries it. INTERIM (Q9) re-point to the I6 tree (batch plan I6, 8901d74), not for any
    # image; G1 redoes it officially and keeps one tree in environment/nvidia.
    "environment/nvidia/release-assets-v2-i6/manifest.json",
)

FORBIDDEN_SELF_HASH_FILES: frozenset[str] = frozenset(
    {
        "environment/nvidia/release.json",
        "release.json",
        "prepared-assets-receipt.json",
        "assets-receipt.json",
        "release-build-receipt.json",
        "transfer-receipt.json",
    }
)

FORBIDDEN_BUNDLE_PATH_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(^|/)raw(/|$)"),
    re.compile(r"(^|/)history(/|$)"),
    re.compile(r"(^|/)sealed-final(/|$)"),
    re.compile(r"(^|/)campaigns(/|$)"),
    re.compile(r"\.(safetensors|bin|pt|gguf)$", re.IGNORECASE),
    re.compile(r"(^|/)(id_rsa|id_ed25519|authorized_keys)[^/]*$", re.IGNORECASE),
    re.compile(r"\.(pem|key)$", re.IGNORECASE),
    re.compile(r"(^|/)\.env(\..+)?$"),
)

_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")

# Release assets v2 (Task 12): the Paper A slice and the v3 asset tree, shipped beside v1.
# INTERIM (Q9) - not for any image: the I6 tree (batch plan I6); G1 redoes the re-point officially.
WORKLOAD_ASSETS_V2_DIR = "environment/nvidia/release-assets-v2-i6"
WORKLOAD_ASSETS_V2_MANIFEST = f"{WORKLOAD_ASSETS_V2_DIR}/manifest.json"
WORKLOAD_ASSETS_V2_PLACEHOLDER_SCHEMA = "2.1.0-placeholder"
WORKLOAD_ASSETS_V2_AWAITING = "AWAITING_SLICE"
WORKLOAD_ASSETS_V2_BUILT = "ASSETS_BUILT"
# Keys of the ``phase_campaigns_v3`` sibling block (ruling R20: the v2 ``phase_campaigns`` key set
# stays exactly PILOT / DEVELOPMENT / FINAL).
V3_PHASE_CAMPAIGNS: tuple[tuple[str, str], ...] = (
    ("PILOT", "nvidia-campaign-v3-pilot"),
    ("DEVELOPMENT", "nvidia-campaign-v3-dev"),
    ("FINAL", "nvidia-campaign-v3-final"),
    ("FULL_STUDY", "nvidia-campaign-v3-main"),
)
# Campaign v4: the ``phase_campaigns_v4`` sibling block is keyed by campaign id (v4 has two
# DEVELOPMENT campaigns, so the phase-keyed shape of v3 does not fit).
V4_RELEASE_CAMPAIGNS: tuple[str, ...] = (
    "nvidia-campaign-v4-dev",
    "nvidia-campaign-v4-dev-3b",
    "nvidia-campaign-v4-dev-replacement",  # record 1 of 2026-12-07 §6.1 (a) replacements (batch plan I3)
    "nvidia-campaign-v4-dev-topup",  # DR-4 §5 top-up (Plan A1 Task 9)
    "nvidia-campaign-v4-final",
    "nvidia-campaign-v4-main",
    "nvidia-campaign-v4-pilot",
)
WORKLOAD_ASSETS_V4_MANIFEST_SCHEMA = "2.2.0"
_IMAGE_DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(sk-[A-Za-z0-9_\-]{12,})"),
    re.compile(r"(hf_[A-Za-z0-9]{12,})"),
    re.compile(r"(?i)(authorization\s*:\s*bearer\s+)(\S+)"),
    re.compile(r"(?i)((?:api[_-]?key|token|secret|password|passwd|hf_token|openai_api_key)\s*[=:]\s*)([^\s,;\"']+)"),
    re.compile(r"(https?://[^/\s:@]+:)([^@\s/]+)(@)"),
)


class AssetStatus(StrEnum):
    TOKENIZER_ONLY = "TOKENIZER_ONLY"
    FULL_WEIGHTS_READY = "FULL_WEIGHTS_READY"
    IMAGE_BUILT = "IMAGE_BUILT"
    GPU_QUALIFIED = "GPU_QUALIFIED"
    FAILED = "FAILED"


@dataclass(frozen=True)
class AssetFileDescriptor:
    filename: str
    sha256: str
    size_bytes: int


@dataclass(frozen=True)
class ModelAssetDescriptor:
    model_key: str
    role: str
    repo_id: str
    revision: str
    local_tokenizer_dir: str
    required_metadata_files: dict[str, AssetFileDescriptor]
    required_weight_files: tuple[str, ...]
    weight_file_digests: dict[str, str] = field(default_factory=dict)


PINNED_MODEL_ASSET_DESCRIPTORS: dict[str, ModelAssetDescriptor] = {
    "main7b": ModelAssetDescriptor(
        model_key="main7b",
        role="primary",
        repo_id="Qwen/Qwen2.5-7B-Instruct",
        revision="a09a35458c702b33eeacc393d103063234e8bc28",
        local_tokenizer_dir="inputs/upstream/qwen2.5-7b-instruct-a09a3545-tokenizer",
        required_metadata_files={
            "LICENSE": AssetFileDescriptor(
                filename="LICENSE",
                sha256="832dd9e00a68dd83b3c3fb9f5588dad7dcf337a0db50f7d9483f310cd292e92e",
                size_bytes=11343,
            ),
            "REVISION": AssetFileDescriptor(
                filename="REVISION",
                sha256="0ea063ddef3204a922d1b540c91f02e2fe28ca711ea9d26b2a2fb2874fb07a76",
                size_bytes=41,
            ),
            "config.json": AssetFileDescriptor(
                filename="config.json",
                sha256="7463bb0ea78315365e6c6b74de4e73bbcc8359dfb0c5a737584e077d42c0b03c",
                size_bytes=663,
            ),
            "generation_config.json": AssetFileDescriptor(
                filename="generation_config.json",
                sha256="3a8f9087e486054c8a4a08dae2e5a3ba62e23da212b5b8c08bc42cb983c3459f",
                size_bytes=243,
            ),
            "merges.txt": AssetFileDescriptor(
                filename="merges.txt",
                sha256="599bab54075088774b1733fde865d5bd747cbcc7a547c5bc12610e874e26f5e3",
                size_bytes=1671839,
            ),
            "tokenizer.json": AssetFileDescriptor(
                filename="tokenizer.json",
                sha256="c0382117ea329cdf097041132f6d735924b697924d6f6fc3945713e96ce87539",
                size_bytes=7031645,
            ),
            "tokenizer_config.json": AssetFileDescriptor(
                filename="tokenizer_config.json",
                sha256="5b5d4f65d0acd3b2d56a35b56d374a36cbc1c8fa5cf3b3febbbfabf22f359583",
                size_bytes=7305,
            ),
            "vocab.json": AssetFileDescriptor(
                filename="vocab.json",
                sha256="ca10d7e9fb3ed18575dd1e277a2579c16d108e32f27439684afa0e10b1440910",
                size_bytes=2776833,
            ),
        },
        required_weight_files=(
            "model.safetensors.index.json",
            "model-00001-of-00004.safetensors",
            "model-00002-of-00004.safetensors",
            "model-00003-of-00004.safetensors",
            "model-00004-of-00004.safetensors",
        ),
    ),
    "external3b": ModelAssetDescriptor(
        model_key="external3b",
        role="secondary",
        repo_id="Qwen/Qwen2.5-3B-Instruct",
        revision="aa8e72537993ba99e69dfaafa59ed015b17504d1",
        local_tokenizer_dir="inputs/upstream/qwen2.5-3b-instruct-aa8e7253-tokenizer",
        required_metadata_files={
            "LICENSE": AssetFileDescriptor(
                filename="LICENSE",
                sha256="ef52482bb785733093dc9a2e8edd8e764c77d12d8e9d8f10a80c9b547d32d0f9",
                size_bytes=7388,
            ),
            "REVISION": AssetFileDescriptor(
                filename="REVISION",
                sha256="702c40b80a5694beb1133a629ea4f546e9c05e439e9b6a8a76261dab65eadec7",
                size_bytes=41,
            ),
            "config.json": AssetFileDescriptor(
                filename="config.json",
                sha256="eed00b17e22553979d090fa492e587e92885e328914c8e0b0b78f0a0d3576b3b",
                size_bytes=661,
            ),
            "generation_config.json": AssetFileDescriptor(
                filename="generation_config.json",
                sha256="ea35dfb6fc5051b01114f9b995820d55dab01ed33ee490f6378b442af82c09f9",
                size_bytes=242,
            ),
            "merges.txt": AssetFileDescriptor(
                filename="merges.txt",
                sha256="599bab54075088774b1733fde865d5bd747cbcc7a547c5bc12610e874e26f5e3",
                size_bytes=1671839,
            ),
            "tokenizer.json": AssetFileDescriptor(
                filename="tokenizer.json",
                sha256="c0382117ea329cdf097041132f6d735924b697924d6f6fc3945713e96ce87539",
                size_bytes=7031645,
            ),
            "tokenizer_config.json": AssetFileDescriptor(
                filename="tokenizer_config.json",
                sha256="5b5d4f65d0acd3b2d56a35b56d374a36cbc1c8fa5cf3b3febbbfabf22f359583",
                size_bytes=7305,
            ),
            "vocab.json": AssetFileDescriptor(
                filename="vocab.json",
                sha256="ca10d7e9fb3ed18575dd1e277a2579c16d108e32f27439684afa0e10b1440910",
                size_bytes=2776833,
            ),
        },
        required_weight_files=(
            "model.safetensors.index.json",
            "model-00001-of-00002.safetensors",
            "model-00002-of-00002.safetensors",
        ),
    ),
}


@dataclass(frozen=True)
class ModelVerificationReport:
    model_key: str
    repo_id: str
    expected_revision: str
    observed_revision: str | None
    asset_dir: str
    status: str
    verified: bool
    full_weights_ready: bool
    execution_ready: bool
    missing_files: tuple[str, ...]
    missing_metadata_files: tuple[str, ...]
    missing_weight_files: tuple[str, ...]
    mismatched_files: tuple[str, ...]
    observed_metadata_digests: dict[str, str]
    observed_weight_digests: dict[str, str]
    errors: tuple[str, ...]


@dataclass(frozen=True)
class AssetPreparationResult:
    verified: bool
    status: str
    full_weights_ready: bool
    execution_ready: bool
    offline_enforced: bool
    local_files_only: bool
    release_descriptor_sha256: str
    asset_root: str
    receipt_path: str | None
    models: dict[str, ModelVerificationReport]
    missing_files: tuple[str, ...]
    mismatched_files: tuple[str, ...]
    errors: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": "paper1-nvidia-assets-receipt-v2",
            "verified": self.verified,
            "status": self.status,
            "full_weights_ready": self.full_weights_ready,
            "execution_ready": self.execution_ready,
            "offline_enforced": self.offline_enforced,
            "local_files_only": self.local_files_only,
            "release_descriptor_sha256": self.release_descriptor_sha256,
            "asset_root": self.asset_root,
            "receipt_path": self.receipt_path,
            "models": {k: asdict(v) for k, v in self.models.items()},
            "missing_files": list(self.missing_files),
            "mismatched_files": list(self.mismatched_files),
            "errors": list(self.errors),
        }


@dataclass(frozen=True)
class ReleaseCheckReport:
    descriptor_verified: bool
    release_ready: bool
    schema_version: str
    release_descriptor_sha256: str
    build_code_sha256: str
    built_image_digest_status: str
    qualification_status: str
    verified_file_count: int
    missing_files: tuple[str, ...]
    mismatched_files: tuple[str, ...]
    pending_gates: tuple[str, ...]
    errors: tuple[str, ...]
    # ABSENT (no workload_assets_v2 block), AWAITING_SLICE (placeholder manifest),
    # ASSETS_BUILT (schema 2.1.0 manifest) or INVALID.
    workload_assets_v2_status: str = "ABSENT"
    # Final review I3: true only for a verified descriptor whose release-assets-v2 tree is
    # ASSETS_BUILT and whose build receipt binds the tokenizer recount (recount_manifest_sha256
    # and recount_image_id equal to built_image_id). Plain release_ready is unchanged for v2 use.
    v3_release_ready: bool = False
    # The build receipt records successful by-digest pulls of the base image and the uv image
    # for the digests this release pins (G2, 2026-11-16); required by v3_release_ready.
    digest_pulls_recorded: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class AuthorizationCheck:
    authorized: bool
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class VersionCompatibilityResult:
    version_compatibility_verified: bool
    evidence_sha256: str
    errors: tuple[str, ...]


@dataclass(frozen=True)
class RuntimeEvidence:
    os_name: str
    arch: str
    python_version: str
    captured_on_gpu_host: bool
    gpu_health_checked: bool
    gpu_count: int = 0
    driver_version: str = ""
    gpu_name: str = ""
    gpu_uuid: str = ""
    gpu_total_memory_mib: int = 0
    mig_mode: str = ""
    vllm_cli_help_sha256: str = ""
    effective_serving_config_sha256: str = ""
    foreign_gpu_pids: tuple[int, ...] = ()
    observed_model_revisions: dict[str, str] | None = None
    gpu_temperature_c: float | None = None


@dataclass(frozen=True)
class SessionInstructions:
    campaign_id: str
    env_file_contents: str
    preflight_command: str
    rsync_pull_command: str


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def compute_build_code_sha256(file_digests: Mapping[str, str]) -> str:
    canonical = "\n".join(
        f"{relpath}:{digest}" for relpath, digest in sorted(file_digests.items())
    )
    return _sha256_bytes(canonical.encode("utf-8"))


def compute_repo_source_file_digests(
    repo_root: Path,
    relpaths: Sequence[str] = REQUIRED_RELEASE_SOURCE_FILES,
) -> dict[str, str]:
    digests: dict[str, str] = {}
    for relpath in relpaths:
        target = repo_root / relpath
        if not target.is_file():
            raise FileNotFoundError(f"Missing required release source file: {target}")
        digests[relpath] = _sha256_file(target)
    return digests


def _parse_model_descriptors_from_release(
    release_payload: Mapping[str, Any],
) -> tuple[dict[str, ModelAssetDescriptor], list[str]]:
    errors: list[str] = []
    raw_models = release_payload.get("models")
    if not isinstance(raw_models, Mapping) or not raw_models:
        return {}, ["MISSING_MODELS_SECTION"]

    resolved: dict[str, ModelAssetDescriptor] = {}
    for raw_key, raw_entry in raw_models.items():
        if not isinstance(raw_entry, Mapping):
            errors.append(f"INVALID_MODEL_DESCRIPTOR:{raw_key}")
            continue
        canonical_key = MODEL_ROLE_ALIASES.get(
            str(raw_entry.get("model_key") or raw_key),
            MODEL_ROLE_ALIASES.get(str(raw_entry.get("repo_id", "")), str(raw_key)),
        )
        pinned = PINNED_MODEL_ASSET_DESCRIPTORS.get(canonical_key)
        if pinned is None:
            errors.append(f"UNKNOWN_MODEL_KEY:{raw_key}")
            continue
        repo_id = str(raw_entry.get("repo_id", pinned.repo_id))
        revision = str(raw_entry.get("revision", ""))
        if repo_id != pinned.repo_id:
            errors.append(f"MODEL_REPO_ID_MISMATCH:{canonical_key}:{repo_id}")
        if revision != pinned.revision:
            errors.append(f"MODEL_REVISION_MISMATCH:{canonical_key}:{revision}")

        meta_files = dict(pinned.required_metadata_files)
        raw_meta = raw_entry.get("required_metadata_files")
        if isinstance(raw_meta, Mapping):
            for fname, fdesc in raw_meta.items():
                if not isinstance(fdesc, Mapping):
                    errors.append(f"INVALID_METADATA_FILE_DESC:{canonical_key}:{fname}")
                    continue
                f_sha = str(fdesc.get("sha256", ""))
                f_size = int(fdesc.get("size_bytes", -1))
                if fname in pinned.required_metadata_files:
                    p_desc = pinned.required_metadata_files[fname]
                    if f_sha != p_desc.sha256 or f_size != p_desc.size_bytes:
                        errors.append(
                            f"PINNED_METADATA_DIGEST_MISMATCH:{canonical_key}:{fname}"
                        )
                meta_files[str(fname)] = AssetFileDescriptor(
                    filename=str(fname),
                    sha256=f_sha,
                    size_bytes=f_size,
                )

        raw_weights = raw_entry.get("required_weight_files")
        if isinstance(raw_weights, list) and raw_weights:
            weight_files = tuple(str(x) for x in raw_weights)
            if set(weight_files) != set(pinned.required_weight_files):
                errors.append(f"PINNED_WEIGHT_FILE_SET_MISMATCH:{canonical_key}")
        else:
            weight_files = pinned.required_weight_files

        raw_weight_digests = raw_entry.get("weight_file_digests")
        weight_digests: dict[str, str] = {}
        if raw_weight_digests is not None and not isinstance(raw_weight_digests, Mapping):
            errors.append(f"INVALID_WEIGHT_FILE_DIGESTS:{canonical_key}")
        elif isinstance(raw_weight_digests, Mapping):
            for wname, wsha in raw_weight_digests.items():
                if (
                    not isinstance(wname, str)
                    or not isinstance(wsha, str)
                    or not _HEX64_RE.match(wsha)
                ):
                    errors.append(f"INVALID_WEIGHT_FILE_DIGEST:{canonical_key}:{wname}")
                    continue
                weight_digests[str(wname)] = str(wsha)

        resolved[canonical_key] = ModelAssetDescriptor(
            model_key=canonical_key,
            role=pinned.role,
            repo_id=repo_id,
            revision=revision,
            local_tokenizer_dir=str(
                raw_entry.get("local_tokenizer_dir", pinned.local_tokenizer_dir)
            ),
            required_metadata_files=meta_files,
            required_weight_files=weight_files,
            weight_file_digests=weight_digests,
        )

    for required_key in ("main7b", "external3b"):
        if required_key not in resolved:
            errors.append(f"MISSING_REQUIRED_MODEL:{required_key}")

    return resolved, errors


def _inspect_safetensors_file(path: Path) -> tuple[bool, set[str], int]:
    try:
        if path.is_symlink():
            return False, set(), 0
        size = path.stat().st_size
        if size <= 8:
            return False, set(), 0
        with path.open("rb") as fh:
            header_bytes = fh.read(8)
            if len(header_bytes) != 8:
                return False, set(), 0
            header_len = int.from_bytes(header_bytes, byteorder="little", signed=False)
            data_section_len = size - 8 - header_len
            if header_len <= 0 or header_len > min( size - 8, 100 * 1024 * 1024) or data_section_len <= 0:
                return False, set(), 0
            raw_header = fh.read(header_len)
            if len(raw_header) != header_len:
                return False, set(), 0
        header_obj = json.loads(raw_header.decode("utf-8"))
        if not isinstance(header_obj, Mapping) or not header_obj:
            return False, set(), 0
        tensor_keys: set[str] = set()
        total_tensor_bytes = 0
        max_end = 0
        for tname, tmeta in header_obj.items():
            if tname == "__metadata__":
                if not isinstance(tmeta, Mapping):
                    return False, set(), 0
                continue
            if not isinstance(tmeta, Mapping):
                return False, set(), 0
            dtype = tmeta.get("dtype")
            shape = tmeta.get("shape")
            offsets = tmeta.get("data_offsets")
            if not isinstance(dtype, str) or not dtype.strip():
                return False, set(), 0
            if not isinstance(shape, list) or not all(
                isinstance(d, int) and not isinstance(d, bool) and d >= 0 for d in shape
            ):
                return False, set(), 0
            if (
                not isinstance(offsets, list)
                or len(offsets) != 2
                or not all(isinstance(x, int) and not isinstance(x, bool) for x in offsets)
            ):
                return False, set(), 0
            start, end = int(offsets[0]), int(offsets[1])
            if start < 0 or end < start or end > data_section_len:
                return False, set(), 0
            tensor_keys.add(str(tname))
            total_tensor_bytes += end - start
            max_end = max(max_end, end)
        if not tensor_keys or max_end <= 0 or (8 + header_len + max_end) != size:
            return False, set(), 0
        return True, tensor_keys, total_tensor_bytes
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return False, set(), 0


def _validate_safetensors_file(path: Path) -> bool:
    return _inspect_safetensors_file(path)[0]


def _normalize_macos_system_prefix(path: Path) -> Path:
    raw = os.path.abspath(path) if ".." not in Path(path).parts else str(path)
    if sys.platform == "darwin":
        for prefix in ("/var/", "/tmp/", "/etc/"):
            if raw.startswith(prefix):
                return Path("/private" + raw)
        if raw in {"/var", "/tmp", "/etc"}:
            return Path("/private" + raw)
    return Path(raw)


def _has_symlink_in_path(path: Path) -> bool:
    cur = _normalize_macos_system_prefix(path)
    if os.path.islink(cur):
        return True
    for parent in cur.parents:
        if os.path.islink(parent):
            return True
    return False


def _atomic_write_no_replace(target: Path, data: bytes) -> None:
    if _has_symlink_in_path(target) or os.path.lexists(target):
        raise FileExistsError(target)
    norm_target = _normalize_macos_system_prefix(target)
    norm_target.parent.mkdir(parents=True, exist_ok=True)
    if _has_symlink_in_path(norm_target.parent):
        raise OSError("Refusing to traverse symlink parent; no-follow required")
    parent_fd = os.open(
        norm_target.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    )
    temp_path: Path | None = None
    try:
        fd, raw_tmp = tempfile.mkstemp(
            prefix=f".{norm_target.name}.staging-",
            dir=norm_target.parent,
        )
        temp_path = Path(raw_tmp)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.fsync(parent_fd)
        _rename_no_replace(temp_path, norm_target)
        temp_path = None
        os.fsync(parent_fd)
    finally:
        if temp_path is not None and os.path.lexists(temp_path):
            try:
                temp_path.unlink()
            except OSError:
                pass
        os.close(parent_fd)


def verify_model_asset_directory(
    model_dir: Path,
    descriptor: ModelAssetDescriptor,
    *,
    require_full_weights: bool = True,
    allow_tokenizer_only: bool = False,
) -> ModelVerificationReport:
    missing_metadata: list[str] = []
    missing_weights: list[str] = []
    mismatched: list[str] = []
    errors: list[str] = []
    observed_metadata_digests: dict[str, str] = {}
    observed_weight_digests: dict[str, str] = {}
    observed_revision: str | None = None

    if os.path.islink(model_dir):
        missing_metadata = sorted(descriptor.required_metadata_files.keys())
        missing_weights = list(descriptor.required_weight_files)
        return ModelVerificationReport(
            model_key=descriptor.model_key,
            repo_id=descriptor.repo_id,
            expected_revision=descriptor.revision,
            observed_revision=None,
            asset_dir=str(model_dir),
            status=AssetStatus.FAILED.value,
            verified=False,
            full_weights_ready=False,
            execution_ready=False,
            missing_files=tuple(missing_metadata + missing_weights),
            missing_metadata_files=tuple(missing_metadata),
            missing_weight_files=tuple(missing_weights),
            mismatched_files=(),
            observed_metadata_digests={},
            observed_weight_digests={},
            errors=(f"SYMLINK_MODEL_DIR:{descriptor.model_key}",),
        )

    if not model_dir.exists() or not model_dir.is_dir():
        missing_metadata = sorted(descriptor.required_metadata_files.keys())
        missing_weights = list(descriptor.required_weight_files)
        missing_all = tuple(missing_metadata + missing_weights)
        return ModelVerificationReport(
            model_key=descriptor.model_key,
            repo_id=descriptor.repo_id,
            expected_revision=descriptor.revision,
            observed_revision=None,
            asset_dir=str(model_dir),
            status=AssetStatus.FAILED.value,
            verified=False,
            full_weights_ready=False,
            execution_ready=False,
            missing_files=missing_all,
            missing_metadata_files=tuple(missing_metadata),
            missing_weight_files=tuple(missing_weights),
            mismatched_files=(),
            observed_metadata_digests={},
            observed_weight_digests={},
            errors=(f"MODEL_DIR_MISSING:{descriptor.model_key}",),
        )

    try:
        entries = list(model_dir.iterdir())
    except OSError:
        entries = []

    if not entries:
        missing_metadata = sorted(descriptor.required_metadata_files.keys())
        missing_weights = list(descriptor.required_weight_files)
        missing_all = tuple(missing_metadata + missing_weights)
        return ModelVerificationReport(
            model_key=descriptor.model_key,
            repo_id=descriptor.repo_id,
            expected_revision=descriptor.revision,
            observed_revision=None,
            asset_dir=str(model_dir),
            status=AssetStatus.FAILED.value,
            verified=False,
            full_weights_ready=False,
            execution_ready=False,
            missing_files=missing_all,
            missing_metadata_files=tuple(missing_metadata),
            missing_weight_files=tuple(missing_weights),
            mismatched_files=(),
            observed_metadata_digests={},
            observed_weight_digests={},
            errors=(f"MODEL_DIR_EMPTY:{descriptor.model_key}",),
        )

    for fname, fdesc in sorted(descriptor.required_metadata_files.items()):
        fpath = model_dir / fname
        if os.path.islink(fpath):
            mismatched.append(fname)
            errors.append(f"SYMLINK_METADATA_FILE:{descriptor.model_key}:{fname}")
            continue
        if not fpath.is_file():
            missing_metadata.append(fname)
            errors.append(f"MISSING_METADATA_FILE:{descriptor.model_key}:{fname}")
            continue

        if fname == "REVISION":
            try:
                observed_revision = fpath.read_text(encoding="utf-8").strip()
            except OSError:
                observed_revision = ""
            if observed_revision != descriptor.revision:
                mismatched.append(fname)
                errors.append(
                    f"REVISION_MISMATCH:{descriptor.model_key}:expected={descriptor.revision}:observed={observed_revision}"
                )

        actual_sha = _sha256_file(fpath)
        actual_size = fpath.stat().st_size
        observed_metadata_digests[fname] = actual_sha
        if actual_sha != fdesc.sha256 or (fdesc.size_bytes >= 0 and actual_size != fdesc.size_bytes):
            if fname not in mismatched:
                mismatched.append(fname)
            errors.append(
                f"METADATA_SHA256_MISMATCH:{descriptor.model_key}:{fname}:expected={fdesc.sha256}:observed={actual_sha}"
            )

    expected_shards = [
        w for w in descriptor.required_weight_files if w != "model.safetensors.index.json"
    ]
    expected_tensors_by_shard: dict[str, set[str]] = {}
    expected_total_size: int | None = None
    index_path = model_dir / "model.safetensors.index.json"
    if "model.safetensors.index.json" in descriptor.required_weight_files:
        if os.path.islink(index_path):
            mismatched.append("model.safetensors.index.json")
            errors.append(f"SYMLINK_WEIGHT_FILE:{descriptor.model_key}:model.safetensors.index.json")
        elif not index_path.is_file():
            missing_weights.append("model.safetensors.index.json")
        else:
            try:
                idx_payload = json.loads(index_path.read_text(encoding="utf-8"))
                weight_map = idx_payload.get("weight_map") if isinstance(idx_payload, Mapping) else None
                idx_meta = idx_payload.get("metadata") if isinstance(idx_payload, Mapping) else None
                if isinstance(idx_meta, Mapping):
                    raw_tot = idx_meta.get("total_size")
                    if isinstance(raw_tot, int) and not isinstance(raw_tot, bool) and raw_tot > 0:
                        expected_total_size = raw_tot
                if not isinstance(weight_map, Mapping) or not weight_map:
                    mismatched.append("model.safetensors.index.json")
                    errors.append(f"INVALID_WEIGHT_INDEX:{descriptor.model_key}")
                else:
                    for tkey, sname in weight_map.items():
                        if isinstance(tkey, str) and isinstance(sname, str):
                            expected_tensors_by_shard.setdefault(sname, set()).add(tkey)
                    referenced_shards = set(expected_tensors_by_shard.keys())
                    for req_shard in expected_shards:
                        if req_shard not in referenced_shards:
                            mismatched.append("model.safetensors.index.json")
                            errors.append(
                                f"WEIGHT_INDEX_MISSING_SHARD_REF:{descriptor.model_key}:{req_shard}"
                            )
                            break
                    for ref_shard in sorted(referenced_shards):
                        if ref_shard not in expected_shards:
                            expected_shards.append(ref_shard)
                    observed_weight_digests["model.safetensors.index.json"] = _sha256_file(index_path)
                    expected_idx_sha = descriptor.weight_file_digests.get("model.safetensors.index.json")
                    if not isinstance(expected_idx_sha, str) or not _HEX64_RE.match(expected_idx_sha):
                        if "model.safetensors.index.json" not in mismatched:
                            mismatched.append("model.safetensors.index.json")
                        errors.append(
                            f"MISSING_PINNED_WEIGHT_DIGEST:{descriptor.model_key}:model.safetensors.index.json"
                        )
                    elif observed_weight_digests["model.safetensors.index.json"] != expected_idx_sha:
                        if "model.safetensors.index.json" not in mismatched:
                            mismatched.append("model.safetensors.index.json")
                        errors.append(
                            f"WEIGHT_SHA256_MISMATCH:{descriptor.model_key}:model.safetensors.index.json"
                        )
            except (OSError, json.JSONDecodeError, UnicodeDecodeError):
                mismatched.append("model.safetensors.index.json")
                errors.append(f"INVALID_WEIGHT_INDEX_JSON:{descriptor.model_key}")

    observed_total_tensor_bytes = 0
    invalid_shard_structure = False
    for shard_name in expected_shards:
        shard_path = model_dir / shard_name
        if os.path.islink(shard_path):
            mismatched.append(shard_name)
            errors.append(f"SYMLINK_WEIGHT_FILE:{descriptor.model_key}:{shard_name}")
            invalid_shard_structure = True
            continue
        if not shard_path.is_file():
            missing_weights.append(shard_name)
            continue
        ok_st, shard_tensors, shard_tensor_bytes = _inspect_safetensors_file(shard_path)
        if not ok_st:
            mismatched.append(shard_name)
            errors.append(f"INVALID_SAFETENSORS_SHARD:{descriptor.model_key}:{shard_name}")
            invalid_shard_structure = True
            continue
        if expected_tensors_by_shard and shard_tensors != expected_tensors_by_shard.get(shard_name, set()):
            mismatched.append(shard_name)
            errors.append(f"SHARD_WEIGHT_MAP_KEYS_MISMATCH:{descriptor.model_key}:{shard_name}")
            invalid_shard_structure = True
            continue
        observed_total_tensor_bytes += shard_tensor_bytes
        shard_sha = _sha256_file(shard_path)
        observed_weight_digests[shard_name] = shard_sha
        expected_shard_sha = descriptor.weight_file_digests.get(shard_name)
        if not isinstance(expected_shard_sha, str) or not _HEX64_RE.match(expected_shard_sha):
            if shard_name not in mismatched:
                mismatched.append(shard_name)
            errors.append(f"MISSING_PINNED_WEIGHT_DIGEST:{descriptor.model_key}:{shard_name}")
        elif shard_sha != expected_shard_sha:
            if shard_name not in mismatched:
                mismatched.append(shard_name)
            errors.append(
                f"WEIGHT_SHA256_MISMATCH:{descriptor.model_key}:{shard_name}:expected={expected_shard_sha}:observed={shard_sha}"
            )

    if (
        not missing_weights
        and not invalid_shard_structure
        and expected_total_size is not None
        and observed_total_tensor_bytes != expected_total_size
    ):
        if "model.safetensors.index.json" not in mismatched:
            mismatched.append("model.safetensors.index.json")
        errors.append(
            f"WEIGHT_INDEX_TOTAL_SIZE_MISMATCH:{descriptor.model_key}:expected={expected_total_size}:observed={observed_total_tensor_bytes}"
        )

    if missing_metadata or mismatched:
        if require_full_weights:
            for w in descriptor.required_weight_files:
                w_sha = descriptor.weight_file_digests.get(w)
                if not isinstance(w_sha, str) or not _HEX64_RE.match(w_sha):
                    err_code = f"MISSING_PINNED_WEIGHT_DIGEST:{descriptor.model_key}:{w}"
                    if err_code not in errors:
                        errors.append(err_code)
        all_missing = list(missing_metadata)
        if require_full_weights or not allow_tokenizer_only:
            for w in missing_weights:
                if w not in all_missing:
                    all_missing.append(w)
        return ModelVerificationReport(
            model_key=descriptor.model_key,
            repo_id=descriptor.repo_id,
            expected_revision=descriptor.revision,
            observed_revision=observed_revision,
            asset_dir=str(model_dir),
            status=AssetStatus.FAILED.value,
            verified=False,
            full_weights_ready=False,
            execution_ready=False,
            missing_files=tuple(all_missing),
            missing_metadata_files=tuple(missing_metadata),
            missing_weight_files=tuple(missing_weights),
            mismatched_files=tuple(mismatched),
            observed_metadata_digests=observed_metadata_digests,
            observed_weight_digests=observed_weight_digests,
            errors=tuple(errors),
        )

    if not missing_weights:
        return ModelVerificationReport(
            model_key=descriptor.model_key,
            repo_id=descriptor.repo_id,
            expected_revision=descriptor.revision,
            observed_revision=observed_revision,
            asset_dir=str(model_dir),
            status=AssetStatus.FULL_WEIGHTS_READY.value,
            verified=True,
            full_weights_ready=True,
            execution_ready=True,
            missing_files=(),
            missing_metadata_files=(),
            missing_weight_files=(),
            mismatched_files=(),
            observed_metadata_digests=observed_metadata_digests,
            observed_weight_digests=observed_weight_digests,
            errors=(),
        )

    # All metadata/tokenizer/config/license/revision files verified, but weights missing:
    if require_full_weights or not allow_tokenizer_only:
        weight_errors = list(errors)
        weight_errors.append(f"FULL_WEIGHTS_REQUIRED_BUT_MISSING:{descriptor.model_key}")
        for w in missing_weights:
            weight_errors.append(f"MISSING_WEIGHT_FILE:{descriptor.model_key}:{w}")
        for w in descriptor.required_weight_files:
            w_sha = descriptor.weight_file_digests.get(w)
            if not isinstance(w_sha, str) or not _HEX64_RE.match(w_sha):
                err_code = f"MISSING_PINNED_WEIGHT_DIGEST:{descriptor.model_key}:{w}"
                if err_code not in weight_errors:
                    weight_errors.append(err_code)
        return ModelVerificationReport(
            model_key=descriptor.model_key,
            repo_id=descriptor.repo_id,
            expected_revision=descriptor.revision,
            observed_revision=observed_revision,
            asset_dir=str(model_dir),
            status=AssetStatus.TOKENIZER_ONLY.value,
            verified=False,
            full_weights_ready=False,
            execution_ready=False,
            missing_files=tuple(missing_weights),
            missing_metadata_files=(),
            missing_weight_files=tuple(missing_weights),
            mismatched_files=(),
            observed_metadata_digests=observed_metadata_digests,
            observed_weight_digests=observed_weight_digests,
            errors=tuple(weight_errors),
        )

    return ModelVerificationReport(
        model_key=descriptor.model_key,
        repo_id=descriptor.repo_id,
        expected_revision=descriptor.revision,
        observed_revision=observed_revision,
        asset_dir=str(model_dir),
        status=AssetStatus.TOKENIZER_ONLY.value,
        verified=True,
        full_weights_ready=False,
        execution_ready=False,
        missing_files=(),
        missing_metadata_files=(),
        missing_weight_files=tuple(missing_weights),
        mismatched_files=(),
        observed_metadata_digests=observed_metadata_digests,
        observed_weight_digests=observed_weight_digests,
        errors=(),
    )


def _resolve_local_model_source_dir(
    descriptor: ModelAssetDescriptor,
    *,
    source_root: Path | None,
    hf_cache_dir: Path | None,
) -> Path | None:
    if source_root is not None:
        candidates = [
            source_root / descriptor.model_key,
            source_root / descriptor.role,
            source_root / Path(descriptor.local_tokenizer_dir).name,
            source_root / descriptor.local_tokenizer_dir,
        ]
        for cand in candidates:
            if cand.is_dir():
                return cand
        if (source_root / "config.json").is_file() or (source_root / "tokenizer.json").is_file():
            return source_root

    if hf_cache_dir is not None:
        org_Model = "models--" + descriptor.repo_id.replace("/", "--")
        snap_dir = hf_cache_dir / org_Model / "snapshots" / descriptor.revision
        if snap_dir.is_dir():
            return snap_dir
        alt_snap = hf_cache_dir / "hub" / org_Model / "snapshots" / descriptor.revision
        if alt_snap.is_dir():
            return alt_snap

    return None


def _write_pinned_revision_if_hf_snapshot(
    src_dir: Path,
    stage_model_dir: Path,
    descriptor: ModelAssetDescriptor,
    *,
    hf_cache_dir: Path | None,
) -> None:
    """Write ``REVISION`` (the pinned revision and a newline) for a model staged from an HF cache.

    A Hugging Face cache snapshot never contains ``REVISION``; the snapshot directory name is the
    revision. Only when the source is ``<hf_cache>/.../snapshots/<pinned revision>`` and the staged
    copy has no ``REVISION`` is the file written; an existing file is never overwritten, and the
    file is then verified against the pinned digest like every other file
    (decision 2026-11-20-paper1-v4-preflight-probes-note.md, §7).
    """
    if hf_cache_dir is None or src_dir.name != descriptor.revision or src_dir.parent.name != "snapshots":
        return
    target = stage_model_dir / "REVISION"
    if os.path.lexists(target):
        return
    with target.open("x", encoding="utf-8") as fh:
        fh.write(descriptor.revision + "\n")


def _copy_model_directory_contents(
    src_dir: Path,
    dst_dir: Path,
    *,
    allow_hf_cache_symlinks_under: Path | None = None,
) -> None:
    if _has_symlink_in_path(src_dir) or _has_symlink_in_path(dst_dir):
        raise ValueError(f"SYMLINK_MODEL_PATH_REJECTED:{src_dir}->{dst_dir}")
    if os.path.lexists(dst_dir):
        raise FileExistsError(f"Destination model directory already exists: {dst_dir}")
    dst_dir.mkdir(parents=True, exist_ok=False)
    allowed_cache_root = (
        allow_hf_cache_symlinks_under.resolve(strict=True)
        if allow_hf_cache_symlinks_under is not None
        else None
    )
    for item in sorted(src_dir.iterdir()):
        dst_file = dst_dir / item.name
        if os.path.lexists(dst_file):
            raise FileExistsError(f"Refusing to overwrite model file: {dst_file}")
        if os.path.islink(item):
            if allowed_cache_root is None:
                raise ValueError(f"SYMLINK_IN_MODEL_SOURCE_REJECTED:{item}")
            resolved = item.resolve(strict=True)
            try:
                resolved.relative_to(allowed_cache_root)
            except ValueError as exc:
                raise ValueError(
                    f"HF_CACHE_SYMLINK_ESCAPES_CACHE_ROOT:{item}->{resolved}"
                ) from exc
            if not resolved.is_file():
                raise ValueError(f"HF_CACHE_SYMLINK_NOT_REGULAR_FILE:{item}")
            src_to_read = resolved
        elif item.is_file():
            src_to_read = item
        else:
            continue
        with src_to_read.open("rb") as rfh, dst_file.open("xb") as wfh:
            shutil.copyfileobj(rfh, wfh, length=65536)
            wfh.flush()
            os.fsync(wfh.fileno())


def prepare_release_assets(
    *,
    release_json_path: Path,
    asset_root: Path,
    source_root: Path | None = None,
    hf_cache_dir: Path | None = None,
    require_full_weights: bool = True,
    allow_tokenizer_only: bool = False,
    download_pinned_snapshot: bool = False,
    authorization: Mapping[str, Any] | None = None,
    receipt_out: Path | None = None,
    snapshot_downloader: Callable[[str, str, Path], None] | None = None,
) -> AssetPreparationResult:
    """Verify existing assets or publish new assets and their default receipt together.

    Materialization requires an absent destination and an in-root default receipt.
    Custom receipt locations remain supported for in-place verification only.
    """
    if not download_pinned_snapshot:
        os.environ["TRANSFORMERS_OFFLINE"] = "1"
        os.environ["HF_HUB_OFFLINE"] = "1"

    release_json_path = Path(release_json_path)
    asset_root = Path(asset_root)
    default_receipt_path = (
        Path(receipt_out)
        if receipt_out is not None
        else (asset_root / "prepared-assets-receipt.json")
    )
    legacy_receipt_path = asset_root / "assets-receipt.json"

    paths_to_check = [
        release_json_path,
        asset_root,
        default_receipt_path,
        legacy_receipt_path,
    ]
    if source_root is not None:
        paths_to_check.append(Path(source_root))
    if hf_cache_dir is not None:
        paths_to_check.append(Path(hf_cache_dir))

    if any(_has_symlink_in_path(p) for p in paths_to_check):
        return AssetPreparationResult(
            verified=False,
            status=AssetStatus.FAILED.value,
            full_weights_ready=False,
            execution_ready=False,
            offline_enforced=True,
            local_files_only=True,
            release_descriptor_sha256="",
            asset_root=str(asset_root),
            receipt_path=None,
            models={},
            missing_files=(),
            mismatched_files=(),
            errors=("SYMLINK_PATH_REJECTED",),
        )

    if not release_json_path.is_file():
        return AssetPreparationResult(
            verified=False,
            status=AssetStatus.FAILED.value,
            full_weights_ready=False,
            execution_ready=False,
            offline_enforced=True,
            local_files_only=True,
            release_descriptor_sha256="",
            asset_root=str(asset_root),
            receipt_path=None,
            models={},
            missing_files=(),
            mismatched_files=(),
            errors=("MISSING_RELEASE_DESCRIPTOR",),
        )

    release_sha = _sha256_file(release_json_path)
    try:
        release_payload = json.loads(release_json_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return AssetPreparationResult(
            verified=False,
            status=AssetStatus.FAILED.value,
            full_weights_ready=False,
            execution_ready=False,
            offline_enforced=True,
            local_files_only=True,
            release_descriptor_sha256=release_sha,
            asset_root=str(asset_root),
            receipt_path=None,
            models={},
            missing_files=(),
            mismatched_files=(),
            errors=(f"INVALID_RELEASE_JSON:{exc}",),
        )

    if not isinstance(release_payload, Mapping):
        return AssetPreparationResult(
            verified=False,
            status=AssetStatus.FAILED.value,
            full_weights_ready=False,
            execution_ready=False,
            offline_enforced=True,
            local_files_only=True,
            release_descriptor_sha256=release_sha,
            asset_root=str(asset_root),
            receipt_path=None,
            models={},
            missing_files=(),
            mismatched_files=(),
            errors=("INVALID_RELEASE_PAYLOAD_ROOT_TYPE",),
        )

    if download_pinned_snapshot:
        if authorization is None or not isinstance(authorization, Mapping):
            return AssetPreparationResult(
                verified=False,
                status=AssetStatus.FAILED.value,
                full_weights_ready=False,
                execution_ready=False,
                offline_enforced=True,
                local_files_only=True,
                release_descriptor_sha256=release_sha,
                asset_root=str(asset_root),
                receipt_path=None,
                models={},
                missing_files=(),
                mismatched_files=(),
                errors=("UNAPPROVED_NETWORK_DOWNLOAD_BLOCKED",),
            )
        auth_check = verify_authorization(
            authorization,
            expected_manifest_sha256=release_sha,
            expected_scope="prepare-assets",
        )
        if not auth_check.authorized:
            return AssetPreparationResult(
                verified=False,
                status=AssetStatus.FAILED.value,
                full_weights_ready=False,
                execution_ready=False,
                offline_enforced=True,
                local_files_only=True,
                release_descriptor_sha256=release_sha,
                asset_root=str(asset_root),
                receipt_path=None,
                models={},
                missing_files=(),
                mismatched_files=(),
                errors=("UNAPPROVED_NETWORK_DOWNLOAD_BLOCKED", *auth_check.reasons),
            )

    if os.path.lexists(default_receipt_path) or (
        receipt_out is None and os.path.lexists(legacy_receipt_path)
    ):
        return AssetPreparationResult(
            verified=False,
            status=AssetStatus.FAILED.value,
            full_weights_ready=False,
            execution_ready=False,
            offline_enforced=True,
            local_files_only=True,
            release_descriptor_sha256=release_sha,
            asset_root=str(asset_root),
            receipt_path=None,
            models={},
            missing_files=(),
            mismatched_files=(),
            errors=("EXISTING_RECEIPT_REFUSED_NO_OVERWRITE",),
        )

    descriptors, desc_errors = _parse_model_descriptors_from_release(release_payload)
    if desc_errors:
        return AssetPreparationResult(
            verified=False,
            status=AssetStatus.FAILED.value,
            full_weights_ready=False,
            execution_ready=False,
            offline_enforced=True,
            local_files_only=True,
            release_descriptor_sha256=release_sha,
            asset_root=str(asset_root),
            receipt_path=None,
            models={},
            missing_files=(),
            mismatched_files=(),
            errors=tuple(desc_errors),
        )

    effective_require_full = bool(require_full_weights and not allow_tokenizer_only)
    is_materializing = (
        source_root is not None
        or hf_cache_dir is not None
        or download_pinned_snapshot
    )

    if is_materializing and _normalize_macos_system_prefix(default_receipt_path) != (
        _normalize_macos_system_prefix(asset_root / "prepared-assets-receipt.json")
    ):
        return AssetPreparationResult(
            verified=False,
            status=AssetStatus.FAILED.value,
            full_weights_ready=False,
            execution_ready=False,
            offline_enforced=True,
            local_files_only=True,
            release_descriptor_sha256=release_sha,
            asset_root=str(asset_root),
            receipt_path=None,
            models={},
            missing_files=(),
            mismatched_files=(),
            errors=("MATERIALIZATION_REQUIRES_DEFAULT_RECEIPT",),
        )

    if is_materializing and os.path.lexists(asset_root):
        if not asset_root.is_dir() or os.path.islink(asset_root):
            return AssetPreparationResult(
                verified=False,
                status=AssetStatus.FAILED.value,
                full_weights_ready=False,
                execution_ready=False,
                offline_enforced=True,
                local_files_only=True,
                release_descriptor_sha256=release_sha,
                asset_root=str(asset_root),
                receipt_path=None,
                models={},
                missing_files=(),
                mismatched_files=(),
                errors=("INVALID_ASSET_ROOT_DESTINATION",),
            )
        return AssetPreparationResult(
            verified=False,
            status=AssetStatus.FAILED.value,
            full_weights_ready=False,
            execution_ready=False,
            offline_enforced=True,
            local_files_only=True,
            release_descriptor_sha256=release_sha,
            asset_root=str(asset_root),
            receipt_path=None,
            models={},
            missing_files=(),
            mismatched_files=(),
            errors=(
                "DESTINATION_ALREADY_EXISTS_NON_EMPTY"
                if any(asset_root.iterdir()) else "DESTINATION_ALREADY_EXISTS",
            ),
        )

    model_reports: dict[str, ModelVerificationReport] = {}
    all_missing: list[str] = []
    all_mismatched: list[str] = []
    all_errors: list[str] = []

    if is_materializing:
        asset_root.parent.mkdir(parents=True, exist_ok=True)
        temp_stage_root: Path | None = Path(
            tempfile.mkdtemp(
                prefix=f".{asset_root.name}.prepare-",
                dir=str(asset_root.parent),
            )
        )
        try:
            for model_key, descriptor in sorted(descriptors.items()):
                stage_model_dir = temp_stage_root / model_key
                final_model_dir = asset_root / model_key
                src_dir = _resolve_local_model_source_dir(
                    descriptor,
                    source_root=source_root,
                    hf_cache_dir=hf_cache_dir,
                )
                if src_dir is not None:
                    try:
                        _copy_model_directory_contents(
                            src_dir,
                            stage_model_dir,
                            allow_hf_cache_symlinks_under=(
                                hf_cache_dir if source_root is None else None
                            ),
                        )
                    except (OSError, ValueError) as exc:
                        all_errors.append(f"ASSET_STAGING_FAILED:{model_key}:{exc}")
                    else:
                        _write_pinned_revision_if_hf_snapshot(
                            src_dir,
                            stage_model_dir,
                            descriptor,
                            hf_cache_dir=hf_cache_dir if source_root is None else None,
                        )
                elif download_pinned_snapshot:
                    stage_model_dir.mkdir(parents=True, exist_ok=False)
                    effective_downloader = snapshot_downloader
                    if effective_downloader is None:
                        def _default_snapshot_downloader(
                            repo_id: str, revision: str, dest: Path
                        ) -> None:
                            from huggingface_hub import (
                                snapshot_download,  # type: ignore[import-not-found]
                            )

                            snapshot_download(
                                repo_id=repo_id,
                                revision=revision,
                                local_dir=str(dest),
                                cache_dir=str(hf_cache_dir) if hf_cache_dir is not None else None,
                                etag_timeout=30,
                            )

                        effective_downloader = _default_snapshot_downloader
                    try:
                        effective_downloader(
                            descriptor.repo_id,
                            descriptor.revision,
                            stage_model_dir,
                        )
                    except Exception as exc:  # noqa: BLE001
                        all_errors.append(f"SNAPSHOT_DOWNLOAD_FAILED:{model_key}:{exc}")

                raw_report = verify_model_asset_directory(
                    stage_model_dir,
                    descriptor,
                    require_full_weights=effective_require_full,
                    allow_tokenizer_only=allow_tokenizer_only,
                )
                report = ModelVerificationReport(
                    model_key=raw_report.model_key,
                    repo_id=raw_report.repo_id,
                    expected_revision=raw_report.expected_revision,
                    observed_revision=raw_report.observed_revision,
                    asset_dir=str(final_model_dir),
                    status=raw_report.status,
                    verified=raw_report.verified,
                    full_weights_ready=raw_report.full_weights_ready,
                    execution_ready=raw_report.execution_ready,
                    missing_files=raw_report.missing_files,
                    missing_metadata_files=raw_report.missing_metadata_files,
                    missing_weight_files=raw_report.missing_weight_files,
                    mismatched_files=raw_report.mismatched_files,
                    observed_metadata_digests=raw_report.observed_metadata_digests,
                    observed_weight_digests=raw_report.observed_weight_digests,
                    errors=raw_report.errors,
                )
                model_reports[model_key] = report
                for m in report.missing_files:
                    all_missing.append(f"{model_key}/{m}")
                for mm in report.mismatched_files:
                    all_mismatched.append(f"{model_key}/{mm}")
                all_errors.extend(report.errors)

            all_verified = (
                not all_errors
                and bool(model_reports)
                and all(r.verified for r in model_reports.values())
            )
            all_full_weights = bool(model_reports) and all(
                r.full_weights_ready for r in model_reports.values()
            )
            if not all_verified:
                overall_status = (
                    AssetStatus.TOKENIZER_ONLY.value
                    if model_reports
                    and all(
                        r.status == AssetStatus.TOKENIZER_ONLY.value
                        for r in model_reports.values()
                    )
                    else AssetStatus.FAILED.value
                )
                return AssetPreparationResult(
                    verified=False,
                    status=overall_status,
                    full_weights_ready=False,
                    execution_ready=False,
                    offline_enforced=True,
                    local_files_only=True,
                    release_descriptor_sha256=release_sha,
                    asset_root=str(asset_root),
                    receipt_path=None,
                    models=model_reports,
                    missing_files=tuple(all_missing),
                    mismatched_files=tuple(all_mismatched),
                    errors=tuple(all_errors),
                )

            overall_status = (
                AssetStatus.FULL_WEIGHTS_READY.value
                if all_full_weights
                else AssetStatus.TOKENIZER_ONLY.value
            )
            result = AssetPreparationResult(
                verified=True,
                status=overall_status,
                full_weights_ready=all_full_weights,
                execution_ready=all_full_weights,
                offline_enforced=True,
                local_files_only=True,
                release_descriptor_sha256=release_sha,
                asset_root=str(asset_root),
                receipt_path=str(default_receipt_path),
                models=model_reports,
                missing_files=(),
                mismatched_files=(),
                errors=(),
            )
            receipt_bytes = (
                json.dumps(result.to_dict(), indent=2, sort_keys=True) + "\n"
            ).encode("utf-8")

            _atomic_write_no_replace(
                temp_stage_root / "prepared-assets-receipt.json",
                receipt_bytes,
            )
            _rename_no_replace(temp_stage_root, asset_root)
            temp_stage_root = None
            return result
        except (OSError, ValueError) as exc:
            return AssetPreparationResult(
                verified=False,
                status=AssetStatus.FAILED.value,
                full_weights_ready=False,
                execution_ready=False,
                offline_enforced=True,
                local_files_only=True,
                release_descriptor_sha256=release_sha,
                asset_root=str(asset_root),
                receipt_path=None,
                models=model_reports,
                missing_files=tuple(all_missing),
                mismatched_files=tuple(all_mismatched),
                errors=(*all_errors, f"ATOMIC_PUBLISH_FAILED:{exc}"),
            )
        finally:
            if (
                temp_stage_root is not None
                and temp_stage_root.exists()
                and not os.path.islink(temp_stage_root)
            ):
                shutil.rmtree(temp_stage_root)

    # In-place verification mode (no source_root, hf_cache_dir, or download_pinned_snapshot)
    for model_key, descriptor in sorted(descriptors.items()):
        target_model_dir = asset_root / model_key
        if not target_model_dir.is_dir() and not os.path.islink(target_model_dir):
            alt_role_dir = asset_root / descriptor.role
            if alt_role_dir.is_dir() or os.path.islink(alt_role_dir):
                target_model_dir = alt_role_dir

        report = verify_model_asset_directory(
            target_model_dir,
            descriptor,
            require_full_weights=effective_require_full,
            allow_tokenizer_only=allow_tokenizer_only,
        )
        model_reports[model_key] = report
        for m in report.missing_files:
            all_missing.append(f"{model_key}/{m}")
        for mm in report.mismatched_files:
            all_mismatched.append(f"{model_key}/{mm}")
        all_errors.extend(report.errors)

    all_verified = (
        not all_errors
        and bool(model_reports)
        and all(r.verified for r in model_reports.values())
    )
    all_full_weights = bool(model_reports) and all(
        r.full_weights_ready for r in model_reports.values()
    )
    if not all_verified:
        overall_status = (
            AssetStatus.TOKENIZER_ONLY.value
            if model_reports
            and all(
                r.status == AssetStatus.TOKENIZER_ONLY.value
                for r in model_reports.values()
            )
            else AssetStatus.FAILED.value
        )
        return AssetPreparationResult(
            verified=False,
            status=overall_status,
            full_weights_ready=False,
            execution_ready=False,
            offline_enforced=True,
            local_files_only=True,
            release_descriptor_sha256=release_sha,
            asset_root=str(asset_root),
            receipt_path=None,
            models=model_reports,
            missing_files=tuple(all_missing),
            mismatched_files=tuple(all_mismatched),
            errors=tuple(all_errors),
        )

    overall_status = (
        AssetStatus.FULL_WEIGHTS_READY.value
        if all_full_weights
        else AssetStatus.TOKENIZER_ONLY.value
    )
    result = AssetPreparationResult(
        verified=True,
        status=overall_status,
        full_weights_ready=all_full_weights,
        execution_ready=all_full_weights,
        offline_enforced=True,
        local_files_only=True,
        release_descriptor_sha256=release_sha,
        asset_root=str(asset_root),
        receipt_path=str(default_receipt_path),
        models=model_reports,
        missing_files=(),
        mismatched_files=(),
        errors=(),
    )
    try:
        _atomic_write_no_replace(
            default_receipt_path,
            (json.dumps(result.to_dict(), indent=2, sort_keys=True) + "\n").encode("utf-8"),
        )
    except (OSError, ValueError) as exc:
        return AssetPreparationResult(
            verified=False,
            status=AssetStatus.FAILED.value,
            full_weights_ready=False,
            execution_ready=False,
            offline_enforced=True,
            local_files_only=True,
            release_descriptor_sha256=release_sha,
            asset_root=str(asset_root),
            receipt_path=None,
            models=model_reports,
            missing_files=(),
            mismatched_files=(),
            errors=(f"RECEIPT_WRITE_FAILED:{exc}",),
        )
    return result


_REQUIRED_ASSETS_RECEIPT_FIELDS: tuple[str, ...] = (
    "schema_version",
    "verified",
    "status",
    "full_weights_ready",
    "execution_ready",
    "release_descriptor_sha256",
    "asset_root",
    "models",
)
_REQUIRED_ASSETS_RECEIPT_MODEL_FIELDS: tuple[str, ...] = (
    "model_key",
    "repo_id",
    "expected_revision",
    "observed_revision",
    "status",
    "verified",
    "full_weights_ready",
    "execution_ready",
    "observed_metadata_digests",
    "observed_weight_digests",
)


def verify_prepared_assets_receipt(
    receipt_or_asset_root: Path,
    *,
    release_json_path: Path,
    require_full_weights: bool = True,
) -> AssetPreparationResult:
    receipt_errors: list[str] = []
    receipt_or_asset_root = Path(receipt_or_asset_root)
    release_json_path = Path(release_json_path)

    if _has_symlink_in_path(receipt_or_asset_root):
        receipt_errors.append("SYMLINK_PREPARED_ASSETS_RECEIPT")
    if receipt_or_asset_root.is_dir() and not os.path.islink(receipt_or_asset_root):
        asset_root = receipt_or_asset_root
        receipt_path = asset_root / "prepared-assets-receipt.json"
        if not os.path.lexists(receipt_path):
            alt = asset_root / "assets-receipt.json"
            if os.path.lexists(alt):
                receipt_path = alt
    else:
        receipt_path = receipt_or_asset_root
        asset_root = receipt_path.parent

    if (
        _has_symlink_in_path(receipt_path)
        and "SYMLINK_PREPARED_ASSETS_RECEIPT" not in receipt_errors
    ):
        receipt_errors.append("SYMLINK_PREPARED_ASSETS_RECEIPT")

    receipt_payload: dict[str, Any] | None = None
    if not receipt_path.is_file() or os.path.islink(receipt_path):
        receipt_errors.append("MISSING_PREPARED_ASSETS_RECEIPT")
    else:
        try:
            loaded = json.loads(receipt_path.read_text(encoding="utf-8"))
            if type(loaded) is dict:
                receipt_payload = loaded
                if isinstance(loaded.get("asset_root"), str) and loaded["asset_root"]:
                    cand_root = Path(loaded["asset_root"])
                    if cand_root.exists() and not _has_symlink_in_path(cand_root):
                        asset_root = cand_root
            else:
                receipt_errors.append("INVALID_PREPARED_ASSETS_RECEIPT_ROOT_TYPE")
        except (OSError, json.JSONDecodeError):
            receipt_errors.append("CORRUPTED_PREPARED_ASSETS_RECEIPT")

    if _has_symlink_in_path(release_json_path) or not release_json_path.is_file():
        return AssetPreparationResult(
            verified=False,
            status=AssetStatus.FAILED.value,
            full_weights_ready=False,
            execution_ready=False,
            offline_enforced=True,
            local_files_only=True,
            release_descriptor_sha256="",
            asset_root=str(asset_root),
            receipt_path=str(receipt_path) if receipt_path.is_file() else None,
            models={},
            missing_files=(),
            mismatched_files=(),
            errors=(*receipt_errors, "MISSING_RELEASE_DESCRIPTOR"),
        )

    release_sha = _sha256_file(release_json_path)
    try:
        release_payload = json.loads(release_json_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return AssetPreparationResult(
            verified=False,
            status=AssetStatus.FAILED.value,
            full_weights_ready=False,
            execution_ready=False,
            offline_enforced=True,
            local_files_only=True,
            release_descriptor_sha256=release_sha,
            asset_root=str(asset_root),
            receipt_path=str(receipt_path) if receipt_path.is_file() else None,
            models={},
            missing_files=(),
            mismatched_files=(),
            errors=(*receipt_errors, "INVALID_RELEASE_JSON"),
        )

    if not isinstance(release_payload, Mapping):
        return AssetPreparationResult(
            verified=False,
            status=AssetStatus.FAILED.value,
            full_weights_ready=False,
            execution_ready=False,
            offline_enforced=True,
            local_files_only=True,
            release_descriptor_sha256=release_sha,
            asset_root=str(asset_root),
            receipt_path=str(receipt_path) if receipt_path.is_file() else None,
            models={},
            missing_files=(),
            mismatched_files=(),
            errors=(*receipt_errors, "INVALID_RELEASE_PAYLOAD_ROOT_TYPE"),
        )

    descriptors, desc_errors = _parse_model_descriptors_from_release(release_payload)
    if desc_errors:
        return AssetPreparationResult(
            verified=False,
            status=AssetStatus.FAILED.value,
            full_weights_ready=False,
            execution_ready=False,
            offline_enforced=True,
            local_files_only=True,
            release_descriptor_sha256=release_sha,
            asset_root=str(asset_root),
            receipt_path=str(receipt_path) if receipt_path.is_file() else None,
            models={},
            missing_files=(),
            mismatched_files=(),
            errors=(*receipt_errors, *desc_errors),
        )

    allow_tok = not require_full_weights
    model_reports: dict[str, ModelVerificationReport] = {}
    all_missing: list[str] = []
    all_mismatched: list[str] = []
    all_errors: list[str] = list(receipt_errors)

    rec_models: dict[str, Any] = {}
    if receipt_payload is not None:
        if receipt_payload.get("schema_version") != "paper1-nvidia-assets-receipt-v2":
            all_errors.append(
                f"INVALID_RECEIPT_SCHEMA_VERSION:{receipt_payload.get('schema_version')}"
            )
        for req_field in _REQUIRED_ASSETS_RECEIPT_FIELDS:
            if req_field not in receipt_payload:
                all_errors.append(f"RECEIPT_MISSING_REQUIRED_FIELD:{req_field}")
        rec_rel_sha = receipt_payload.get("release_descriptor_sha256")
        if (
            not isinstance(rec_rel_sha, str)
            or not _HEX64_RE.match(rec_rel_sha)
            or rec_rel_sha != release_sha
        ):
            all_errors.append("RECEIPT_RELEASE_DESCRIPTOR_SHA256_MISMATCH")
        if receipt_payload.get("verified") is not True:
            all_errors.append("RECEIPT_NOT_VERIFIED")
        rec_status = receipt_payload.get("status")
        if not isinstance(rec_status, str) or rec_status not in {
            AssetStatus.FULL_WEIGHTS_READY.value,
            AssetStatus.TOKENIZER_ONLY.value,
        }:
            all_errors.append(f"INVALID_RECEIPT_STATUS:{rec_status}")
        if require_full_weights:
            if rec_status != AssetStatus.FULL_WEIGHTS_READY.value:
                all_errors.append("RECEIPT_STATUS_NOT_FULL_WEIGHTS_READY")
            if (
                receipt_payload.get("full_weights_ready") is not True
                or receipt_payload.get("execution_ready") is not True
            ):
                all_errors.append("RECEIPT_NOT_EXECUTION_READY")
        raw_rec_models = receipt_payload.get("models")
        if type(raw_rec_models) is not dict or not raw_rec_models:
            all_errors.append("RECEIPT_MISSING_MODELS_MAPPING")
        else:
            rec_models = raw_rec_models

    for model_key, descriptor in sorted(descriptors.items()):
        target_dir = asset_root / model_key
        if not target_dir.is_dir() and (asset_root / descriptor.role).is_dir():
            target_dir = asset_root / descriptor.role
        report = verify_model_asset_directory(
            target_dir,
            descriptor,
            require_full_weights=require_full_weights,
            allow_tokenizer_only=allow_tok,
        )
        model_reports[model_key] = report
        for m in report.missing_files:
            all_missing.append(f"{model_key}/{m}")
        for mm in report.mismatched_files:
            all_mismatched.append(f"{model_key}/{mm}")
        all_errors.extend(report.errors)

        if receipt_payload is not None:
            rec_model = rec_models.get(model_key)
            if type(rec_model) is not dict:
                all_errors.append(f"RECEIPT_MISSING_MODEL_ENTRY:{model_key}")
            else:
                for req_m_field in _REQUIRED_ASSETS_RECEIPT_MODEL_FIELDS:
                    if req_m_field not in rec_model:
                        all_errors.append(
                            f"RECEIPT_MODEL_MISSING_FIELD:{model_key}:{req_m_field}"
                        )
                if rec_model.get("verified") is not True:
                    all_errors.append(f"RECEIPT_MODEL_NOT_VERIFIED:{model_key}")
                if (
                    rec_model.get("repo_id") != descriptor.repo_id
                    or rec_model.get("expected_revision") != descriptor.revision
                    or rec_model.get("observed_revision") != descriptor.revision
                ):
                    all_errors.append(f"RECEIPT_MODEL_IDENTITY_MISMATCH:{model_key}")
                if rec_model.get("status") != report.status:
                    all_errors.append(
                        f"RECEIPT_ON_DISK_STATUS_MISMATCH:{model_key}:receipt={rec_model.get('status')}:disk={report.status}"
                    )
                rec_meta = rec_model.get("observed_metadata_digests")
                if (
                    type(rec_meta) is not dict
                    or not rec_meta
                    or dict(rec_meta) != report.observed_metadata_digests
                ):
                    all_errors.append(
                        f"RECEIPT_ON_DISK_METADATA_DIGEST_MISMATCH:{model_key}"
                    )
                rec_weights = rec_model.get("observed_weight_digests")
                if (
                    type(rec_weights) is not dict
                    or dict(rec_weights) != report.observed_weight_digests
                    or (require_full_weights and not rec_weights)
                ):
                    all_errors.append(
                        f"RECEIPT_ON_DISK_WEIGHT_DIGEST_MISMATCH:{model_key}"
                    )

    all_full_weights = bool(model_reports) and all(
        r.full_weights_ready for r in model_reports.values()
    )
    if (
        require_full_weights
        and not all_full_weights
        and "TOKENIZER_ONLY_NOT_EXECUTION_READY" not in all_errors
    ):
        all_errors.append("TOKENIZER_ONLY_NOT_EXECUTION_READY")

    verified = (
        not all_errors
        and receipt_payload is not None
        and bool(model_reports)
        and all(r.verified for r in model_reports.values())
        and (all_full_weights or not require_full_weights)
    )
    overall_status = (
        AssetStatus.FULL_WEIGHTS_READY.value
        if all_full_weights and verified
        else (
            AssetStatus.TOKENIZER_ONLY.value
            if model_reports
            and all(r.status == AssetStatus.TOKENIZER_ONLY.value for r in model_reports.values())
            else AssetStatus.FAILED.value
        )
    )
    return AssetPreparationResult(
        verified=verified,
        status=overall_status,
        full_weights_ready=all_full_weights and verified,
        execution_ready=all_full_weights and verified,
        offline_enforced=True,
        local_files_only=True,
        release_descriptor_sha256=release_sha,
        asset_root=str(asset_root),
        receipt_path=str(receipt_path) if receipt_path.is_file() else None,
        models=model_reports,
        missing_files=tuple(all_missing),
        mismatched_files=tuple(all_mismatched),
        errors=tuple(all_errors),
    )


def verify_dockerfile_contract(
    dockerfile_path: Path,
    release_payload: Mapping[str, Any] | None = None,
) -> tuple[bool, tuple[str, ...]]:
    errors: list[str] = []
    if not dockerfile_path.is_file():
        return False, ("MISSING_DOCKERFILE",)

    text = dockerfile_path.read_text(encoding="utf-8")
    if ":latest" in text:
        errors.append("DOCKERFILE_USES_FLOATING_LATEST_TAG")
    if "BEGIN OPENSSH PRIVATE KEY" in text or "BEGIN RSA PRIVATE KEY" in text:
        errors.append("DOCKERFILE_CONTAINS_PRIVATE_KEY")

    from_lines = [
        line.strip()
        for line in text.splitlines()
        if line.strip().upper().startswith("FROM ")
    ]
    if not from_lines:
        errors.append("DOCKERFILE_MISSING_FROM")
    else:
        for fline in from_lines:
            if PINNED_BASE_IMAGE_REF not in fline:
                errors.append(f"DOCKERFILE_UNPINNED_FROM:{fline}")

    if "PAPER1_UPSTREAM_PYTHON=/usr/bin/python3" not in text:
        errors.append("DOCKERFILE_MISSING_UPSTREAM_PYTHON_ENV")
    if "PAPER1_HARNESS_VENV=/opt/paper1-harness-venv" not in text:
        errors.append("DOCKERFILE_MISSING_HARNESS_VENV_ENV")
    if 'PATH="/opt/paper1-harness-venv/bin' not in text:
        errors.append("DOCKERFILE_MISSING_HARNESS_VENV_PATH")
    if "vllm-0.25.0-admission.patch" not in text:
        errors.append("DOCKERFILE_MISSING_ADMISSION_PATCH")
    # The image identity is checked by value before the patch is applied (decision of
    # 2026-11-16): the wheel's build commit, and the shipped vllm files byte for byte.
    if f'assert commit_id == "{PINNED_VLLM_IMAGE_COMMIT_ID}", commit_id' not in text:
        errors.append("DOCKERFILE_MISSING_VLLM_IMAGE_COMMIT_CHECK")
    if (
        f"assert len(files) == {PINNED_VLLM_SHIPPED_PACKAGE_FILES}, len(files)" not in text
        or "assert not bad, bad" not in text
        or f"{PINNED_UPSTREAM_VLLM_RELPATH}/manifest.json" not in text
    ):
        errors.append("DOCKERFILE_MISSING_VLLM_SOURCE_IDENTITY_CHECK")
    identity_at = text.find("assert commit_id ==")
    patch_at = text.find("patch -d ")
    if identity_at != -1 and patch_at != -1 and identity_at > patch_at:
        errors.append("DOCKERFILE_VLLM_IDENTITY_CHECK_AFTER_PATCH")

    # Ensure vLLM locate/patch uses explicit PAPER1_UPSTREAM_PYTHON, never bare python3
    if re.search(r"(?<![/\w\"\{\$])python3\s+-c\s+['\"][^'\"]*import\s+[^'\"]*vllm", text):
        errors.append("DOCKERFILE_USES_BARE_PYTHON3_FOR_VLLM")
    if '"${PAPER1_UPSTREAM_PYTHON}" -c' not in text:
        errors.append("DOCKERFILE_DOES_NOT_USE_UPSTREAM_PYTHON_FOR_VLLM")

    # Ensure locked dependency installation via uv.lock (--frozen) and no unconstrained pip install or --no-deps
    if "COPY --from=ghcr.io/astral-sh/uv:" not in text:
        errors.append("DOCKERFILE_MISSING_UV_BINARY_INSTALL")
    elif f"COPY --from={PINNED_UV_IMAGE_REF}@{PINNED_UV_IMAGE_INDEX_DIGEST} " not in text:
        errors.append("DOCKERFILE_UV_IMAGE_NOT_PINNED_BY_DIGEST")
    if "uv sync --frozen" not in text:
        errors.append("DOCKERFILE_MISSING_LOCKED_UV_SYNC")
    if "--no-deps" in text:
        errors.append("DOCKERFILE_FORBIDDEN_NO_DEPS")
    if re.search(r"\bpip\s+install\b", text):
        errors.append("DOCKERFILE_USES_UNLOCKED_PIP_INSTALL")

    # `set -o pipefail` is a bash option; under the image's /bin/sh (dash) the RUN step fails.
    pipefail_at = text.find("pipefail")
    while pipefail_at != -1 and text.rfind("\n", 0, pipefail_at) != -1 and text[
        text.rfind("\n", 0, pipefail_at) + 1 :
    ].lstrip().startswith("#"):
        pipefail_at = text.find("pipefail", pipefail_at + 1)
    bash_shell_at = text.find('SHELL ["/bin/bash", "-c"]')
    if pipefail_at != -1 and (bash_shell_at == -1 or bash_shell_at > pipefail_at):
        errors.append("DOCKERFILE_PIPEFAIL_WITHOUT_BASH_SHELL")
    # The flags are checked statically at build time (a GPU-less build cannot run the CLI);
    # the Dockerfile must not try to run `serve --help`, and must pin the definition files.
    # The installed package must run the preflight check of the installed vLLM source in the
    # image itself (decision of 2026-11-16: a check that only works in the repository layout
    # was found by the pass-2 build, for the second time).
    if (
        "check_installed_vllm_source(_probe_installed_vllm_source(" not in text
        or '"${PAPER1_HARNESS_VENV}/bin/python" -c \'import os; from paper1.nvidia_qualification' not in text
    ):
        errors.append("DOCKERFILE_MISSING_INSTALLED_VLLM_SOURCE_CHECK")
    if "PAPER1_RELEASE_ROOT=/opt/paper1" not in text:
        errors.append("DOCKERFILE_MISSING_RELEASE_ROOT_ENV")
    if "serve --help=all)" in text or 'help_out="$(' in text:
        errors.append("DOCKERFILE_RUNS_VLLM_CLI_HELP_AT_BUILD_TIME")
    for rel_path, digest in PINNED_VLLM_FLAG_DEFINITION_FILES.items():
        if f'"{rel_path}": "{digest}"' not in text:
            errors.append(f"DOCKERFILE_MISSING_PINNED_FLAG_DEFINITION_FILE:{rel_path}")
    for req_flag in REQUIRED_VLLM_CLI_FLAGS:
        if req_flag not in text:
            errors.append(f"DOCKERFILE_MISSING_CLI_FLAG_CHECK:{req_flag}")

    if release_payload is not None:
        container_img = release_payload.get("container_image")
        upstream_vllm = release_payload.get("upstream_vllm")
        if not isinstance(container_img, Mapping):
            errors.append("MISSING_CONTAINER_IMAGE_SECTION")
        else:
            if container_img.get("upstream_index_digest") != PINNED_BASE_IMAGE_INDEX_DIGEST:
                errors.append("CONTAINER_IMAGE_UPSTREAM_INDEX_DIGEST_MISMATCH")
            if container_img.get("linux_amd64_digest") != PINNED_BASE_IMAGE_LINUX_AMD64_DIGEST:
                errors.append("CONTAINER_IMAGE_LINUX_AMD64_DIGEST_MISMATCH")
            if container_img.get("dockerfile_from_digest") != PINNED_BASE_IMAGE_LINUX_AMD64_DIGEST:
                errors.append("CONTAINER_IMAGE_DOCKERFILE_FROM_DIGEST_MISMATCH")
            plat_map = container_img.get("platform_digests")
            if (
                not isinstance(plat_map, Mapping)
                or plat_map.get("linux/amd64") != PINNED_BASE_IMAGE_LINUX_AMD64_DIGEST
            ):
                errors.append("CONTAINER_IMAGE_PLATFORM_DIGEST_MAP_MISMATCH")

        if not isinstance(upstream_vllm, Mapping):
            errors.append("MISSING_UPSTREAM_VLLM_SECTION")
        else:
            if upstream_vllm.get("version") != PINNED_VLLM_VERSION:
                errors.append("UPSTREAM_VLLM_VERSION_MISMATCH")
            if upstream_vllm.get("commit") != PINNED_VLLM_COMMIT:
                errors.append("UPSTREAM_VLLM_COMMIT_MISMATCH")
            if upstream_vllm.get("image_build_commit") != PINNED_VLLM_IMAGE_BUILD_COMMIT:
                errors.append("UPSTREAM_VLLM_IMAGE_BUILD_COMMIT_MISMATCH")
            if upstream_vllm.get("source_manifest_sha256") != PINNED_VLLM_MANIFEST_SHA256:
                errors.append("UPSTREAM_VLLM_MANIFEST_SHA256_MISMATCH")
            if upstream_vllm.get("docker_index_digest") != PINNED_BASE_IMAGE_INDEX_DIGEST:
                errors.append("UPSTREAM_VLLM_DOCKER_INDEX_DIGEST_MISMATCH")
            if (
                upstream_vllm.get("docker_linux_amd64_digest")
                != PINNED_BASE_IMAGE_LINUX_AMD64_DIGEST
            ):
                errors.append("UPSTREAM_VLLM_DOCKER_LINUX_AMD64_DIGEST_MISMATCH")

    return len(errors) == 0, tuple(errors)


def workload_assets_v2_status(manifest_path: Path) -> str:
    """Status of the release-assets-v2 manifest named by the ``workload_assets_v2`` block.

    ``AWAITING_SLICE`` for the placeholder (no v3 pod run may start), ``ASSETS_BUILT`` for a
    manifest of schema 2.1.0 with the v2 field set, ``INVALID`` otherwise. Ruling R21: the tree is
    built locally by ``build_assets`` from the v3 main config and the slice dir once plan Tasks
    9-11 replace the placeholder; ``init_campaign`` on the pod requires that built manifest.
    """
    try:
        raw = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "INVALID"
    if not isinstance(raw, Mapping):
        return "INVALID"
    schema = raw.get("schema_version")
    if schema == WORKLOAD_ASSETS_V2_PLACEHOLDER_SCHEMA:
        if set(raw) == {"schema_version", "status", "note"} and (
            raw.get("status") == WORKLOAD_ASSETS_V2_AWAITING
        ):
            return WORKLOAD_ASSETS_V2_AWAITING
        return "INVALID"
    if schema in ("2.1.0", "2.2.0"):
        # 2.2.0: campaign v4 tree built from a label-free slice (schema 1.3.0 config). Reviewer ruling 2026-12-10
        # Q46: the shared field-set check of nvidia_workload (a FINAL-only tree carries capacity_measurement).
        from paper1.nvidia_workload import manifest_field_set_errors_for_tree

        errors = manifest_field_set_errors_for_tree(Path(manifest_path).parent, raw)
        return "INVALID" if errors else WORKLOAD_ASSETS_V2_BUILT
    return "INVALID"


def expected_workload_assets_v2_block(repo_root: Path, manifest_path: Path) -> dict[str, Any]:
    """The ``workload_assets_v2`` block derived from the manifest and the v3 configs.

    The release builder writes it and the verifier compares the descriptor's block with it, key
    for key (review M1).
    """
    status = workload_assets_v2_status(manifest_path)
    validation = WORKLOAD_ASSETS_V2_AWAITING
    raw: Mapping[str, Any] = {}
    if status == WORKLOAD_ASSETS_V2_BUILT:
        raw = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
        validation = str(raw["tokenizer_validation"])
    return {
        "asset_dir": WORKLOAD_ASSETS_V2_DIR,
        "asset_root": WORKLOAD_ASSETS_V2_DIR,
        # the campaigns the shipped tree serves: v4 for a label-free tree (manifest 2.2.0)
        "attempt_counts": (
            compute_attempt_counts(repo_root, V4_RELEASE_CAMPAIGNS)
            if status == WORKLOAD_ASSETS_V2_BUILT
            and raw.get("schema_version") == WORKLOAD_ASSETS_V4_MANIFEST_SCHEMA
            else compute_v3_attempt_counts(repo_root)
        ),
        "manifest_path": WORKLOAD_ASSETS_V2_MANIFEST,
        "manifest_sha256": _sha256_file(Path(manifest_path)),
        "slice_dir": f"{WORKLOAD_ASSETS_V2_DIR}/slice",
        "status": status,
        "tokenizer_validation": validation,
    }


def _verify_built_assets_v2_tree(asset_root: Path) -> list[str]:
    """A built release-assets-v2 tree: its file inventory, and ``slice/`` equal to the gated copy.

    ``init_campaign`` builds from ``slice/``; the manifest binds ``workloads/slice/``. Both copies
    must hold the same files byte for byte (review I1).
    """
    found: list[str] = []
    raw = json.loads((asset_root / "manifest.json").read_text(encoding="utf-8"))
    inventory = raw.get("files")
    if not isinstance(inventory, Mapping):
        return ["WORKLOAD_ASSETS_V2_FILE_INVENTORY:malformed"]
    actual: dict[str, Path] = {}
    for path in sorted(asset_root.rglob("*")):
        if os.path.islink(path):
            found.append(f"WORKLOAD_ASSETS_V2_FILE_INVENTORY:symlink {path.relative_to(asset_root)}")
            continue
        rel = path.relative_to(asset_root).as_posix()
        if path.is_file() and rel != "manifest.json" and not rel.startswith("slice/"):
            actual[rel] = path
    for rel in sorted(set(actual) ^ set(inventory)):
        found.append(f"WORKLOAD_ASSETS_V2_FILE_INVENTORY:missing or unexpected {rel}")
    for rel in sorted(set(actual) & set(inventory)):
        if _sha256_file(actual[rel]) != inventory[rel]:
            found.append(f"WORKLOAD_ASSETS_V2_FILE_INVENTORY:hash mismatch {rel}")
    gated = asset_root / "workloads" / "slice"
    shipped = asset_root / "slice"
    gated_names = sorted(p.name for p in gated.iterdir() if p.is_file()) if gated.is_dir() else []
    shipped_names = (
        sorted(p.name for p in shipped.iterdir() if p.is_file()) if shipped.is_dir() else []
    )
    if not shipped_names or gated_names != shipped_names:
        found.append("WORKLOAD_ASSETS_V2_SLICE_COPY_MISMATCH:file set")
    else:
        for name in gated_names:
            if _sha256_file(gated / name) != _sha256_file(shipped / name):
                found.append(f"WORKLOAD_ASSETS_V2_SLICE_COPY_MISMATCH:{name}")
    return found


def compute_v3_attempt_counts(repo_root: Path) -> dict[str, dict[str, int]]:
    """Measurement and warm-up attempt totals of each v3 campaign config, from ``expand_runs``."""
    return compute_attempt_counts(repo_root, [campaign_id for _phase, campaign_id in V3_PHASE_CAMPAIGNS])


def compute_attempt_counts(repo_root: Path, campaign_ids: Sequence[str]) -> dict[str, dict[str, int]]:
    """Measurement and warm-up attempt totals of the named campaign configs, from ``expand_runs``."""
    from paper1.nvidia_contract import expand_runs, load_campaign
    from paper1.nvidia_workload import _OPEN_MODES

    counts: dict[str, dict[str, int]] = {}
    for campaign_id in campaign_ids:
        runs = expand_runs(load_campaign(Path(repo_root) / "configs" / f"{campaign_id}.toml"))
        closed = [run for run in runs if run.arrival_mode not in _OPEN_MODES]
        opened = [run for run in runs if run.arrival_mode in _OPEN_MODES]
        counts[campaign_id] = {
            "MEASUREMENT": sum(run.attempt_budget for run in runs),
            "MEASUREMENT_CLOSED": sum(run.attempt_budget for run in closed),
            "MEASUREMENT_OPEN": sum(run.attempt_budget for run in opened),
            "WARMUP_CLOSED": sum(run.warmup_attempt_ceiling for run in closed),
            "WARMUP_OPEN": sum(run.warmup_attempt_ceiling for run in opened),
            "WARMUP_POTENTIAL": sum(run.warmup_attempt_ceiling for run in runs),
        }
    return counts


def verify_release_descriptor(
    release_json_path: Path,
    *,
    repo_root: Path | None = None,
) -> ReleaseCheckReport:
    release_json_path = Path(release_json_path)
    if _has_symlink_in_path(release_json_path) or (
        repo_root is not None and _has_symlink_in_path(Path(repo_root))
    ):
        return ReleaseCheckReport(
            descriptor_verified=False,
            release_ready=False,
            schema_version="",
            release_descriptor_sha256="",
            build_code_sha256="",
            built_image_digest_status="INVALID",
            qualification_status="INVALID",
            verified_file_count=0,
            missing_files=(),
            mismatched_files=(),
            pending_gates=(),
            errors=("SYMLINK_RELEASE_PATH_REJECTED",),
        )

    if not release_json_path.is_file():
        return ReleaseCheckReport(
            descriptor_verified=False,
            release_ready=False,
            schema_version="",
            release_descriptor_sha256="",
            build_code_sha256="",
            built_image_digest_status="MISSING",
            qualification_status="MISSING",
            verified_file_count=0,
            missing_files=(str(release_json_path),),
            mismatched_files=(),
            pending_gates=(),
            errors=("MISSING_RELEASE_DESCRIPTOR",),
        )

    release_sha = _sha256_file(release_json_path)
    try:
        payload = json.loads(release_json_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return ReleaseCheckReport(
            descriptor_verified=False,
            release_ready=False,
            schema_version="",
            release_descriptor_sha256=release_sha,
            build_code_sha256="",
            built_image_digest_status="INVALID",
            qualification_status="INVALID",
            verified_file_count=0,
            missing_files=(),
            mismatched_files=(),
            pending_gates=(),
            errors=(f"INVALID_RELEASE_JSON:{exc}",),
        )

    if not isinstance(payload, Mapping):
        return ReleaseCheckReport(
            descriptor_verified=False,
            release_ready=False,
            schema_version="",
            release_descriptor_sha256=release_sha,
            build_code_sha256="",
            built_image_digest_status="INVALID",
            qualification_status="INVALID",
            verified_file_count=0,
            missing_files=(),
            mismatched_files=(),
            pending_gates=(),
            errors=("INVALID_RELEASE_PAYLOAD",),
        )

    if repo_root is None:
        if (
            release_json_path.parent.name == "nvidia"
            and release_json_path.parent.parent.name == "environment"
        ):
            repo_root = release_json_path.parent.parent.parent
        else:
            repo_root = release_json_path.parent

    schema_version = str(payload.get("schema_version", ""))
    if schema_version not in {"paper1-nvidia-release-v1", "paper1-nvidia-release-v2"}:
        return ReleaseCheckReport(
            descriptor_verified=False,
            release_ready=False,
            schema_version=schema_version,
            release_descriptor_sha256=release_sha,
            build_code_sha256="",
            built_image_digest_status="INVALID",
            qualification_status="INVALID",
            verified_file_count=0,
            missing_files=(),
            mismatched_files=(),
            pending_gates=(),
            errors=(f"UNSUPPORTED_RELEASE_SCHEMA_VERSION:{schema_version}",),
        )
    file_digests = payload.get("file_digests")
    if not isinstance(file_digests, Mapping) or not file_digests:
        return ReleaseCheckReport(
            descriptor_verified=False,
            release_ready=False,
            schema_version=schema_version,
            release_descriptor_sha256=release_sha,
            build_code_sha256="",
            built_image_digest_status="INVALID",
            qualification_status="INVALID",
            verified_file_count=0,
            missing_files=(),
            mismatched_files=(),
            pending_gates=(),
            errors=("EMPTY_FILE_DIGESTS",),
        )

    is_full_release_descriptor = (
        schema_version == "paper1-nvidia-release-v2"
        or any(
            k in payload
            for k in ("container_image", "upstream_vllm", "models", "build_code_sha256")
        )
    )

    missing_files: list[str] = []
    mismatched_files: list[str] = []
    errors: list[str] = []

    for relpath in file_digests:
        if (
            not isinstance(relpath, str)
            or not relpath.strip()
            or relpath.startswith("/")
            or "\\" in relpath
            or ".." in Path(relpath).parts
        ):
            errors.append(f"UNSAFE_FILE_DIGEST_PATH:{relpath}")
            continue
        norm = str(relpath).replace("\\", "/").lstrip("./")
        if norm in FORBIDDEN_SELF_HASH_FILES or Path(norm).name in FORBIDDEN_SELF_HASH_FILES:
            errors.append(f"SELF_REFERENTIAL_FILE_DIGEST:{relpath}")

    if is_full_release_descriptor:
        for req_rel in REQUIRED_RELEASE_SOURCE_FILES:
            if req_rel not in file_digests:
                missing_files.append(req_rel)
                errors.append(f"MISSING_REQUIRED_RELEASE_SOURCE_FILE:{req_rel}")

    verified_count = 0
    str_digests: dict[str, str] = {}
    for relpath, expected_sha in sorted(file_digests.items()):
        rel_str = str(relpath)
        exp_str = str(expected_sha) if isinstance(expected_sha, str) else ""
        str_digests[rel_str] = exp_str
        if not _HEX64_RE.match(exp_str):
            mismatched_files.append(rel_str)
            errors.append(f"INVALID_FILE_DIGEST_HEX:{rel_str}")
            continue
        if (
            not rel_str.strip()
            or rel_str.startswith("/")
            or "\\" in rel_str
            or ".." in Path(rel_str).parts
        ):
            continue
        candidate = repo_root / rel_str
        if not candidate.is_file():
            alt = release_json_path.parent / rel_str
            if alt.is_file():
                candidate = alt
            else:
                if rel_str not in missing_files:
                    missing_files.append(rel_str)
                errors.append(f"MISSING_RELEASE_FILE:{rel_str}")
                continue
        if os.path.islink(candidate):
            mismatched_files.append(rel_str)
            errors.append(f"SYMLINK_RELEASE_FILE:{rel_str}")
            continue
        actual_sha = _sha256_file(candidate)
        if actual_sha != exp_str:
            mismatched_files.append(rel_str)
            errors.append(
                f"FILE_DIGEST_MISMATCH:{rel_str}:expected={exp_str}:observed={actual_sha}"
            )
        else:
            verified_count += 1

    computed_build_code_sha = compute_build_code_sha256(str_digests)

    if is_full_release_descriptor:
        declared_build_sha = str(payload.get("build_code_sha256", ""))
        if not declared_build_sha:
            errors.append("MISSING_BUILD_CODE_SHA256")
        elif declared_build_sha != computed_build_code_sha:
            errors.append(
                f"BUILD_CODE_SHA256_MISMATCH:expected={declared_build_sha}:observed={computed_build_code_sha}"
            )

        dockerfile_path = repo_root / "environment" / "nvidia" / "Dockerfile"
        df_ok, df_errors = verify_dockerfile_contract(dockerfile_path, payload)
        if not df_ok:
            errors.extend(df_errors)

        patch_path = repo_root / PINNED_PATCH_RELPATH
        upstream_vllm = payload.get("upstream_vllm")
        if isinstance(upstream_vllm, Mapping) and patch_path.is_file():
            actual_patch_sha = _sha256_file(patch_path)
            if upstream_vllm.get("admission_patch_sha256") != actual_patch_sha:
                mismatched_files.append(PINNED_PATCH_RELPATH)
                errors.append("UPSTREAM_VLLM_PATCH_SHA256_MISMATCH")
            vllm_src = repo_root / PINNED_UPSTREAM_VLLM_RELPATH
            if not vllm_src.is_dir() or os.path.islink(vllm_src):
                missing_files.append(PINNED_UPSTREAM_VLLM_RELPATH)
                errors.append("MISSING_UPSTREAM_VLLM_SOURCE_DIR")
            else:
                vllm_manifest_path = vllm_src / "manifest.json"
                if not vllm_manifest_path.is_file() or os.path.islink(vllm_manifest_path):
                    missing_files.append(f"{PINNED_UPSTREAM_VLLM_RELPATH}/manifest.json")
                    errors.append("MISSING_UPSTREAM_VLLM_SOURCE_MANIFEST")
                elif _sha256_file(vllm_manifest_path) != PINNED_VLLM_MANIFEST_SHA256:
                    mismatched_files.append(f"{PINNED_UPSTREAM_VLLM_RELPATH}/manifest.json")
                    errors.append("UPSTREAM_VLLM_SOURCE_MANIFEST_ON_DISK_MISMATCH")
                else:
                    try:
                        vllm_manifest = json.loads(
                            vllm_manifest_path.read_text(encoding="utf-8")
                        )
                        vllm_files = (
                            vllm_manifest.get("files")
                            if isinstance(vllm_manifest, Mapping)
                            else None
                        )
                        if isinstance(vllm_files, list):
                            for entry in vllm_files:
                                if not isinstance(entry, Mapping):
                                    continue
                                v_rel = str(entry.get("path", ""))
                                exp_v_sha = str(entry.get("sha256", ""))
                                v_path = vllm_src / v_rel
                                full_v_rel = f"{PINNED_UPSTREAM_VLLM_RELPATH}/{v_rel}"
                                if not v_path.is_file() or os.path.islink(v_path):
                                    missing_files.append(full_v_rel)
                                    errors.append(
                                        f"MISSING_UPSTREAM_VLLM_SOURCE_FILE:{v_rel}"
                                    )
                                elif exp_v_sha and _sha256_file(v_path) != exp_v_sha:
                                    mismatched_files.append(full_v_rel)
                                    errors.append(
                                        f"UPSTREAM_VLLM_SOURCE_FILE_MISMATCH:{v_rel}"
                                    )
                    except (OSError, json.JSONDecodeError):
                        errors.append("CORRUPTED_UPSTREAM_VLLM_SOURCE_MANIFEST")
                if not verify_vllm_patch_applies(vllm_src, patch_path):
                    errors.append("VLLM_ADMISSION_PATCH_DOES_NOT_APPLY_CLEANLY")

        descriptors, model_desc_errors = _parse_model_descriptors_from_release(payload)
        if model_desc_errors:
            errors.extend(model_desc_errors)
        else:
            for model_key, desc in sorted(descriptors.items()):
                tok_dir = repo_root / desc.local_tokenizer_dir
                if not tok_dir.is_dir():
                    missing_files.append(desc.local_tokenizer_dir)
                    errors.append(
                        f"MISSING_LOCAL_TOKENIZER_DIR:{model_key}:{desc.local_tokenizer_dir}"
                    )
                else:
                    tok_report = verify_model_asset_directory(
                        tok_dir,
                        desc,
                        require_full_weights=False,
                        allow_tokenizer_only=True,
                    )
                    if not tok_report.verified:
                        for m in tok_report.missing_files:
                            missing_files.append(f"{desc.local_tokenizer_dir}/{m}")
                        for mm in tok_report.mismatched_files:
                            mismatched_files.append(f"{desc.local_tokenizer_dir}/{mm}")
                        errors.extend(tok_report.errors)

    workload_assets = payload.get("workload_assets")
    if isinstance(workload_assets, Mapping):
        manifest_rel = workload_assets.get("manifest_path")
        expected_manifest_sha = workload_assets.get("manifest_sha256")
        if not isinstance(manifest_rel, str) or not isinstance(expected_manifest_sha, str):
            errors.append("INVALID_WORKLOAD_ASSETS_SECTION")
        else:
            manifest_path = repo_root / manifest_rel
            if not manifest_path.is_file():
                alt_manifest = release_json_path.parent / manifest_rel
                if alt_manifest.is_file():
                    manifest_path = alt_manifest
            if not manifest_path.is_file():
                missing_files.append(manifest_rel)
                errors.append(f"MISSING_WORKLOAD_MANIFEST:{manifest_rel}")
            else:
                if (
                    manifest_path.name == "manifest.json"
                    and (manifest_path.parent / "prompts.jsonl").is_file()
                    and not validate_workload_asset_bundle(manifest_path.parent)
                ):
                    mismatched_files.append(manifest_rel)
                    errors.append("INVALID_WORKLOAD_ASSET_BUNDLE")
                actual_manifest_sha = _sha256_file(manifest_path)
                if actual_manifest_sha != expected_manifest_sha:
                    if manifest_rel not in mismatched_files:
                        mismatched_files.append(manifest_rel)
                    errors.append("WORKLOAD_MANIFEST_SHA256_MISMATCH")

    v2_status = "ABSENT"
    if "workload_assets_v2" in payload:
        v2_status = "INVALID"
        v2_block = payload.get("workload_assets_v2")
        v2_rel = v2_block.get("manifest_path") if isinstance(v2_block, Mapping) else None
        v2_sha = v2_block.get("manifest_sha256") if isinstance(v2_block, Mapping) else None
        if (
            not isinstance(v2_block, Mapping)
            or v2_rel != WORKLOAD_ASSETS_V2_MANIFEST
            or not isinstance(v2_sha, str)
            or not _HEX64_RE.match(v2_sha)
        ):
            errors.append("INVALID_WORKLOAD_ASSETS_V2_SECTION")
        else:
            v2_path = repo_root / v2_rel
            if not v2_path.is_file() and (release_json_path.parent / v2_rel).is_file():
                v2_path = release_json_path.parent / v2_rel
            if not v2_path.is_file() or os.path.islink(v2_path):
                missing_files.append(v2_rel)
                errors.append(f"MISSING_WORKLOAD_ASSETS_V2_MANIFEST:{v2_rel}")
            else:
                if _sha256_file(v2_path) != v2_sha:
                    mismatched_files.append(v2_rel)
                    errors.append("WORKLOAD_ASSETS_V2_MANIFEST_SHA256_MISMATCH")
                v2_status = workload_assets_v2_status(v2_path)
                if v2_status == "INVALID":
                    errors.append("INVALID_WORKLOAD_ASSETS_V2_MANIFEST")
                else:
                    if v2_block.get("status") != v2_status:
                        errors.append(f"WORKLOAD_ASSETS_V2_STATUS_MISMATCH:{v2_status}")
                    try:
                        expected_v2 = expected_workload_assets_v2_block(repo_root, v2_path)
                    except (OSError, ValueError, TypeError, KeyError) as exc:
                        errors.append(f"WORKLOAD_ASSETS_V2_BLOCK_UNVERIFIABLE:{exc}")
                    else:
                        if set(v2_block) != set(expected_v2):
                            errors.append("WORKLOAD_ASSETS_V2_SECTION_KEYS_MISMATCH")
                        if v2_block.get("attempt_counts") != expected_v2["attempt_counts"]:
                            errors.append("WORKLOAD_ASSETS_V2_ATTEMPT_COUNTS_MISMATCH")
                        for v2_key in ("asset_dir", "asset_root", "slice_dir", "tokenizer_validation"):
                            if v2_block.get(v2_key) != expected_v2[v2_key]:
                                errors.append(f"WORKLOAD_ASSETS_V2_FIELD_MISMATCH:{v2_key}")
                    if v2_status == WORKLOAD_ASSETS_V2_BUILT:
                        try:
                            errors.extend(_verify_built_assets_v2_tree(v2_path.parent))
                        except (OSError, ValueError) as exc:
                            errors.append(f"WORKLOAD_ASSETS_V2_TREE_UNVERIFIABLE:{exc}")

    study_contract = payload.get("study_contract")
    if isinstance(study_contract, Mapping):
        sc_path = str(study_contract.get("contract_path") or "")
        sc_sha = str(study_contract.get("contract_sha256") or "")
        if not sc_path or not _HEX64_RE.match(sc_sha) or str_digests.get(sc_path) != sc_sha:
            if sc_path and sc_path not in mismatched_files:
                mismatched_files.append(sc_path)
            errors.append("STUDY_CONTRACT_SHA256_MISMATCH")

    phase_campaigns = payload.get("phase_campaigns")
    if isinstance(phase_campaigns, Mapping):
        required_phases = ("PILOT", "DEVELOPMENT", "FINAL")
        extra_phases = tuple(sorted(str(k) for k in phase_campaigns if k not in required_phases))
        for req_phase in (*required_phases, *extra_phases):
            p_entry = phase_campaigns.get(req_phase)
            if not isinstance(p_entry, Mapping):
                errors.append(f"MISSING_PHASE_CAMPAIGN:{req_phase}")
                continue
            p_path = str(p_entry.get("contract_path") or "")
            p_sha = str(p_entry.get("contract_sha256") or "")
            if not p_path or not _HEX64_RE.match(p_sha) or str_digests.get(p_path) != p_sha:
                if p_path and p_path not in mismatched_files:
                    mismatched_files.append(p_path)
                errors.append(f"PHASE_CAMPAIGN_SHA256_MISMATCH:{req_phase}")

    # R20: v3 campaigns live in the sibling block phase_campaigns_v3; it is required with the
    # workload_assets_v2 block and verified whenever present.
    phase_campaigns_v3 = payload.get("phase_campaigns_v3")
    if "phase_campaigns_v3" in payload or "workload_assets_v2" in payload:
        if not isinstance(phase_campaigns_v3, Mapping):
            errors.append("MISSING_PHASE_CAMPAIGNS_V3")
        else:
            v3_ids = dict(V3_PHASE_CAMPAIGNS)
            unexpected = sorted(str(k) for k in phase_campaigns_v3 if k not in v3_ids)
            for key in unexpected:
                errors.append(f"UNEXPECTED_PHASE_CAMPAIGN_V3:{key}")
            for v3_phase, v3_id in V3_PHASE_CAMPAIGNS:
                v3_entry = phase_campaigns_v3.get(v3_phase)
                if not isinstance(v3_entry, Mapping):
                    errors.append(f"MISSING_PHASE_CAMPAIGN_V3:{v3_phase}")
                    continue
                if v3_entry.get("campaign_id") != v3_id:
                    errors.append(f"PHASE_CAMPAIGN_V3_ID_MISMATCH:{v3_phase}")
                v3_path = str(v3_entry.get("contract_path") or "")
                v3_sha = str(v3_entry.get("contract_sha256") or "")
                if (
                    not v3_path
                    or not _HEX64_RE.match(v3_sha)
                    or str_digests.get(v3_path) != v3_sha
                ):
                    if v3_path and v3_path not in mismatched_files:
                        mismatched_files.append(v3_path)
                    errors.append(f"PHASE_CAMPAIGN_V3_SHA256_MISMATCH:{v3_phase}")

    # Campaign v4: required as soon as the descriptor tracks a v4 config; verified when present.
    phase_campaigns_v4 = payload.get("phase_campaigns_v4")
    tracks_v4 = any(f"configs/{v4_id}.toml" in str_digests for v4_id in V4_RELEASE_CAMPAIGNS)
    if "phase_campaigns_v4" in payload or tracks_v4:
        if not isinstance(phase_campaigns_v4, Mapping):
            errors.append("MISSING_PHASE_CAMPAIGNS_V4")
        else:
            for key in sorted(str(k) for k in phase_campaigns_v4 if k not in V4_RELEASE_CAMPAIGNS):
                errors.append(f"UNEXPECTED_PHASE_CAMPAIGN_V4:{key}")
            for v4_id in V4_RELEASE_CAMPAIGNS:
                v4_entry = phase_campaigns_v4.get(v4_id)
                if not isinstance(v4_entry, Mapping):
                    errors.append(f"MISSING_PHASE_CAMPAIGN_V4:{v4_id}")
                    continue
                if v4_entry.get("campaign_id") != v4_id or v4_entry.get("schema_version") != "1.3.0":
                    errors.append(f"PHASE_CAMPAIGN_V4_ID_MISMATCH:{v4_id}")
                v4_path = str(v4_entry.get("contract_path") or "")
                v4_sha = str(v4_entry.get("contract_sha256") or "")
                if (
                    v4_path != f"configs/{v4_id}.toml"
                    or not _HEX64_RE.match(v4_sha)
                    or str_digests.get(v4_path) != v4_sha
                ):
                    if v4_path and v4_path not in mismatched_files:
                        mismatched_files.append(v4_path)
                    errors.append(f"PHASE_CAMPAIGN_V4_SHA256_MISMATCH:{v4_id}")

    container_img = payload.get("container_image")
    built_status = (
        str(container_img.get("built_image_digest_status", "UNSPECIFIED"))
        if isinstance(container_img, Mapping)
        else "NOT_APPLICABLE"
    )
    qual_status = (
        str(container_img.get("qualification_status", "UNSPECIFIED"))
        if isinstance(container_img, Mapping)
        else "NOT_APPLICABLE"
    )

    descriptor_ok = len(errors) == 0
    return ReleaseCheckReport(
        descriptor_verified=descriptor_ok,
        release_ready=descriptor_ok and not is_full_release_descriptor,
        schema_version=schema_version,
        release_descriptor_sha256=release_sha,
        build_code_sha256=computed_build_code_sha,
        built_image_digest_status=built_status,
        qualification_status=qual_status,
        verified_file_count=verified_count,
        missing_files=tuple(missing_files),
        mismatched_files=tuple(mismatched_files),
        pending_gates=(),
        errors=tuple(errors),
        workload_assets_v2_status=v2_status,
    )


_REQUIRED_BUILD_RECEIPT_FIELDS: tuple[str, ...] = (
    "schema_version",
    "release_descriptor_sha256",
    "build_code_sha256",
    "built_image_digest",
    "built_image_digest_status",
    "qualification_status",
)


def expected_digest_pull_refs() -> dict[str, str]:
    """The two external images of the build, as by-digest references (G2; decision of
    2026-11-16: an external digest is pinned only after a real pull of it succeeded)."""
    return {
        "base": f"vllm/vllm-openai@{PINNED_BASE_IMAGE_LINUX_AMD64_DIGEST}",
        "uv": f"{PINNED_UV_IMAGE_REF.split(':', 1)[0]}@{PINNED_UV_IMAGE_INDEX_DIGEST}",
    }


def _receipt_records_digest_pulls(rec: Mapping[str, Any]) -> bool:
    """The receipt records a successful by-digest pull of the base image and of the uv image,
    for exactly the digests this release pins."""
    pulls = rec.get("digest_pulls")
    if not isinstance(pulls, Mapping):
        return False
    for name, ref in expected_digest_pull_refs().items():
        entry = pulls.get(name)
        if not isinstance(entry, Mapping) or entry.get("ref") != ref or entry.get("pulled") is not True:
            return False
    return True


def _receipt_binds_tokenizer_recount(rec: Mapping[str, Any]) -> bool:
    """The receipt names a recount manifest and the recount ran in the built image."""
    recount_sha = rec.get("recount_manifest_sha256")
    recount_image = rec.get("recount_image_id")
    return (
        isinstance(recount_sha, str)
        and bool(_HEX64_RE.match(recount_sha))
        and isinstance(recount_image, str)
        and bool(_IMAGE_DIGEST_RE.match(recount_image))
        and recount_image == rec.get("built_image_id")
    )


def verify_release_and_receipt(
    release_json_path: Path,
    *,
    repo_root: Path | None = None,
    receipt_path: Path | None = None,
    asset_root: Path | None = None,
    descriptor_only: bool = False,
    require_full_weights: bool = False,
) -> ReleaseCheckReport:
    base_report = verify_release_descriptor(release_json_path, repo_root=repo_root)
    if not base_report.descriptor_verified:
        return base_report

    payload = json.loads(release_json_path.read_text(encoding="utf-8"))
    is_full_release_descriptor = any(
        k in payload
        for k in ("container_image", "upstream_vllm", "models", "build_code_sha256")
    )
    if not is_full_release_descriptor or (descriptor_only and not require_full_weights):
        return ReleaseCheckReport(
            descriptor_verified=True,
            release_ready=True,
            schema_version=base_report.schema_version,
            release_descriptor_sha256=base_report.release_descriptor_sha256,
            build_code_sha256=base_report.build_code_sha256,
            built_image_digest_status=base_report.built_image_digest_status,
            qualification_status=base_report.qualification_status,
            verified_file_count=base_report.verified_file_count,
            missing_files=(),
            mismatched_files=(),
            pending_gates=(),
            errors=(),
            workload_assets_v2_status=base_report.workload_assets_v2_status,
        )

    errors: list[str] = []
    pending_gates: list[str] = []
    built_status = base_report.built_image_digest_status
    qual_status = base_report.qualification_status
    assets_v2_built = base_report.workload_assets_v2_status == WORKLOAD_ASSETS_V2_BUILT
    recount_bound = False
    pulls_recorded = False

    if receipt_path is not None:
        receipt_path = Path(receipt_path)
        if _has_symlink_in_path(receipt_path):
            pending_gates.append("G2_DOCKER_IMAGE_BUILD")
            errors.append("SYMLINK_RELEASE_RECEIPT")
        elif not receipt_path.is_file():
            pending_gates.append("G2_DOCKER_IMAGE_BUILD")
            errors.append(f"MISSING_RELEASE_RECEIPT:{receipt_path}")
        else:
            rec_loaded = False
            rec: Any = None
            try:
                rec = json.loads(receipt_path.read_text(encoding="utf-8"))
                rec_loaded = True
            except (OSError, json.JSONDecodeError) as exc:
                pending_gates.append("G2_DOCKER_IMAGE_BUILD")
                errors.append(f"INVALID_RELEASE_RECEIPT:{exc}")

            if rec_loaded:
                if type(rec) is not dict:
                    pending_gates.append("G2_DOCKER_IMAGE_BUILD")
                    errors.append("INVALID_RELEASE_RECEIPT_ROOT_TYPE")
                else:
                    rec_err_before = len(errors)
                    if rec.get("schema_version") != "paper1-nvidia-build-receipt-v2":
                        errors.append(
                            f"INVALID_RELEASE_RECEIPT_SCHEMA_VERSION:{rec.get('schema_version')}"
                        )
                    for req_field in _REQUIRED_BUILD_RECEIPT_FIELDS:
                        if req_field not in rec:
                            errors.append(
                                f"RECEIPT_MISSING_REQUIRED_FIELD:{req_field}"
                            )
                    rec_rel_sha = rec.get("release_descriptor_sha256")
                    if (
                        not isinstance(rec_rel_sha, str)
                        or not _HEX64_RE.match(rec_rel_sha)
                        or rec_rel_sha != base_report.release_descriptor_sha256
                    ):
                        errors.append("RECEIPT_RELEASE_DESCRIPTOR_SHA256_MISMATCH")
                    rec_code_sha = rec.get("build_code_sha256")
                    if (
                        not isinstance(rec_code_sha, str)
                        or not _HEX64_RE.match(rec_code_sha)
                        or rec_code_sha != base_report.build_code_sha256
                    ):
                        errors.append("RECEIPT_BUILD_CODE_SHA256_MISMATCH")
                    rec_img_digest = str(rec.get("built_image_digest", ""))
                    rec_base_digest = str(rec.get("base_image_digest", ""))
                    rec_img_status = str(rec.get("built_image_digest_status", ""))
                    if (
                        _IMAGE_DIGEST_RE.match(rec_img_digest)
                        and (not rec_base_digest or _IMAGE_DIGEST_RE.match(rec_base_digest))
                        and rec_img_status
                        in {
                            AssetStatus.IMAGE_BUILT.value,
                            AssetStatus.GPU_QUALIFIED.value,
                        }
                    ):
                        built_status = rec_img_status
                    else:
                        pending_gates.append("G2_DOCKER_IMAGE_BUILD")
                        errors.append("RECEIPT_MISSING_BUILT_IMAGE_DIGEST")
                    rec_qual = rec.get("qualification_status")
                    if isinstance(rec_qual, str) and rec_qual.strip():
                        qual_status = rec_qual
                    else:
                        errors.append("RECEIPT_MISSING_QUALIFICATION_STATUS")
                    if (
                        len(errors) > rec_err_before
                        and "G2_DOCKER_IMAGE_BUILD" not in pending_gates
                    ):
                        pending_gates.append("G2_DOCKER_IMAGE_BUILD")
                    # G2 (2026-11-16): both external images were pulled by the pinned digests
                    # when this image was built. A record that is present but incomplete or
                    # for other digests is an error; a receipt without any record (written
                    # before this rule) stays valid for the v1/v2 campaigns but never makes
                    # the release ready for v3 / v4 campaigns (v3_release_ready below).
                    pulls_recorded = _receipt_records_digest_pulls(rec)
                    if rec.get("digest_pulls") is not None and not pulls_recorded:
                        pending_gates.append("G2_BASE_IMAGES_PULLED_BY_DIGEST")
                        errors.append("RECEIPT_INVALID_DIGEST_PULLS")
                    if assets_v2_built:
                        # Final review I3: a built release-assets-v2 tree ships only behind the
                        # tokenizer recount run in the shipped image (rulings R22/R24).
                        recount_bound = _receipt_binds_tokenizer_recount(rec)
                        if not recount_bound:
                            pending_gates.append("G2_TOKENIZER_RECOUNT")
                            errors.append("RECEIPT_MISSING_TOKENIZER_RECOUNT")
                    rec_asset_root = rec.get("asset_root")
                    if (
                        asset_root is None
                        and isinstance(rec_asset_root, str)
                        and rec_asset_root
                    ):
                        asset_root = Path(rec_asset_root)

    if asset_root is not None:
        asset_check = verify_prepared_assets_receipt(
            asset_root,
            release_json_path=release_json_path,
            require_full_weights=require_full_weights,
        )
        if not asset_check.verified:
            if "G2_MODEL_WEIGHTS_VERIFICATION" not in pending_gates:
                pending_gates.append("G2_MODEL_WEIGHTS_VERIFICATION")
            errors.extend(asset_check.errors)
    elif require_full_weights:
        pending_gates.append("G2_MODEL_WEIGHTS_VERIFICATION")
        errors.append("MISSING_ASSET_ROOT_FOR_FULL_WEIGHTS")

    container_img = payload.get("container_image")
    if receipt_path is None and isinstance(container_img, Mapping):
        c_digest = str(container_img.get("built_image_digest", ""))
        c_status = str(container_img.get("built_image_digest_status", ""))
        if not (_IMAGE_DIGEST_RE.match(c_digest) and c_status == AssetStatus.IMAGE_BUILT.value):
            pending_gates.append("G2_DOCKER_IMAGE_BUILD")
            errors.append("G2_PENDING_DOCKER_DAEMON_BUILD")

    release_ready = len(errors) == 0
    return ReleaseCheckReport(
        descriptor_verified=True,
        release_ready=release_ready,
        v3_release_ready=release_ready and assets_v2_built and recount_bound and pulls_recorded,
        digest_pulls_recorded=pulls_recorded,
        schema_version=base_report.schema_version,
        release_descriptor_sha256=base_report.release_descriptor_sha256,
        build_code_sha256=base_report.build_code_sha256,
        built_image_digest_status=built_status,
        qualification_status=qual_status,
        verified_file_count=base_report.verified_file_count,
        missing_files=base_report.missing_files,
        mismatched_files=base_report.mismatched_files,
        pending_gates=tuple(pending_gates),
        errors=tuple(errors),
        workload_assets_v2_status=base_report.workload_assets_v2_status,
    )


def write_build_delivery_receipt(
    *,
    release_json_path: Path,
    receipt_path: Path,
    repo_root: Path | None = None,
    built_image_digest: str,
    built_image_id: str | None = None,
    build_metadata_path: Path | None = None,
    oci_archive_path: Path | None = None,
    qualification_status: str = "PENDING_GPU_QUALIFICATION",
    asset_root: Path | None = None,
    recount_manifest_sha256: str | None = None,
    recount_image_id: str | None = None,
    digest_pulls: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Write the build receipt; ``recount_manifest_sha256`` binds the R0-R2 recount manifest.

    ``digest_pulls`` is the record written by ``build-release.sh`` of the by-digest pulls of
    the base image and the uv image (``{"base": {"ref", "pulled", "pulled_at_utc"}, "uv":
    {...}}``); ``release-check`` treats a receipt without a complete record as not ready.

    ``recount_image_id`` is the id of the image the recount ran in (the ``--load`` build); it is
    required with a recount manifest and must equal the built image id (ruling R24).
    """
    receipt_path = Path(receipt_path)
    if recount_manifest_sha256 is not None and (
        not isinstance(recount_manifest_sha256, str)
        or not _HEX64_RE.match(recount_manifest_sha256)
    ):
        raise ValueError(
            f"recount_manifest_sha256 must be a lowercase SHA-256 hex digest: "
            f"{recount_manifest_sha256!r}"
        )
    if _has_symlink_in_path(receipt_path):
        raise ValueError(f"Refusing to write build receipt to symlink path: {receipt_path}")
    if os.path.lexists(receipt_path):
        raise FileExistsError(f"Refusing to overwrite existing build receipt: {receipt_path}")
    desc_report = verify_release_descriptor(release_json_path, repo_root=repo_root)
    if not desc_report.descriptor_verified:
        raise ValueError(
            "Cannot write build delivery receipt for unverified release descriptor: "
            + ", ".join(desc_report.errors)
        )

    rel_payload = json.loads(Path(release_json_path).read_text(encoding="utf-8"))
    container_img = rel_payload.get("container_image")
    if not isinstance(container_img, Mapping):
        container_img = {}
    upstream_vllm = rel_payload.get("upstream_vllm")
    if not isinstance(upstream_vllm, Mapping):
        upstream_vllm = {}
    base_image_digest = str(
        rel_payload.get("base_image_digest")
        or container_img.get("dockerfile_from_digest")
        or container_img.get("linux_amd64_digest")
        or upstream_vllm.get("docker_linux_amd64_digest")
        or rel_payload.get("image_digest")
        or ""
    )
    if not _IMAGE_DIGEST_RE.match(base_image_digest):
        raise ValueError(
            f"Invalid or missing base_image_digest in release descriptor: {base_image_digest!r}"
        )

    if build_metadata_path is not None:
        meta_path = Path(build_metadata_path)
        if _has_symlink_in_path(meta_path):
            raise ValueError(f"Refusing to read build metadata from symlink path: {meta_path}")
        if meta_path.is_file():
            meta_payload = json.loads(meta_path.read_text(encoding="utf-8"))
            if isinstance(meta_payload, Mapping):
                meta_oci_digest = str(meta_payload.get("containerimage.digest") or "").strip()
                meta_config_id = str(meta_payload.get("containerimage.config.digest") or "").strip()
                if _IMAGE_DIGEST_RE.match(meta_config_id) and not built_image_id:
                    built_image_id = meta_config_id
                if _IMAGE_DIGEST_RE.match(meta_oci_digest):
                    if not built_image_id and _IMAGE_DIGEST_RE.match(built_image_digest):
                        built_image_id = built_image_digest
                    built_image_digest = meta_oci_digest

    if not _IMAGE_DIGEST_RE.match(built_image_digest):
        raise ValueError(f"Invalid built_image_digest: {built_image_digest!r}")
    eff_image_id = built_image_id if built_image_id is not None else built_image_digest
    if not _IMAGE_DIGEST_RE.match(eff_image_id):
        raise ValueError(f"Invalid built_image_id: {eff_image_id!r}")
    if recount_manifest_sha256 is not None and recount_image_id is None:
        raise ValueError("recount_image_id is required with recount_manifest_sha256")
    if recount_image_id is not None and recount_image_id != eff_image_id:
        raise ValueError(
            f"recount_image_id {recount_image_id!r} differs from the built image id "
            f"{eff_image_id!r}: the recount did not run in the shipped image"
        )
    if (build_metadata_path is not None or built_image_id is not None) and (
        built_image_digest == base_image_digest or eff_image_id == base_image_digest
    ):
        raise ValueError(
            "built_image_digest and built_image_id must differ from base_image_digest"
        )

    oci_sha = (
        _sha256_file(oci_archive_path)
        if oci_archive_path is not None and oci_archive_path.is_file()
        else None
    )
    receipt: dict[str, Any] = {
        "schema_version": "paper1-nvidia-build-receipt-v2",
        "release_descriptor_path": str(release_json_path.resolve()),
        "release_descriptor_sha256": desc_report.release_descriptor_sha256,
        "build_code_sha256": desc_report.build_code_sha256,
        "base_image_digest": base_image_digest,
        # The Dockerfile contract (checked with the descriptor above) requires this digest.
        "uv_image_ref": PINNED_UV_IMAGE_REF,
        "uv_image_digest": PINNED_UV_IMAGE_INDEX_DIGEST,
        "built_image_digest": built_image_digest,
        "built_image_id": eff_image_id,
        "oci_manifest_digest": built_image_digest,
        "built_image_digest_status": AssetStatus.IMAGE_BUILT.value,
        "qualification_status": qualification_status,
        "oci_archive_path": str(oci_archive_path.resolve()) if oci_archive_path else None,
        "oci_archive_sha256": oci_sha,
        "asset_root": str(asset_root.resolve()) if asset_root else None,
        "recount_manifest_sha256": recount_manifest_sha256,
        "recount_image_id": recount_image_id,
        "digest_pulls": (
            {str(k): dict(v) for k, v in digest_pulls.items()} if digest_pulls is not None else None
        ),
    }
    _atomic_write_no_replace(
        receipt_path,
        (json.dumps(receipt, indent=2, sort_keys=True) + "\n").encode("utf-8"),
    )
    return receipt


def is_forbidden_transfer_or_context_path(relpath: str) -> bool:
    norm = relpath.replace("\\", "/").lstrip("./")
    return any(pat.search(norm) for pat in FORBIDDEN_BUNDLE_PATH_PATTERNS)


def stage_docker_build_context(
    *,
    repo_root: Path,
    stage_dir: Path,
    release_json_path: Path | None = None,
) -> dict[str, Any]:
    repo_root = Path(repo_root)
    stage_dir = Path(stage_dir)
    if release_json_path is None:
        release_json_path = repo_root / "environment" / "nvidia" / "release.json"
    else:
        release_json_path = Path(release_json_path)

    if os.path.lexists(stage_dir):
        raise FileExistsError(
            f"Refusing to overwrite existing destination or symlink: {stage_dir}"
        )
    if (
        _has_symlink_in_path(repo_root)
        or _has_symlink_in_path(stage_dir)
        or _has_symlink_in_path(release_json_path)
    ):
        raise OSError("Refusing to traverse symlink path; no-follow required")

    repo_root = _normalize_macos_system_prefix(repo_root)
    stage_dir = _normalize_macos_system_prefix(stage_dir)
    release_json_path = _normalize_macos_system_prefix(release_json_path)

    repo_abs = repo_root.resolve()
    stage_abs = stage_dir.parent.resolve() / stage_dir.name
    if repo_abs == stage_abs or stage_abs in repo_abs.parents:
        raise ValueError("repo_root and stage_dir must not overlap")

    desc_report = verify_release_descriptor(release_json_path, repo_root=repo_root)
    if not desc_report.descriptor_verified:
        raise ValueError(
            "Release descriptor failed verification prior to Docker staging: "
            + ", ".join(desc_report.errors)
        )

    files_to_stage: list[str] = [
        *REQUIRED_RELEASE_SOURCE_FILES,
        "environment/nvidia/release.json",
        "environment/nvidia/release-assets-v1/manifest.json",
    ]
    # The whole release-assets-v2 tree ships (the placeholder manifest, or the built tree with
    # slice/, workloads/, snapshots/ and source/), so the staged copy re-verifies its inventory.
    v2_assets_root = repo_root / WORKLOAD_ASSETS_V2_DIR
    if v2_assets_root.is_dir():
        for f in sorted(v2_assets_root.rglob("*")):
            if f.is_file():
                files_to_stage.append(f.relative_to(repo_root).as_posix())
    for extra_cfg in (
        "nvidia-campaign-v2-pilot.toml",
        "nvidia-campaign-v2-dev.toml",
        "nvidia-campaign-v2-final.toml",
        "nvidia-campaign-v2-main.toml",
    ):
        if (repo_root / "configs" / extra_cfg).is_file():
            files_to_stage.append(f"configs/{extra_cfg}")
    rel_assets_root = repo_root / "environment" / "nvidia" / "release-assets-v1"
    for extra_name in ("prompts.jsonl", "calibration.json"):
        if (rel_assets_root / extra_name).is_file():
            files_to_stage.append(f"environment/nvidia/release-assets-v1/{extra_name}")
    for sub_dir_name in ("workloads", "snapshots"):
        sub_dir = rel_assets_root / sub_dir_name
        if sub_dir.is_dir():
            for f in sorted(sub_dir.rglob("*")):
                if f.is_file():
                    files_to_stage.append(f.relative_to(repo_root).as_posix())

    for desc in PINNED_MODEL_ASSET_DESCRIPTORS.values():
        for fname in sorted(desc.required_metadata_files):
            files_to_stage.append(f"{desc.local_tokenizer_dir}/{fname}")

    vllm_src = repo_root / PINNED_UPSTREAM_VLLM_RELPATH
    if vllm_src.is_dir():
        for f in sorted(vllm_src.rglob("*")):
            if f.is_file():
                files_to_stage.append(f.relative_to(repo_root).as_posix())

    # Deduplicate while preserving deterministic order
    ordered_unique_files = list(dict.fromkeys(files_to_stage))

    stage_dir.parent.mkdir(parents=True, exist_ok=True)
    if _has_symlink_in_path(stage_dir.parent):
        raise OSError("Refusing to traverse symlink path; no-follow required")
    staging: Path | None = None
    staged_files: dict[str, str] = {}
    try:
        staging = Path(
            tempfile.mkdtemp(
                prefix=f".{stage_dir.name}.staging-",
                dir=str(stage_dir.parent),
            )
        )
        for relpath in ordered_unique_files:
            if is_forbidden_transfer_or_context_path(relpath):
                raise ValueError(f"Forbidden file in Docker build staging list: {relpath}")
            src = (
                release_json_path
                if relpath == "environment/nvidia/release.json"
                else (repo_root / relpath)
            )
            if os.path.islink(src) or _has_symlink_in_path(src):
                raise ValueError(f"Symlink source file rejected during staging: {src}")
            if not src.is_file():
                raise FileNotFoundError(f"Missing required build-context file: {src}")
            fd = os.open(src, os.O_RDONLY | os.O_NOFOLLOW)
            with os.fdopen(fd, "rb") as stream:
                before = os.fstat(stream.fileno())
                if not stat.S_ISREG(before.st_mode):
                    raise ValueError(f"Source must be a regular file: {src}")
                contents = stream.read()
            dst = staging / relpath
            dst.parent.mkdir(parents=True, exist_ok=True)
            with dst.open("xb") as handle:
                handle.write(contents)
                handle.flush()
                os.fsync(handle.fileno())
            staged_files[relpath] = _sha256_bytes(contents)

        dockerignore_contents = (
            b"# Generated by paper1.nvidia_release.stage_docker_build_context\n"
            b".git/\n"
            b".venv/\n"
            b"inputs/\n"
            b"!inputs/upstream/\n"
            b"inputs/upstream/*\n"
            b"!inputs/upstream/qwen2.5-7b-instruct-a09a3545-tokenizer/\n"
            b"!inputs/upstream/qwen2.5-3b-instruct-aa8e7253-tokenizer/\n"
            b"!inputs/upstream/vllm-0.25.0-702f4814-source/\n"
            b"campaigns/\n"
            b"dist/\n"
            b"**/raw/\n"
            b"**/history/\n"
            b"**/sealed-final/\n"
            b"*.safetensors\n"
            b"*.bin\n"
            b"*.pt\n"
            b"*.gguf\n"
            b"id_rsa*\n"
            b"id_ed25519*\n"
            b"*.pem\n"
            b"*.key\n"
            b".env*\n"
        )
        with (staging / ".dockerignore").open("xb") as handle:
            handle.write(dockerignore_contents)
            handle.flush()
            os.fsync(handle.fileno())

        # Verify no forbidden files leaked into staging
        for p in staging.rglob("*"):
            if os.path.islink(p):
                raise ValueError(f"Symlink detected in staged build context: {p}")
            if p.is_file():
                rel = p.relative_to(staging).as_posix()
                if rel != ".dockerignore" and is_forbidden_transfer_or_context_path(rel):
                    raise ValueError(f"Forbidden file detected in staged build context: {rel}")

        # Self-verify the staged directory before atomic publication
        self_check = verify_release_descriptor(
            staging / "environment" / "nvidia" / "release.json",
            repo_root=staging,
        )
        if not self_check.descriptor_verified:
            raise ValueError(
                "Staged Docker build context failed self-verification: "
                + ", ".join(self_check.errors)
            )

        _rename_no_replace(staging, stage_dir)
        staging = None
    finally:
        if staging is not None and staging.exists() and not os.path.islink(staging):
            shutil.rmtree(staging)

    return {
        "stage_dir": str(stage_dir.resolve()),
        "release_descriptor_sha256": desc_report.release_descriptor_sha256,
        "build_code_sha256": desc_report.build_code_sha256,
        "staged_files": staged_files,
    }


def package_release_transfer_bundle(
    *,
    repo_root: Path,
    out_dir: Path,
    release_json_path: Path | None = None,
) -> dict[str, Any]:
    """Publish a complete bundle and receipt into an absent destination atomically."""
    repo_root = Path(repo_root)
    out_dir = Path(out_dir)
    if release_json_path is None:
        release_json_path = repo_root / "environment" / "nvidia" / "release.json"
    else:
        release_json_path = Path(release_json_path)

    if os.path.lexists(out_dir):
        raise FileExistsError(
            f"Refusing to overwrite existing transfer bundle destination or symlink: {out_dir}"
        )
    if (
        _has_symlink_in_path(repo_root)
        or _has_symlink_in_path(out_dir)
        or _has_symlink_in_path(release_json_path)
    ):
        raise OSError("Refusing to traverse symlink path; no-follow required")
    repo_root = _normalize_macos_system_prefix(repo_root)
    out_dir = _normalize_macos_system_prefix(out_dir)
    release_json_path = _normalize_macos_system_prefix(release_json_path)

    desc_report = verify_release_descriptor(release_json_path, repo_root=repo_root)
    if not desc_report.descriptor_verified:
        raise ValueError(
            "Cannot package transfer bundle from unverified release descriptor: "
            + ", ".join(desc_report.errors)
        )

    out_dir.parent.mkdir(parents=True, exist_ok=True)
    temp_out_dir: Path | None = Path(
        tempfile.mkdtemp(
            prefix=f".{out_dir.name}.transfer-",
            dir=str(out_dir.parent),
        )
    )
    try:
        temp_bundle_root = temp_out_dir / "bundle"
        stage_info = stage_docker_build_context(
            repo_root=repo_root,
            stage_dir=temp_bundle_root,
            release_json_path=release_json_path,
        )
        published_bundle_abs = out_dir.resolve() / "bundle"
        file_entries: dict[str, dict[str, str]] = {}
        for relpath, digest in sorted(stage_info["staged_files"].items()):
            abs_path = published_bundle_abs / relpath
            file_entries[relpath] = {
                "canonical_relpath": relpath,
                "absolute_path": str(abs_path),
                "sha256": digest,
            }

        receipt = {
            "schema_version": "paper1-nvidia-transfer-receipt-v2",
            "release_descriptor_sha256": desc_report.release_descriptor_sha256,
            "build_code_sha256": desc_report.build_code_sha256,
            "bundle_root": str(published_bundle_abs),
            "excluded_patterns": [p.pattern for p in FORBIDDEN_BUNDLE_PATH_PATTERNS],
            "files": file_entries,
        }
        receipt_bytes = (
            json.dumps(receipt, indent=2, sort_keys=True) + "\n"
        ).encode("utf-8")

        _atomic_write_no_replace(
            temp_out_dir / "transfer-receipt.json",
            receipt_bytes,
        )
        _rename_no_replace(temp_out_dir, out_dir)
        temp_out_dir = None
        return receipt
    finally:
        if (
            temp_out_dir is not None
            and temp_out_dir.exists()
            and not os.path.islink(temp_out_dir)
        ):
            shutil.rmtree(temp_out_dir)


def build_release_descriptor_payload(repo_root: Path) -> dict[str, Any]:
    from paper1.nvidia_contract import (
        compute_shared_calibration_config_sha256,
        load_campaign,
    )

    file_digests = compute_repo_source_file_digests(repo_root)
    build_code_sha = compute_build_code_sha256(file_digests)
    patch_sha = file_digests[PINNED_PATCH_RELPATH]
    dockerfile_sha = file_digests["environment/nvidia/Dockerfile"]
    contract_sha = file_digests["configs/nvidia-campaign-v1.toml"]
    workload_manifest_rel = "environment/nvidia/release-assets-v1/manifest.json"
    workload_manifest_sha = _sha256_file(repo_root / workload_manifest_rel)

    v2_main_cfg = load_campaign(repo_root / "configs" / "nvidia-campaign-v2-main.toml")
    v2_pilot_cfg = load_campaign(repo_root / "configs" / "nvidia-campaign-v2-pilot.toml")
    v2_dev_cfg = load_campaign(repo_root / "configs" / "nvidia-campaign-v2-dev.toml")
    v2_final_cfg = load_campaign(repo_root / "configs" / "nvidia-campaign-v2-final.toml")
    v3_phase_entries: dict[str, Any] = {}
    for phase_key, v3_id in V3_PHASE_CAMPAIGNS:
        v3_rel = f"configs/{v3_id}.toml"
        v3_cfg = load_campaign(repo_root / v3_rel)
        v3_phase_entries[phase_key] = {
            "campaign_id": v3_id,
            "contract_path": v3_rel,
            "contract_sha256": file_digests[v3_rel],
            "contract_mode": v3_cfg.resolved_contract_mode.value,
            "shared_calibration_config_sha256": compute_shared_calibration_config_sha256(v3_cfg),
        }

    from paper1.nvidia_contract import expand_runs

    v4_campaign_entries: dict[str, Any] = {}
    for v4_id in V4_RELEASE_CAMPAIGNS:
        v4_rel = f"configs/{v4_id}.toml"
        v4_cfg = load_campaign(repo_root / v4_rel)
        v4_campaign_entries[v4_id] = {
            "campaign_id": v4_id,
            "contract_path": v4_rel,
            "contract_sha256": file_digests[v4_rel],
            "contract_mode": v4_cfg.resolved_contract_mode.value,
            "schema_version": v4_cfg.schema_version,
            "runs": len(expand_runs(v4_cfg)),
        }

    models_payload: dict[str, Any] = {}
    for key, desc in PINNED_MODEL_ASSET_DESCRIPTORS.items():
        models_payload[key] = {
            "model_key": desc.model_key,
            "role": desc.role,
            "repo_id": desc.repo_id,
            "revision": desc.revision,
            "local_tokenizer_dir": desc.local_tokenizer_dir,
            "local_tokenizer_snapshot": desc.local_tokenizer_dir,
            "local_snapshot_status": AssetStatus.TOKENIZER_ONLY.value,
            "full_weights_status": "PENDING_GPU_HOST_TRANSFER",
            "required_metadata_files": {
                fname: {
                    "filename": fdesc.filename,
                    "sha256": fdesc.sha256,
                    "size_bytes": fdesc.size_bytes,
                }
                for fname, fdesc in sorted(desc.required_metadata_files.items())
            },
            "required_weight_files": list(desc.required_weight_files),
            "weight_file_digests": dict(desc.weight_file_digests),
        }

    return {
        "schema_version": "paper1-nvidia-release-v2",
        "release_id": "paper1-nvidia-release-v2-20261023",
        "campaign_id": "nvidia-campaign-v1",
        "contract_path": "configs/nvidia-campaign-v1.toml",
        "contract_sha256": contract_sha,
        "study_contract": {
            "campaign_id": "nvidia-campaign-v2-main",
            "contract_path": "configs/nvidia-campaign-v2-main.toml",
            "contract_sha256": file_digests["configs/nvidia-campaign-v2-main.toml"],
            "contract_mode": v2_main_cfg.resolved_contract_mode.value,
            "shared_calibration_config_sha256": compute_shared_calibration_config_sha256(
                v2_main_cfg
            ),
        },
        "phase_campaigns": {
            "PILOT": {
                "campaign_id": "nvidia-campaign-v2-pilot",
                "contract_path": "configs/nvidia-campaign-v2-pilot.toml",
                "contract_sha256": file_digests["configs/nvidia-campaign-v2-pilot.toml"],
                "contract_mode": v2_pilot_cfg.resolved_contract_mode.value,
                "shared_calibration_config_sha256": compute_shared_calibration_config_sha256(
                    v2_pilot_cfg
                ),
            },
            "DEVELOPMENT": {
                "campaign_id": "nvidia-campaign-v2-dev",
                "contract_path": "configs/nvidia-campaign-v2-dev.toml",
                "contract_sha256": file_digests["configs/nvidia-campaign-v2-dev.toml"],
                "contract_mode": v2_dev_cfg.resolved_contract_mode.value,
                "shared_calibration_config_sha256": compute_shared_calibration_config_sha256(
                    v2_dev_cfg
                ),
            },
            "FINAL": {
                "campaign_id": "nvidia-campaign-v2-final",
                "contract_path": "configs/nvidia-campaign-v2-final.toml",
                "contract_sha256": file_digests["configs/nvidia-campaign-v2-final.toml"],
                "contract_mode": v2_final_cfg.resolved_contract_mode.value,
                "shared_calibration_config_sha256": compute_shared_calibration_config_sha256(
                    v2_final_cfg
                ),
            },
        },
        "phase_campaigns_v3": v3_phase_entries,
        "phase_campaigns_v4": v4_campaign_entries,
        "build_code_sha256": build_code_sha,
        "container_image": {
            "upstream_image": "vllm/vllm-openai:v0.25.0",
            "upstream_index_digest": PINNED_BASE_IMAGE_INDEX_DIGEST,
            "linux_amd64_digest": PINNED_BASE_IMAGE_LINUX_AMD64_DIGEST,
            "dockerfile_from_digest": PINNED_BASE_IMAGE_LINUX_AMD64_DIGEST,
            "dockerfile_path": "environment/nvidia/Dockerfile",
            "dockerfile_sha256": dockerfile_sha,
            "build_script_path": "environment/nvidia/build-release.sh",
            "platform_digests": {
                "linux/amd64": PINNED_BASE_IMAGE_LINUX_AMD64_DIGEST,
            },
            "built_image_tag": "paper1-nvidia-harness:0.1.0",
            "built_image_digest": "PENDING_DOCKER_DAEMON_BUILD",
            "built_image_digest_status": "PENDING_DOCKER_DAEMON_BUILD",
            "qualification_status": "PENDING_GPU_QUALIFICATION",
        },
        "upstream_vllm": {
            "version": PINNED_VLLM_VERSION,
            "commit": PINNED_VLLM_COMMIT,
            "git_commit": PINNED_VLLM_COMMIT,
            # The image's wheel is built from the parent of the tag commit; see the note at
            # PINNED_VLLM_IMAGE_BUILD_COMMIT.
            "image_build_commit": PINNED_VLLM_IMAGE_BUILD_COMMIT,
            "image_build_commit_id": PINNED_VLLM_IMAGE_COMMIT_ID,
            "image_build_commit_difference": [
                "vllm/model_executor/layers/fused_moe/layer.py (docstring)",
                "vllm/v1/kv_offload/tiering/p2p/manager.py (type annotation)",
            ],
            "source_manifest_sha256": PINNED_VLLM_MANIFEST_SHA256,
            "base_image": f"vllm/vllm-openai:v0.25.0@{PINNED_BASE_IMAGE_LINUX_AMD64_DIGEST}",
            "docker_index_digest": PINNED_BASE_IMAGE_INDEX_DIGEST,
            "docker_linux_amd64_digest": PINNED_BASE_IMAGE_LINUX_AMD64_DIGEST,
            "admission_patch_path": PINNED_PATCH_RELPATH,
            "admission_patch_sha256": patch_sha,
            "upstream_python": "/usr/bin/python3",
            "harness_venv": "/opt/paper1-harness-venv",
            "required_cli_flags": list(REQUIRED_VLLM_CLI_FLAGS),
        },
        "models": models_payload,
        "workload_assets": {
            "asset_dir": "environment/nvidia/release-assets-v1",
            "asset_root": "environment/nvidia/release-assets-v1",
            "attempt_counts": {
                "MEASUREMENT": 369600,
                "MEASUREMENT_CLOSED": 211200,
                "MEASUREMENT_OPEN": 158400,
                "WARMUP_CLOSED": 42240,
                "WARMUP_OPEN": 15840,
                "WARMUP_POTENTIAL": 58080,
            },
            "manifest_path": workload_manifest_rel,
            "manifest_sha256": workload_manifest_sha,
            "tokenizer_validation": "LOCAL_TOKENIZER_INPUTS_CHECKED",
        },
        "workload_assets_v2": expected_workload_assets_v2_block(
            repo_root, repo_root / WORKLOAD_ASSETS_V2_MANIFEST
        ),
        "file_digests": file_digests,
    }


def verify_vllm_patch_applies(vllm_source_root: Path, patch_path: Path) -> bool:
    if not vllm_source_root.exists() or not patch_path.exists():
        return False
    proc = subprocess.run(
        [
            "git",
            "-C",
            str(vllm_source_root),
            "apply",
            "--check",
            str(patch_path.resolve()),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.returncode == 0


def verify_authorization(
    payload: Mapping[str, Any],
    *,
    expected_manifest_sha256: str | None = None,
    expected_scope: str | None = None,
) -> AuthorizationCheck:
    if not isinstance(payload, Mapping):
        return AuthorizationCheck(
            authorized=False,
            reasons=("INVALID_AUTHORIZATION_PAYLOAD",),
        )
    reasons: list[str] = []
    manifest_sha = payload.get("manifest_sha256")
    if not isinstance(manifest_sha, str) or not _HEX64_RE.match(manifest_sha):
        reasons.append("INVALID_MANIFEST_SHA256")
    elif (
        expected_manifest_sha256 is not None
        and manifest_sha != expected_manifest_sha256
    ):
        reasons.append("MANIFEST_SHA256_MISMATCH")

    run_scope = payload.get("run_scope")
    stage_scope = payload.get("stage_scope")
    valid_scopes = {"qualify", "pilot", "main", "prepare-assets"}
    if not (
        run_scope in valid_scopes
        or (
            isinstance(run_scope, str)
            and bool(run_scope.strip())
            and stage_scope in valid_scopes
        )
    ):
        reasons.append("INVALID_RUN_SCOPE")
    elif expected_scope is not None:
        if expected_scope == "prepare-assets":
            if (
                (run_scope != "prepare-assets" and stage_scope != "prepare-assets")
                or run_scope in {"qualify", "pilot", "main"}
                or stage_scope in {"qualify", "pilot", "main"}
            ):
                reasons.append(f"SCOPE_MISMATCH:expected={expected_scope}")
        elif run_scope != expected_scope and stage_scope != expected_scope:
            reasons.append(f"SCOPE_MISMATCH:expected={expected_scope}")

    max_seconds = payload.get("max_seconds")
    if (
        not isinstance(max_seconds, (int, float))
        or isinstance(max_seconds, bool)
        or max_seconds <= 0
    ):
        reasons.append("INVALID_MAX_SECONDS")

    max_usd = payload.get("max_usd")
    if (
        not isinstance(max_usd, (int, float))
        or isinstance(max_usd, bool)
        or max_usd <= 0
    ):
        reasons.append("INVALID_MAX_USD")

    if stage_scope not in valid_scopes:
        for sig_key in ("researcher_signature", "supervisor_signature"):
            sig = payload.get(sig_key)
            if not isinstance(sig, str) or not sig.strip():
                reasons.append(f"MISSING_{sig_key.upper()}")
    else:
        auth_by = payload.get("authorized_by")
        sig = payload.get("researcher_signature")
        if (not isinstance(auth_by, str) or not auth_by.strip()) and (
            not isinstance(sig, str) or not sig.strip()
        ):
            reasons.append("MISSING_AUTHORIZED_BY")

    return AuthorizationCheck(authorized=len(reasons) == 0, reasons=tuple(reasons))


def verify_compatibility(
    response_fixtures: Sequence[Mapping[str, Any]],
    cli_mapping: Mapping[str, Any],
) -> VersionCompatibilityResult:
    errors: list[str] = []
    if cli_mapping.get("vllm_version") != "0.25.0":
        errors.append("UNEXPECTED_VLLM_VERSION")
    if cli_mapping.get("vllm_commit") != PINNED_VLLM_COMMIT:
        errors.append("UNEXPECTED_VLLM_COMMIT")
    if cli_mapping.get("source_manifest_sha256") != PINNED_VLLM_MANIFEST_SHA256:
        errors.append("UNEXPECTED_SOURCE_MANIFEST_SHA256")

    cli_help_sha = cli_mapping.get("cli_help_sha256")
    if not isinstance(cli_help_sha, str) or not _HEX64_RE.match(cli_help_sha):
        errors.append("MISSING_CLI_HELP_HASH")

    supported_flags = set(cli_mapping.get("supported_flags", ()))
    required_flags = tuple(cli_mapping.get("required_flags", ()))
    if not required_flags:
        errors.append("MISSING_REQUIRED_FLAGS")
    for flag in required_flags:
        if flag not in supported_flags:
            errors.append("UNSUPPORTED_CLI_FLAG")
            break

    if not response_fixtures:
        errors.append("MISSING_RESPONSE_FIXTURES")

    fixture_hashes: list[str] = []
    for fixture in response_fixtures:
        f_hash = fixture.get("fixture_sha256")
        if not isinstance(f_hash, str) or not _HEX64_RE.match(f_hash):
            errors.append("MISSING_RESPONSE_FIXTURE_HASH")
            break
        usage = fixture.get("usage")
        metrics = fixture.get("metrics")
        if not isinstance(usage, Mapping) or not isinstance(metrics, Mapping):
            errors.append("MALFORMED_RESPONSE_FIXTURE")
            break
        fixture_hashes.append(f_hash)

    if errors:
        return VersionCompatibilityResult(
            version_compatibility_verified=False,
            evidence_sha256="",
            errors=tuple(errors),
        )

    canonical = json.dumps(
        {
            "vllm_commit": PINNED_VLLM_COMMIT,
            "source_manifest_sha256": PINNED_VLLM_MANIFEST_SHA256,
            "cli_help_sha256": cli_help_sha,
            "fixture_hashes": fixture_hashes,
            "required_flags": list(required_flags),
        },
        sort_keys=True,
    ).encode("utf-8")
    return VersionCompatibilityResult(
        version_compatibility_verified=True,
        evidence_sha256=_sha256_bytes(canonical),
        errors=(),
    )


def _parse_kv_lines(text: str) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for line in text.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            parsed[k.strip()] = v.strip()
    return parsed


def capture_runtime(probe_runner: Callable[[str], str]) -> RuntimeEvidence:
    uname_full = probe_runner("uname").strip()
    uname_s = probe_runner("uname -s").strip()
    uname_m = probe_runner("uname -m").strip()
    if uname_s and uname_m:
        os_name, arch = uname_s, uname_m
    elif " " in uname_full:
        os_name, arch = uname_full.split(" ", 1)
    else:
        os_name, arch = uname_full or "Unknown", "unknown"

    py_ver = probe_runner("python").strip() or "3.12"
    smi_out = probe_runner("nvidia-smi").strip()
    if not smi_out:
        return RuntimeEvidence(
            os_name=os_name,
            arch=arch,
            python_version=py_ver,
            captured_on_gpu_host=False,
            gpu_health_checked=False,
        )

    kv = _parse_kv_lines(smi_out)
    gpu_count = int(kv.get("gpu_count", "1") or "1")
    driver = kv.get("driver_version", "")
    gpu_name = kv.get("gpu_name", "")
    gpu_uuid = kv.get("gpu_uuid", "")
    mem_mib = int(kv.get("memory_total_mib", "0") or "0")
    mig_mode = kv.get("mig_mode", "")
    temp_str = kv.get("temperature_c", "")
    gpu_temp: float | None = None
    if temp_str:
        try:
            gpu_temp = float(temp_str)
        except ValueError:
            gpu_temp = None

    vllm_help = probe_runner("vllm --help=all").strip()
    serving_cfg = probe_runner("serving-config").strip()
    help_sha = _sha256_bytes(vllm_help.encode("utf-8")) if vllm_help else ""
    cfg_sha = _sha256_bytes(serving_cfg.encode("utf-8")) if serving_cfg else ""

    pids_raw = probe_runner("foreign-gpu-pids").strip()
    foreign_pids: list[int] = []
    if pids_raw:
        for tok in pids_raw.replace(",", " ").split():
            try:
                foreign_pids.append(int(tok))
            except ValueError:
                pass

    revs_raw = probe_runner("model-revisions").strip()
    observed_revs: dict[str, str] | None = None
    if revs_raw:
        try:
            loaded = json.loads(revs_raw)
            if isinstance(loaded, dict):
                observed_revs = {str(k): str(v) for k, v in loaded.items()}
        except json.JSONDecodeError:
            observed_revs = None

    return RuntimeEvidence(
        os_name=os_name,
        arch=arch,
        python_version=py_ver,
        captured_on_gpu_host=True,
        gpu_health_checked=bool(driver and gpu_count >= 1),
        gpu_count=gpu_count,
        driver_version=driver,
        gpu_name=gpu_name,
        gpu_uuid=gpu_uuid,
        gpu_total_memory_mib=mem_mib,
        mig_mode=mig_mode,
        vllm_cli_help_sha256=help_sha,
        effective_serving_config_sha256=cfg_sha,
        foreign_gpu_pids=tuple(foreign_pids),
        observed_model_revisions=observed_revs,
        gpu_temperature_c=gpu_temp,
    )


def sanitize_log_text(text: str) -> str:
    redacted = text
    redacted = _SECRET_PATTERNS[0].sub("[REDACTED_SECRET]", redacted)
    redacted = _SECRET_PATTERNS[1].sub("[REDACTED_SECRET]", redacted)
    redacted = _SECRET_PATTERNS[2].sub(r"\1[REDACTED_SECRET]", redacted)
    redacted = _SECRET_PATTERNS[3].sub(r"\1[REDACTED_SECRET]", redacted)
    redacted = _SECRET_PATTERNS[4].sub(r"\1[REDACTED_SECRET]\3", redacted)
    return redacted


def build_session_instructions(
    *,
    campaign_id: str,
    image_digest: str,
    release_archive_path: str,
    ssh_host: str,
    ssh_port: int,
    ssh_user: str,
    local_inbox_dir: str,
    authorized_max_usd: float,
) -> SessionInstructions:
    if not _IMAGE_DIGEST_RE.match(image_digest):
        raise ValueError("image_digest must be a pinned sha256 digest")

    env_contents = "\n".join(
        [
            f"CAMPAIGN_ID={campaign_id}",
            f"IMAGE_DIGEST={image_digest}",
            f"RELEASE_ARCHIVE_PATH={release_archive_path}",
            f"SSH_HOST={ssh_host}",
            f"SSH_PORT={ssh_port}",
            f"SSH_USER={ssh_user}",
            f"LOCAL_INBOX_DIR={local_inbox_dir}",
            f"AUTHORIZED_MAX_USD={authorized_max_usd:.2f}",
            "SSH_STRICT_HOST_KEY_CHECKING=yes",
        ]
    )
    preflight_cmd = (
        f"ssh -p {ssh_port} -o StrictHostKeyChecking=yes {ssh_user}@{ssh_host} "
        f"'paper1ctl qualify --campaign {campaign_id}'"
    )
    rsync_cmd = (
        f"rsync -avz --checksum -e 'ssh -p {ssh_port} -o StrictHostKeyChecking=yes' "
        f"{ssh_user}@{ssh_host}:/workspace/campaigns/{campaign_id}/ {local_inbox_dir}/{campaign_id}/"
    )
    return SessionInstructions(
        campaign_id=campaign_id,
        env_file_contents=env_contents,
        preflight_command=preflight_cmd,
        rsync_pull_command=rsync_cmd,
    )


def validate_workload_asset_bundle(asset_dir: Path) -> bool:
    manifest_path = asset_dir / "manifest.json"
    prompts_path = asset_dir / "prompts.jsonl"
    calibration_path = asset_dir / "calibration.json"
    if (
        not manifest_path.exists()
        or not prompts_path.exists()
        or not calibration_path.exists()
    ):
        return False
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return False

    files = manifest.get("files")
    if not isinstance(files, Mapping):
        return False

    for fname in ("prompts.jsonl", "calibration.json"):
        expected = files.get(fname)
        actual = _sha256_bytes((asset_dir / fname).read_bytes())
        if expected != actual:
            return False
    return True


def export_release_assets(
    bundle: Any,
    out_dir: Path,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    if repo_root is None:
        repo_root = Path(__file__).resolve().parents[2]

    prompts_lines = [
        json.dumps(asdict(item), sort_keys=True) for item in bundle.items
    ]
    prompts_bytes = ("\n".join(prompts_lines) + "\n").encode("utf-8")
    prompts_path = out_dir / "prompts.jsonl"
    prompts_path.write_bytes(prompts_bytes)
    prompts_sha = _sha256_bytes(prompts_bytes)

    calibration_payload = {
        "schema_version": bundle.schema_version,
        "seed": bundle.seed,
        "tokenizer_revisions": dict(bundle.tokenizer_revisions),
        "calib_short_count": sum(
            1 for x in bundle.items if x.stratum == "calib_short"
        ),
        "calib_long_count": sum(
            1 for x in bundle.items if x.stratum == "calib_long"
        ),
    }
    calibration_bytes = (
        json.dumps(calibration_payload, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")
    calibration_path = out_dir / "calibration.json"
    calibration_path.write_bytes(calibration_bytes)
    calibration_sha = _sha256_bytes(calibration_bytes)

    files_map: dict[str, str] = {
        "prompts.jsonl": prompts_sha,
        "calibration.json": calibration_sha,
    }
    for lock_name in ("pyproject.toml", "uv.lock"):
        src = repo_root / lock_name
        if src.exists():
            data = src.read_bytes()
            files_map[lock_name] = _sha256_bytes(data)

    manifest_payload = {
        "schema_version": bundle.schema_version,
        "bundle_manifest_sha256": bundle.manifest_sha256,
        "seed": bundle.seed,
        "tokenizer_revisions": dict(bundle.tokenizer_revisions),
        "item_count": len(bundle.items),
        "files": files_map,
    }
    manifest_bytes = (
        json.dumps(manifest_payload, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")
    manifest_path = out_dir / "manifest.json"
    manifest_path.write_bytes(manifest_bytes)
    manifest_file_sha = _sha256_bytes(manifest_bytes)

    return {
        "manifest_sha256": bundle.manifest_sha256,
        "manifest_file_sha256": manifest_file_sha,
        "files": {
            "manifest.json": manifest_file_sha,
            **files_map,
        },
    }


@dataclass(frozen=True)
class SourceFile:
    path: str
    sha256: str
    size_bytes: int


@dataclass(frozen=True)
class SourceInventory:
    root: Path
    files: tuple[SourceFile, ...]
    lock_files: tuple[str, ...]
    build_code_sha256: str


@dataclass(frozen=True)
class RateProbe:
    """Measured facts used for a provisional duration estimate.

    Closed/serial runs require ``requests_per_second``. Open-loop runs instead
    use the last offset from their already-frozen schedule, so callers need not
    invent a throughput value for them.
    """

    requests_per_second: float | None
    last_scheduled_arrival_offset_s: float | None = None
    calibrated_drain_seconds: float = 0.0
    source: str = "measured probe"


@dataclass(frozen=True)
class BudgetVariable:
    run_id: str
    arrival_mode: str
    attempt_budget: int
    requests_per_second: float | None
    last_scheduled_arrival_offset_s: float | None
    variable_seconds: float
    calibrated_drain_seconds: float
    source: str


@dataclass(frozen=True)
class BudgetReport:
    lower_seconds: float
    base_seconds: float
    upper_seconds: float
    cost_lower: float
    cost_base: float
    cost_upper: float
    is_estimate: bool
    sources: tuple[str, ...]
    variables: tuple[BudgetVariable, ...]
    lower_assumption: str
    base_assumption: str
    upper_assumption: str

    @property
    def assumptions(self) -> str:
        """Compatibility summary for callers that previously consumed one string."""
        return f"{self.lower_assumption} {self.base_assumption} {self.upper_assumption}"


_FORBIDDEN_PARTS = frozenset(
    {
        ".git",
        ".ssh",
        "raw",
        "history",
        "sealed-final",
        "weights",
        "models",
        "checkpoints",
    }
)
_FORBIDDEN_SUFFIXES = (
    ".pem",
    ".key",
    ".p12",
    ".safetensors",
    ".bin",
    ".pt",
    ".pth",
    ".gguf",
)
_FORBIDDEN_NAMES = frozenset(
    {
        ".netrc",
        "credentials",
        "credentials.json",
        "id_rsa",
        "id_dsa",
        "id_ecdsa",
        "id_ed25519",
        "authorized_keys",
    }
)
_LOCK_NAMES = frozenset(
    {"package-lock.json", "pnpm-lock.yaml", "yarn.lock", "bun.lock", "bun.lockb"}
)
_CREDENTIAL_SIGNATURES = (
    re.compile(rb"-----BEGIN (?:OPENSSH |RSA |EC |DSA )?PRIVATE KEY-----"),
    re.compile(rb"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(rb"\bsk-[A-Za-z0-9_-]{20,}\b"),
    re.compile(rb"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(rb"\bhf_[A-Za-z0-9]{20,}\b"),
)


def package_release_sources(
    source_root: Path, allowlist: Sequence[str], destination: Path
) -> SourceInventory:
    """Atomically copy exactly allowlisted regular files without consulting Git.

    Every input path component is opened without following symlinks. The source
    allowlist can include untracked files, but raw/history/model paths and narrow
    credential signatures fail closed. Publication is an atomic no-replace rename.
    """
    source_root, destination = Path(source_root), Path(destination)
    if os.path.lexists(destination):
        raise FileExistsError(destination)
    if not allowlist or len(set(allowlist)) != len(allowlist):
        raise ValueError("source allowlist must be non-empty and unique")
    source_absolute, destination_absolute = source_root.absolute(), destination.absolute()
    if (
        source_absolute == destination_absolute
        or destination_absolute in source_absolute.parents
    ):
        raise ValueError("source and destination must not overlap")

    source_fd = _open_directory(source_root)
    os.close(source_fd)
    selected: list[tuple[str, bytes]] = []
    for raw_name in allowlist:
        relative = _validate_allowlist_path(raw_name)
        contents = _read_regular(source_root / relative)
        if any(pattern.search(contents) for pattern in _CREDENTIAL_SIGNATURES):
            raise ValueError(f"credential material detected in {relative.as_posix()}")
        selected.append((relative.as_posix(), contents))

    destination.parent.mkdir(parents=True, exist_ok=True)
    parent_fd = _open_directory(destination.parent)
    staging: Path | None = None
    try:
        staging = Path(
            tempfile.mkdtemp(prefix=f".{destination.name}.staging-", dir=destination.parent)
        )
        staging_identity = staging.lstat()
        files: list[SourceFile] = []
        for relative, contents in sorted(selected):
            target = staging / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as handle:
                handle.write(contents)
                handle.flush()
                os.fsync(handle.fileno())
            files.append(SourceFile(relative, _sha_bytes(contents), len(contents)))

        _verify_parent_identity(destination.parent, parent_fd)
        _rename_no_replace(staging, destination)
        staging = None
        _verify_parent_identity(destination.parent, parent_fd)
        published = os.stat(destination.name, dir_fd=parent_fd, follow_symlinks=False)
        if (published.st_dev, published.st_ino) != (
            staging_identity.st_dev,
            staging_identity.st_ino,
        ):
            raise OSError("source package publication identity changed")
    finally:
        if staging is not None and staging.exists() and not staging.is_symlink():
            shutil.rmtree(staging)
        os.close(parent_fd)

    frozen_files = tuple(files)
    return SourceInventory(
        root=destination,
        files=frozen_files,
        lock_files=tuple(row.path for row in frozen_files if _is_lock_file(row.path)),
        build_code_sha256=_sha_bytes(canonical_json_bytes([asdict(row) for row in frozen_files])),
    )


def estimate_budget(
    plans: Sequence[RunPlan],
    probe_rates: Mapping[str, RateProbe],
    fixed_seconds: float,
    hourly_rate: float,
) -> BudgetReport:
    """Estimate lower/base/upper time and cost without promising a runtime."""
    if not plans or not _nonnegative(fixed_seconds):
        raise ValueError("plans and fixed_seconds must be finite and non-empty")
    if not _nonnegative(hourly_rate):
        raise ValueError("hourly_rate must be finite and non-negative")
    if any(type(plan) is not RunPlan for plan in plans):
        raise ValueError("plans must contain RunPlan values")
    run_ids = [plan.run_id for plan in plans]
    if len(run_ids) != len(set(run_ids)):
        raise ValueError("duplicate run_id values are forbidden")
    if set(probe_rates) != set(run_ids):
        raise ValueError("probe rates must match plan run_id values exactly")

    variable_total = 0.0
    drains = 0.0
    sources: list[str] = []
    variables: list[BudgetVariable] = []
    for plan in plans:
        if type(plan.attempt_budget) is not int or plan.attempt_budget <= 0:
            raise ValueError(f"attempt budget must be positive for {plan.run_id}")
        probe = probe_rates[plan.run_id]
        if type(probe) is not RateProbe:
            raise ValueError(f"missing probe facts for {plan.run_id}")
        if type(probe.source) is not str or not probe.source.strip():
            raise ValueError("probe source must be a non-empty string")
        if not _nonnegative(probe.calibrated_drain_seconds):
            raise ValueError("calibrated drain must be finite and non-negative")

        is_open = plan.arrival_mode in {
            ArrivalMode.POISSON_RHO,
            ArrivalMode.PERIODIC_POISSON,
            ArrivalMode.GAMMA_RENEWAL,
        }
        if is_open:
            if not _nonnegative(probe.last_scheduled_arrival_offset_s):
                raise ValueError("open-loop plans require a last scheduled arrival offset")
            if probe.requests_per_second is not None and not _positive(probe.requests_per_second):
                raise ValueError(f"invalid probe rate for {plan.run_id}")
            variable_seconds = float(probe.last_scheduled_arrival_offset_s)
        else:
            if not _positive(probe.requests_per_second):
                raise ValueError(f"invalid probe rate for {plan.run_id}")
            variable_seconds = plan.attempt_budget / float(probe.requests_per_second)

        variable_total += variable_seconds
        drains += float(probe.calibrated_drain_seconds)
        sources.append(f"{plan.run_id}: {probe.source}")
        variables.append(
            BudgetVariable(
                run_id=plan.run_id,
                arrival_mode=plan.arrival_mode.value,
                attempt_budget=plan.attempt_budget,
                requests_per_second=(
                    None
                    if probe.requests_per_second is None
                    else float(probe.requests_per_second)
                ),
                last_scheduled_arrival_offset_s=(
                    None
                    if probe.last_scheduled_arrival_offset_s is None
                    else float(probe.last_scheduled_arrival_offset_s)
                ),
                variable_seconds=variable_seconds,
                calibrated_drain_seconds=float(probe.calibrated_drain_seconds),
                source=probe.source,
            )
        )

    fixed = float(fixed_seconds)
    rate = float(hourly_rate)
    lower = fixed + variable_total
    base = lower + drains
    upper = fixed + 1.5 * (variable_total + drains)
    return BudgetReport(
        lower_seconds=lower,
        base_seconds=base,
        upper_seconds=upper,
        cost_lower=rate * lower / 3600,
        cost_base=rate * base / 3600,
        cost_upper=rate * upper / 3600,
        is_estimate=True,
        sources=tuple(sources),
        variables=tuple(variables),
        lower_assumption=(
            "Lower scenario includes known fixed time plus measured closed/serial throughput "
            "or frozen open-loop last-arrival offsets; it is not a guaranteed minimum."
        ),
        base_assumption=(
            "Base scenario adds calibrated drain observations to the lower planning estimate."
        ),
        upper_assumption=(
            "Upper scenario retains known fixed time and applies a 1.5 planning buffer to "
            "variable time plus drain; the 600-second safety ceiling is an operational stop "
            "limit, not a typical runtime or confidence bound."
        ),
    )


def _validate_allowlist_path(raw_name: object) -> PurePosixPath:
    if type(raw_name) is not str or not raw_name:
        raise ValueError("source allowlist paths must be relative strings")
    relative = PurePosixPath(raw_name)
    if relative.is_absolute() or relative.as_posix() == "." or ".." in relative.parts:
        raise ValueError("source allowlist path escape is forbidden")
    lowered = tuple(part.lower() for part in relative.parts)
    name = lowered[-1]
    if (
        any(part in _FORBIDDEN_PARTS for part in lowered)
        or name == ".env"
        or name.startswith(".env.")
        or name in _FORBIDDEN_NAMES
        or name.endswith(_FORBIDDEN_SUFFIXES)
    ):
        raise ValueError("forbidden source path")
    return relative


def _verify_parent_identity(path: Path, held_fd: int) -> None:
    check_fd = _open_directory(path)
    try:
        current, held = os.fstat(check_fd), os.fstat(held_fd)
        if (current.st_dev, current.st_ino) != (held.st_dev, held.st_ino):
            raise OSError("destination parent changed during publication")
    finally:
        os.close(check_fd)


def _is_lock_file(path: str) -> bool:
    name = PurePosixPath(path).name.lower()
    return name.endswith(".lock") or name in _LOCK_NAMES


def _sha_bytes(contents: bytes) -> str:
    return hashlib.sha256(contents).hexdigest()


def _positive(value: object) -> bool:
    return type(value) in {int, float} and math.isfinite(value) and value > 0


def _nonnegative(value: object) -> bool:
    return type(value) in {int, float} and math.isfinite(value) and value >= 0

