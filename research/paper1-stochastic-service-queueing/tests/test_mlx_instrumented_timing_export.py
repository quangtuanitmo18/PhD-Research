"""End-to-end integrity checks for the append-only V10 MLX timing export."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from paper1.mlx_instrumented_timing_export import export_v10_timing, verify_export

PROJECT_ROOT = Path(__file__).resolve().parents[1]
V10_ROOT = PROJECT_ROOT / "data/interim/mei-overhead-prepared-20261012-seed11-v10"


def _digest_tree(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def test_export_is_canonical_complete_and_does_not_mutate_v10_evidence(tmp_path: Path) -> None:
    before = _digest_tree(V10_ROOT)
    destination = tmp_path / "mlx-instrumented-v1"

    result = export_v10_timing(V10_ROOT, destination)

    assert result["row_count"] == 96
    assert _digest_tree(V10_ROOT) == before
    assert sorted(path.name for path in destination.iterdir()) == [
        "README.md",
        "manifest.json",
        "timing-rows.jsonl",
    ]
    rows = [json.loads(line) for line in (destination / "timing-rows.jsonl").read_text().splitlines()]
    assert len(rows) == 96
    assert {row["schema_version"] for row in rows} == {"paper1.mlx_instrumented_timing.v1"}
    assert {row["evidence_class"] for row in rows} == {"mlx-instrumented-v1"}
    assert sum(row["is_setup"] for row in rows) == 24
    assert sum(row["service_sequential_candidate"] for row in rows) == 24
    assert sum(row["waiting_burst_candidate"] for row in rows) == 48
    assert all(row["complete_engine_trace"] and row["time_complete"] for row in rows)
    assert all(row["output_length_censored"] for row in rows)
    assert verify_export(destination) == result


def test_verifier_rejects_tampered_output_and_exporter_is_no_replace(tmp_path: Path) -> None:
    destination = tmp_path / "mlx-instrumented-v1"
    export_v10_timing(V10_ROOT, destination)

    with pytest.raises(FileExistsError):
        export_v10_timing(V10_ROOT, destination)
    rows = destination / "timing-rows.jsonl"
    rows.write_bytes(rows.read_bytes().replace(b'"C_adm":1', b'"C_adm":9', 1))
    with pytest.raises(ValueError, match="digest|canonical|row"):
        verify_export(destination)


def test_exporter_rejects_a_legacy_v9_root(tmp_path: Path) -> None:
    legacy = PROJECT_ROOT / "data/interim/mei-overhead-prepared-20261012-seed11-v9"

    with pytest.raises(ValueError, match="accepted V10"):
        export_v10_timing(legacy, tmp_path / "legacy")
