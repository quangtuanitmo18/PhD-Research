"""Sample-size record 2026-12-04 §8 (M8) and §6D.5/6D.6 (report rows): the report verifies the slice
manifest it reads and shows evidence-integrity failures. Synthetic trees only."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from analysis.preregistered import measurement_report_v4 as rep

SLICE_BODY = json.dumps({"repeat_subset": {}}).encode()


def _asset_root(tmp_path: Path, *, bound_sha: str | None, default_copy: bool = False) -> Path:
    root = tmp_path / "assets"
    root.mkdir()
    manifest: dict = {}
    if bound_sha is not None:
        manifest["slice_bindings"] = {"slice_manifest_sha256": bound_sha}
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    if default_copy:
        (root / "workloads" / "slice").mkdir(parents=True)
        (root / "workloads" / "slice" / "slice-manifest.json").write_bytes(SLICE_BODY)
    return root


def _slice_file(tmp_path: Path, body: bytes = SLICE_BODY) -> Path:
    path = tmp_path / "given-slice-manifest.json"
    path.write_bytes(body)
    return path


def test_a_bound_manifest_given_by_path_is_used(tmp_path: Path) -> None:
    root = _asset_root(tmp_path, bound_sha=hashlib.sha256(SLICE_BODY).hexdigest())
    given = _slice_file(tmp_path)
    assert rep.resolve_slice_manifest(root, given) == given


def test_a_manifest_with_another_sha_is_refused(tmp_path: Path) -> None:
    root = _asset_root(tmp_path, bound_sha=hashlib.sha256(SLICE_BODY).hexdigest())
    other = _slice_file(tmp_path, b'{"repeat_subset": {"x": []}}')
    with pytest.raises(rep.SliceManifestError, match="SLICE_MANIFEST_MISMATCH"):
        rep.resolve_slice_manifest(root, other)


def test_an_unbound_asset_manifest_is_refused(tmp_path: Path) -> None:
    root = _asset_root(tmp_path, bound_sha=None)
    with pytest.raises(rep.SliceManifestError, match="SLICE_MANIFEST_UNBOUND"):
        rep.resolve_slice_manifest(root, _slice_file(tmp_path))


def test_without_a_path_the_default_location_is_used_and_checked(tmp_path: Path) -> None:
    (tmp_path / "good").mkdir()
    good = _asset_root(tmp_path / "good", bound_sha=hashlib.sha256(SLICE_BODY).hexdigest(), default_copy=True)
    assert rep.resolve_slice_manifest(good, None) == good / "workloads" / "slice" / "slice-manifest.json"
    (tmp_path / "bad").mkdir()
    bad = _asset_root(tmp_path / "bad", bound_sha="0" * 64, default_copy=True)
    with pytest.raises(rep.SliceManifestError, match="SLICE_MANIFEST_MISMATCH"):
        rep.resolve_slice_manifest(bad, None)


def test_no_manifest_anywhere_gives_none(tmp_path: Path) -> None:
    root = _asset_root(tmp_path, bound_sha=None)
    assert rep.resolve_slice_manifest(root, None) is None

