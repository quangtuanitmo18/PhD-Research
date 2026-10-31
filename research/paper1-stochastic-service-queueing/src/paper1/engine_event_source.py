"""Offline, fail-closed preparation of the pinned, isolated MLX-LM research copy."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path, PurePosixPath

from paper1.storage import _rename_no_replace

PINNED_SOURCE_HASHES = {
    "server.py": "cdfcb4ac848636f9927851a0ec7a951584526530cb7832ba58049e4a9144db8b",
    "generate.py": "270778ad53eaca55a8533d82e6752660fe5d2605c4aa0879b48a50a91f69345f",
}
RUNTIME_SHA256 = "ea78bb7174281d7cc10b8df06daa9eeeeedec0ff89b55bab83169ccee0f97931"
PATCH_SHA256 = "66e8f15f01d10d17431fd5bd358e56f80e9a86cc0945ec9bcb20223b1d8a600f"
_HUNK = re.compile(rb"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@[^\n]*\n")


def prepare_engine_copy(
    source_package: Path, destination: Path, patch_path: Path, runtime_path: Path
) -> Path:
    """Publish a new copy; callers cannot override the production source/patch pins."""
    _absent(destination)
    return _prepare_engine_copy(
        source_package,
        destination,
        patch_path,
        runtime_path,
        expected_hashes=PINNED_SOURCE_HASHES,
        expected_patch_sha256=PATCH_SHA256,
        expected_runtime_sha256=RUNTIME_SHA256,
    )


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _json(data: object) -> bytes:
    return json.dumps(data, sort_keys=True, indent=2).encode() + b"\n"


def _absent(path: Path) -> None:
    if os.path.lexists(path):
        raise FileExistsError(path)


def _open_directory(path: Path) -> int:
    """Walk every component with no-follow, including ancestor directories."""
    path = Path(os.path.abspath(path)) if ".." not in Path(path).parts else Path(path)
    if ".." in path.parts:
        raise ValueError("parent traversal is not allowed")
    fd = os.open(path.anchor or ".", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in path.parts[1:] if path.is_absolute() else path.parts:
            try:
                next_fd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            except OSError as exc:
                raise OSError("directory is absent or is a symlink; no-follow required") from exc
            os.close(fd)
            fd = next_fd
        return fd
    except BaseException:
        os.close(fd)
        raise


def _read_regular(path: Path) -> bytes:
    parent_fd = _open_directory(path.parent)
    try:
        try:
            fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=parent_fd)
        except OSError as exc:
            raise OSError("input must be a regular file, not a symlink (no-follow)") from exc
        with os.fdopen(fd, "rb") as stream:
            before = os.fstat(stream.fileno())
            if not stat.S_ISREG(before.st_mode):
                raise ValueError("input must be a regular file")
            contents = stream.read()
            after = os.fstat(stream.fileno())
            if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                raise ValueError("input changed while reading")
            return contents
    finally:
        os.close(parent_fd)


def _source_files(source: Path) -> dict[str, bytes]:
    source_fd = _open_directory(source)
    os.close(source_fd)
    result = {}
    for directory, dirs, files in os.walk(source, followlinks=False):
        parent = Path(directory)
        for name in [*dirs, *files]:
            if (parent / name).is_symlink():
                raise ValueError("symlink in source package")
        dirs[:] = sorted(
            name
            for name in dirs
            if not (
                name.startswith(".")
                or name.endswith((".dist-info", ".egg-info"))
                or name in {"__pycache__", "weights", "checkpoints", "credentials"}
            )
        )
        for name in sorted(files):
            if name.startswith(".") or not (name.endswith(".py") or name == "py.typed"):
                continue
            path = parent / name
            result[path.relative_to(source).as_posix()] = _read_regular(path)
    if "_paper1_events.py" in result:
        raise ValueError("source is already instrumented")
    return result


def _expected_patch_result(
    patch: bytes, files: dict[str, bytes], allowed: set[str]
) -> dict[str, bytes]:
    """Verify every unified hunk at its exact old/new coordinate, without applying it.

    Apple patch can tolerate offsets even with -F0. This independent verifier
    rejects those before invoking patch; the computed bytes are only an oracle
    for checking patch's output, never a replacement-based patch implementation.
    """
    lines = patch.splitlines(keepends=True)
    index, results = 0, {}
    while index < len(lines):
        if not lines[index].startswith(b"--- a/mlx_lm/") or index + 1 >= len(lines):
            raise ValueError("unrecognized patch file header")
        old = lines[index][len(b"--- a/mlx_lm/") :].removesuffix(b"\n").decode("ascii")
        if lines[index + 1] != b"+++ b/mlx_lm/" + old.encode() + b"\n":
            raise ValueError("patch must edit an existing same-name package file")
        path = PurePosixPath(old)
        if path.is_absolute() or ".." in path.parts or old not in allowed or old in results:
            raise ValueError("patch target is not an allowed pinned source file")
        original = files[old].splitlines(keepends=True)
        output, cursor, hunks = [], 0, 0
        index += 2
        while index < len(lines) and lines[index].startswith(b"@@"):
            match = _HUNK.fullmatch(lines[index])
            if match is None:
                raise ValueError("malformed patch hunk")
            old_start, old_count, new_start, new_count = (
                int(match[1]),
                int(match[2] or 1),
                int(match[3]),
                int(match[4] or 1),
            )
            position = old_start - 1 if old_count else old_start
            new_position = new_start - 1 if new_count else new_start
            if position < cursor or position > len(original):
                raise ValueError("patch hunk position is invalid")
            output.extend(original[cursor:position])
            if len(output) != new_position:
                raise ValueError("patch hunk offset is forbidden")
            old_lines, new_lines = [], []
            index += 1
            while index < len(lines) and not lines[index].startswith((b"@@", b"--- ")):
                line = lines[index]
                if not line.endswith(b"\n") or line[:1] not in {b" ", b"-", b"+"}:
                    raise ValueError("unrecognized patch hunk content")
                if line[:1] != b"+":
                    old_lines.append(line[1:])
                if line[:1] != b"-":
                    new_lines.append(line[1:])
                index += 1
            if len(old_lines) != old_count or len(new_lines) != new_count:
                raise ValueError("patch hunk line counts do not match")
            if original[position : position + old_count] != old_lines:
                raise ValueError("patch hunk requires offset, fuzz, reversal or changed source")
            output.extend(new_lines)
            cursor = position + old_count
            hunks += 1
        if not hunks:
            raise ValueError("patch file has no hunks")
        output.extend(original[cursor:])
        results[old] = b"".join(output)
    if not results:
        raise ValueError("empty patch")
    return results


def _write(path: Path, contents: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(contents)


def _apply_patch(staging: Path, patch: bytes, expected: dict[str, bytes]) -> str:
    executable = Path("/usr/bin/patch")
    if not executable.is_file():
        raise OSError("system patch executable is unavailable")
    version = subprocess.run(
        [str(executable), "--version"], capture_output=True, check=True, text=True
    ).stdout.strip()
    for dry_run in (True, False):
        result = subprocess.run(
            [str(executable), "-p1", "-f", "-F", "0", "--posix", *(["-C"] if dry_run else [])],
            input=patch,
            capture_output=True,
            cwd=staging,
            env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"},
            timeout=30,
            check=False,
        )
        diagnostics = (result.stdout + result.stderr).decode("utf-8", "replace")
        if result.returncode or re.search(
            r"offset|fuzz|revers|skip|fail|reject|malformed|unexpected", diagnostics, re.IGNORECASE
        ):
            raise ValueError("system patch did not apply all exact forward hunks")
    for name, data in expected.items():
        if (staging / "mlx_lm" / name).read_bytes() != data:
            raise ValueError("system patch output differs from exact hunk verification")
    return version


def _prepare_engine_copy(
    source_package: Path,
    destination: Path,
    patch_path: Path,
    runtime_path: Path,
    *,
    expected_hashes: dict[str, str],
    expected_patch_sha256: str | None = None,
    expected_runtime_sha256: str | None = None,
) -> Path:
    """Internal fixture seam; the public entry point always supplies the frozen pins."""
    source, destination = Path(source_package), Path(destination)
    _absent(destination)
    if ".." in source.parts or ".." in destination.parts:
        raise ValueError("source/destination traversal is forbidden")
    source_abs, target_abs = source.absolute(), destination.absolute()
    if (
        source_abs == target_abs
        or source_abs in target_abs.parents
        or target_abs in source_abs.parents
    ):
        raise ValueError("source and destination overlap")
    parent_fd = _open_directory(destination.parent)
    staging = None
    try:
        files = _source_files(source)
        original_hashes = {name: _sha(data) for name, data in sorted(files.items())}
        if any(original_hashes.get(name) != value for name, value in expected_hashes.items()):
            raise ValueError("pinned source hash mismatch")
        patch, runtime = _read_regular(Path(patch_path)), _read_regular(Path(runtime_path))
        if expected_patch_sha256 is not None and _sha(patch) != expected_patch_sha256:
            raise ValueError("checked-in patch hash mismatch")
        if expected_runtime_sha256 is not None and _sha(runtime) != expected_runtime_sha256:
            raise ValueError("runtime hash mismatch")
        license_bytes = _read_regular(source.parent / "mlx_lm-0.31.3.dist-info/licenses/LICENSE")
        expected = _expected_patch_result(patch, files, set(expected_hashes))
        staging = Path(
            tempfile.mkdtemp(prefix=f".{destination.name}.staging-", dir=destination.parent)
        )
        staging_identity = staging.stat()
        for name, contents in files.items():
            _write(staging / "mlx_lm" / name, contents)
        _write(staging / "LICENSE", license_bytes)
        _write(staging / "applied.patch", patch)
        version = _apply_patch(staging, patch, expected)
        patched_files = {**files, **expected, "_paper1_events.py": runtime}
        _write(staging / "mlx_lm/_paper1_events.py", runtime)
        actual = {
            p.relative_to(staging / "mlx_lm").as_posix(): p.read_bytes()
            for p in (staging / "mlx_lm").rglob("*")
            if p.is_file()
        }
        if actual != patched_files:
            raise ValueError("patch changed unapproved package contents")
        if _source_files(source) != files:
            raise ValueError("source changed during preparation")
        patched_hashes = {name: _sha(data) for name, data in sorted(patched_files.items())}
        manifest = {
            "instrumentation_version": "mlx-int-v1",
            "mlx_lm_version": "0.31.3",
            "original_files": original_hashes,
            "patched_files": patched_hashes,
            "original_package_sha256": _sha(_json(original_hashes)),
            "patched_package_sha256": _sha(_json(patched_hashes)),
            "runtime_sha256": _sha(runtime),
            "patch_sha256": _sha(patch),
            "patch_executable": "/usr/bin/patch",
            "patch_executable_version": version,
            "patch_verification": "exact_coordinates_and_bytes_zero_fuzz_dry_run_then_apply",
            "output_files": {
                p.relative_to(staging).as_posix(): _sha(p.read_bytes())
                for p in sorted(staging.rglob("*"))
                if p.is_file()
            },
            "output_hash_scope": "all files except this manifest (no recursive self-hash)",
        }
        _write(staging / "manifest.json", _json(manifest))
        current = staging.lstat()
        if (current.st_dev, current.st_ino) != (staging_identity.st_dev, staging_identity.st_ino):
            raise OSError("staging directory changed before publication")
        # Ensure the name returned to the caller still denotes our held parent.
        check_fd = _open_directory(destination.parent)
        try:
            check_stat, parent_stat = os.fstat(check_fd), os.fstat(parent_fd)
            if (check_stat.st_dev, check_stat.st_ino) != (parent_stat.st_dev, parent_stat.st_ino):
                raise OSError("destination parent changed before publication")
        finally:
            os.close(check_fd)
        _rename_no_replace(staging, destination)
        staging = None
        check_fd = _open_directory(destination.parent)
        try:
            check_stat, parent_stat = os.fstat(check_fd), os.fstat(parent_fd)
            if (check_stat.st_dev, check_stat.st_ino) != (parent_stat.st_dev, parent_stat.st_ino):
                raise OSError("destination parent changed after publication")
            published = os.stat(destination.name, dir_fd=check_fd, follow_symlinks=False)
            if (published.st_dev, published.st_ino) != (
                staging_identity.st_dev,
                staging_identity.st_ino,
            ):
                raise OSError("destination changed after publication")
        finally:
            os.close(check_fd)
        return destination / "manifest.json"
    finally:
        if staging is not None and staging.exists() and not staging.is_symlink():
            shutil.rmtree(staging)
        os.close(parent_fd)
