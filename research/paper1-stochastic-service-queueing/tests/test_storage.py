import json
from pathlib import Path

import pyarrow.parquet as pq
import pytest

from paper1 import storage
from paper1.readiness import validate_readiness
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
    assert manifest == {
        "finalized": True,
        "run_id": "run-001",
        "schema_version": "1.0.0",
        "parquet_files": {
            "iterations.parquet": {"row_count": 1, "schema_version": "1.0.0"},
            "requests.parquet": {"row_count": 1, "schema_version": "1.0.0"},
            "run.parquet": {"row_count": 1, "schema_version": "1.0.0"},
        },
    }
    assert (run_dir / "SHA256SUMS").exists()


def test_run_bundle_checksums_auxiliary_artifacts(tmp_path: Path) -> None:
    """Catches pilot evidence omitted from a finalized bundle's checksum file."""
    run_dir = tmp_path / "run-001"

    write_run_bundle(
        run_dir,
        make_run(),
        [make_request()],
        [],
        artifacts={"evidence/prompt-bank.json": b'{"version":1}\n'},
    )

    manifest = json.loads((run_dir / "manifest.json").read_text())
    assert manifest["artifact_files"] == {
        "evidence/prompt-bank.json": {"byte_count": 14}
    }
    assert (run_dir / "evidence/prompt-bank.json").read_bytes() == b'{"version":1}\n'
    assert "50208d78350a7a160dec59a82df1499b6ca7da33e54c5eb11c97e342118e68bb  evidence/prompt-bank.json" in (
        run_dir / "SHA256SUMS"
    ).read_text().splitlines()
    report = validate_readiness(run_dir, backend="mlx", report_root=tmp_path / "reports")
    assert "checksum verification failed" not in report.reasons


@pytest.mark.parametrize("line_separator", ["\n", "\r", "\v", "\f", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029"])
def test_run_bundle_rejects_checksum_line_separator_in_artifact_path_before_staging(
    tmp_path: Path, line_separator: str
) -> None:
    """Catches checksum entries split into multiple lines by Python's parser."""
    run_dir = tmp_path / "run-001"

    with pytest.raises(ValueError, match="line separator"):
        write_run_bundle(
            run_dir,
            make_run(),
            [make_request()],
            [],
            artifacts={f"evidence/prompt{line_separator}bank.json": b"invalid"},
        )

    assert not run_dir.exists()
    assert not list(tmp_path.glob(".run-001.staging-*"))


@pytest.mark.parametrize("artifact_path", ["evidence/manifest.json", "evidence/SHA256SUMS"])
def test_run_bundle_rejects_finalization_filename_at_any_artifact_depth(
    tmp_path: Path, artifact_path: str
) -> None:
    """Catches nested finalization names that readiness omits from expected checksums."""
    run_dir = tmp_path / "run-001"

    with pytest.raises(ValueError, match="reserved"):
        write_run_bundle(
            run_dir,
            make_run(),
            [make_request()],
            [],
            artifacts={artifact_path: b"invalid"},
        )

    assert not run_dir.exists()
    assert not list(tmp_path.glob(".run-001.staging-*"))


@pytest.mark.parametrize(
    "artifacts",
    [
        {"/escaped-artifact": b"invalid"},
        {"../escaped-artifact": b"invalid"},
        {"evidence/../escaped-artifact": b"invalid"},
        {"": b"invalid"},
        {".": b"invalid"},
        {"manifest.json": b"invalid"},
        {"SHA256SUMS": b"invalid"},
        {"run.parquet": b"invalid"},
        {"requests.parquet": b"invalid"},
        {"iterations.parquet": b"invalid"},
        {"evidence/prompt-bank.json": b"one", "evidence//prompt-bank.json": b"two"},
        {"evidence": b"file", "evidence/prompt-bank.json": b"nested"},
    ],
)
def test_run_bundle_rejects_unsafe_artifact_paths_before_staging(
    tmp_path: Path, artifacts: dict[str, bytes]
) -> None:
    """Catches artifact inputs that could escape or collide inside raw evidence."""
    run_dir = tmp_path / "run-001"

    with pytest.raises(ValueError, match="artifact"):
        write_run_bundle(run_dir, make_run(), [make_request()], [], artifacts=artifacts)

    assert not run_dir.exists()
    assert not (tmp_path / "escaped-artifact").exists()
    assert not list(tmp_path.glob(".run-001.staging-*"))


@pytest.mark.parametrize("artifact_path", ["run.parquet/nested", "manifest.json/nested"])
def test_run_bundle_rejects_reserved_artifact_parent_before_staging(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, artifact_path: str
) -> None:
    """Catches artifact directories that collide with fixed bundle files after staging begins."""
    parquet_writes = 0
    original_write_parquet_files = storage._write_parquet_files

    def count_parquet_write(*args, **kwargs):
        nonlocal parquet_writes
        parquet_writes += 1
        return original_write_parquet_files(*args, **kwargs)

    monkeypatch.setattr(storage, "_write_parquet_files", count_parquet_write)

    with pytest.raises(ValueError, match="artifact"):
        write_run_bundle(
            tmp_path / "run-001",
            make_run(),
            [make_request()],
            [],
            artifacts={artifact_path: b"invalid"},
        )

    assert parquet_writes == 0
    assert not list(tmp_path.glob(".run-001.staging-*"))


def test_run_bundle_rejects_staging_symlink_collision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Catches auxiliary bytes being redirected outside their private staging directory."""
    run_dir = tmp_path / "run-001"
    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()
    original_write_parquet_files = storage._write_parquet_files

    def create_symlink_before_artifact_write(*args, **kwargs):
        parquet_files = original_write_parquet_files(*args, **kwargs)
        (args[0] / "evidence").symlink_to(outside_dir, target_is_directory=True)
        return parquet_files

    monkeypatch.setattr(storage, "_write_parquet_files", create_symlink_before_artifact_write)

    with pytest.raises(ValueError, match="symlink"):
        write_run_bundle(
            run_dir,
            make_run(),
            [make_request()],
            [],
            artifacts={"evidence/prompt-bank.json": b"must-not-escape"},
        )

    assert not run_dir.exists()
    assert not (outside_dir / "prompt-bank.json").exists()
    assert not list(tmp_path.glob(".run-001.staging-*"))


def test_run_bundle_rejects_staging_leaf_symlink_collision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Catches an artifact leaf redirected outside staging by a symlink."""
    run_dir = tmp_path / "run-001"
    outside_file = tmp_path / "outside-prompt-bank.json"
    outside_file.write_bytes(b"outside")
    original_write_parquet_files = storage._write_parquet_files

    def create_leaf_symlink_before_artifact_write(*args, **kwargs):
        parquet_files = original_write_parquet_files(*args, **kwargs)
        evidence_dir = args[0] / "evidence"
        evidence_dir.mkdir()
        (evidence_dir / "prompt-bank.json").symlink_to(outside_file)
        return parquet_files

    monkeypatch.setattr(storage, "_write_parquet_files", create_leaf_symlink_before_artifact_write)

    with pytest.raises(ValueError, match="symlink"):
        write_run_bundle(
            run_dir,
            make_run(),
            [make_request()],
            [],
            artifacts={"evidence/prompt-bank.json": b"must-not-escape"},
        )

    assert not run_dir.exists()
    assert outside_file.read_bytes() == b"outside"
    assert not list(tmp_path.glob(".run-001.staging-*"))


def test_run_bundle_cleans_its_staging_directory_after_mid_write_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Catches partial artifact writes leaving a publishable staging directory behind."""
    run_dir = tmp_path / "run-001"
    original_fdopen = storage.os.fdopen

    class FailingArtifactFile:
        def __init__(self, artifact_file) -> None:
            self._artifact_file = artifact_file

        def __enter__(self):
            return self

        def __exit__(self, *args) -> None:
            self._artifact_file.close()

        def write(self, content: bytes) -> int:
            self._artifact_file.write(content[:1])
            raise OSError("injected artifact write failure")

    def fail_after_partial_write(fd: int, mode: str):
        return FailingArtifactFile(original_fdopen(fd, mode))

    monkeypatch.setattr(storage.os, "fdopen", fail_after_partial_write)

    with pytest.raises(OSError, match="injected artifact write failure"):
        write_run_bundle(
            run_dir,
            make_run(),
            [make_request()],
            [],
            artifacts={"evidence/prompt-bank.json": b"partial"},
        )

    assert not run_dir.exists()
    assert not list(tmp_path.glob(".run-001.staging-*"))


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
