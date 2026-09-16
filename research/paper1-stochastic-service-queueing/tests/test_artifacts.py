import json

import pytest

from paper1.artifacts import finalize_run_bundle, sha256_file, write_json_atomic


def test_finalize_writes_manifest_and_sorted_relative_checksums(tmp_path) -> None:
    """Catches a finalized bundle missing portable checksums or finalization state."""
    run_dir = tmp_path / "run-001"
    run_dir.mkdir()
    (run_dir / "z-output.parquet").write_bytes(b"output")
    nested_dir = run_dir / "telemetry"
    nested_dir.mkdir()
    (nested_dir / "a-requests.parquet").write_bytes(b"requests")

    manifest_path = finalize_run_bundle(
        run_dir, {"run_id": "run-001", "schema_version": "1.0.0"}
    )

    assert manifest_path == run_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    assert manifest["finalized"] is True
    assert manifest["run_id"] == "run-001"
    assert (run_dir / "SHA256SUMS").read_text().splitlines() == [
        f"{sha256_file(nested_dir / 'a-requests.parquet')}  telemetry/a-requests.parquet",
        f"{sha256_file(run_dir / 'z-output.parquet')}  z-output.parquet",
    ]


def test_finalized_bundle_cannot_be_finalized_twice(tmp_path) -> None:
    """Catches overwriting an already finalized raw bundle."""
    run_dir = tmp_path / "run-001"
    run_dir.mkdir()
    (run_dir / "requests.parquet").write_bytes(b"test")
    finalize_run_bundle(run_dir, {"run_id": "run-001", "schema_version": "1.0.0"})

    with pytest.raises(FileExistsError):
        finalize_run_bundle(run_dir, {"run_id": "run-001"})


@pytest.mark.parametrize("finalization_filename", ["manifest.json", "SHA256SUMS"])
def test_finalize_refuses_dangling_finalization_symlink_before_writing(
    tmp_path, finalization_filename: str
) -> None:
    """Catches replacing a dangling finalization symlink with finalized output."""
    run_dir = tmp_path / "run-001"
    run_dir.mkdir()
    dangling_path = run_dir / finalization_filename
    dangling_path.symlink_to(tmp_path / "missing-finalization-file")
    other_finalization_path = run_dir / (
        {"manifest.json", "SHA256SUMS"} - {finalization_filename}
    ).pop()

    with pytest.raises(FileExistsError):
        finalize_run_bundle(run_dir, {"run_id": "run-001", "schema_version": "1.0.0"})

    assert dangling_path.is_symlink()
    assert not other_finalization_path.exists()


def test_finalize_rejects_normalized_secret_keys_without_echoing_value(tmp_path) -> None:
    """Catches secrets being persisted while allowing scientific token count fields."""
    run_dir = tmp_path / "run-001"
    run_dir.mkdir()

    with pytest.raises(ValueError) as exc_info:
        finalize_run_bundle(
            run_dir,
            {
                "input_tokens": 10,
                "output_tokens_actual": 9,
                "nested": {"Authorization": "do-not-leak"},
            },
        )

    assert "authorization" in str(exc_info.value).lower()
    assert "do-not-leak" not in str(exc_info.value)
    assert not (run_dir / "manifest.json").exists()
    assert not (run_dir / "SHA256SUMS").exists()


def test_write_json_atomic_writes_json_payload(tmp_path) -> None:
    """Catches atomic writing failing to produce a complete JSON document."""
    path = tmp_path / "manifest.json"

    write_json_atomic(path, {"schema_version": "1.0.0"})

    assert json.loads(path.read_text()) == {"schema_version": "1.0.0"}
