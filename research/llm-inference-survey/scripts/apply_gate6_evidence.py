#!/usr/bin/env python3
"""Merge Gate 6 prior-art records and apply audited evidence."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.apply_gate3_evidence import apply_evidence, read_csv, write_csv
from scripts.apply_gate4_evidence import merge_new_records


MATRIX_PATH = ROOT / "data" / "literature-matrix.csv"
ADDITIONS_PATH = ROOT / "data" / "gate6-new-records.csv"
EVIDENCE_PATH = ROOT / "data" / "gate6-fulltext-evidence.csv"


def apply_gate6(
    matrix_path: Path,
    additions_path: Path,
    evidence_path: Path,
) -> tuple[int, int]:
    """Apply Gate 6 additions and evidence and return their input counts."""

    fieldnames, matrix_rows = read_csv(matrix_path)
    _, new_rows = read_csv(additions_path)
    _, evidence_rows = read_csv(evidence_path)
    merged_rows = merge_new_records(matrix_rows, new_rows)
    updated_rows = apply_evidence(
        merged_rows,
        evidence_rows,
        audit_tag="FULLTEXT_GATE6",
    )
    write_csv(matrix_path, fieldnames, updated_rows)
    return len(merged_rows) - len(matrix_rows), len(evidence_rows)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--matrix", type=Path, default=MATRIX_PATH)
    parser.add_argument("--additions", type=Path, default=ADDITIONS_PATH)
    parser.add_argument("--evidence", type=Path, default=EVIDENCE_PATH)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    added, evidenced = apply_gate6(args.matrix, args.additions, args.evidence)
    print(
        f"Added {added} Gate 6 records and applied {evidenced} evidence records "
        f"to {args.matrix}"
    )


if __name__ == "__main__":
    main()
