"""Immutable artifact manifests and portable SHA-256 checksum files."""

import hashlib
import json
import os
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

_SECRET_KEYS = frozenset(
    {"api_key", "access_token", "auth_token", "secret", "password", "authorization"}
)
_FINALIZATION_FILES = frozenset({"manifest.json", "SHA256SUMS"})


def sha256_file(path: Path) -> str:
    """Return the SHA-256 digest of a file as lowercase hexadecimal."""
    digest = hashlib.sha256()
    with path.open("rb") as artifact_file:
        for chunk in iter(lambda: artifact_file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json_atomic(path: Path, payload: Mapping[str, object]) -> None:
    """Durably write a JSON object by atomically replacing ``path``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", delete=False
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
            json.dump(payload, temporary_file, indent=2, sort_keys=True)
            temporary_file.write("\n")
            temporary_file.flush()
            os.fsync(temporary_file.fileno())
        os.replace(temporary_path, path)
    except Exception:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
        raise


def finalize_run_bundle(run_dir: Path, manifest: Mapping[str, object]) -> Path:
    """Write immutable finalization metadata and checksums for a run bundle."""
    manifest_path = run_dir / "manifest.json"
    checksums_path = run_dir / "SHA256SUMS"
    if os.path.lexists(manifest_path) or os.path.lexists(checksums_path):
        raise FileExistsError("run bundle has already been finalized")
    if not run_dir.is_dir():
        raise NotADirectoryError(run_dir)

    _reject_secret_keys(manifest)
    checksum_lines = _checksum_lines(run_dir)
    _write_text_atomic(checksums_path, "\n".join(checksum_lines) + ("\n" if checksum_lines else ""))
    write_json_atomic(manifest_path, dict(manifest) | {"finalized": True})
    return manifest_path


def _checksum_lines(run_dir: Path) -> list[str]:
    artifacts = sorted(
        (
            path
            for path in run_dir.rglob("*")
            if path.is_file() and path.relative_to(run_dir).as_posix() not in _FINALIZATION_FILES
        ),
        key=lambda path: path.relative_to(run_dir).as_posix(),
    )
    return [f"{sha256_file(path)}  {path.relative_to(run_dir).as_posix()}" for path in artifacts]


def _write_text_atomic(path: Path, content: str) -> None:
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", delete=False
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
            temporary_file.write(content)
            temporary_file.flush()
            os.fsync(temporary_file.fileno())
        os.replace(temporary_path, path)
    except Exception:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
        raise


def _reject_secret_keys(payload: Mapping[str, object]) -> None:
    for key, value in payload.items():
        if isinstance(key, str) and key.casefold() in _SECRET_KEYS:
            raise ValueError(f"manifest contains prohibited key: {key.casefold()}")
        _reject_secret_keys_in_value(value)


def _reject_secret_keys_in_value(value: Any) -> None:
    if isinstance(value, Mapping):
        _reject_secret_keys(value)
    elif isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        for item in value:
            _reject_secret_keys_in_value(item)
