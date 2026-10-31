"""Preparation is offline, exact, non-mutating and exclusively published."""

from __future__ import annotations

import hashlib
import importlib
import importlib.util
import json
from pathlib import Path

import pytest


def source_module():
    assert importlib.util.find_spec("paper1.engine_event_source") is not None, (
        "isolated pinned-source preparation is not implemented"
    )
    return importlib.import_module("paper1.engine_event_source")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def test_final_fix_cleanup_patch_is_the_pinned_artifact_pending_review():
    patch = Path("experiments/patches/mlx-lm-0.31.3-engine-events.patch")
    candidate = "66e8f15f01d10d17431fd5bd358e56f80e9a86cc0945ec9bcb20223b1d8a600f"
    assert digest(patch.read_bytes()) == source_module().PATCH_SHA256 == candidate


@pytest.fixture
def package(tmp_path):
    source = tmp_path / "installed" / "mlx_lm"
    source.mkdir(parents=True)
    files = {"server.py": b"value = 1\n", "generate.py": b"token = 2\n"}
    for name, data in files.items():
        (source / name).write_bytes(data)
    (source / "__init__.py").write_text("")
    (source / "py.typed").write_text("")
    license_path = source.parent / "mlx_lm-0.31.3.dist-info" / "licenses" / "LICENSE"
    license_path.parent.mkdir(parents=True)
    license_path.write_text("Fixture license retained verbatim.\n")
    patch = tmp_path / "test.patch"
    patch.write_text(
        "--- a/mlx_lm/server.py\n+++ b/mlx_lm/server.py\n@@ -1 +1 @@\n-value = 1\n+value = 3\n"
    )
    runtime = tmp_path / "runtime.py"
    runtime.write_text("def get_runtime():\n    return None\n")
    return source, patch, runtime, {name: digest(data) for name, data in files.items()}


def prepare(package, destination):
    source, patch, runtime, expected = package
    return source_module()._prepare_engine_copy(
        source, destination, patch, runtime, expected_hashes=expected
    )


def test_existing_destination_fails_before_reading_any_input(tmp_path):
    destination = tmp_path / "already-exists"
    destination.mkdir()
    with pytest.raises(FileExistsError):
        source_module().prepare_engine_copy(
            tmp_path / "absent", destination, tmp_path / "absent.patch", tmp_path / "absent.py"
        )
    assert list(destination.iterdir()) == []


def test_copy_preserves_license_hashes_every_output_and_never_changes_source(package, tmp_path):
    source, patch, runtime, _ = package
    before = {p.relative_to(source): p.read_bytes() for p in source.rglob("*") if p.is_file()}
    (source / "__pycache__").mkdir()
    (source / "__pycache__" / "server.pyc").write_bytes(b"cache")
    (source / "weights.safetensors").write_bytes(b"not source")
    (source / ".env").write_bytes(b"fixture credential must not be copied")
    destination = tmp_path / "prepared"

    manifest_path = prepare(package, destination)

    assert manifest_path == destination / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    assert (destination / "mlx_lm" / "server.py").read_text() == "value = 3\n"
    assert (destination / "LICENSE").read_bytes() == (
        source.parent / "mlx_lm-0.31.3.dist-info/licenses/LICENSE"
    ).read_bytes()
    assert (destination / "mlx_lm/_paper1_events.py").read_bytes() == runtime.read_bytes()
    assert manifest["patch_sha256"] == digest(patch.read_bytes())
    assert manifest["runtime_sha256"] == digest(runtime.read_bytes())
    assert manifest["original_files"]["server.py"] == digest(b"value = 1\n")
    assert manifest["patched_files"]["server.py"] == digest(b"value = 3\n")
    outputs = {
        str(p.relative_to(destination)): digest(p.read_bytes())
        for p in destination.rglob("*")
        if p.is_file() and p != manifest_path
    }
    assert manifest["output_files"] == outputs
    assert len(manifest["original_package_sha256"]) == 64
    assert len(manifest["patched_package_sha256"]) == 64
    assert before == {name: (source / name).read_bytes() for name in before}
    assert not list(destination.rglob("*.pyc"))
    assert not list(destination.rglob("*.safetensors"))
    assert not list(destination.rglob(".env"))


def test_source_mismatch_never_publishes(package, tmp_path):
    (package[0] / "server.py").write_text("drift = True\n")
    with pytest.raises(ValueError, match="source hash"):
        prepare(package, tmp_path / "prepared")
    assert not (tmp_path / "prepared").exists()


@pytest.mark.parametrize("location", ["inside", "ancestor"])
def test_source_destination_overlap_is_rejected(package, tmp_path, location):
    source = package[0]
    destination = source / "copy" if location == "inside" else tmp_path / "installed"
    with pytest.raises((ValueError, FileExistsError)):
        prepare(package, destination)


@pytest.mark.parametrize("escape", ["source", "parent", "license", "runtime", "patch"])
def test_symlinks_cannot_escape_copy_or_publication(package, tmp_path, escape):
    source, patch, runtime, _ = package
    destination = tmp_path / "prepared"
    if escape == "source":
        (source / "escape.py").symlink_to(runtime)
    elif escape == "parent":
        (tmp_path / "linked").symlink_to(tmp_path, target_is_directory=True)
        destination = tmp_path / "linked" / "prepared"
    else:
        target = {"runtime": runtime, "patch": patch}.get(
            escape, source.parent / "mlx_lm-0.31.3.dist-info/licenses/LICENSE"
        )
        data = target.read_bytes()
        target.unlink()
        (tmp_path / "outside").write_bytes(data)
        target.symlink_to(tmp_path / "outside")
    with pytest.raises((ValueError, OSError), match="symlink|symbolic|follow"):
        prepare(package, destination)
    assert not (tmp_path / "prepared").exists()


@pytest.mark.parametrize("fault", ["offset", "fuzz", "reversed", "traversal", "extra"])
def test_patch_must_match_exact_positions_and_only_existing_package_files(package, tmp_path, fault):
    source, patch, runtime, expected = package
    if fault == "offset":
        patch.write_text(patch.read_text().replace("@@ -1 +1 @@", "@@ -2 +2 @@"))
    elif fault == "fuzz":
        patch.write_text(
            "--- a/mlx_lm/server.py\n+++ b/mlx_lm/server.py\n"
            "@@ -1,2 +1,2 @@\n wrong-context\n-value = 1\n+value = 3\n"
        )
    elif fault == "reversed":
        (source / "server.py").write_text("value = 3\n")
        expected["server.py"] = digest(b"value = 3\n")
    elif fault == "traversal":
        patch.write_text(patch.read_text().replace("mlx_lm/server.py", "../escape.py"))
    else:
        patch.write_text(patch.read_text() + "unparsed patch directive\n")
    with pytest.raises(ValueError, match="patch|hunk"):
        source_module()._prepare_engine_copy(
            source, tmp_path / "prepared", patch, runtime, expected_hashes=expected
        )
    assert not (tmp_path / "prepared").exists()


def test_publish_race_preserves_competing_destination(package, tmp_path, monkeypatch):
    module = source_module()
    original = module._rename_no_replace

    def competing_publish(source, target):
        target.mkdir()
        (target / "owned-by-other").write_text("keep")
        original(source, target)

    monkeypatch.setattr(module, "_rename_no_replace", competing_publish)
    with pytest.raises(FileExistsError):
        prepare(package, tmp_path / "prepared")
    assert (tmp_path / "prepared/owned-by-other").read_text() == "keep"


def test_production_rejects_fixture_hash_override_and_arbitrary_patch(package, tmp_path):
    module = source_module()
    with pytest.raises((ValueError, TypeError)):
        module.prepare_engine_copy(package[0], tmp_path / "prepared", package[1], package[2])
    assert not (tmp_path / "prepared").exists()


def test_parent_substitution_after_rename_fails_closed_and_retains_published_copy(
    package, tmp_path, monkeypatch
):
    module = source_module()
    parent = tmp_path / "publication-parent"
    parent.mkdir()
    displaced = tmp_path / "displaced-parent"
    original = module._rename_no_replace

    def substitute_after_publish(source, target):
        original(source, target)
        parent.rename(displaced)
        parent.mkdir()

    monkeypatch.setattr(module, "_rename_no_replace", substitute_after_publish)
    with pytest.raises(OSError, match="parent|publication"):
        prepare(package, parent / "prepared")
    assert not (parent / "prepared").exists()
    assert (displaced / "prepared/manifest.json").is_file()


def test_mutated_runtime_and_patch_pins_fail_before_copy(package, tmp_path):
    source, patch, runtime, expected = package
    for kwargs in ({"expected_runtime_sha256": "0" * 64}, {"expected_patch_sha256": "0" * 64}):
        with pytest.raises(ValueError, match="hash mismatch"):
            source_module()._prepare_engine_copy(
                source, tmp_path / "prepared", patch, runtime, expected_hashes=expected, **kwargs
            )
        assert not (tmp_path / "prepared").exists()
