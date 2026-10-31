"""Manifest-bound import roots for the composite MLX/harness runtime (offline)."""

from __future__ import annotations

import os
import re
import stat
from hashlib import sha256
from importlib.machinery import PathFinder
from importlib.metadata import Distribution
from pathlib import Path

from paper1.engine_event_source import _open_directory, _read_regular

LEGACY_SCHEMA = "paper1.mei_overhead.child_environment.v1"
SCHEMA = "paper1.mei_overhead.child_environment.v2"
HARNESS_VERSIONS = {"pydantic": "2.13.5", "openai": "3.14.1", "pyarrow": "25.0.1"}
_ROOT = Path(__file__).resolve().parents[2]
_LOADER_OVERRIDE_NAMES = frozenset({"LIBPATH", "SHLIB_PATH", "_RLD_LIST"})


def is_dynamic_loader_override(name):
    return name.startswith(("DYLD_", "LD_")) or name in _LOADER_OVERRIDE_NAMES


def validate_outer_environment(inherited):
    """Reject loader injection before claim; final runner must use `/usr/bin/env -i`."""
    if type(inherited) is not dict or any(
        type(name) is not str or is_dynamic_loader_override(name) for name in inherited
    ):
        raise ValueError(
            "outer dynamic-loader environment is unsafe; final runner must use /usr/bin/env -i"
        )


def _roots(runtime_identity, controller_root=None, harness_root=None):
    launch = Path(runtime_identity["python_launch"]["path"])
    harness = Path(harness_root) if harness_root is not None else _ROOT
    return [Path(controller_root) if controller_root is not None else _ROOT / "src",
            launch.parent.parent / "lib/python3.12/site-packages",
            harness / ".venv/lib/python3.12/site-packages"]


def _closed_roots(runtime_identity, harness_root=None):
    executable = Path(runtime_identity["python_executable"]["path"])
    roots = _roots(runtime_identity, harness_root=harness_root)
    return [
        ("base_stdlib", executable.parent.parent / "lib/python3.12", ("site-packages",)),
        ("runtime_site_packages", roots[1], ()),
        ("harness_site_packages", roots[2], ()),
    ]


def _digest_record(digest, kind: bytes, relative: str, contents: bytes) -> None:
    encoded = relative.encode("utf-8")
    digest.update(kind)
    digest.update(len(encoded).to_bytes(8, "big"))
    digest.update(encoded)
    digest.update(len(contents).to_bytes(8, "big"))
    digest.update(contents)


def _read_tree_file(directory_fd, name):
    try:
        descriptor = os.open(
            name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd
        )
    except OSError as exc:
        raise OSError("closed tree file must be opened no-follow") from exc
    with os.fdopen(descriptor, "rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode):
            raise ValueError("closed tree entry is not a regular file")
        raw = stream.read()
        after = os.fstat(stream.fileno())
        if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) != (
            after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns
        ):
            raise ValueError("closed tree file changed while reading")
        return raw


def _capture_tree_fd(directory_fd, prefix, digest, excluded):
    names = sorted(os.listdir(directory_fd))
    file_count = total_bytes = 0
    for name in names:
        relative = prefix / name
        before = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
        if stat.S_ISDIR(before.st_mode):
            _digest_record(digest, b"D", relative.as_posix() + "/", b"")
            if relative.as_posix() not in excluded:
                try:
                    child_fd = os.open(
                        name,
                        os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                        dir_fd=directory_fd,
                    )
                except OSError as exc:
                    raise OSError("closed tree directory must be opened no-follow") from exc
                try:
                    child_count, child_bytes = _capture_tree_fd(
                        child_fd, relative, digest, excluded
                    )
                finally:
                    os.close(child_fd)
                file_count += child_count
                total_bytes += child_bytes
        elif stat.S_ISREG(before.st_mode):
            raw = _read_tree_file(directory_fd, name)
            _digest_record(digest, b"F", relative.as_posix(), raw)
            file_count += 1
            total_bytes += len(raw)
        else:
            raise ValueError("closed tree contains a symlink or special file")
        after = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
        if (before.st_dev, before.st_ino, before.st_mode, before.st_size, before.st_mtime_ns) != (
            after.st_dev, after.st_ino, after.st_mode, after.st_size, after.st_mtime_ns
        ):
            raise ValueError("closed tree entry changed while reading")
    if sorted(os.listdir(directory_fd)) != names:
        raise ValueError("closed tree directory membership changed while reading")
    return file_count, total_bytes


def capture_closed_tree(root, excluded_subtrees=()):
    """Capture one lexical tree without following links or executing its contents."""
    root = Path(root)
    if (not root.is_absolute() or ".." in root.parts or str(root) != os.path.abspath(root)
            or any(type(item) is not str or not item or "/" in item or item in {".", ".."}
                   for item in excluded_subtrees)
            or len(set(excluded_subtrees)) != len(tuple(excluded_subtrees))):
        raise ValueError("closed tree root or exclusion is unsafe")
    directory_fd = _open_directory(root)
    before = os.fstat(directory_fd)
    digest = sha256()
    try:
        count, total = _capture_tree_fd(
            directory_fd, Path(), digest, frozenset(excluded_subtrees)
        )
        after = os.fstat(directory_fd)
    finally:
        os.close(directory_fd)
    rebound = os.stat(root, follow_symlinks=False)
    identity = lambda value: (value.st_dev, value.st_ino, value.st_mode)
    if identity(before) != identity(after) or identity(before) != identity(rebound):
        raise ValueError("closed tree root binding changed while reading")
    return {"tree_sha256": digest.hexdigest(), "file_count": count, "total_bytes": total}


def validate_child_environment(contract, runtime_identity, *, controller_root=None):
    """Validate a bound contract without importing dependencies or executing code."""
    if contract is None:
        raise ValueError("reprepare required: manifest lacks child environment contract")
    if type(contract) is not dict or contract.get("schema_version") not in {LEGACY_SCHEMA, SCHEMA}:
        raise ValueError("child environment schema or import roots changed")
    fields = {"schema_version", "pythonpath", "distributions"}
    harness_root = None
    if contract["schema_version"] == SCHEMA:
        fields.update(("closed_roots", "harness_root"))
        harness_root = contract.get("harness_root")
        if (
            type(harness_root) is not str
            or not Path(harness_root).is_absolute()
            or ".." in Path(harness_root).parts
            or str(Path(harness_root)) != harness_root
        ):
            raise ValueError("closed harness root is unsafe")
    roots = _roots(runtime_identity, controller_root, harness_root)
    if (set(contract) != fields
            or contract["pythonpath"] != [str(path) for path in roots]
            or type(contract["distributions"]) is not dict
            or set(contract["distributions"]) != set(HARNESS_VERSIONS)):
        raise ValueError("child environment schema or import roots changed")
    for name, version in HARNESS_VERSIONS.items():
        entry = contract["distributions"][name]
        origin = str(roots[2] / name / "__init__.py")
        if (type(entry) is not dict or set(entry) != {"version", "module_origin", "files"}
                or entry["version"] != version or entry["module_origin"] != origin
                or type(entry["files"]) is not list or not entry["files"]):
            raise ValueError("child dependency version or origin changed")
        paths = []
        for item in entry["files"]:
            if (type(item) is not dict or set(item) != {"path", "sha256", "size_bytes"}
                    or type(item["path"]) is not str or not Path(item["path"]).is_absolute()
                    or ".." in Path(item["path"]).parts
                    or not Path(item["path"]).is_relative_to(roots[2].parents[2])
                    or type(item["sha256"]) is not str
                    or re.fullmatch("[0-9a-f]{64}", item["sha256"]) is None
                    or type(item["size_bytes"]) is not int or item["size_bytes"] < 0):
                raise ValueError("child dependency file identity is invalid")
            paths.append(item["path"])
        if paths != sorted(set(paths)) or origin not in paths:
            raise ValueError("child dependency inventory is incomplete or duplicated")
    if contract["schema_version"] == SCHEMA:
        closed = contract["closed_roots"]
        expected = _closed_roots(runtime_identity, harness_root)
        if type(closed) is not list or len(closed) != len(expected):
            raise ValueError("closed execution roots are incomplete")
        for row, (kind, path, exclusions) in zip(closed, expected, strict=True):
            if (type(row) is not dict
                    or set(row) != {"kind", "path", "excluded_subtrees", "tree_sha256",
                                    "file_count", "total_bytes"}
                    or row["kind"] != kind or row["path"] != str(path)
                    or row["excluded_subtrees"] != list(exclusions)
                    or type(row["tree_sha256"]) is not str
                    or re.fullmatch("[0-9a-f]{64}", row["tree_sha256"]) is None
                    or type(row["file_count"]) is not int or row["file_count"] < 0
                    or type(row["total_bytes"]) is not int or row["total_bytes"] < 0):
                raise ValueError("closed execution root identity is invalid")


def capture_child_environment(
    runtime_identity, *, closed=False, controller_root=None, controller_access_root=None,
    harness_root=None,
):
    """Capture only reviewed roots and exact installed libraries, with no imports."""
    harness = Path(harness_root) if harness_root is not None else _ROOT
    roots = _roots(runtime_identity, controller_root, harness)
    access_roots = [
        Path(controller_access_root) if controller_access_root is not None else roots[0],
        *roots[1:],
    ]
    for root in access_roots:
        os.close(_open_directory(root))
    paths = [str(root) for root in roots]
    # The fallback must never select another MLX/Transformers installation.
    mlx = PathFinder.find_spec("mlx", paths)
    if (mlx is None or mlx.origin is not None
            or list(mlx.submodule_search_locations or ()) != [str(roots[1] / "mlx")]):
        raise ValueError("child MLX namespace would be shadowed")
    for name in ("mlx_lm", "transformers"):
        spec = PathFinder.find_spec(name, paths)
        if spec is None or spec.origin != str(roots[1] / name / "__init__.py"):
            raise ValueError("child runtime package would be shadowed")
    distributions = {}
    for name, version in HARNESS_VERSIONS.items():
        matches = list(Distribution.discover(name=name, path=[str(roots[2])]))
        if len(matches) != 1 or matches[0].version != version:
            raise ValueError("reviewed child dependency version is unavailable")
        installed = matches[0]
        spec = PathFinder.find_spec(name, paths)
        if spec is None or spec.origin != str(roots[2] / name / "__init__.py"):
            raise ValueError("child harness dependency would be shadowed")
        files = []
        for relative in installed.files or ():
            if "__pycache__" in relative.parts or relative.suffix == ".pyc":
                continue
            path = Path(os.path.abspath(installed.locate_file(relative)))
            if not path.is_relative_to(harness / ".venv"):
                raise ValueError("child dependency file escapes reviewed environment")
            raw = _read_regular(path)
            files.append({"path": str(path), "sha256": sha256(raw).hexdigest(),
                          "size_bytes": len(raw)})
        distributions[name] = {"version": version, "module_origin": spec.origin,
                               "files": sorted(files, key=lambda item: item["path"])}
    contract = {"schema_version": SCHEMA if closed else LEGACY_SCHEMA,
                "pythonpath": paths, "distributions": distributions}
    if closed:
        contract["harness_root"] = str(harness)
        contract["closed_roots"] = [
            {"kind": kind, "path": str(path), "excluded_subtrees": list(exclusions),
             **capture_closed_tree(path, exclusions)}
            for kind, path, exclusions in _closed_roots(runtime_identity, harness)
        ]
    validate_child_environment(
        contract, runtime_identity, controller_root=controller_root
    )
    return contract


def child_environment(preparation, inherited):
    """One allowlisted Python environment for outer, server and client children."""
    contract = preparation.environment_contract.get("child_environment")
    controller_root = None
    if preparation.schema_version == "paper1.mei_overhead.prepare.v3":
        controller_root = Path(preparation.controller_source["project_root"]) / "src"
    validate_child_environment(
        contract,
        preparation.environment_contract["runtime_identity"],
        controller_root=controller_root,
    )
    # macOS CPython consumes this non-PYTHON-prefixed launcher override too.
    env = {name: value for name, value in inherited.items()
           if not name.startswith(("PYTHON", "PAPER1_MEI_"))
           and name != "__PYVENV_LAUNCHER__"
           and not is_dynamic_loader_override(name)}
    env.update(PYTHONPATH=os.pathsep.join(contract["pythonpath"]),
               PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1", PYTHONSAFEPATH="1")
    return env
