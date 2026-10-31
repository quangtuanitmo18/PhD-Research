"""Offline, immutable A/B/C source isolation for the overhead gate."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path

from paper1.engine_event_source import (
    PINNED_SOURCE_HASHES,
    _open_directory,
    _read_regular,
    _source_files,
    prepare_engine_copy,
)
from paper1.storage import _rename_no_replace


@dataclass(frozen=True, slots=True)
class ProtectedSourceFile:
    condition: str
    relative_path: str
    sha256: str
    size_bytes: int


@dataclass(frozen=True, slots=True)
class SourcePreparation:
    a_root: Path
    b_root: Path
    c_root: Path
    a_tree_sha256: str
    b_tree_sha256: str
    c_tree_sha256: str
    protected_files: tuple[ProtectedSourceFile, ...]


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical(data: object) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode() + b"\n"


def _validate_tree_input(root: Path) -> None:
    descriptor = _open_directory(root)
    os.close(descriptor)
    for directory, dirs, files in os.walk(root, followlinks=False):
        parent = Path(directory)
        for name in [*dirs, *files]:
            mode = (parent / name).lstat().st_mode
            if stat.S_ISLNK(mode):
                raise ValueError("symlink in source tree")
            if not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
                raise ValueError("special source entry is not a regular file or directory")


def _strict_destination(destination: Path) -> tuple[Path, Path, int]:
    destination = Path(destination)
    if ".." in destination.parts:
        raise ValueError("destination traversal is forbidden")
    destination = Path(os.path.abspath(destination))
    if os.path.lexists(destination):
        raise FileExistsError(destination)
    parent = destination.parent
    return destination, parent, _open_directory(parent)


def _require_same_directory(path: Path, held_fd: int, stage: str) -> None:
    check_fd = _open_directory(path)
    try:
        current, held = os.fstat(check_fd), os.fstat(held_fd)
        if (current.st_dev, current.st_ino) != (held.st_dev, held.st_ino):
            raise OSError(f"publication parent identity changed {stage}")
    finally:
        os.close(check_fd)


def _write_exclusive(path: Path, contents: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(contents)


def _prepare_original_copy(source_package: Path, destination: Path) -> None:
    files = _source_files(source_package)
    actual_pins = {name: _sha(files[name]) for name in PINNED_SOURCE_HASHES if name in files}
    if actual_pins != PINNED_SOURCE_HASHES:
        raise ValueError("pinned source hash mismatch")
    destination.mkdir()
    for name, contents in sorted(files.items()):
        _write_exclusive(destination / "mlx_lm" / name, contents)
    license_bytes = _read_regular(
        source_package.parent / "mlx_lm-0.31.3.dist-info/licenses/LICENSE"
    )
    _write_exclusive(destination / "LICENSE", license_bytes)
    output_files = {
        path.relative_to(destination).as_posix(): _sha(path.read_bytes())
        for path in sorted(destination.rglob("*"))
        if path.is_file()
    }
    manifest = {
        "condition": "A",
        "mlx_lm_version": "0.31.3",
        "instrumentation": "ABSENT",
        "original_files": {name: _sha(data) for name, data in sorted(files.items())},
        "output_files": output_files,
    }
    _write_exclusive(destination / "manifest.json", _canonical(manifest))


def _original_source_inventory(root: Path) -> dict[str, str]:
    payload = json.loads(_read_regular(root / "manifest.json"))
    original = payload.get("original_files") if type(payload) is dict else None
    if type(original) is not dict or not original:
        raise ValueError("prepared source original-file inventory is absent")
    if any(
        not isinstance(name, str)
        or not isinstance(digest, str)
        or len(digest) != 64
        for name, digest in original.items()
    ):
        raise ValueError("prepared source original-file inventory is invalid")
    return original


def _inventory(root: Path) -> tuple[tuple[str, str, int], ...]:
    descriptor = _open_directory(root)
    os.close(descriptor)
    entries: list[tuple[str, str, int]] = []
    for directory, dirs, files in os.walk(root, followlinks=False):
        parent = Path(directory)
        for name in [*dirs, *files]:
            path = parent / name
            mode = path.lstat().st_mode
            if stat.S_ISLNK(mode):
                raise ValueError("symlink in prepared source tree")
            if not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
                raise ValueError("special entry in prepared source tree")
        dirs.sort()
        for name in sorted(files):
            path = parent / name
            raw = _read_regular(path)
            entries.append((path.relative_to(root).as_posix(), _sha(raw), len(raw)))
    return tuple(entries)


def _tree_sha256(inventory: tuple[tuple[str, str, int], ...]) -> str:
    return _sha(_canonical([
        {"relative_path": path, "sha256": digest, "size_bytes": size}
        for path, digest, size in inventory
    ]))


def _make_read_only(root: Path) -> None:
    for path in sorted(root.rglob("*"), key=lambda item: len(item.parts), reverse=True):
        path.chmod(0o444 if path.is_file() else 0o555)
    root.chmod(0o555)


def _remove_tree(root: Path) -> None:
    if not root.exists() or root.is_symlink():
        return
    for path in root.rglob("*"):
        try:
            path.chmod(0o700 if path.is_dir() else 0o600)
        except OSError:
            pass
    root.chmod(0o700)
    shutil.rmtree(root)


def _protected_files(
    inventories: tuple[tuple[str, tuple[tuple[str, str, int], ...]], ...]
) -> tuple[ProtectedSourceFile, ...]:
    return tuple(
        ProtectedSourceFile(condition, relative_path, digest, size)
        for condition, inventory in inventories
        for relative_path, digest, size in inventory
    )


def prepare_overhead_sources(
    *,
    source_package: Path,
    destination: Path,
    patch_path: Path,
    runtime_path: Path,
) -> SourcePreparation:
    """Publish three disjoint read-only trees without touching installed source."""
    destination, parent, parent_fd = _strict_destination(destination)
    source = Path(source_package)
    if ".." in source.parts:
        raise ValueError("source traversal is forbidden")
    _validate_tree_input(source)
    source_absolute = source.absolute()
    destination_absolute = destination.absolute()
    if source_absolute == destination_absolute or source_absolute in destination_absolute.parents:
        raise ValueError("source and destination overlap")

    staging: Path | None = None
    published = False
    try:
        staging = Path(tempfile.mkdtemp(prefix=f".{destination.name}.staging-", dir=parent))
        staging_identity = staging.stat()
        _require_same_directory(parent, parent_fd, "after staging creation")
        a_root, b_root, c_root = staging / "A", staging / "B", staging / "C"
        _prepare_original_copy(source, a_root)
        prepare_engine_copy(source, b_root, Path(patch_path), Path(runtime_path))
        prepare_engine_copy(source, c_root, Path(patch_path), Path(runtime_path))
        original_inventories = tuple(
            _original_source_inventory(root) for root in (a_root, b_root, c_root)
        )
        if len({tuple(sorted(value.items())) for value in original_inventories}) != 1:
            raise ValueError("source snapshot drifted across A/B/C original-file inventories")
        a_inventory = _inventory(a_root)
        b_inventory = _inventory(b_root)
        c_inventory = _inventory(c_root)
        if b_inventory != c_inventory:
            raise ValueError("independently prepared B/C whole-tree inventories differ")
        if any(path == "mlx_lm/_paper1_events.py" for path, _, _ in a_inventory):
            raise ValueError("condition A contains the recorder")
        for root in (a_root, b_root, c_root):
            _make_read_only(root)
        staging.chmod(0o555)
        _require_same_directory(parent, parent_fd, "before publication")
        _rename_no_replace(staging, destination)
        published = True
        _require_same_directory(parent, parent_fd, "after publication")
        published_stat = os.stat(destination.name, dir_fd=parent_fd, follow_symlinks=False)
        if (published_stat.st_dev, published_stat.st_ino) != (
            staging_identity.st_dev,
            staging_identity.st_ino,
        ):
            raise OSError("published source identity changed after publication")
        inventories = (("A", a_inventory), ("B", b_inventory), ("C", c_inventory))
        return SourcePreparation(
            a_root=destination / "A",
            b_root=destination / "B",
            c_root=destination / "C",
            a_tree_sha256=_tree_sha256(a_inventory),
            b_tree_sha256=_tree_sha256(b_inventory),
            c_tree_sha256=_tree_sha256(c_inventory),
            protected_files=_protected_files(inventories),
        )
    finally:
        if not published and staging is not None:
            _remove_tree(staging)
        os.close(parent_fd)


def attest_overhead_sources(preparation: SourcePreparation) -> None:
    """Rehash every prepared source byte and reject additions or substitutions."""
    if not isinstance(preparation, SourcePreparation):
        raise TypeError("preparation must be SourcePreparation")
    roots = (preparation.a_root, preparation.b_root, preparation.c_root)
    if len({root.parent for root in roots}) != 1:
        raise ValueError("prepared source roots do not share one isolated container")
    if roots[0].parent.stat().st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH):
        raise ValueError("prepared source container became writable")
    resolved = tuple(root.resolve() for root in roots)
    if len(set(resolved)) != 3 or any(
        left in right.parents or right in left.parents
        for index, left in enumerate(resolved)
        for right in resolved[index + 1 :]
    ):
        raise ValueError("prepared source roots are not disjoint")
    inventories = tuple(_inventory(root) for root in roots)
    original_inventories = tuple(_original_source_inventory(root) for root in roots)
    if len({tuple(sorted(value.items())) for value in original_inventories}) != 1:
        raise ValueError("prepared A/B/C original-file inventories differ")
    expected_digests = (
        preparation.a_tree_sha256,
        preparation.b_tree_sha256,
        preparation.c_tree_sha256,
    )
    if tuple(_tree_sha256(value) for value in inventories) != expected_digests:
        raise ValueError("prepared source tree digest changed")
    if inventories[1] != inventories[2]:
        raise ValueError("prepared B/C inventories changed or differ")
    if any(path == "mlx_lm/_paper1_events.py" for path, _, _ in inventories[0]):
        raise ValueError("condition A recorder must remain absent")
    if any(path == "applied.patch" for path, _, _ in inventories[0]):
        raise ValueError("condition A patch must remain absent")
    if _protected_files((("A", inventories[0]), ("B", inventories[1]), ("C", inventories[2]))) != preparation.protected_files:
        raise ValueError("protected source file inventory changed")
    for root in roots:
        if root.stat().st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH):
            raise ValueError("prepared source root became writable")
        for path in root.rglob("*"):
            if path.stat().st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH):
                raise ValueError("prepared source entry became writable")
