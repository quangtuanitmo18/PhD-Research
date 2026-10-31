"""Offline A/B/C source preparation is isolated, exact, and immutable."""

from __future__ import annotations

import hashlib
import json
import os
import stat
from pathlib import Path

import pytest

from paper1.engine_overhead_source import prepare_overhead_sources

ROOT = Path(__file__).resolve().parents[1]
INSTALLED = ROOT / ".venv-mlx/lib/python3.12/site-packages/mlx_lm"
PATCH = ROOT / "experiments/patches/mlx-lm-0.31.3-engine-events.patch"
RUNTIME = ROOT / "src/paper1/engine_event_runtime.py"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _inventory(root: Path) -> dict[str, tuple[str, int]]:
    return {
        path.relative_to(root).as_posix(): (_sha(path), path.stat().st_size)
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


@pytest.fixture
def pinned_source(tmp_path: Path) -> Path:
    source = tmp_path / "site-packages/mlx_lm"
    source.mkdir(parents=True)
    for name in ("server.py", "generate.py"):
        (source / name).write_bytes((INSTALLED / name).read_bytes())
    (source / "__init__.py").write_text("__version__ = '0.31.3'\n", encoding="utf-8")
    (source / "shared.py").write_text("SNAPSHOT = 'original'\n", encoding="utf-8")
    (source / "py.typed").write_bytes(b"")
    license_path = source.parent / "mlx_lm-0.31.3.dist-info/licenses/LICENSE"
    license_path.parent.mkdir(parents=True)
    license_path.write_text("fixture license\n", encoding="utf-8")
    return source


def _prepare(source: Path, destination: Path):
    return prepare_overhead_sources(
        source_package=source,
        destination=destination,
        patch_path=PATCH,
        runtime_path=RUNTIME,
    )


def test_prepares_disjoint_original_a_and_independent_identical_patched_b_c(
    pinned_source: Path, tmp_path: Path
) -> None:
    before = {path.relative_to(pinned_source): path.read_bytes() for path in pinned_source.rglob("*") if path.is_file()}

    prepared = _prepare(pinned_source, tmp_path / "sources")

    assert len({prepared.a_root, prepared.b_root, prepared.c_root}) == 3
    assert all(not (left == right or left in right.parents or right in left.parents)
               for left, right in ((prepared.a_root, prepared.b_root),
                                   (prepared.a_root, prepared.c_root),
                                   (prepared.b_root, prepared.c_root)))
    assert (prepared.a_root / "mlx_lm/server.py").read_bytes() == (pinned_source / "server.py").read_bytes()
    assert (prepared.a_root / "mlx_lm/generate.py").read_bytes() == (pinned_source / "generate.py").read_bytes()
    assert not (prepared.a_root / "mlx_lm/_paper1_events.py").exists()
    assert not (prepared.a_root / "applied.patch").exists()
    assert (prepared.b_root / "mlx_lm/_paper1_events.py").read_bytes() == RUNTIME.read_bytes()
    assert (prepared.c_root / "mlx_lm/_paper1_events.py").read_bytes() == RUNTIME.read_bytes()
    assert _inventory(prepared.b_root) == _inventory(prepared.c_root)
    assert prepared.b_tree_sha256 == prepared.c_tree_sha256
    assert prepared.a_tree_sha256 != prepared.b_tree_sha256
    assert before == {name: (pinned_source / name).read_bytes() for name in before}
    assert prepared.protected_files
    assert not (prepared.a_root.parent.stat().st_mode & stat.S_IWUSR)
    for root in (prepared.a_root, prepared.b_root, prepared.c_root):
        assert not (root.stat().st_mode & stat.S_IWUSR)
        for path in root.rglob("*"):
            assert not (path.stat().st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))


def test_existing_destination_is_never_overwritten(pinned_source: Path, tmp_path: Path) -> None:
    destination = tmp_path / "sources"
    destination.mkdir()
    marker = destination / "keep"
    marker.write_text("owned", encoding="utf-8")

    with pytest.raises(FileExistsError):
        _prepare(pinned_source, destination)

    assert marker.read_text(encoding="utf-8") == "owned"


def test_source_drift_between_a_and_b_copy_is_rejected(
    pinned_source: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Catches A and B/C being prepared from different complete source snapshots."""
    from paper1 import engine_overhead_source as source_module

    original_prepare = source_module.prepare_engine_copy
    calls = 0

    def drift_before_first_patched_copy(source, destination, patch, runtime):
        nonlocal calls
        if calls == 0:
            (source / "shared.py").write_text("SNAPSHOT = 'drifted'\n", encoding="utf-8")
        calls += 1
        return original_prepare(source, destination, patch, runtime)

    monkeypatch.setattr(source_module, "prepare_engine_copy", drift_before_first_patched_copy)

    with pytest.raises(ValueError, match="source.*drift|original.*inventor|snapshot"):
        _prepare(pinned_source, tmp_path / "sources")

    assert calls == 2
    assert not (tmp_path / "sources").exists()


def test_parent_substitution_after_source_publication_fails_closed(
    pinned_source: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Catches path-based publication losing the validated parent identity."""
    from paper1 import engine_overhead_source as source_module

    parent = tmp_path / "publication-parent"
    parent.mkdir()
    displaced = tmp_path / "displaced-parent"
    original_publish = source_module._rename_no_replace

    def substitute_parent(source: Path, target: Path) -> None:
        original_publish(source, target)
        parent.rename(displaced)
        parent.mkdir()

    monkeypatch.setattr(source_module, "_rename_no_replace", substitute_parent)

    with pytest.raises(OSError, match="parent|publication|identity"):
        _prepare(pinned_source, parent / "sources")

    assert not (parent / "sources").exists()
    assert (displaced / "sources/A/manifest.json").is_file()
    assert json.loads((displaced / "sources/A/manifest.json").read_text())["condition"] == "A"


@pytest.mark.parametrize("fault", ["source-symlink", "parent-symlink", "traversal", "fifo"])
def test_rejects_symlink_path_escape_and_special_files(
    pinned_source: Path, tmp_path: Path, fault: str
) -> None:
    destination = tmp_path / "sources"
    if fault == "source-symlink":
        (pinned_source / "escape.py").symlink_to(RUNTIME)
    elif fault == "parent-symlink":
        (tmp_path / "linked").symlink_to(tmp_path, target_is_directory=True)
        destination = tmp_path / "linked/sources"
    elif fault == "traversal":
        destination = tmp_path / "child/../sources"
        (tmp_path / "child").mkdir()
    else:
        os.mkfifo(pinned_source / "special.py")

    with pytest.raises((OSError, ValueError), match="symlink|follow|traversal|regular|special"):
        _prepare(pinned_source, destination)

    assert not (tmp_path / "sources").exists()
