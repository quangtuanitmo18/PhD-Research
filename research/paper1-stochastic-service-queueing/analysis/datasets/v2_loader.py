"""Strict read-only v2 asset loader for Paper 1 synthetic workload datasets."""

from __future__ import annotations

import errno
import json
import os
import unicodedata
from collections.abc import Iterator, Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from paper1.nvidia_contract import canonical_json_bytes
from paper1.nvidia_release import _has_symlink_in_path, _normalize_macos_system_prefix
from paper1.nvidia_workload import (
    _MANIFEST_FIELDS,
    _load_manifest,
    _open_regular,
    _read_regular_bytes,
    _sha256_regular,
    _verify_source_inventory,
    _verify_tokenizer_receipt,
    _walk_regular_files,
    verify_assets,
)

LARGE_FILE_THRESHOLD_BYTES = 10 * 1024 * 1024  # 10 MiB

MANDATORY_INVENTORY_FILES = (
    "measurement-closed-inventory.jsonl",
    "measurement-open-skeleton.jsonl",
    "warmup-closed-inventory.jsonl",
    "warmup-open-skeleton.jsonl",
)

REQUIRED_PROMPT_FIELDS = frozenset({
    "prompt_id", "model_id", "split", "task_class",
    "expected_input_tokens", "output_tokens_max", "messages",
})


class _DictAccessMixin:
    """Shared read-only mapping protocol (`__getitem__`, `__contains__`, `get`, `to_dict`) for audit dataclasses."""

    __slots__ = ()

    def __getitem__(self, item: str) -> Any:
        try:
            return getattr(self, item)
        except AttributeError:
            raise KeyError(item) from None

    def __contains__(self, item: object) -> bool:
        return hasattr(self, str(item))

    def get(self, item: str, default: Any = None) -> Any:
        return getattr(self, item, default)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)  # type: ignore[arg-type]


def extract_prompt_text(prompt: Mapping[str, Any]) -> str:
    """Extracts NFC-normalized UTF-8 text from a prompt dictionary."""
    messages = prompt.get("messages")
    if (
        isinstance(messages, list)
        and len(messages) > 0
        and isinstance(messages[0], dict)
        and "content" in messages[0]
    ):
        raw = messages[0]["content"]
        if not isinstance(raw, str):
            raise ValueError(f"messages content must be str, got {type(raw).__name__}")
        return unicodedata.normalize("NFC", raw)
    for key in ("text", "prompt"):
        if key in prompt and isinstance(prompt[key], str):
            return unicodedata.normalize("NFC", prompt[key])
    raise ValueError(f"unable to extract prompt text from record with keys: {list(prompt.keys())}")


class AssetLoaderError(ValueError):
    """Base exception for all v2 asset loader errors, inheriting from ValueError."""


class SymlinkSecurityError(AssetLoaderError, OSError):
    """Raised when a file or directory is a symbolic link or traverses a symlink."""


class NonRegularFileError(AssetLoaderError, OSError):
    """Raised when a path is not a regular file (e.g. FIFO, socket, directory)."""


class MissingAssetFileError(AssetLoaderError, FileNotFoundError):
    """Raised when a mandatory asset file is missing."""


class MalformedAssetError(AssetLoaderError):
    """Base exception for malformed asset file contents."""


class MalformedJsonError(MalformedAssetError):
    """Raised when a JSON asset is syntactically invalid, truncated, or structurally wrong."""


class CorruptedJsonlLineError(MalformedAssetError):
    """Raised when a JSONL line is corrupted or fails to parse as a JSON object."""

    def __init__(
        self,
        message: str,
        line_number: int | None = None,
        raw_line: str | None = None,
    ) -> None:
        super().__init__(message)
        self.line_number = line_number
        self.raw_line = raw_line


class DuplicatePromptIdError(MalformedAssetError):
    """Raised when duplicate prompt IDs are detected in prompt-bank.json."""

    def __init__(self, message: str, duplicate_ids: tuple[str, ...] = ()) -> None:
        super().__init__(message)
        self.duplicate_ids = duplicate_ids


class FileMutatedDuringReadError(AssetLoaderError, OSError):
    """Raised when st_size or st_mtime_ns changes between file open and completion."""


class DigestMismatchError(AssetLoaderError):
    """Raised when an asset file's computed SHA-256 does not match its expected digest."""


@dataclass(frozen=True, slots=True)
class AssetFileRecord:
    """Immutable metadata and optional content for an individual asset file."""

    relpath: str
    absolute_path: Path
    size_bytes: int
    sha256: str
    raw_bytes: bytes | None


@dataclass(frozen=True, slots=True)
class V2AssetBundle:
    """Immutable bundle containing all parsed v2 assets and file descriptors."""

    root: Path
    files: Mapping[str, AssetFileRecord]
    manifest_raw: dict[str, Any] | None
    campaign_raw: dict[str, Any]
    prompt_bank: list[dict[str, Any]]
    tokenizer_receipt_raw: dict[str, Any] | None


def _is_symlink_error(exc: BaseException) -> bool:
    msg = str(exc).lower()
    return (
        (isinstance(exc, OSError) and exc.errno in (errno.ELOOP, errno.EMLINK))
        or "symlink" in msg
        or "no-follow" in msg
    )


def _decode_json_record(record: AssetFileRecord) -> Any:
    assert record.raw_bytes is not None
    try:
        return json.loads(record.raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MalformedJsonError(f"malformed JSON in {record.relpath}: {exc}") from exc


def stream_inventory_records(inventory_path: Path | str) -> Iterator[dict[str, Any]]:
    """Memory-safe line-by-line generator for .jsonl inventory files."""
    raw_path = Path(inventory_path)
    if ".." in raw_path.parts:
        raise AssetLoaderError("parent traversal is not allowed")

    norm_path = _normalize_macos_system_prefix(raw_path)
    if not norm_path.exists():
        raise MissingAssetFileError(f"inventory file missing: {inventory_path}")
    if not norm_path.is_file():
        raise NonRegularFileError(f"non-regular file forbidden: {raw_path.name}")
    if _has_symlink_in_path(norm_path):
        raise SymlinkSecurityError(f"symlink forbidden: {raw_path.name}")

    try:
        handle = _open_regular(norm_path, "r")
    except OSError as exc:
        if _is_symlink_error(exc):
            raise SymlinkSecurityError(f"symlink forbidden: {raw_path.name}") from exc
        if isinstance(exc, FileNotFoundError):
            raise MissingAssetFileError(f"inventory file missing: {inventory_path}") from exc
        raise
    except ValueError as exc:
        if _is_symlink_error(exc):
            raise SymlinkSecurityError(f"symlink forbidden: {raw_path.name}") from exc
        raise NonRegularFileError(f"non-regular file forbidden: {raw_path.name}") from exc

    with handle:
        before = os.fstat(handle.fileno())
        for line_number, line in enumerate(handle, start=1):
            stripped = line.rstrip("\r\n")
            if not stripped:
                raise CorruptedJsonlLineError(
                    f"corrupted JSONL record at line {line_number} in {raw_path.name}: empty line",
                    line_number=line_number,
                    raw_line=line,
                )
            try:
                record = json.loads(stripped)
            except json.JSONDecodeError as exc:
                raise CorruptedJsonlLineError(
                    f"corrupted JSONL record at line {line_number} in {raw_path.name}: "
                    f"{exc.msg} (col {exc.colno})",
                    line_number=line_number,
                    raw_line=line,
                ) from exc
            if not isinstance(record, dict):
                raise CorruptedJsonlLineError(
                    f"corrupted JSONL record at line {line_number} in {raw_path.name}: "
                    f"expected JSON object, got {type(record).__name__}",
                    line_number=line_number,
                    raw_line=line,
                )
            yield record

        after = os.fstat(handle.fileno())
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise FileMutatedDuringReadError(f"input changed while reading: {raw_path.name}")


def read_v2_assets(asset_root: Path | str) -> V2AssetBundle:
    """Strictly loads v2 assets read-only, verifying regular files and SHA-256 digests."""
    raw_root = Path(asset_root)
    if ".." in raw_root.parts:
        raise AssetLoaderError("parent traversal is not allowed")

    norm_root = _normalize_macos_system_prefix(raw_root)
    if not norm_root.exists():
        raise MissingAssetFileError(f"asset root directory does not exist: {asset_root}")
    if not norm_root.is_dir():
        raise NonRegularFileError(f"asset root must be a directory: {asset_root}")
    if _has_symlink_in_path(norm_root):
        raise SymlinkSecurityError(f"symlink forbidden: {raw_root.name}")

    try:
        walked_paths = _walk_regular_files(norm_root)
    except OSError as exc:
        if _is_symlink_error(exc):
            raise SymlinkSecurityError(str(exc)) from exc
        raise
    except ValueError as exc:
        if _is_symlink_error(exc):
            raise SymlinkSecurityError(str(exc)) from exc
        if "parent traversal" in str(exc).lower():
            raise AssetLoaderError(str(exc)) from exc
        raise NonRegularFileError(str(exc)) from exc

    if (norm_root / "workloads").is_dir():
        workloads_dir = norm_root / "workloads"
    elif (norm_root / "prompt-bank.json").is_file():
        workloads_dir = norm_root
    else:
        raise MissingAssetFileError(
            f"neither 'workloads/' directory nor 'prompt-bank.json' found in {asset_root}"
        )

    files: dict[str, AssetFileRecord] = {}
    for p in walked_paths:
        rel = p.relative_to(norm_root).as_posix()
        st_size = p.stat().st_size
        try:
            file_hash = _sha256_regular(p)
        except ValueError as exc:
            if "input changed while" in str(exc):
                raise FileMutatedDuringReadError(f"input changed while hashing: {rel}") from exc
            raise

        if p.suffix == ".jsonl" or st_size > LARGE_FILE_THRESHOLD_BYTES:
            raw_bytes = None
        else:
            try:
                raw_bytes = _read_regular_bytes(p)
            except ValueError as exc:
                if "input changed while" in str(exc):
                    raise FileMutatedDuringReadError(f"input changed while reading: {rel}") from exc
                raise

        files[rel] = AssetFileRecord(
            relpath=rel,
            absolute_path=p.resolve(),
            size_bytes=st_size,
            sha256=file_hash,
            raw_bytes=raw_bytes,
        )

    campaign_rel = (workloads_dir / "campaign.json").relative_to(norm_root).as_posix()
    if campaign_rel not in files:
        raise MissingAssetFileError(f"mandatory asset file missing: {campaign_rel}")
    campaign_raw = _decode_json_record(files[campaign_rel])
    if (
        not isinstance(campaign_raw, dict)
        or "campaign_id" not in campaign_raw
        or "cells" not in campaign_raw
    ):
        raise MalformedJsonError(
            f"{campaign_rel} must be a JSON object with 'campaign_id' and 'cells'"
        )

    prompt_bank_rel = (workloads_dir / "prompt-bank.json").relative_to(norm_root).as_posix()
    if prompt_bank_rel not in files:
        raise MissingAssetFileError(f"mandatory asset file missing: {prompt_bank_rel}")
    prompt_bank = _decode_json_record(files[prompt_bank_rel])
    if not isinstance(prompt_bank, list):
        raise MalformedJsonError(
            f"prompt bank in {prompt_bank_rel} must be a list of prompt objects"
        )
    if not prompt_bank:
        raise MalformedJsonError(f"prompt bank in {prompt_bank_rel} must not be empty")

    seen_prompt_ids: set[str] = set()
    duplicate_prompt_ids: list[str] = []
    for idx, row in enumerate(prompt_bank):
        if not isinstance(row, dict):
            raise MalformedJsonError(f"prompt bank row {idx} is not a JSON object")
        missing = REQUIRED_PROMPT_FIELDS - set(row)
        if missing:
            raise MalformedJsonError(f"missing required prompt bank field(s): {sorted(missing)}")
        pid = row.get("prompt_id")
        if not isinstance(pid, str) or not pid:
            raise MalformedJsonError(f"prompt bank row {idx} missing valid 'prompt_id'")
        if pid in seen_prompt_ids:
            duplicate_prompt_ids.append(pid)
        else:
            seen_prompt_ids.add(pid)

    if duplicate_prompt_ids:
        dupes = tuple(sorted(set(duplicate_prompt_ids)))
        raise DuplicatePromptIdError(
            f"duplicate deterministic prompt IDs in prompt bank: {dupes}",
            duplicate_ids=dupes,
        )

    for inv_name in MANDATORY_INVENTORY_FILES:
        inv_rel = (workloads_dir / inv_name).relative_to(norm_root).as_posix()
        if inv_rel not in files:
            raise MissingAssetFileError(f"mandatory asset file missing: {inv_rel}")

    manifest_rel = (norm_root / "manifest.json").relative_to(norm_root).as_posix()
    manifest_raw: dict[str, Any] | None = None
    if manifest_rel in files:
        manifest_raw = _decode_json_record(files[manifest_rel])
        if not isinstance(manifest_raw, dict):
            raise MalformedJsonError(f"{manifest_rel} must be a JSON object")
        if "files" in manifest_raw:
            if not isinstance(manifest_raw["files"], dict):
                raise MalformedJsonError(f"'files' in {manifest_rel} must be a JSON object")
            for file_name, expected_sha in manifest_raw["files"].items():
                if not isinstance(file_name, str) or not isinstance(expected_sha, str):
                    raise MalformedJsonError(
                        f"invalid file hash entry in {manifest_rel}: {file_name!r}"
                    )
                if file_name not in files:
                    raise MissingAssetFileError(
                        f"manifest-declared asset file missing: {file_name}"
                    )
                if files[file_name].sha256 != expected_sha:
                    raise DigestMismatchError(
                        f"hash mismatch for {file_name}: expected {expected_sha}, "
                        f"observed {files[file_name].sha256}"
                    )
        if _MANIFEST_FIELDS.issubset(manifest_raw):
            report = verify_assets(_load_manifest(norm_root))
            inv_errors = list(report.errors)
            try:
                _verify_tokenizer_receipt(norm_root, manifest_raw)
                _verify_source_inventory(norm_root, manifest_raw, inv_errors)
            except (ValueError, KeyError, TypeError) as exc:
                inv_errors.append(str(exc))
            unexpected = [
                e for e in inv_errors if "already-installed transformers runtime" not in e
            ]
            if unexpected:
                raise DigestMismatchError(f"verify_assets failed: {unexpected[0]}")

    receipt_rel = (workloads_dir / "tokenizer-input-receipt.json").relative_to(norm_root).as_posix()
    tokenizer_receipt_raw: dict[str, Any] | None = None
    if receipt_rel in files:
        tokenizer_receipt_raw = _decode_json_record(files[receipt_rel])
        if not isinstance(tokenizer_receipt_raw, dict):
            raise MalformedJsonError(f"{receipt_rel} must be a JSON object")

    return V2AssetBundle(
        root=norm_root.resolve(),
        files=files,
        manifest_raw=manifest_raw,
        campaign_raw=campaign_raw,
        prompt_bank=prompt_bank,
        tokenizer_receipt_raw=tokenizer_receipt_raw,
    )


__all__ = [
    "AssetFileRecord", "AssetLoaderError", "CorruptedJsonlLineError", "DigestMismatchError",
    "DuplicatePromptIdError", "FileMutatedDuringReadError", "MalformedAssetError",
    "MalformedJsonError", "MissingAssetFileError", "NonRegularFileError", "SymlinkSecurityError",
    "V2AssetBundle", "canonical_json_bytes", "read_v2_assets", "stream_inventory_records",
]
