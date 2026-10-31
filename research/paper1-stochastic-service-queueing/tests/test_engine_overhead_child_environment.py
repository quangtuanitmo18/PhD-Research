"""Real import-only children: no model, worker main, network or live dispatch."""

import hashlib
import importlib.util
import json
import os
import subprocess
import sys
from copy import deepcopy
from dataclasses import replace
from pathlib import Path

import pytest

from paper1 import engine_overhead_environment as environment
from paper1 import engine_overhead_prepare as prepare
from paper1.engine_overhead_server_worker import server_environment

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "data/interim/mei-overhead-prepared-20260927-seed11-v1/manifest.json"
PYTHON = ROOT / ".venv-mlx/bin/python"
HARNESS_SITE = ROOT / ".venv/lib/python3.12/site-packages"
MLX_SITE = ROOT / ".venv-mlx/lib/python3.12/site-packages"


def test_closed_tree_digest_binds_membership_content_counts_and_empty_directories(tmp_path):
    root = tmp_path / "root"
    (root / "nested/empty").mkdir(parents=True)
    (root / "a.txt").write_bytes(b"A")
    (root / "nested/b.bin").write_bytes(b"BC")

    first = environment.capture_closed_tree(root)
    assert first["file_count"] == 2
    assert first["total_bytes"] == 3
    assert len(first["tree_sha256"]) == hashlib.sha256().digest_size * 2

    (root / "added-empty").mkdir()
    assert environment.capture_closed_tree(root) != first
    (root / "added-empty").rmdir()
    (root / "nested/b.bin").write_bytes(b"BD")
    assert environment.capture_closed_tree(root) != first
    (root / "nested/b.bin").unlink()
    assert environment.capture_closed_tree(root) != first


@pytest.mark.parametrize("entry", ["symlink", "fifo"])
def test_closed_tree_rejects_symlink_and_special_files(tmp_path, entry):
    root = tmp_path / "root"
    root.mkdir()
    if entry == "symlink":
        (root / "bad").symlink_to(tmp_path)
    else:
        os.mkfifo(root / "bad")
    with pytest.raises((ValueError, OSError), match="symlink|special|regular|no-follow"):
        environment.capture_closed_tree(root)


def test_closed_tree_detects_directory_membership_race(tmp_path, monkeypatch):
    root = tmp_path / "root"
    root.mkdir()
    (root / "a").write_bytes(b"a")
    real_listdir = environment.os.listdir
    calls = 0

    def raced(path):
        nonlocal calls
        values = real_listdir(path)
        calls += 1
        return values if calls == 1 else [*values, "late"]

    monkeypatch.setattr(environment.os, "listdir", raced)
    with pytest.raises(ValueError, match="membership.*changed"):
        environment.capture_closed_tree(root)


def test_stdlib_tree_excludes_only_declared_site_packages_subtree(tmp_path):
    root = tmp_path / "python3.12"
    site = root / "site-packages"
    site.mkdir(parents=True)
    (root / "os.py").write_bytes(b"stdlib")
    (site / "unbound.py").write_bytes(b"first")
    first = environment.capture_closed_tree(root, ("site-packages",))

    (site / "unbound.py").write_bytes(b"second")
    assert environment.capture_closed_tree(root, ("site-packages",)) == first
    (root / "os.py").write_bytes(b"changed")
    assert environment.capture_closed_tree(root, ("site-packages",)) != first


def test_closed_tree_rejects_lexical_path_escape(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    with pytest.raises(ValueError, match="unsafe"):
        environment.capture_closed_tree(root / ".." / "root")


@pytest.fixture
def preparation():
    # Read only the frozen manifest: never attest weights, execute workers or write it.
    return prepare._from_payload(json.loads(MANIFEST.read_bytes()))


@pytest.fixture
def outer():
    spec = importlib.util.spec_from_file_location(
        "overhead_import_environment_supervisor", ROOT / "experiments/run_mlx_event_overhead.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def generated_outer_environment(outer, preparation, tmp_path, monkeypatch):
    """Stop exactly at Popen; inspect its env without starting the lifecycle."""
    class Captured(BaseException):
        pass

    captured = {}
    monkeypatch.setattr(outer, "_attest_and_claim", lambda path: (
        preparation, "a" * 64, tmp_path / "lifecycle.json", tmp_path, tmp_path / "exit.json"
    ))

    def capture(argv, **kwargs):
        captured.update(argv=argv, env=kwargs["env"])
        raise Captured

    with pytest.raises(Captured):
        outer._main(["--manifest", str(MANIFEST), "--confirm-overhead-study"],
                    interruption=outer.InterruptionState(), process_factory=capture)
    return captured


def test_real_non_no_site_outer_exits_before_attempt_marker(preparation):
    marker = MANIFEST.parent / "live/lifecycle/outer-attempt"
    assert not marker.exists()
    preparation = replace(preparation, environment_contract={
        **preparation.environment_contract,
        "child_environment": prepare.capture_child_environment(
            preparation.environment_contract["runtime_identity"]
        ),
    })
    env = environment.child_environment(preparation, os.environ)
    result = subprocess.run(
        [str(PYTHON), str(ROOT / "experiments/run_mlx_event_overhead.py"),
         "--manifest", str(MANIFEST), "--confirm-overhead-study"],
        capture_output=True,
        env=env,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 2
    assert not marker.exists()


# Break caught: a src-only child path cannot import the actual reviewed harness
# under .venv-mlx; a reversed path silently selects fallback MLX dependencies.
@pytest.mark.parametrize("layer", ["outer", "server", "client"])
def test_generated_child_environment_imports_pinned_harness_without_loading_mlx(
    preparation, outer, tmp_path, monkeypatch, layer
):
    # New contracts are constructed in memory; never rewrite the frozen v1.
    if hasattr(prepare, "capture_child_environment"):
        preparation = replace(preparation, environment_contract={
            **preparation.environment_contract,
            "child_environment": prepare.capture_child_environment(
                preparation.environment_contract["runtime_identity"]
            ),
        })
    monkeypatch.setenv("PYTHONPATH", "/unreviewed/inherited/path")
    monkeypatch.setenv("PYTHONHOME", "/unreviewed/home")
    monkeypatch.setenv("__PYVENV_LAUNCHER__", "/usr/bin/python3")
    if layer == "outer":
        captured = generated_outer_environment(outer, preparation, tmp_path, monkeypatch)
        assert captured["argv"][0] == str(PYTHON)
        assert captured["argv"][1:4] == [
            "-S", "-m", "paper1.engine_overhead_lifecycle_worker"
        ]
        env = captured["env"]
    else:
        env = server_environment(preparation, preparation.plan.runs[0], os.environ)
    target = {"outer": "lifecycle", "server": "server", "client": "client"}[layer]
    code = f"""
import importlib, importlib.metadata, importlib.machinery, json, sys
importlib.import_module('paper1.engine_overhead_{target}_worker')
names = ('pydantic', 'openai', 'pyarrow')
modules = {{name: importlib.import_module(name) for name in names}}
print(json.dumps({{
  'executable': sys.executable,
  'virtualenv': getattr(sys.modules.get('_virtualenv'), '__file__', None),
  'modules': {{n: [importlib.metadata.version(n), m.__version__, m.__file__]
              for n,m in modules.items()}},
  'runtime': {{n: importlib.machinery.PathFinder.find_spec(n).origin
              for n in ('mlx_lm', 'transformers')}},
  'loaded_model_modules': [n for n in sys.modules if n == 'mlx' or n == 'mlx_lm'
                          or n.startswith(('mlx.', 'mlx_lm.'))],
  'path': sys.path,
}}))
"""
    result = subprocess.run([str(PYTHON), "-S", "-B", "-c", code], env=env, cwd=tmp_path,
                            capture_output=True, text=True, timeout=30, check=False)
    assert result.returncode == 0, result.stderr
    details = json.loads(result.stdout)
    assert details.get("virtualenv") is None
    assert details["executable"] == str(PYTHON)
    assert "__PYVENV_LAUNCHER__" not in env
    assert details["loaded_model_modules"] == []
    assert str(tmp_path) not in details["path"]
    assert "/unreviewed/inherited/path" not in details["path"]
    assert details["path"].index(str(MLX_SITE)) < details["path"].index(str(HARNESS_SITE))
    assert details["modules"] == {
        "pydantic": ["2.13.5", "2.13.5", str(HARNESS_SITE / "pydantic/__init__.py")],
        "openai": ["3.14.1", "3.14.1", str(HARNESS_SITE / "openai/__init__.py")],
        "pyarrow": ["25.0.1", "25.0.1", str(HARNESS_SITE / "pyarrow/__init__.py")],
    }
    assert details["runtime"] == {
        "mlx_lm": str(MLX_SITE / "mlx_lm/__init__.py"),
        "transformers": str(MLX_SITE / "transformers/__init__.py"),
    }


# Break caught: silently constructing new paths for a legacy manifest authorizes
# unbound libraries. Old artifacts remain parseable, but cannot dispatch.
def test_legacy_preparation_requires_reprepare_before_child_environment(preparation):
    with pytest.raises(ValueError, match="reprepare"):
        server_environment(preparation, preparation.plan.runs[0], {})


def test_legacy_outer_rejected_before_claim_or_dispatch(preparation, outer, tmp_path, monkeypatch):
    preparation = replace(preparation, paths={**preparation.paths,
        "lifecycle_root": str(tmp_path), "report_root": str(tmp_path)})
    monkeypatch.setattr(outer, "load_overhead_manifest", lambda *a, **kw: preparation)
    monkeypatch.setattr(outer, "_read_regular", lambda path: outer._canonical(
        outer._preparation_payload(preparation)))
    with pytest.raises(ValueError, match="reprepare"):
        outer._attest_and_claim(MANIFEST)
    assert list(tmp_path.iterdir()) == []


def test_legacy_private_capability_is_not_enough_to_dispatch(preparation, monkeypatch):
    from hashlib import sha256

    from paper1 import engine_overhead_server_worker as server

    monkeypatch.setattr(server, "load_overhead_manifest", lambda *a, **kw: preparation)
    monkeypatch.setenv(server.CAPABILITY, sha256(MANIFEST.read_bytes()).hexdigest())
    with pytest.raises(ValueError, match="reprepare"):
        server.confirmed_preparation(MANIFEST)


def test_child_environment_drops_python_startup_overrides(preparation):
    from paper1.engine_overhead_environment import child_environment

    preparation = replace(preparation, environment_contract={
        **preparation.environment_contract,
        "child_environment": prepare.capture_child_environment(
            preparation.environment_contract["runtime_identity"]),
    })
    env = child_environment(preparation, {"PYTHONHOME": "/unreviewed/home",
        "PYTHONUSERBASE": "/unreviewed/user", "PYTHONPATH": "/unreviewed/path",
        "PYTHONINSPECT": "1", "DYLD_INSERT_LIBRARIES": "/unreviewed/inject.dylib",
        "DYLD_LIBRARY_PATH": "/unreviewed/lib", "DYLD_FRAMEWORK_PATH": "/unreviewed/fw",
        "DYLD_FALLBACK_LIBRARY_PATH": "/unreviewed/fallback", "LD_PRELOAD": "/unreviewed/preload.so",
        "LD_LIBRARY_PATH": "/unreviewed/ldlib", "PATH": "/usr/bin"})
    assert {key for key in env if key.startswith("PYTHON")} == {
        "PYTHONPATH", "PYTHONNOUSERSITE", "PYTHONSAFEPATH", "PYTHONDONTWRITEBYTECODE"}
    assert env["PATH"] == "/usr/bin"
    assert not any(name.startswith(("DYLD_", "LD_")) for name in env)


def test_native_runtime_shadowing_is_rejected_without_import(preparation, tmp_path, monkeypatch):
    from paper1 import engine_overhead_environment as environment

    # Emulate a conflicting harness package in the higher-priority runtime root.
    source, runtime, harness = tmp_path / "src", tmp_path / "native", tmp_path / "harness"
    for root in (source, runtime, harness):
        root.mkdir()
    (runtime / "mlx").mkdir()
    for name in ("mlx_lm", "transformers", "pydantic"):
        package = runtime / name
        package.mkdir()
        (package / "__init__.py").write_text("raise AssertionError('must never execute')\n")
    monkeypatch.setattr(
        environment,
        "_roots",
        lambda identity, controller_root=None, harness_root=None: [
            source, runtime, HARNESS_SITE
        ],
    )
    with pytest.raises(ValueError, match="shadowed"):
        environment.capture_child_environment(preparation.environment_contract["runtime_identity"])


def test_mlx_namespace_shadowing_is_rejected_without_metal_import(preparation, tmp_path, monkeypatch):
    from paper1 import engine_overhead_environment as environment

    source = tmp_path / "src"
    source.mkdir()
    (source / "mlx.py").write_text("raise AssertionError('must never execute')\n")
    monkeypatch.setattr(
        environment,
        "_roots",
        lambda identity, controller_root=None, harness_root=None: [
            source, MLX_SITE, HARNESS_SITE
        ],
    )
    with pytest.raises(ValueError, match="shadowed"):
        environment.capture_child_environment(preparation.environment_contract["runtime_identity"])


@pytest.mark.parametrize("mutation", ["order", "root", "version", "origin", "file_escape", "duplicate"])
def test_child_environment_rejects_unbound_roots_versions_and_inventory(preparation, mutation):
    contract = prepare.capture_child_environment(preparation.environment_contract["runtime_identity"])
    if mutation == "order":
        contract["pythonpath"][1:] = reversed(contract["pythonpath"][1:])
    elif mutation == "root":
        contract["pythonpath"][2] = "/unreviewed"
    else:
        entry = contract["distributions"]["pydantic"]
        if mutation == "version":
            entry["version"] = "2.0.0"
        elif mutation == "origin":
            entry["module_origin"] = str(MLX_SITE / "pydantic/__init__.py")
        elif mutation == "file_escape":
            entry["files"][0]["path"] = "/unreviewed/module.py"
        else:
            entry["files"].append(deepcopy(entry["files"][0]))
    changed = replace(preparation, environment_contract={
        **preparation.environment_contract, "child_environment": contract})
    with pytest.raises(ValueError):
        server_environment(changed, changed.plan.runs[0], {})
