"""G-1 (T9 on image 2g, 2026-11-23): the campaign's measurement inventory travels inside the export.

On the pod the report and diagnostics were run, as guide C8R7 said, against the repository's
``release-assets-v2`` inventory. That inventory holds the main campaign's runs only, so the report
crashed on the pilot's first request. The export now carries the campaign's own workload manifest and
its two measurement inventories, after checking the chain freeze pin -> manifest -> inventories; the
report refuses an asset root that is not the frozen one.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
import tarfile
from pathlib import Path

import pytest

from analysis.preregistered.campaign_rows import AssetRootMismatchError, check_asset_root
from paper1.nvidia_campaign import (
    EXPORT_WORKLOAD_INVENTORIES,
    EXPORT_WORKLOAD_MANIFEST,
    _validate_relative_member_name,
    export_campaign_archive,
)
from tests.v4_pilot_collect_fixtures import ATTEMPTS, collect_selected

REPO_ASSETS = Path(__file__).resolve().parents[1] / "environment" / "nvidia" / "release-assets-v2"


def _one_run(tmp_path: Path) -> Path:
    first: list[str] = []

    def select(run: object) -> bool:
        if not first:
            first.append(run.run_id)  # type: ignore[attr-defined]
            return True
        return False

    rehearsal = collect_selected(tmp_path / "pilot", select, attempts=ATTEMPTS)
    assert rehearsal.collect_rc == 0
    return rehearsal.campaign_dir


def _writable(path: Path) -> None:
    os.chmod(path, os.stat(path).st_mode | stat.S_IWUSR)


def test_the_export_carries_the_frozen_inventory(tmp_path: Path) -> None:
    camp = _one_run(tmp_path)
    archive, _sums = export_campaign_archive(camp, tmp_path / "export")
    members = (EXPORT_WORKLOAD_MANIFEST, *EXPORT_WORKLOAD_INVENTORIES)
    with tarfile.open(archive) as tf:
        names = tf.getnames()
        inventory = json.load(tf.extractfile("manifest/export-inventory.json"))  # type: ignore[arg-type]
        tf.extractall(tmp_path / "extract", filter="data")
    assert [n for n in names if n.startswith("workload/")] == list(members)  # nothing else of workload/
    for rel in members:
        assert inventory["files"][rel]["sha256"] == hashlib.sha256((camp / rel).read_bytes()).hexdigest()
    freeze = json.loads((camp / "qualification" / "scenario-freeze.json").read_text())
    pin = freeze["raw_file_inventory"][EXPORT_WORKLOAD_MANIFEST]
    assert hashlib.sha256((tmp_path / "extract" / EXPORT_WORKLOAD_MANIFEST).read_bytes()).hexdigest() == pin
    check_asset_root(tmp_path / "extract", tmp_path / "extract" / "workload")  # the report's asset root


@pytest.mark.parametrize("member", EXPORT_WORKLOAD_INVENTORIES)
def test_a_changed_inventory_is_refused(tmp_path: Path, member: str) -> None:
    camp = _one_run(tmp_path)
    _writable(camp / member)
    with (camp / member).open("a", encoding="utf-8") as handle:
        handle.write("\n")
    with pytest.raises(ValueError, match="EXPORT_WORKLOAD_INVENTORY_MISMATCH"):
        export_campaign_archive(camp, tmp_path / "export")
    assert not (tmp_path / "export").exists()


def test_a_manifest_other_than_the_frozen_one_is_refused(tmp_path: Path) -> None:
    camp = _one_run(tmp_path)
    manifest = camp / EXPORT_WORKLOAD_MANIFEST
    _writable(manifest)
    manifest.write_text(manifest.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="EXPORT_WORKLOAD_INVENTORY_MISMATCH.*scenario freeze pins"):
        export_campaign_archive(camp, tmp_path / "export")


def test_a_missing_inventory_is_refused(tmp_path: Path) -> None:
    camp = _one_run(tmp_path)
    target = camp / EXPORT_WORKLOAD_INVENTORIES[1]
    _writable(target.parent)
    target.unlink()
    with pytest.raises(ValueError, match="EXPORT_WORKLOAD_INVENTORY_MISSING"):
        export_campaign_archive(camp, tmp_path / "export")


@pytest.mark.parametrize("name", [
    "workload/workloads/prompt-bank-v2.jsonl",
    "workload/workloads/warmup-closed-inventory.jsonl",
    "workload/snapshots/main7b/config.json",
    "workload/manifest.json.bak",
])
def test_no_other_workload_file_is_an_archive_member(name: str) -> None:
    with pytest.raises(ValueError, match="unexpected archive directory"):
        _validate_relative_member_name(name)


def test_the_report_refuses_an_asset_root_that_is_not_the_frozen_inventory(tmp_path: Path) -> None:
    """The T9 failure: the repository's release assets against a pilot campaign."""
    camp = _one_run(tmp_path)
    with pytest.raises(AssetRootMismatchError, match="ASSET_ROOT_NOT_CAMPAIGN_INVENTORY"):
        check_asset_root(camp, REPO_ASSETS)
    check_asset_root(camp, camp / "workload")


def test_a_v4_freeze_without_the_workload_pin_is_refused(tmp_path: Path) -> None:
    """A v4 campaign's freeze must pin the workload manifest; a pre-v4 campaign keeps its old export
    (tests/test_nvidia_operator_workflow.py)."""
    camp = _one_run(tmp_path)
    freeze_path = camp / "qualification" / "scenario-freeze.json"
    freeze = json.loads(freeze_path.read_text())
    del freeze["raw_file_inventory"][EXPORT_WORKLOAD_MANIFEST]
    _writable(freeze_path)
    freeze_path.write_text(json.dumps(freeze), encoding="utf-8")
    with pytest.raises(ValueError, match="EXPORT_WORKLOAD_INVENTORY_UNVERIFIED.*pins no digest"):
        export_campaign_archive(camp, tmp_path / "export")
