"""Integrity of the v4 reference-numerics fixtures (spec v4 section 2, item S0).

The fixtures are SYNTHETIC oracle values exported once from the pinned reference archive.
These tests check that the committed files are the exported ones and that the pin is the
one named in the signed record. They never import or run the reference implementation.
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "v4_reference"
SIGNATURE_RECORD = (
    Path(__file__).resolve().parents[2]
    / "docs/decisions/2026-11-14-paper1-v4-signature-record.md"
)
EXPECTED_FILES = {
    "analytic_curves.json",
    "measured_P_by_deadline.json",
    "mu_hat.json",
    "runs_errors.json",
    "stationary_vs_window.json",
    "summary.json",
    "verdicts.json",
}


def load_fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_bytes())


def fixture_rows(name: str) -> list[dict[str, Any]]:
    table = load_fixture(name)
    return [dict(zip(table["columns"], row, strict=True)) for row in table["rows"]]


def _manifest() -> dict[str, Any]:
    return json.loads((FIXTURES / "manifest.json").read_bytes())


def test_manifest_lists_exactly_the_committed_fixtures() -> None:
    manifest = _manifest()
    assert manifest["schema_version"] == "paper1.v4_reference_fixtures.v1"
    assert manifest["synthetic"] is True
    assert set(manifest["fixtures_sha256"]) == EXPECTED_FILES
    on_disk = {p.name for p in FIXTURES.glob("*.json")} - {"manifest.json"}
    assert on_disk == EXPECTED_FILES


def test_fixture_bytes_match_the_manifest() -> None:
    for name, expected in _manifest()["fixtures_sha256"].items():
        assert hashlib.sha256((FIXTURES / name).read_bytes()).hexdigest() == expected, name


def test_reference_archive_pin_is_the_signed_one() -> None:
    pin = _manifest()["reference_zip_sha256"]
    assert len(pin) == 64
    assert pin in SIGNATURE_RECORD.read_text(encoding="utf-8")


def test_tables_are_rectangular_and_finite() -> None:
    for name in sorted(EXPECTED_FILES - {"summary.json"}):
        table = load_fixture(name)
        width = len(table["columns"])
        assert table["rows"], name
        for row in table["rows"]:
            assert len(row) == width, name
            for value in row:
                assert not isinstance(value, float) or math.isfinite(value), name


def test_worlds_and_models_present() -> None:
    summary = load_fixture("summary.json")
    assert sorted(summary["worlds"]) == ["W1", "W2", "W3"]
    assert summary["n_reps"] == 200
    for world in summary["worlds"].values():
        assert len(world["mu_l1"]) == 17 and world["mu_l1"][0] == 0.0
    verdicts = fixture_rows("verdicts.json")
    assert {"L1", "L1-const"} <= {row["model"] for row in verdicts}
    assert {row["verdict"] for row in verdicts} <= {"PASS", "FAIL", "INCONCLUSIVE"}
    mu_rows = fixture_rows("mu_hat.json")
    assert sorted({row["c"] for row in mu_rows}) == list(range(1, 17))
