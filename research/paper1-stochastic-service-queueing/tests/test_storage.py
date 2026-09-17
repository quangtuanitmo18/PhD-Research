import json
from pathlib import Path

import pyarrow.parquet as pq
import pytest

from paper1 import storage
from paper1.storage import write_run_bundle
from tests.factories import make_iteration, make_request, make_run


def test_run_bundle_round_trips_declared_schemas_and_manifest_counts(tmp_path: Path) -> None:
    """Catches bundles whose persisted records diverge from their declared contracts."""
    run_dir = tmp_path / "run-001"

    write_run_bundle(run_dir, make_run(), [make_request()], [make_iteration()])

    requests = pq.read_table(run_dir / "requests.parquet")
    iterations = pq.read_table(run_dir / "iterations.parquet")
    manifest = json.loads((run_dir / "manifest.json").read_text())
    assert requests.schema.metadata == {b"schema_version": b"1.0.0"}
    assert requests.column("request_id").to_pylist() == ["req-001"]
    assert requests.column("deadline_ms").to_pylist() == [100.0]
    assert requests.column("client_deadline_met").to_pylist() == [True]
    assert requests.column("server_deadline_met").to_pylist() == [True]
    assert iterations.column("running_request_ids").to_pylist() == [["req-001"]]
    assert manifest["parquet_files"] == {
        "iterations.parquet": {"row_count": 1, "schema_version": "1.0.0"},
        "requests.parquet": {"row_count": 1, "schema_version": "1.0.0"},
        "run.parquet": {"row_count": 1, "schema_version": "1.0.0"},
    }
    assert (run_dir / "SHA256SUMS").exists()


def test_run_bundle_refuses_existing_directory(tmp_path: Path) -> None:
    """Catches replacing a finalized raw run bundle."""
    run_dir = tmp_path / "run-001"
    write_run_bundle(run_dir, make_run(), [make_request()], [])

    with pytest.raises(FileExistsError):
        write_run_bundle(run_dir, make_run(), [make_request()], [])


def test_run_bundle_does_not_replace_target_created_at_publication_boundary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Catches a competing empty target being overwritten between check and rename."""
    run_dir = tmp_path / "run-001"
    original_reject = storage._reject_existing_target
    checks = 0
    competing_target_inode: int | None = None

    def create_competing_target_after_final_check(path: Path) -> None:
        nonlocal checks, competing_target_inode
        original_reject(path)
        checks += 1
        if checks == 2:
            path.mkdir()
            competing_target_inode = path.stat().st_ino

    monkeypatch.setattr(storage, "_reject_existing_target", create_competing_target_after_final_check)

    with pytest.raises(FileExistsError):
        write_run_bundle(run_dir, make_run(), [make_request()], [])

    assert run_dir.stat().st_ino == competing_target_inode
    assert list(run_dir.iterdir()) == []
    staging_directories = list(tmp_path.glob(".run-001.staging-*"))
    assert len(staging_directories) == 1
    assert (staging_directories[0] / "manifest.json").exists()


def test_run_bundle_rejects_duplicate_request_ids_before_publication(tmp_path: Path) -> None:
    """Catches ambiguous request references in the persisted experiment evidence."""
    run_dir = tmp_path / "run-001"

    with pytest.raises(ValueError, match="unique"):
        write_run_bundle(run_dir, make_run(), [make_request(), make_request()], [])

    assert not run_dir.exists()


def test_run_bundle_rejects_cross_run_rows_before_publication(tmp_path: Path) -> None:
    """Catches a bundle that mixes observations from distinct experiment runs."""
    run_dir = tmp_path / "run-001"

    with pytest.raises(ValueError, match="run_id"):
        write_run_bundle(run_dir, make_run(), [make_request(run_id="run-other")], [])

    assert not run_dir.exists()


def test_run_bundle_rejects_iteration_reference_to_unknown_request(tmp_path: Path) -> None:
    """Catches scheduler telemetry that cannot be joined to a persisted request."""
    run_dir = tmp_path / "run-001"
    unknown_request_iteration = make_iteration(waiting_request_ids=["req-missing"])

    with pytest.raises(ValueError, match="unknown request_id"):
        write_run_bundle(run_dir, make_run(), [make_request()], [unknown_request_iteration])

    assert not run_dir.exists()
