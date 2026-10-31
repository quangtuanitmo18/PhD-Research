"""Prepared overhead manifests freeze and re-attest every offline input."""

from __future__ import annotations

import importlib.util
import json
import os
import py_compile
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
from copy import deepcopy
from dataclasses import FrozenInstanceError, replace
from hashlib import sha256
from pathlib import Path

import pytest

from paper1.engine_overhead_prepare import (
    MANIFEST_SCHEMA_VERSION,
    attest_overhead_inputs,
    inventory_model_snapshot,
    load_overhead_manifest,
    prepare_overhead_inputs,
)
from paper1.engine_overhead_workload import build_overhead_workload

ROOT = Path(__file__).resolve().parents[1]
INSTALLED = ROOT / ".venv-mlx/lib/python3.12/site-packages/mlx_lm"
PATCH = ROOT / "experiments/patches/mlx-lm-0.31.3-engine-events.patch"
RUNTIME = ROOT / "src/paper1/engine_event_runtime.py"
RUNTIME_VERSIONS = {
    "mlx": "0.32.2",
    "mlx_metal": "0.32.2",
    "mlx_lm": "0.31.3",
    "transformers": "5.17.0",
}


def _real_runtime_identity() -> dict[str, object]:
    python = ROOT / ".venv-mlx/bin/python"
    pythonpath = os.pathsep.join(
        (
            str(ROOT / "src"),
            str(ROOT / ".venv-mlx/lib/python3.12/site-packages"),
            str(ROOT / ".venv/lib/python3.12/site-packages"),
        )
    )
    result = subprocess.run(
        [
            str(python),
            "-S",
            "-c",
            (
                "import json; "
                "from paper1.engine_overhead_prepare import _capture_runtime_identity; "
                "print(json.dumps(_capture_runtime_identity(), sort_keys=True))"
            ),
        ],
        env={
            "PYTHONPATH": pythonpath,
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONNOUSERSITE": "1",
            "PYTHONSAFEPATH": "1",
            "LC_ALL": "C",
            "LANG": "C",
        },
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def fake_child_environment(
    runtime_identity, *, closed=False, controller_root=None, controller_access_root=None,
    harness_root=None,
):
    """Structural synthetic inventory; fake lifecycle tests never import it."""
    del controller_access_root
    harness = Path(harness_root) if harness_root is not None else ROOT
    site = harness / ".venv/lib/python3.12/site-packages"
    runtime_site = Path(runtime_identity["python_launch"]["path"]).parent.parent / "lib/python3.12/site-packages"
    contract = {
        "schema_version": (
            "paper1.mei_overhead.child_environment.v2"
            if closed
            else "paper1.mei_overhead.child_environment.v1"
        ),
        "pythonpath": [
            str(Path(controller_root) if controller_root is not None else ROOT / "src"),
            str(runtime_site),
            str(site),
        ],
        "distributions": {
            name: {"version": version, "module_origin": str(site / name / "__init__.py"),
                   "files": [{"path": str(site / name / "__init__.py"), "sha256": "0" * 64,
                              "size_bytes": 0}]}
            for name, version in {"pydantic": "2.13.5", "openai": "3.14.1", "pyarrow": "25.0.1"}.items()
        },
    }
    if closed:
        contract["harness_root"] = str(harness)
        stdlib = (
            Path(runtime_identity["python_executable"]["path"]).parent.parent
            / "lib/python3.12"
        )
        contract["closed_roots"] = [
            {"kind": "base_stdlib", "path": str(stdlib),
             "excluded_subtrees": ["site-packages"], "tree_sha256": "0" * 64,
             "file_count": 1, "total_bytes": 1},
            {"kind": "runtime_site_packages", "path": str(runtime_site),
             "excluded_subtrees": [], "tree_sha256": "1" * 64,
             "file_count": 1, "total_bytes": 1},
            {"kind": "harness_site_packages", "path": str(site),
             "excluded_subtrees": [], "tree_sha256": "2" * 64,
             "file_count": 1, "total_bytes": 1},
        ]
    return contract


@pytest.fixture(autouse=True)
def fake_runtime_installation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> dict[str, object]:
    """Provide real regular files whose paths/digests are captured on every call."""
    from paper1 import engine_overhead_prepare as prepare_module

    runtime = tmp_path / "runtime"
    runtime.mkdir()
    python = runtime / "python3.12"
    python.write_bytes(b"fixture-python-runtime\n")
    distributions: dict[str, tuple[str, Path]] = {}
    for package, version in RUNTIME_VERSIONS.items():
        root = runtime / package.replace("_", "-")
        root.mkdir()
        (root / "METADATA").write_text(f"Name: {package}\nVersion: {version}\n", encoding="utf-8")
        (root / "runtime.bin").write_bytes(f"{package}-{version}\n".encode())
        distributions[package] = (version, root)

    def capture() -> dict[str, object]:
        return prepare_module._runtime_identity_from_paths(python, distributions)

    monkeypatch.setattr(prepare_module, "_capture_runtime_identity", capture)
    monkeypatch.setattr(prepare_module, "capture_child_environment", fake_child_environment)
    return {"python": python, "distributions": distributions, "capture": capture}


def fake_counter(prompt: str) -> int:
    return 1 + prompt.count(" note") + prompt.count(" detail")


@pytest.fixture
def preparation_inputs(tmp_path: Path) -> tuple[Path, Path]:
    source = tmp_path / "site-packages/mlx_lm"
    source.mkdir(parents=True)
    for name in ("server.py", "generate.py"):
        (source / name).write_bytes((INSTALLED / name).read_bytes())
    (source / "__init__.py").write_text("__version__ = '0.31.3'\n", encoding="utf-8")
    (source / "py.typed").write_bytes(b"")
    license_path = source.parent / "mlx_lm-0.31.3.dist-info/licenses/LICENSE"
    license_path.parent.mkdir(parents=True)
    license_path.write_text("fixture license\n", encoding="utf-8")
    model = tmp_path / "4f83f8f146fdf28b512a06562b671d7af4fab457"
    model.mkdir()
    (model / "config.json").write_text("{}\n", encoding="utf-8")
    (model / "tokenizer.json").write_text("{}\n", encoding="utf-8")
    return source, model


def _prepare(inputs: tuple[Path, Path], output: Path) -> Path:
    source, model = inputs
    plan = build_overhead_workload(fake_counter, study_id="overhead-study", seed=11)
    return prepare_overhead_inputs(
        plan=plan,
        source_package=source,
        model_snapshot=model,
        output_dir=output,
        patch_path=PATCH,
        runtime_path=RUNTIME,
    )


def _controller_fixture(root: Path) -> Path:
    project = root / "controller-project"
    package = project / "src/paper1"
    package.mkdir(parents=True)
    (package / "__init__.py").write_bytes(b"")
    (package / "engine_overhead_lifecycle.py").write_bytes(b"LISTENER_FIX = True\n")
    runner = project / "experiments/run_mlx_event_overhead.py"
    runner.parent.mkdir()
    runner.write_bytes(b"raise SystemExit(0)\n")
    (runner.parent / "run_mlx_event_overhead_once.py").write_bytes(
        b"raise SystemExit(0)\n"
    )
    return project


def _use_controller_fixture(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> Path:
    from paper1 import engine_overhead_prepare as module

    project = _controller_fixture(root)
    monkeypatch.setattr(module, "_controller_project_root", lambda: project, raising=False)
    return project


def _make_frozen_controller_mutable(controller: Path) -> None:
    controller.chmod(0o755)
    for path in controller.rglob("*"):
        path.chmod(0o755 if path.is_dir() else 0o644)


def _make_frozen_controller_readonly(controller: Path) -> None:
    for path in controller.rglob("*"):
        path.chmod(0o555 if path.is_dir() else 0o444)
    controller.chmod(0o555)


def _remove_frozen_controller(manifest: Path) -> None:
    prepared = manifest.parent
    controller = prepared / "controller"
    _make_frozen_controller_mutable(controller)
    prepared.chmod(0o755)
    shutil.rmtree(controller)
    prepared.chmod(0o555)


def _rewrite_manifest_as_legacy_v1(manifest: Path) -> bytes:
    payload = json.loads(manifest.read_bytes())
    payload["environment_contract"]["child_environment"] = fake_child_environment(
        payload["environment_contract"]["runtime_identity"]
    )
    payload.pop("controller_source", None)
    payload["schema_version"] = "paper1.mei_overhead.prepare.v1"
    _remove_frozen_controller(manifest)
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode() + b"\n"
    manifest.chmod(0o644)
    manifest.write_bytes(raw)
    manifest.chmod(0o444)
    return raw


def _rewrite_manifest_as_v2(manifest: Path) -> bytes:
    payload = json.loads(manifest.read_bytes())
    payload["schema_version"] = "paper1.mei_overhead.prepare.v2"
    payload["controller_source"]["project_root"] = str(ROOT)
    payload["controller_source"]["files"] = {
        name: row
        for name, row in payload["controller_source"]["files"].items()
        if not name.endswith(".pyc")
        and name != "experiments/run_mlx_event_overhead_once.py"
    }
    payload["environment_contract"]["child_environment"] = fake_child_environment(
        payload["environment_contract"]["runtime_identity"]
    )
    _remove_frozen_controller(manifest)
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode() + b"\n"
    manifest.chmod(0o644)
    manifest.write_bytes(raw)
    manifest.chmod(0o444)
    return raw


def test_new_manifest_binds_current_controller_lifecycle_and_supervisor(
    preparation_inputs: tuple[Path, Path], tmp_path: Path
) -> None:
    manifest = _prepare(preparation_inputs, tmp_path / "prepared")
    prepared = load_overhead_manifest(manifest)

    assert prepared.schema_version == MANIFEST_SCHEMA_VERSION == "paper1.mei_overhead.prepare.v3"
    assert prepared.environment_contract["child_environment"]["harness_root"] == str(ROOT)
    assert prepared.controller_source["project_root"] == str(manifest.parent / "controller")
    files = prepared.controller_source["files"]
    assert "experiments/run_mlx_event_overhead.py" in files
    assert "experiments/run_mlx_event_overhead_once.py" in files
    assert {
        "src/paper1/engine_overhead_lifecycle.py",
        "src/paper1/engine_overhead_lifecycle_worker.py",
        "src/paper1/engine_overhead_server_worker.py",
        "src/paper1/engine_overhead_client_worker.py",
    } <= set(files)
    assert set(files) == {
        path.relative_to(ROOT).as_posix()
        for path in (ROOT / "src/paper1").rglob("*")
        if path.is_file() and path.suffix in {".py", ".pyc"}
    } | {
        "experiments/run_mlx_event_overhead.py",
        "experiments/run_mlx_event_overhead_once.py",
    }
    assert prepared.live_authorized is False
    with pytest.raises(ValueError, match="not live authorized"):
        load_overhead_manifest(manifest, require_live=True)


@pytest.mark.parametrize(
    "relative",
    (
        "src/paper1/engine_overhead_environment.py",
        "src/paper1/backends",
    ),
)
def test_v3_frozen_controller_rejects_writable_file_or_nested_directory(
    preparation_inputs: tuple[Path, Path], tmp_path: Path, relative: str
) -> None:
    manifest = _prepare(preparation_inputs, tmp_path / "prepared")
    prepared = load_overhead_manifest(manifest)
    target = manifest.parent / "controller" / relative
    before = target.read_bytes() if target.is_file() else None
    target.chmod(0o644 if target.is_file() else 0o755)

    for check in (
        lambda: load_overhead_manifest(manifest),
        lambda: attest_overhead_inputs(prepared),
    ):
        with pytest.raises(ValueError, match="controller.*writable|read-only"):
            check()
    if before is not None:
        assert target.read_bytes() == before


def test_v3_freezes_controller_and_ignores_later_active_workspace_mutation(
    preparation_inputs: tuple[Path, Path], tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = _use_controller_fixture(tmp_path, monkeypatch)
    active_outer = project / "experiments/run_mlx_event_overhead.py"
    original = active_outer.read_bytes()
    manifest = _prepare(preparation_inputs, tmp_path / "prepared")
    prepared = load_overhead_manifest(manifest)
    frozen = manifest.parent / "controller"

    assert prepared.controller_source["project_root"] == str(frozen)
    assert (frozen / "experiments/run_mlx_event_overhead.py").read_bytes() == original
    active_outer.write_bytes(b"MUTATED_ACTIVE = True\n")
    (project / "src/paper1/engine_overhead_lifecycle.py").write_bytes(
        b"MUTATED_ACTIVE = True\n"
    )

    assert load_overhead_manifest(manifest) == prepared
    attest_overhead_inputs(prepared)
    assert (frozen / "experiments/run_mlx_event_overhead.py").read_bytes() == original


def test_generated_env_i_runs_real_frozen_wrapper_and_environment_contract(
    preparation_inputs: tuple[Path, Path], tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from paper1 import engine_overhead_environment as environment_module
    from paper1 import engine_overhead_prepare as prepare_module

    project = tmp_path / "active-controller"
    shutil.copytree(
        ROOT / "src/paper1",
        project / "src/paper1",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    experiments = project / "experiments"
    experiments.mkdir()
    shutil.copy2(
        ROOT / "experiments/run_mlx_event_overhead_once.py",
        experiments / "run_mlx_event_overhead_once.py",
    )
    safe_outer = experiments / "run_mlx_event_overhead.py"
    safe_outer.write_text(
        """\
import sys
from pathlib import Path
manifest = Path(sys.argv[sys.argv.index("--manifest") + 1])
(manifest.parent / "reports/frozen-outer-ran").write_text("frozen\\n")
raise SystemExit(0)
""",
        encoding="utf-8",
    )
    runtime_identity = _real_runtime_identity()
    monkeypatch.setattr(prepare_module, "_controller_project_root", lambda: project)
    monkeypatch.setattr(
        prepare_module, "_capture_runtime_identity", lambda: runtime_identity
    )
    monkeypatch.setattr(
        prepare_module,
        "capture_child_environment",
        environment_module.capture_child_environment,
    )

    manifest = _prepare(preparation_inputs, tmp_path / "prepared-real-env")
    prepared = load_overhead_manifest(manifest)
    active_marker = Path(prepared.paths["report_root"]) / "active-outer-ran"
    safe_outer.write_text(
        f"from pathlib import Path\nPath({str(active_marker)!r}).write_text('active\\n')\n",
        encoding="utf-8",
    )
    (project / "src/paper1/engine_overhead_environment.py").write_text(
        "raise AssertionError('active controller imported after preparation')\n",
        encoding="utf-8",
    )

    target = ROOT / "experiments/run_mlx_event_overhead_once.py"
    spec = importlib.util.spec_from_file_location("real_frozen_env_runner", target)
    runner = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = runner
    spec.loader.exec_module(runner)
    digest = sha256(manifest.read_bytes()).hexdigest()
    result = subprocess.run(
        runner.env_i_command(prepared, manifest, digest),
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )

    assert result.returncode == 0, result.stderr
    assert not active_marker.exists()
    assert (Path(prepared.paths["report_root"]) / "frozen-outer-ran").read_text() == (
        "frozen\n"
    )
    record = json.loads(
        (Path(prepared.paths["report_root"]) / "process-runner-exit.json").read_bytes()
    )
    assert record["subprocess_returncode"] == 0
    assert record["argv"][2] == str(
        manifest.parent / "controller/experiments/run_mlx_event_overhead.py"
    )
    assert prepared.environment_contract["child_environment"]["pythonpath"][0] == str(
        manifest.parent / "controller/src"
    )


def test_new_manifest_binds_project_bytecode_loaded_by_exact_no_site_child(
    preparation_inputs: tuple[Path, Path], tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project = _use_controller_fixture(tmp_path, monkeypatch)
    source = project / "src/paper1/engine_overhead_lifecycle.py"
    cache = Path(py_compile.compile(str(source), doraise=True))
    manifest = _prepare(preparation_inputs, tmp_path / "prepared")
    prepared = load_overhead_manifest(manifest)
    relative = cache.relative_to(project).as_posix()

    assert relative in prepared.controller_source["files"]
    result = subprocess.run(
        [sys.executable, "-S", "-v", "-c", "import paper1.engine_overhead_lifecycle"],
        env={"PYTHONPATH": str(project / "src"), "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert str(cache) in result.stderr


@pytest.mark.parametrize("mutation", ["content", "addition", "removal"])
def test_controller_bytecode_mutation_fails_v3_attestation(
    preparation_inputs: tuple[Path, Path], tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch, mutation: str,
) -> None:
    project = _use_controller_fixture(tmp_path, monkeypatch)
    source = project / "src/paper1/engine_overhead_lifecycle.py"
    cache = Path(py_compile.compile(str(source), doraise=True))
    manifest = _prepare(preparation_inputs, tmp_path / "prepared")
    prepared = load_overhead_manifest(manifest)
    frozen = manifest.parent / "controller"
    _make_frozen_controller_mutable(frozen)
    frozen_source = frozen / source.relative_to(project)
    cache = frozen / cache.relative_to(project)

    if mutation == "content":
        cache.write_bytes(cache.read_bytes() + b"mutation")
    elif mutation == "addition":
        py_compile.compile(
            str(frozen_source), cfile=str(cache.with_name("added.pyc")), doraise=True
        )
    else:
        cache.unlink()
    _make_frozen_controller_readonly(frozen)

    for check in (
        lambda: load_overhead_manifest(manifest),
        lambda: attest_overhead_inputs(prepared),
    ):
        with pytest.raises(ValueError, match="controller.*inventory|controller source"):
            check()


@pytest.mark.parametrize("mutation", ("content", "addition", "removal", "symlink"))
def test_controller_inventory_mutation_fails_loading_and_attestation(
    preparation_inputs: tuple[Path, Path], tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch, mutation: str,
) -> None:
    _use_controller_fixture(tmp_path, monkeypatch)
    manifest = _prepare(preparation_inputs, tmp_path / "prepared")
    prepared = load_overhead_manifest(manifest)
    frozen = manifest.parent / "controller"
    _make_frozen_controller_mutable(frozen)
    lifecycle = frozen / "src/paper1/engine_overhead_lifecycle.py"

    if mutation == "content":
        lifecycle.write_bytes(b"LISTENER_FIX = False\n")
    elif mutation == "addition":
        (frozen / "src/paper1/added.py").write_bytes(b"ADDED = True\n")
    elif mutation == "removal":
        lifecycle.unlink()
    else:
        outside = tmp_path / "outside.py"
        outside.write_bytes(lifecycle.read_bytes())
        lifecycle.unlink()
        lifecycle.symlink_to(outside)

    for check in (
        lambda: load_overhead_manifest(manifest),
        lambda: attest_overhead_inputs(prepared),
    ):
        with pytest.raises((ValueError, OSError), match="controller|inventory|symlink|regular"):
            check()


def test_controller_inventory_rejects_unsafe_manifest_paths(
    preparation_inputs: tuple[Path, Path], tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _use_controller_fixture(tmp_path, monkeypatch)
    manifest = _prepare(preparation_inputs, tmp_path / "prepared")
    payload = json.loads(manifest.read_bytes())
    row = payload["controller_source"]["files"].pop("src/paper1/__init__.py")
    payload["controller_source"]["files"]["../escaped.py"] = row
    manifest.chmod(0o644)
    manifest.write_bytes(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        + b"\n"
    )
    manifest.chmod(0o444)

    with pytest.raises(ValueError, match="controller.*path|unsafe"):
        load_overhead_manifest(manifest)


@pytest.mark.parametrize(
    "relative",
    (
        "experiments/run_mlx_event_overhead.py",
        "experiments/run_mlx_event_overhead_once.py",
    ),
)
@pytest.mark.parametrize("mutation", ("content", "removal"))
def test_each_v3_controller_runner_is_re_attested(
    preparation_inputs: tuple[Path, Path], tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch, relative: str, mutation: str,
) -> None:
    _use_controller_fixture(tmp_path, monkeypatch)
    manifest = _prepare(preparation_inputs, tmp_path / "prepared")
    prepared = load_overhead_manifest(manifest)
    frozen = manifest.parent / "controller"
    _make_frozen_controller_mutable(frozen)
    runner = frozen / relative
    if mutation == "content":
        runner.write_bytes(b"raise SystemExit(2)\n")
    else:
        runner.unlink()

    for check in (
        lambda: load_overhead_manifest(manifest),
        lambda: attest_overhead_inputs(prepared),
    ):
        with pytest.raises((ValueError, OSError), match="controller|inventory|regular"):
            check()


def test_v3_controller_inventory_rejects_added_runner_row(
    preparation_inputs: tuple[Path, Path], tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _use_controller_fixture(tmp_path, monkeypatch)
    manifest = _prepare(preparation_inputs, tmp_path / "prepared")
    payload = json.loads(manifest.read_bytes())
    payload["controller_source"]["files"]["experiments/unreviewed_runner.py"] = {
        "sha256": "0" * 64,
        "size_bytes": 0,
    }
    manifest.chmod(0o644)
    manifest.write_bytes(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        + b"\n"
    )
    manifest.chmod(0o444)

    with pytest.raises(ValueError, match="controller source path"):
        load_overhead_manifest(manifest)


def test_legacy_v1_manifest_bytes_and_loading_remain_compatible(
    preparation_inputs: tuple[Path, Path], tmp_path: Path
) -> None:
    manifest = _prepare(preparation_inputs, tmp_path / "prepared")
    raw = _rewrite_manifest_as_legacy_v1(manifest)

    assert b'"schema_version":"paper1.mei_overhead.prepare.v1"' in raw
    assert b'"controller_source"' not in raw
    legacy = load_overhead_manifest(manifest)
    assert legacy.schema_version == "paper1.mei_overhead.prepare.v1"
    assert legacy.controller_source is None
    assert manifest.read_bytes() == raw


def test_v2_manifest_bytes_and_loading_remain_compatible(
    preparation_inputs: tuple[Path, Path], tmp_path: Path
) -> None:
    manifest = _prepare(preparation_inputs, tmp_path / "prepared")
    raw = _rewrite_manifest_as_v2(manifest)

    legacy = load_overhead_manifest(manifest)
    assert legacy.schema_version == "paper1.mei_overhead.prepare.v2"
    assert legacy.controller_source is not None
    assert set(legacy.controller_source["files"]) == {
        name
        for name in legacy.controller_source["files"]
        if name.startswith("src/paper1/")
    } | {"experiments/run_mlx_event_overhead.py"}
    assert legacy.environment_contract["child_environment"]["schema_version"] == (
        "paper1.mei_overhead.child_environment.v1"
    )
    assert manifest.read_bytes() == raw


def test_prepare_freezes_controller_before_later_active_mutation(
    preparation_inputs: tuple[Path, Path], tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from paper1 import engine_overhead_prepare as module

    project = _use_controller_fixture(tmp_path, monkeypatch)
    original = module.prepare_overhead_sources

    def prepare_sources(**kwargs):
        result = original(**kwargs)
        (project / "src/paper1/added_during_prepare.py").write_bytes(b"RACE = True\n")
        return result

    monkeypatch.setattr(module, "prepare_overhead_sources", prepare_sources)
    manifest = _prepare(preparation_inputs, tmp_path / "prepared")
    prepared = load_overhead_manifest(manifest)
    assert "src/paper1/added_during_prepare.py" not in prepared.controller_source["files"]
    assert not (manifest.parent / "controller/src/paper1/added_during_prepare.py").exists()
    assert not list(tmp_path.glob(".prepared.staging-*"))


def test_prepare_rechecks_closed_environment_before_publication(
    preparation_inputs: tuple[Path, Path], tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from paper1 import engine_overhead_prepare as module

    calls = 0

    def capture(identity, *, closed=False, **kwargs):
        nonlocal calls
        calls += 1
        contract = fake_child_environment(identity, closed=closed, **kwargs)
        if calls > 1:
            contract["closed_roots"][0]["tree_sha256"] = "f" * 64
        return contract

    monkeypatch.setattr(module, "capture_child_environment", capture)
    with pytest.raises(ValueError, match="closed execution environment changed.*publication"):
        _prepare(preparation_inputs, tmp_path / "prepared")
    assert not (tmp_path / "prepared").exists()
    assert not list(tmp_path.glob(".prepared.staging-*"))


def test_new_preparation_binds_child_dependencies_and_rejects_digest_drift(
    preparation_inputs, tmp_path, monkeypatch
):
    from paper1 import engine_overhead_prepare as module

    manifest = _prepare(preparation_inputs, tmp_path / "prepared")
    prepared = load_overhead_manifest(manifest)
    contract = prepared.environment_contract["child_environment"]
    assert contract["schema_version"] == "paper1.mei_overhead.child_environment.v2"
    assert [row["kind"] for row in contract["closed_roots"]] == [
        "base_stdlib", "runtime_site_packages", "harness_site_packages"
    ]
    assert {name: entry["version"] for name, entry in contract["distributions"].items()} == {
        "pydantic": "2.13.5", "openai": "3.14.1", "pyarrow": "25.0.1"}

    def changed(identity, *, closed=False, **kwargs):
        captured = fake_child_environment(identity, closed=closed, **kwargs)
        captured["distributions"]["pyarrow"]["files"][0]["sha256"] = "1" * 64
        return captured

    monkeypatch.setattr(module, "capture_child_environment", changed)
    with pytest.raises(ValueError, match="child environment or dependency digest changed"):
        load_overhead_manifest(manifest)


@pytest.mark.parametrize("mutation", ["reorder", "substitute", "digest", "count", "schema"])
def test_v3_rejects_closed_root_contract_mutations(
    preparation_inputs, tmp_path, mutation
):
    prepared = load_overhead_manifest(
        _prepare(preparation_inputs, tmp_path / "prepared")
    )
    contract = deepcopy(prepared.environment_contract["child_environment"])
    if mutation == "reorder":
        contract["closed_roots"][:2] = reversed(contract["closed_roots"][:2])
    elif mutation == "substitute":
        contract["closed_roots"][0]["path"] = "/unreviewed/python3.12"
    elif mutation == "digest":
        contract["closed_roots"][1]["tree_sha256"] = "f" * 64
    elif mutation == "count":
        contract["closed_roots"][2]["file_count"] = -1
    else:
        contract["schema_version"] = "paper1.mei_overhead.child_environment.v3"
    changed = replace(
        prepared,
        environment_contract={
            **prepared.environment_contract,
            "child_environment": contract,
        },
    )
    with pytest.raises(ValueError, match="closed|schema|root|environment|digest"):
        attest_overhead_inputs(changed)


def _temporarily_mutate(path: Path, contents: bytes):
    original = path.read_bytes()
    mode = stat.S_IMODE(path.stat().st_mode)
    path.chmod(mode | stat.S_IWUSR)
    path.write_bytes(contents)
    return original, mode


def _restore(path: Path, original: bytes, mode: int) -> None:
    path.write_bytes(original)
    path.chmod(mode)


def test_manifest_freezes_exact_versions_inventory_contracts_and_paths(
    preparation_inputs: tuple[Path, Path], tmp_path: Path
) -> None:
    output = tmp_path / "prepared"
    manifest = _prepare(preparation_inputs, output)
    prepared = load_overhead_manifest(manifest)

    assert manifest == output / "manifest.json"
    assert prepared.schema_version == MANIFEST_SCHEMA_VERSION == "paper1.mei_overhead.prepare.v3"
    assert prepared.study_id == "overhead-study" and prepared.seed == 11
    assert len(prepared.plan.runs) == 18
    assert sum(len(run.attempts) for run in prepared.plan.runs) == 288
    assert prepared.analysis_contract["versions"] == {
        "design_id": "P1-MEI-OH-01",
        "workload_schema_version": "paper1.mei_overhead.workload.v1",
        "request_schema_version": "paper1.mei_overhead.request.v1",
        "execution_schema_version": "paper1.mei_overhead.condition_execution.v1",
        "bundle_schema_version": "paper1.mei_overhead.condition_bundle.v1",
        "lifecycle_schema_version": "paper1.mei_overhead.lifecycle.v1",
        "instrumentation_version": "mlx-int-v1",
        "event_semantics_version": "p1-mei-events-v1",
        "event_schema_version": "paper1.mlx_engine_events.v1",
    }
    assert prepared.analysis_contract["overhead_margin"] == 0.05
    assert prepared.analysis_contract["t_critical_0_95_df5"] == 2.0150483733330233
    assert prepared.analysis_contract["formulas"] == {
        "d_cb": "log(X_C/X_B)",
        "d_ba": "log(X_B/X_A)",
        "point_ratio": "exp(mean(d))",
        "u_cb_95": "exp(mean(d_cb)+2.0150483733330233*stdev(d_cb)/sqrt(6))",
        "l_cb_95": "exp(mean(d_cb)-2.0150483733330233*stdev(d_cb)/sqrt(6))",
        "ba_90_interval": "exp(mean(d_ba)+/-2.0150483733330233*stdev(d_ba)/sqrt(6))",
    }
    assert prepared.analysis_contract["decision_rules"] == {
        "logger_acceptable": "U_C/B_95 < 1.05",
        "logger_rejected": "L_C/B_95 >= 1.05",
        "patch_equivalent": "0.95 <= L_B/A_90 and U_B/A_90 <= 1.05",
        "patch_rejected": "U_B/A_90 < 0.95 or L_B/A_90 > 1.05",
    }
    assert prepared.deadlines == {
        "request_s": 60,
        "condition_s": 240,
        "cleanup_s": 30,
        "cooldown_s": 30,
        "study_s": 3600,
    }
    assert prepared.environment_contract["runtime_versions"] == RUNTIME_VERSIONS
    assert prepared.environment_contract["runtime_identity"]["python_executable"]["path"].endswith(
        "/runtime/python3.12"
    )
    assert set(prepared.environment_contract["runtime_identity"]["distributions"]) == set(
        RUNTIME_VERSIONS
    )
    assert prepared.environment_contract["condition_a_mei_environment"] == []
    assert prepared.environment_contract["condition_bc_mei_allowlist"] == [
        "PAPER1_MEI_RUN_ID",
        "PAPER1_MEI_SERVER_INSTANCE_ID",
        "PAPER1_MEI_ENABLED",
        "PAPER1_MEI_STAGING_DIR",
    ]
    assert prepared.environment_contract["http"] == {
        "host": "127.0.0.1",
        "port": 8080,
        "base_url": "http://127.0.0.1:8080/v1",
        "send_request_id_header": True,
        "request_id_header": "X-Paper1-Request-ID",
        "response_id_observer": True,
    }
    assert prepared.environment_contract["private_client_controls"] == {
        "authorized_manifest_sha256_env": (
            "PAPER1_OVERHEAD_AUTHORIZED_MANIFEST_SHA256"
        ),
        "absolute_condition_deadline_env": (
            "PAPER1_OVERHEAD_ABSOLUTE_CONDITION_DEADLINE"
        ),
    }
    assert prepared.approved_phase == "PREPARED_NOT_AUTHORIZED"
    assert prepared.live_authorized is False and prepared.authorized_at_utc is None
    assert tuple(run.run_id for run in prepared.plan.runs) == tuple(
        item["run_id"] for item in json.loads(Path(prepared.paths["workload_manifest"]).read_text())["runs"]
    )
    assert all(Path(path).is_absolute() for key, path in prepared.paths.items() if key.endswith(("_root", "_manifest")))
    assert json.loads(manifest.read_text())["approved_phase"] == "PREPARED_NOT_AUTHORIZED"
    assert not (output.stat().st_mode & stat.S_IWUSR)
    assert not (manifest.stat().st_mode & stat.S_IWUSR)
    assert not (Path(prepared.paths["workload_manifest"]).stat().st_mode & stat.S_IWUSR)
    with pytest.raises(FrozenInstanceError):
        prepared.seed = 29
    attest_overhead_inputs(prepared)


def test_runtime_preserves_symlinked_venv_launch_and_attests_binary_and_config(
    preparation_inputs, fake_runtime_installation, tmp_path, monkeypatch,
):
    from paper1 import engine_overhead_prepare as module

    launch = tmp_path / "venv/bin/python"
    launch.parent.mkdir(parents=True)
    launch.symlink_to(fake_runtime_installation["python"])
    config = launch.parent.parent / "pyvenv.cfg"
    config.write_text("include-system-site-packages = false\n")
    monkeypatch.setattr(module, "_capture_runtime_identity", lambda: module._runtime_identity_from_paths(
        launch, fake_runtime_installation["distributions"]))
    manifest = _prepare(preparation_inputs, tmp_path / "prepared-venv")
    prepared = load_overhead_manifest(manifest)
    runtime = prepared.environment_contract["runtime_identity"]
    assert runtime["python_launch"]["path"] == str(launch)
    assert runtime["python_executable"]["path"] == str(launch.resolve())
    assert runtime["python_launch"]["venv_config"] == module._file_identity(config)
    assert prepared.live_authorized is False
    config.write_text("include-system-site-packages = true\n")
    with pytest.raises(ValueError, match="runtime identity"):
        load_overhead_manifest(manifest)


def test_preparation_creates_only_declared_writable_output_roots(
    preparation_inputs: tuple[Path, Path], tmp_path: Path
) -> None:
    output = tmp_path / "prepared"
    manifest = _prepare(preparation_inputs, output)
    prepared = load_overhead_manifest(manifest)
    expected = {
        "staging_root": output / "live/staging",
        "condition_bundle_root": output / "live/condition-bundles",
        "lifecycle_root": output / "live/lifecycle",
        "report_root": output / "reports",
    }
    for key, root in expected.items():
        assert prepared.paths[key] == str(root)
        assert root.is_dir() and not root.is_symlink()
        assert list(root.iterdir()) == []
        assert stat.S_IMODE(root.stat().st_mode) == 0o700

    writable = stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH
    for path in (output, *output.rglob("*")):
        if path not in expected.values():
            assert not path.stat().st_mode & writable, path

    # Future workers can write descendants without chmod of any prepared input.
    for root in expected.values():
        descendant = root / "fixture-run"
        descendant.mkdir()
        (descendant / "fixture-evidence.json").write_bytes(b"{}\n")
    assert load_overhead_manifest(manifest) == prepared
    attest_overhead_inputs(prepared)


@pytest.mark.parametrize(
    "relative", ("live/staging", "live/condition-bundles", "live/lifecycle", "reports")
)
@pytest.mark.parametrize(
    "mutation", ("missing", "file", "symlink", 0o500, 0o300, 0o600, 0o720, 0o702, 0o1700)
)
def test_output_root_mutations_fail_loading_and_attestation(
    preparation_inputs: tuple[Path, Path], tmp_path: Path, relative: str,
    mutation: str | int,
) -> None:
    manifest = _prepare(preparation_inputs, tmp_path / "prepared")
    prepared = load_overhead_manifest(manifest)
    root = manifest.parent / relative
    if isinstance(mutation, int):
        root.chmod(mutation)
    else:
        parent_mode = stat.S_IMODE(root.parent.stat().st_mode)
        root.parent.chmod(parent_mode | stat.S_IWUSR)
        root.rmdir()
        if mutation == "file":
            root.write_bytes(b"not a directory\n")
        elif mutation == "symlink":
            outside = tmp_path / "outside-output"
            outside.mkdir(mode=0o700)
            root.symlink_to(outside, target_is_directory=True)
        root.parent.chmod(parent_mode)

    for check in (lambda: load_overhead_manifest(manifest), lambda: attest_overhead_inputs(prepared)):
        with pytest.raises((ValueError, OSError), match="output|directory|permission|symlink"):
            check()


@pytest.mark.parametrize("mode", (0o700, 0o750, 0o755))
def test_output_root_permission_class_allows_safe_read_and_search_bits(
    preparation_inputs: tuple[Path, Path], tmp_path: Path, mode: int,
) -> None:
    manifest = _prepare(preparation_inputs, tmp_path / "prepared")
    prepared = load_overhead_manifest(manifest)
    for relative in ("live/staging", "live/condition-bundles", "live/lifecycle", "reports"):
        (manifest.parent / relative).chmod(mode)
    assert load_overhead_manifest(manifest) == prepared
    attest_overhead_inputs(prepared)


@pytest.mark.parametrize("mutation", ("missing", "file", "symlink", "writable"))
def test_non_output_live_ancestor_must_remain_a_read_only_real_directory(
    preparation_inputs: tuple[Path, Path], tmp_path: Path, mutation: str,
) -> None:
    manifest = _prepare(preparation_inputs, tmp_path / "prepared")
    prepared = load_overhead_manifest(manifest)
    live = manifest.parent / "live"
    if mutation == "writable":
        live.chmod(0o755)
    else:
        manifest.parent.chmod(0o755)
        displaced = tmp_path / "displaced-live"
        live.chmod(0o755)
        live.rename(displaced)
        displaced.chmod(0o555)
        if mutation == "file":
            live.write_bytes(b"not a directory\n")
        elif mutation == "symlink":
            live.symlink_to(displaced, target_is_directory=True)
        manifest.parent.chmod(0o555)
    for check in (lambda: load_overhead_manifest(manifest), lambda: attest_overhead_inputs(prepared)):
        with pytest.raises((ValueError, OSError), match="live|directory|symlink|writable"):
            check()


@pytest.mark.parametrize("key", ("staging_root", "condition_bundle_root", "lifecycle_root", "report_root", "extra_root"))
def test_output_root_paths_cannot_be_redirected_or_extended(
    preparation_inputs: tuple[Path, Path], tmp_path: Path, key: str,
) -> None:
    manifest = _prepare(preparation_inputs, tmp_path / "prepared")
    prepared = load_overhead_manifest(manifest)
    outside = tmp_path / "outside-output"
    outside.mkdir(mode=0o700)
    paths = {**prepared.paths, key: str(outside)}
    payload = json.loads(manifest.read_bytes())
    payload["paths"] = paths
    manifest.chmod(0o644)
    manifest.write_text(json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n")
    manifest.chmod(0o444)
    for check in (
        lambda: load_overhead_manifest(manifest),
        lambda: attest_overhead_inputs(replace(prepared, paths=paths)),
    ):
        with pytest.raises(ValueError, match="paths|root"):
            check()


@pytest.mark.parametrize("parent_relative", (".", "live"))
def test_undeclared_output_root_is_rejected(
    preparation_inputs: tuple[Path, Path], tmp_path: Path, parent_relative: str,
) -> None:
    manifest = _prepare(preparation_inputs, tmp_path / "prepared")
    prepared = load_overhead_manifest(manifest)
    parent = manifest.parent / parent_relative
    parent.chmod(0o755)
    (parent / "undeclared-output").mkdir(mode=0o700)
    parent.chmod(0o555)
    for check in (lambda: load_overhead_manifest(manifest), lambda: attest_overhead_inputs(prepared)):
        with pytest.raises(ValueError, match="undeclared|entries|root"):
            check()


def test_downstream_endpoint_and_private_client_contract_mutations_fail_closed(
    preparation_inputs: tuple[Path, Path], tmp_path: Path
) -> None:
    manifest = _prepare(preparation_inputs, tmp_path / "prepared")
    prepared = load_overhead_manifest(manifest)
    expected_http = {
        "host": "127.0.0.1",
        "port": 8080,
        "base_url": "http://127.0.0.1:8080/v1",
        "send_request_id_header": True,
        "request_id_header": "X-Paper1-Request-ID",
        "response_id_observer": True,
    }
    expected_controls = {
        "authorized_manifest_sha256_env": (
            "PAPER1_OVERHEAD_AUTHORIZED_MANIFEST_SHA256"
        ),
        "absolute_condition_deadline_env": (
            "PAPER1_OVERHEAD_ABSOLUTE_CONDITION_DEADLINE"
        ),
    }
    assert prepared.environment_contract["http"] == expected_http
    assert prepared.environment_contract["private_client_controls"] == expected_controls

    mutations = (
        ("http", "port", 8081),
        ("http", "port", 8080.0),
        ("http", "base_url", "http://127.0.0.1:8081/v1"),
        (
            "private_client_controls",
            "authorized_manifest_sha256_env",
            "PAPER1_OVERHEAD_WRONG_MANIFEST_SHA256",
        ),
        (
            "private_client_controls",
            "absolute_condition_deadline_env",
            "PAPER1_OVERHEAD_WRONG_CONDITION_DEADLINE",
        ),
    )
    original_manifest, mode = _temporarily_mutate(manifest, manifest.read_bytes())
    try:
        original_payload = json.loads(original_manifest)
        for section, field, replacement in mutations:
            for remove in (False, True):
                environment = deepcopy(prepared.environment_contract)
                if remove:
                    del environment[section][field]
                else:
                    environment[section][field] = replacement

                with pytest.raises(ValueError, match="environment|contract"):
                    attest_overhead_inputs(
                        replace(prepared, environment_contract=environment)
                    )

                payload = deepcopy(original_payload)
                payload["environment_contract"] = environment
                manifest.write_text(
                    json.dumps(payload, sort_keys=True) + "\n", encoding="utf-8"
                )
                with pytest.raises(ValueError, match="environment|contract"):
                    load_overhead_manifest(manifest)
    finally:
        _restore(manifest, original_manifest, mode)


def test_prepared_manifest_rejects_live_use_and_any_input_or_contract_mutation(
    preparation_inputs: tuple[Path, Path], tmp_path: Path
) -> None:
    manifest = _prepare(preparation_inputs, tmp_path / "prepared")
    prepared = load_overhead_manifest(manifest)

    with pytest.raises(ValueError, match="not live authorized"):
        load_overhead_manifest(manifest, require_live=True)

    mutation_paths = [
        prepared.source_preparation.a_root / "mlx_lm/server.py",
        prepared.source_preparation.b_root / "mlx_lm/_paper1_events.py",
        Path(prepared.model_snapshot) / "config.json",
        Path(prepared.paths["workload_manifest"]),
    ]
    for path in mutation_paths:
        original, mode = _temporarily_mutate(path, path.read_bytes() + b"mutation")
        try:
            with pytest.raises(ValueError, match="changed|digest|inventory|tree|hash"):
                attest_overhead_inputs(prepared)
        finally:
            _restore(path, original, mode)
        attest_overhead_inputs(prepared)

    workload_path = Path(prepared.paths["workload_manifest"])
    workload_mode = stat.S_IMODE(workload_path.stat().st_mode)
    workload_path.chmod(workload_mode | stat.S_IWUSR)
    try:
        with pytest.raises(ValueError, match="writable"):
            attest_overhead_inputs(prepared)
    finally:
        workload_path.chmod(workload_mode)

    original_manifest, mode = _temporarily_mutate(manifest, manifest.read_bytes())
    try:
        payload = json.loads(original_manifest)
        payload["schema_version"] = "paper1.mei_overhead.prepare.v4"
        manifest.write_text(json.dumps(payload, sort_keys=True) + "\n", encoding="utf-8")
        with pytest.raises(ValueError, match="schema|version"):
            load_overhead_manifest(manifest)
        payload = json.loads(original_manifest)
        payload["paths"]["workload_sha256"] = "0" * 64
        manifest.write_text(json.dumps(payload, sort_keys=True) + "\n", encoding="utf-8")
        with pytest.raises(ValueError, match="digest|workload"):
            load_overhead_manifest(manifest)
    finally:
        _restore(manifest, original_manifest, mode)


def test_manifest_publication_refuses_existing_destination_symlink_and_special_model(
    preparation_inputs: tuple[Path, Path], tmp_path: Path
) -> None:
    source, model = preparation_inputs
    output = tmp_path / "prepared"
    output.mkdir()
    (output / "keep").write_text("owned", encoding="utf-8")
    with pytest.raises(FileExistsError):
        _prepare((source, model), output)
    assert (output / "keep").read_text(encoding="utf-8") == "owned"

    linked = tmp_path / "linked"
    linked.symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises((OSError, ValueError), match="symlink|follow"):
        _prepare((source, model), linked / "escaped")

    os.mkfifo(model / "special.bin")
    with pytest.raises((OSError, ValueError), match="regular|special"):
        _prepare((source, model), tmp_path / "special-output")
    assert not (tmp_path / "special-output").exists()


def test_model_inventory_rejects_symlink_substitution_at_open(
    preparation_inputs: tuple[Path, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Catches lstat-then-read following a file substituted before its open."""
    source, model = preparation_inputs
    victim = model / "config.json"
    outside = tmp_path / "outside-config.json"
    outside.write_text('{"substituted": true}\n', encoding="utf-8")
    real_open = os.open
    swapped = False

    def substituting_open(path, flags, mode=0o777, *, dir_fd=None):
        nonlocal swapped
        if path == "config.json" and dir_fd is not None and not swapped:
            swapped = True
            victim.unlink()
            victim.symlink_to(outside)
        return real_open(path, flags, mode, dir_fd=dir_fd)

    monkeypatch.setattr(os, "open", substituting_open)

    with pytest.raises((OSError, ValueError), match="symlink|follow|regular|inventory"):
        _prepare((source, model), tmp_path / "prepared-race")

    assert swapped is True
    assert not (tmp_path / "prepared-race").exists()


def test_model_inventory_rejects_fifo_substitution_without_blocking(
    preparation_inputs: tuple[Path, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Catches a blocking FIFO open before the inventory verifies regular-file type."""
    source, model = preparation_inputs
    victim = model / "config.json"
    real_open = os.open
    substituted = False
    observed_flags: int | None = None

    def substituting_open(path, flags, mode=0o777, *, dir_fd=None):
        nonlocal substituted, observed_flags
        if path == "config.json" and dir_fd is not None and not substituted:
            substituted = True
            observed_flags = flags
            victim.unlink()
            os.mkfifo(victim)
            if not flags & os.O_NONBLOCK:
                raise AssertionError("inventory file open must be nonblocking before fstat")
        return real_open(path, flags, mode, dir_fd=dir_fd)

    monkeypatch.setattr(os, "open", substituting_open)

    with pytest.raises((OSError, ValueError), match="regular|inventory|FIFO|nonblocking"):
        _prepare((source, model), tmp_path / "prepared-fifo-race")

    assert substituted is True
    assert observed_flags is not None and observed_flags & os.O_NONBLOCK
    assert not (tmp_path / "prepared-fifo-race").exists()


def test_parent_substitution_after_manifest_publication_fails_closed(
    preparation_inputs: tuple[Path, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Catches the outer manifest publisher losing its held parent identity."""
    from paper1 import engine_overhead_prepare as prepare_module

    parent = tmp_path / "publication-parent"
    parent.mkdir()
    displaced = tmp_path / "displaced-parent"
    original_publish = prepare_module._rename_no_replace

    def substitute_parent(source: Path, target: Path) -> None:
        original_publish(source, target)
        parent.rename(displaced)
        parent.mkdir()

    monkeypatch.setattr(prepare_module, "_rename_no_replace", substitute_parent)

    with pytest.raises(OSError, match="parent|publication|identity"):
        _prepare(preparation_inputs, parent / "prepared")

    assert not (parent / "prepared").exists()
    assert (displaced / "prepared/manifest.json").is_file()


def test_runtime_paths_and_digests_are_re_attested(
    preparation_inputs: tuple[Path, Path], tmp_path: Path,
    fake_runtime_installation: dict[str, object],
) -> None:
    manifest = _prepare(preparation_inputs, tmp_path / "prepared")
    prepared = load_overhead_manifest(manifest)
    python = fake_runtime_installation["python"]
    assert isinstance(python, Path)
    python.write_bytes(b"changed-python-runtime\n")

    with pytest.raises(ValueError, match="runtime.*identity|runtime.*digest|python"):
        attest_overhead_inputs(prepared)


def test_wrong_model_revision_and_runtime_versions_fail_before_publication(
    preparation_inputs: tuple[Path, Path], tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch, fake_runtime_installation: dict[str, object],
) -> None:
    source, model = preparation_inputs
    wrong_model = tmp_path / "wrong-revision"
    model.rename(wrong_model)
    plan = build_overhead_workload(fake_counter, study_id="overhead-study", seed=11)
    with pytest.raises(ValueError, match="model.*revision"):
        prepare_overhead_inputs(
            plan=plan, source_package=source, model_snapshot=wrong_model,
            output_dir=tmp_path / "wrong-model", patch_path=PATCH, runtime_path=RUNTIME,
        )
    wrong_model.rename(model)
    from paper1 import engine_overhead_prepare as prepare_module

    captured = fake_runtime_installation["capture"]
    assert callable(captured)
    wrong_identity = captured()
    wrong_identity["distributions"]["mlx_lm"]["version"] = "0.31.4"
    monkeypatch.setattr(prepare_module, "_capture_runtime_identity", lambda: wrong_identity)
    with pytest.raises(ValueError, match="runtime.*version"):
        prepare_overhead_inputs(
            plan=plan, source_package=source, model_snapshot=model,
            output_dir=tmp_path / "wrong-runtime", patch_path=PATCH, runtime_path=RUNTIME,
        )
    assert not (tmp_path / "wrong-model").exists()
    assert not (tmp_path / "wrong-runtime").exists()


@pytest.fixture
def hf_model(tmp_path):
    from paper1.engine_overhead_prepare import MODEL_REVISION

    repo = tmp_path / "models--mlx-community--Qwen2.5-3B-Instruct-4bit"
    model = repo / "snapshots" / MODEL_REVISION
    model.mkdir(parents=True)
    blobs = repo / "blobs"
    blobs.mkdir()
    for name, digest in (("config.json", "a" * 40), ("model.safetensors", "b" * 64)):
        (blobs / digest).write_bytes(b"abc")
        (model / name).symlink_to("../../blobs/" + digest)
    return model


# Break caught: applying the generic no-symlink policy to the pinned HF cache.
def test_hf_model_prepares_loads_and_reattests_with_exact_link_provenance(
    preparation_inputs, hf_model, tmp_path,
):
    manifest = _prepare((preparation_inputs[0], hf_model), tmp_path / "prepared-hf")
    prepared = load_overhead_manifest(manifest)
    assert prepared.model_snapshot == hf_model
    assert prepared.model_inventory == {
        name: {
            "kind": "hf_blob_link", "link_target": "../../blobs/" + digest,
            "sha256": "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
            "size_bytes": 3,
        }
        for name, digest in (("config.json", "a" * 40), ("model.safetensors", "b" * 64))
    }
    assert prepared.approved_phase == "PREPARED_NOT_AUTHORIZED"
    assert prepared.live_authorized is False
    attest_overhead_inputs(prepared)
    with pytest.raises(ValueError, match="not live authorized"):
        load_overhead_manifest(manifest, require_live=True)


def test_regular_model_inventory_has_explicit_regular_provenance(preparation_inputs, tmp_path):
    prepared = load_overhead_manifest(_prepare(preparation_inputs, tmp_path / "prepared"))
    assert all(row["kind"] == "regular" and row["link_target"] is None
               for row in prepared.model_inventory.values())


# Break caught: broadening the HF exception to arbitrary traversal or targets.
@pytest.mark.parametrize("link", [
    "/tmp/blob", "../../blobs/" + "A" * 40, "../../blobs/" + "a" * 39,
    "../../blobs/" + "a" * 41, "../../blobs/" + "a" * 63,
    "../../blobs/" + "a" * 65, "../../blobs//" + "a" * 40,
    "../../blobs/" + "a" * 40 + "/", "../../blobs/" + "a" * 40 + "/tail",
    "../../blobs/" + "a" * 40 + "\n", "../../blobs/./" + "a" * 40,
    "../../blobs/../blobs/" + "a" * 40, "../../../other/blobs/" + "a" * 40,
])
def test_hf_rejects_noncanonical_link_text(hf_model, link):
    path = hf_model / "config.json"
    path.unlink()
    path.symlink_to(link)
    with pytest.raises((ValueError, OSError)):
        inventory_model_snapshot(hf_model)


@pytest.mark.parametrize("mutation", ["dangling", "chain", "directory", "fifo", "socket",
                                     "hardlink", "group_write", "other_write"])
def test_hf_rejects_unsafe_blob_targets(hf_model, mutation):
    blob = hf_model.parent.parent / "blobs" / ("a" * 40)
    listener = None
    if mutation == "hardlink":
        os.link(blob, blob.parent / "alias")
    elif mutation.endswith("write"):
        blob.chmod(0o664 if mutation == "group_write" else 0o646)
    else:
        blob.unlink()
        if mutation == "chain":
            blob.symlink_to("b" * 64)
        elif mutation == "directory":
            blob.mkdir()
        elif mutation == "fifo":
            os.mkfifo(blob)
        elif mutation == "socket":
            # macOS UNIX socket paths are short; bind elsewhere, then rename.
            listener = socket.socket(socket.AF_UNIX)
            short = Path(tempfile.mkdtemp(prefix="hf-", dir="/private/tmp")) / "s"
            listener.bind(str(short))
            short.rename(blob)
            short.parent.rmdir()
    try:
        with pytest.raises((ValueError, OSError)):
            inventory_model_snapshot(hf_model)
    finally:
        if listener is not None:
            listener.close()


@pytest.mark.parametrize("part", ["repo", "snapshots", "revision", "blobs"])
@pytest.mark.parametrize("mutation", ["group_write", "other_write", "symlink"])
def test_hf_rejects_unsafe_directory_boundaries(hf_model, part, mutation):
    repo = hf_model.parent.parent
    path = {"repo": repo, "snapshots": repo / "snapshots", "revision": hf_model,
            "blobs": repo / "blobs"}[part]
    if mutation == "symlink":
        moved = path.with_name(path.name + "-real")
        path.rename(moved)
        path.symlink_to(moved, target_is_directory=True)
    else:
        path.chmod(0o775 if mutation == "group_write" else 0o757)
    with pytest.raises((ValueError, OSError)):
        inventory_model_snapshot(hf_model)


@pytest.mark.parametrize("mutation", ["wrong_repo", "wrong_snapshots", "wrong_revision",
                                     "nested_regular", "nested_link", "ancestor_link"])
def test_hf_exception_requires_exact_flat_lexical_snapshot(hf_model, tmp_path, mutation):
    if mutation.startswith("wrong_"):
        path = {"wrong_repo": hf_model.parent.parent, "wrong_snapshots": hf_model.parent,
                "wrong_revision": hf_model}[mutation]
        moved = path.with_name("wrong")
        relative = hf_model.relative_to(path)
        path.rename(moved)
        hf_model = moved / relative
    elif mutation == "ancestor_link":
        alias = tmp_path / "alias"
        alias.symlink_to(hf_model.parent.parent, target_is_directory=True)
        hf_model = alias / "snapshots" / hf_model.name
    else:
        nested = hf_model / "nested"
        nested.mkdir()
        if mutation == "nested_regular":
            (nested / "regular").write_bytes(b"abc")
        else:
            (nested / "link").symlink_to("../../../blobs/" + "a" * 40)
    with pytest.raises((ValueError, OSError)):
        inventory_model_snapshot(hf_model)


def test_generic_inventory_still_rejects_hf_links(hf_model):
    from paper1.engine_overhead_prepare import _inventory_directory

    with pytest.raises(ValueError, match="symlink"):
        _inventory_directory(hf_model)


@pytest.mark.parametrize("mutation", [
    "extra", "missing", "bool_size", "float_size", "negative_size", "bad_digest",
    "digest_type", "unknown_kind", "kind_type", "regular_with_link", "link_without_target",
    "link_target_type", "bad_target", "absolute_path", "traversal_path", "empty_path",
    "dot_path", "double_separator", "nul_path", "nested_hf_path", "empty_inventory",
])
def test_model_inventory_exact_schema_is_validated_statically_and_on_load(
    preparation_inputs, hf_model, tmp_path, mutation,
):
    from paper1.engine_overhead_prepare import _validate_static

    manifest = _prepare((preparation_inputs[0], hf_model), tmp_path / "prepared")
    prepared = load_overhead_manifest(manifest)
    inventory = deepcopy(prepared.model_inventory)
    row = inventory["config.json"]
    if mutation == "extra":
        row["extra"] = None
    elif mutation == "missing":
        del row["kind"]
    elif mutation.endswith("size"):
        row["size_bytes"] = {"bool_size": True, "float_size": 3.0,
                             "negative_size": -1}[mutation]
    elif mutation == "bad_digest":
        row["sha256"] = "A" * 64
    elif mutation == "digest_type":
        row["sha256"] = 5
    elif mutation == "unknown_kind":
        row["kind"] = "symlink"
    elif mutation == "kind_type":
        row["kind"] = []
    elif mutation == "regular_with_link":
        row["kind"] = "regular"
    elif mutation == "link_without_target":
        row["link_target"] = None
    elif mutation == "link_target_type":
        row["link_target"] = 3
    elif mutation == "bad_target":
        row["link_target"] = "/arbitrary"
    elif mutation == "empty_inventory":
        inventory.clear()
    else:
        key = {"absolute_path": "/config.json", "traversal_path": "../config.json",
               "empty_path": "", "dot_path": "./config.json",
               "double_separator": "a//b", "nul_path": "a\x00b",
               "nested_hf_path": "nested/config.json"}[mutation]
        inventory[key] = inventory.pop("config.json")
    with pytest.raises(ValueError, match="model inventory"):
        _validate_static(replace(prepared, model_inventory=inventory))
    payload = json.loads(manifest.read_bytes())
    payload["model_inventory"] = inventory
    manifest.chmod(0o644)
    manifest.write_text(json.dumps(payload) + "\n")
    manifest.chmod(0o444)
    with pytest.raises(ValueError, match="model inventory"):
        load_overhead_manifest(manifest)


@pytest.mark.parametrize("mutation", ["regular", "different_link", "added", "deleted", "content"])
def test_hf_attestation_binds_content_membership_and_link_provenance(
    preparation_inputs, hf_model, tmp_path, mutation,
):
    manifest = _prepare((preparation_inputs[0], hf_model), tmp_path / "prepared")
    prepared = load_overhead_manifest(manifest)
    link = hf_model / "config.json"
    if mutation == "regular":
        link.unlink()
        link.write_bytes(b"abc")
    elif mutation == "different_link":
        link.unlink()
        link.symlink_to("../../blobs/" + "b" * 64)
    elif mutation == "added":
        (hf_model / "extra").write_bytes(b"abc")
    elif mutation == "deleted":
        link.unlink()
    else:
        (hf_model.parent.parent / "blobs" / ("a" * 40)).write_bytes(b"xyz")
    for check in (lambda: load_overhead_manifest(manifest), lambda: attest_overhead_inputs(prepared)):
        with pytest.raises(ValueError, match="model snapshot inventory changed"):
            check()


# Break caught: checking only bytes/size or mtime misses pathname substitution.
@pytest.mark.parametrize("boundary", ["lookup", "open", "eof"])
@pytest.mark.parametrize("mutation", ["blob_replace", "blob_write", "link_replace",
                                     "link_retarget", "link_regular", "added", "deleted"])
def test_hf_inventory_rejects_in_call_file_and_member_drift(
    hf_model, monkeypatch, boundary, mutation,
):
    link = hf_model / "config.json"
    blob = hf_model.parent.parent / "blobs" / ("a" * 40)
    before = blob.stat()
    real_open, real_read, real_readlink = os.open, os.read, os.readlink
    fired = False
    blob_fd = None

    def mutate():
        nonlocal fired
        fired = True
        if mutation == "blob_replace":
            replacement = blob.with_name("replacement")
            replacement.write_bytes(b"abc")
            os.utime(replacement, ns=(before.st_atime_ns, before.st_mtime_ns))
            replacement.replace(blob)
        elif mutation == "blob_write":
            blob.write_bytes(b"xyz")
            os.utime(blob, ns=(before.st_atime_ns, before.st_mtime_ns))
        elif mutation.startswith("link_"):
            link.unlink()
            if mutation == "link_regular":
                link.write_bytes(b"abc")
            else:
                link.symlink_to("../../blobs/" + ("a" * 40 if mutation == "link_replace"
                                                  else "b" * 64))
        elif mutation == "added":
            (hf_model / "extra").write_bytes(b"abc")
        else:
            (hf_model / "model.safetensors").unlink()

    def opening(path, flags, mode=0o777, *, dir_fd=None):
        nonlocal blob_fd
        if path == "a" * 40 and dir_fd is not None:
            if boundary == "open" and not fired:
                mutate()
            blob_fd = real_open(path, flags, mode, dir_fd=dir_fd)
            return blob_fd
        return real_open(path, flags, mode, dir_fd=dir_fd)

    def reading(fd, size):
        raw = real_read(fd, size)
        if boundary == "eof" and fd == blob_fd and not raw and not fired:
            mutate()
        return raw

    def readlink(path, *, dir_fd=None):
        raw = real_readlink(path, dir_fd=dir_fd)
        if boundary == "lookup" and path == "config.json" and not fired:
            mutate()
        return raw

    monkeypatch.setattr(os, "open", opening)
    monkeypatch.setattr(os, "read", reading)
    monkeypatch.setattr(os, "readlink", readlink)
    with pytest.raises((ValueError, OSError)):
        inventory_model_snapshot(hf_model)
    assert fired


@pytest.mark.parametrize("part", ["repo", "snapshots", "revision", "blobs"])
@pytest.mark.parametrize("boundary", ["open", "eof"])
def test_hf_inventory_rejects_directory_substitution(hf_model, monkeypatch, part, boundary):
    repo = hf_model.parent.parent
    victim = {"repo": repo, "snapshots": repo / "snapshots", "revision": hf_model,
              "blobs": repo / "blobs"}[part]
    real_open, real_read = os.open, os.read
    fired = False
    blob_fd = None

    def mutate():
        nonlocal fired
        fired = True
        moved = victim.with_name(victim.name + "-displaced")
        victim.rename(moved)
        shutil.copytree(moved, victim, symlinks=True)

    def opening(path, flags, mode=0o777, *, dir_fd=None):
        nonlocal blob_fd
        if boundary == "open" and path == victim.name and dir_fd is not None and not fired:
            mutate()
        fd = real_open(path, flags, mode, dir_fd=dir_fd)
        if path == "a" * 40:
            blob_fd = fd
        return fd

    def reading(fd, size):
        raw = real_read(fd, size)
        if boundary == "eof" and fd == blob_fd and not raw and not fired:
            mutate()
        return raw

    monkeypatch.setattr(os, "open", opening)
    monkeypatch.setattr(os, "read", reading)
    with pytest.raises((ValueError, OSError)):
        inventory_model_snapshot(hf_model)
    assert fired


def test_model_inventory_streams_only_bounded_nofollow_blob_reads(hf_model, monkeypatch):
    real_open, real_read = os.open, os.read
    blobs_fd = None
    observed = []

    def opening(path, flags, mode=0o777, *, dir_fd=None):
        nonlocal blobs_fd
        if path in {"config.json", "model.safetensors"}:
            raise AssertionError("model symlinks must never be opened by pathname")
        if path in {"a" * 40, "b" * 64}:
            assert dir_fd == blobs_fd
            assert flags & os.O_NOFOLLOW and flags & os.O_NONBLOCK
            observed.append(path)
        fd = real_open(path, flags, mode, dir_fd=dir_fd)
        if path == "blobs":
            blobs_fd = fd
        return fd

    def reading(fd, size):
        assert 0 < size <= 1024 * 1024
        return real_read(fd, size)

    monkeypatch.setattr(os, "open", opening)
    monkeypatch.setattr(os, "read", reading)
    assert len(inventory_model_snapshot(hf_model)) == 2
    assert observed == ["a" * 40, "b" * 64]


@pytest.mark.parametrize("boundary", ["entry", "publication"])
def test_prepare_binds_expected_model_inventory_before_any_publication(
    preparation_inputs, hf_model, tmp_path, monkeypatch, boundary,
):
    from paper1 import engine_overhead_prepare as module

    expected = inventory_model_snapshot(hf_model)
    victim = hf_model / "config.json"

    def drift():
        victim.unlink()
        victim.symlink_to("../../blobs/" + "b" * 64)

    if boundary == "entry":
        drift()
    else:
        original = module._require_same_directory

        def check(path, fd, phase):
            original(path, fd, phase)
            if phase == "before publication":
                drift()

        monkeypatch.setattr(module, "_require_same_directory", check)
    with pytest.raises(ValueError, match="model.*inventory.*changed"):
        prepare_overhead_inputs(
            plan=build_overhead_workload(fake_counter, study_id="study", seed=11),
            source_package=preparation_inputs[0], model_snapshot=hf_model,
            output_dir=tmp_path / "prepared", patch_path=PATCH, runtime_path=RUNTIME,
            expected_model_inventory=expected,
        )
    assert not (tmp_path / "prepared").exists()
    assert not list(tmp_path.glob(".prepared.staging-*"))


def test_prepare_without_expected_inventory_still_rechecks_before_publication(
    preparation_inputs, tmp_path, monkeypatch,
):
    from paper1 import engine_overhead_prepare as module

    original = module.prepare_overhead_sources

    def prepare_sources(**kwargs):
        result = original(**kwargs)
        (preparation_inputs[1] / "config.json").write_bytes(b"changed")
        return result

    monkeypatch.setattr(module, "prepare_overhead_sources", prepare_sources)
    with pytest.raises(ValueError, match="model.*inventory.*changed"):
        _prepare(preparation_inputs, tmp_path / "prepared")
    assert not (tmp_path / "prepared").exists()


@pytest.mark.parametrize("file_type", [stat.S_IFCHR, stat.S_IFBLK])
def test_hf_rejects_device_type_at_nofollow_stat_boundary(hf_model, monkeypatch, file_type):
    # Creating device nodes needs privilege. Inject the exact no-follow stat
    # boundary instead; this does not claim a real device was created/opened.
    real_stat = os.stat

    def device_stat(path, *, dir_fd=None, follow_symlinks=True):
        result = real_stat(path, dir_fd=dir_fd, follow_symlinks=follow_symlinks)
        if path == "a" * 40 and dir_fd is not None:
            fields = list(result)
            fields[0] = file_type | 0o600
            return os.stat_result(fields)
        return result

    monkeypatch.setattr(os, "stat", device_stat)
    with pytest.raises(ValueError, match="regular"):
        inventory_model_snapshot(hf_model)


@pytest.mark.parametrize("part", ["repo", "snapshots", "blobs"])
@pytest.mark.parametrize("mutation", ["add", "delete"])
def test_hf_rejects_non_snapshot_directory_member_drift(hf_model, monkeypatch, part, mutation):
    repo = hf_model.parent.parent
    directory = {"repo": repo, "snapshots": repo / "snapshots", "blobs": repo / "blobs"}[part]
    extra = directory / "unreferenced"
    if mutation == "delete":
        extra.write_bytes(b"abc")
    real_read = os.read
    fired = False

    def reading(fd, size):
        nonlocal fired
        raw = real_read(fd, size)
        if not raw and not fired:
            fired = True
            if mutation == "delete":
                extra.unlink()
            else:
                extra.write_bytes(b"abc")
        return raw

    monkeypatch.setattr(os, "read", reading)
    with pytest.raises(ValueError, match="model inventory.*changed"):
        inventory_model_snapshot(hf_model)
    assert fired


def test_hf_rechecks_earlier_blob_after_last_blob_read(hf_model, monkeypatch):
    blob = hf_model.parent.parent / "blobs" / ("a" * 40)
    before = blob.stat()
    real_open, real_read = os.open, os.read
    last_fd = None
    fired = False

    def opening(path, flags, mode=0o777, *, dir_fd=None):
        nonlocal last_fd
        fd = real_open(path, flags, mode, dir_fd=dir_fd)
        if path == "b" * 64:
            last_fd = fd
        return fd

    def reading(fd, size):
        nonlocal fired
        raw = real_read(fd, size)
        if fd == last_fd and not raw and not fired:
            fired = True
            blob.write_bytes(b"xyz")
            os.utime(blob, ns=(before.st_atime_ns, before.st_mtime_ns))
        return raw

    monkeypatch.setattr(os, "open", opening)
    monkeypatch.setattr(os, "read", reading)
    with pytest.raises(ValueError, match="model inventory.*changed"):
        inventory_model_snapshot(hf_model)
    assert fired


def test_regular_model_keeps_nested_regular_files(preparation_inputs):
    model = preparation_inputs[1]
    (model / "nested").mkdir()
    (model / "nested/regular").write_bytes(b"abc")
    row = inventory_model_snapshot(model)["nested/regular"]
    assert row == {"kind": "regular", "link_target": None, "size_bytes": 3,
                   "sha256": "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"}
