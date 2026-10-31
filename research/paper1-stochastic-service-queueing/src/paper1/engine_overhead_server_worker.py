"""Private, same-process source-bound server bootstrap (imports stay offline)."""

from __future__ import annotations

import argparse
import importlib
import json
import os
import sys
import uuid
from hashlib import sha256
from pathlib import Path

from paper1.engine_event_source import _open_directory
from paper1.engine_overhead_collection import _check_directory, _read_file, _write_file
from paper1.engine_overhead_environment import child_environment
from paper1.engine_overhead_evidence import (
    LOGGER_SCHEMA_VERSION,
    FileDigest,
    canonical_protected_source_hashes,
)
from paper1.engine_overhead_prepare import (
    _canonical,
    _preparation_payload,
    load_overhead_manifest,
)
from paper1.engine_overhead_source import _inventory, _tree_sha256
from paper1.json_evidence import strict_json_loads

CAPABILITY = "PAPER1_OVERHEAD_AUTHORIZED_MANIFEST_SHA256"
STARTUP_SCHEMA = "paper1.mei_overhead.server_startup.v1"
canonical = _canonical


def _require_no_site(flags=sys.flags):
    if flags.no_site != 1:
        raise ValueError("private worker requires Python -S site isolation")


def atomic_publish(path: Path, raw: bytes) -> None:
    """Durable no-replace publication under a stable, no-follow parent."""
    fd = _open_directory(path.parent)
    temporary = ".evidence-" + uuid.uuid4().hex
    try:
        _write_file(fd, temporary, raw, readonly=True)
        _check_directory(path.parent, fd)
        os.link(temporary, path.name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
        os.unlink(temporary, dir_fd=fd)
        os.fsync(fd)
        _check_directory(path.parent, fd)
        if _read_file(fd, path.name) != raw:
            raise ValueError("published evidence changed")
    finally:
        if temporary in os.listdir(fd):
            os.unlink(temporary, dir_fd=fd)
        os.close(fd)


def confirmed_preparation(manifest: Path):
    preparation = load_overhead_manifest(manifest, require_live=False)
    child_environment(preparation, {})
    fd = _open_directory(manifest.parent)
    try:
        raw = _read_file(fd, manifest.name)
    finally:
        os.close(fd)
    digest = sha256(raw).hexdigest()
    if raw != canonical(_preparation_payload(preparation)) or os.environ.get(CAPABILITY) != digest:
        raise ValueError("missing or mismatched private manifest capability")
    return preparation, digest


def pinned_server_args(preparation) -> list[str]:
    http = preparation.environment_contract["http"]
    scheduler = preparation.environment_contract["scheduler"]
    return ["--model", str(preparation.model_snapshot), "--host", http["host"],
            "--port", str(http["port"]), "--decode-concurrency", str(scheduler["decode_concurrency"]),
            "--prompt-concurrency", str(scheduler["prompt_concurrency"]),
            "--prefill-step-size", str(scheduler["prefill_step_size"]),
            "--prompt-cache-size", str(scheduler["prompt_cache_size"])]


def server_environment(preparation, run, inherited) -> dict[str, str]:
    env = child_environment(preparation, inherited)
    if run.condition.value != "A":
        env.update(PAPER1_MEI_RUN_ID=run.run_id, PAPER1_MEI_SERVER_INSTANCE_ID=run.run_id,
                   PAPER1_MEI_ENABLED="1" if run.condition.value == "C" else "0",
                   PAPER1_MEI_STAGING_DIR=str(Path(preparation.paths["staging_root"]) / run.run_id / "engine"))
    return env


def expected_startup(preparation, run, pid: int) -> dict:
    condition = run.condition.value
    source = preparation.source_preparation
    root = getattr(source, condition.lower() + "_root")
    protected = [item.to_payload() for item in canonical_protected_source_hashes(
        FileDigest(f.relative_path, f.sha256, f.size_bytes)
        for f in source.protected_files if f.condition == condition
    )]
    hashes = {f["relative_path"]: f["sha256"] for f in protected}
    modules = [{"module_name": name, "resolved_path": str(root / relative), "sha256": hashes[relative]}
               for name, relative in (("mlx_lm", "mlx_lm/__init__.py"),
                   ("mlx_lm.generate", "mlx_lm/generate.py"), ("mlx_lm.server", "mlx_lm/server.py"))]
    environment = server_environment(preparation, run, {})
    return {"schema_version": STARTUP_SCHEMA, "study_id": preparation.study_id, "run_id": run.run_id,
            "condition": condition, "pid": pid, "source_root": str(root),
            "source_tree_sha256": getattr(source, condition.lower() + "_tree_sha256"),
            "protected_source_hashes": protected, "resolved_module_paths": modules,
            "logger_enabled": None if condition == "A" else condition == "C",
            "logger_schema_version": None if condition == "A" else LOGGER_SCHEMA_VERSION,
            "instrumentation_environment": [{"name": k, "value": v} for k, v in sorted(environment.items())
                                             if k.startswith("PAPER1_MEI_")],
            "server_argv": pinned_server_args(preparation)}


def read_startup(path: Path, preparation, run, pid: int) -> dict:
    fd = _open_directory(path.parent)
    try:
        raw = _read_file(fd, path.name)
    finally:
        os.close(fd)
    payload = strict_json_loads(raw)
    expected = expected_startup(preparation, run, pid)
    if payload != expected or raw != canonical(expected):
        raise ValueError("server startup identity, paths or hashes mismatch")
    return payload


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--condition-run-id", required=True)
    parser.add_argument("--startup-attestation", type=Path, required=True)
    parser.add_argument("server_args", nargs=argparse.REMAINDER)
    return parser


def main(argv=None) -> int:
    old_path, old_argv, old_bytecode = list(sys.path), sys.argv, sys.dont_write_bytecode
    try:
        _require_no_site()
        args = build_parser().parse_args(argv)
        preparation, _ = confirmed_preparation(args.manifest)
        run = next(r for r in preparation.plan.runs if r.run_id == args.condition_run_id)
        expected_path = Path(preparation.paths["staging_root"]) / run.run_id / "server-startup.json"
        if args.startup_attestation != expected_path or os.path.lexists(expected_path):
            raise ValueError("startup destination is not fresh and manifest-bound")
        if args.server_args != ["--", *pinned_server_args(preparation)]:
            raise ValueError("server argv differs from frozen configuration")
        expected = expected_startup(preparation, run, os.getpid())
        actual_env = {k: v for k, v in os.environ.items() if k.startswith("PAPER1_MEI_")}
        if actual_env != {e["name"]: e["value"] for e in expected["instrumentation_environment"]}:
            raise ValueError("instrumentation environment differs from exact allowlist")
        if any(name == "mlx_lm" or name.startswith("mlx_lm.") for name in sys.modules):
            raise ValueError("mlx_lm was imported before source binding")
        root = Path(expected["source_root"])
        if _tree_sha256(_inventory(root)) != expected["source_tree_sha256"]:
            raise ValueError("source digest mismatch")
        sys.dont_write_bytecode = True
        sys.path.insert(0, str(root))
        modules = {name: importlib.import_module(name)
                   for name in ("mlx_lm", "mlx_lm.server", "mlx_lm.generate")}
        for evidence in expected["resolved_module_paths"]:
            path = Path(modules[evidence["module_name"]].__file__).resolve(strict=True)
            if str(path) != evidence["resolved_path"] or sha256(path.read_bytes()).hexdigest() != evidence["sha256"]:
                raise ValueError("resolved source path/hash mismatch")
        if _tree_sha256(_inventory(root)) != expected["source_tree_sha256"]:
            raise ValueError("source changed during import")
        serving = modules["mlx_lm.server"]
        if run.condition.value != "A":
            control = serving._paper1_configure()
            if control != (expected["logger_enabled"], expected_path.parent / "engine"):
                raise ValueError("logger controls mismatch")
            if serving.get_runtime().enabled is not expected["logger_enabled"]:
                raise ValueError("logger state mismatch")
        atomic_publish(expected_path, canonical(expected))
        sys.argv = [str(root / "mlx_lm/server.py"), *pinned_server_args(preparation)]
        serving.main()
        return 0
    except (ValueError, TypeError, KeyError, OSError, StopIteration, AttributeError, ImportError, json.JSONDecodeError):
        return 2
    finally:
        sys.path[:], sys.argv, sys.dont_write_bytecode = old_path, old_argv, old_bytecode


if __name__ == "__main__":
    raise SystemExit(main())
