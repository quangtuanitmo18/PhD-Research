"""Export the pinned v4 reference numerics to JSON fixtures (spec v4 section 2, item S0).

The reference implementation is NOT imported or executed here. This script only reads the
result tables that ship inside the pinned archive (``results/*.csv`` and
``results/summary.json``, produced by the archive's own ``scripts/run_all.py 200``) and
rewrites them as JSON, so that production code and tests never depend on the archive, on
SciPy or on pandas.

Usage (standard library only)::

    python tests/analysis/fixtures/v4_reference/export_fixtures.py <path-to-zip>

The archive must have the SHA-256 pinned in the signed record
``docs/decisions/2026-11-14-paper1-v4-signature-record.md`` section 4.4. All values are
SYNTHETIC and must never be cited as measurements.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import sys
import zipfile
from pathlib import Path

REFERENCE_ZIP_SHA256 = "bb716a1fd7f216e3e7fc1e64b23bf87dedbec20b524a1ee79c69f71edfd54c8d"
REFERENCE_VERSION = "paper1_reference_numerics 2026-11-14"
ARCHIVE_ROOT = "paper1_reference_numerics/results/"
TABLES = (
    "analytic_curves",
    "measured_P_by_deadline",
    "mu_hat",
    "runs_errors",
    "stationary_vs_window",
    "verdicts",
)
TEXT_COLUMNS = frozenset({"world", "model", "metric", "verdict"})
INTEGER_COLUMNS = frozenset({"c", "seed", "n"})
OUT_DIR = Path(__file__).resolve().parent


def _cell(column: str, value: str) -> str | int | float | None:
    if column in TEXT_COLUMNS:
        return value
    if value == "":
        return None
    if column in INTEGER_COLUMNS:
        return int(value)
    number = float(value)
    return None if math.isnan(number) else number  # NaN is stored as null


def _table(raw: bytes) -> dict[str, object]:
    reader = csv.reader(io.StringIO(raw.decode("utf-8")))
    columns = next(reader)
    rows = [[_cell(c, v) for c, v in zip(columns, row, strict=True)] for row in reader]
    return {"columns": columns, "rows": rows}


def _dump(payload: object) -> bytes:
    return (json.dumps(payload, sort_keys=True, allow_nan=False, indent=None) + "\n").encode("utf-8")


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    archive = Path(argv[1])
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    if digest != REFERENCE_ZIP_SHA256:
        print(f"refused: archive SHA-256 {digest} is not the pinned {REFERENCE_ZIP_SHA256}")
        return 1
    fixtures: dict[str, str] = {}
    with zipfile.ZipFile(archive) as zf:
        for name in TABLES:
            data = _dump(_table(zf.read(f"{ARCHIVE_ROOT}{name}.csv")))
            (OUT_DIR / f"{name}.json").write_bytes(data)
            fixtures[f"{name}.json"] = hashlib.sha256(data).hexdigest()
        summary = json.loads(zf.read(f"{ARCHIVE_ROOT}summary.json"))
        data = _dump(summary)
        (OUT_DIR / "summary.json").write_bytes(data)
        fixtures["summary.json"] = hashlib.sha256(data).hexdigest()
    manifest = {
        "schema_version": "paper1.v4_reference_fixtures.v1",
        "synthetic": True,
        "reference_version": REFERENCE_VERSION,
        "reference_zip_sha256": REFERENCE_ZIP_SHA256,
        "reference_results_command": "python scripts/run_all.py 200 (inside the archive; not re-run here)",
        "export_command": "python tests/analysis/fixtures/v4_reference/export_fixtures.py <zip>",
        "fixtures_sha256": fixtures,
    }
    (OUT_DIR / "manifest.json").write_bytes(
        (json.dumps(manifest, sort_keys=True, indent=2) + "\n").encode("utf-8")
    )
    print(f"wrote {len(fixtures)} fixtures and manifest.json to {OUT_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
