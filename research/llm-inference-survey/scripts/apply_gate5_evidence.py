#!/usr/bin/env python3
"""Apply audited Gate 5 reliability and workflow evidence to the matrix."""

from __future__ import annotations

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.apply_gate3_evidence import apply_evidence, read_csv, write_csv


MATRIX_PATH = ROOT / "data" / "literature-matrix.csv"
EVIDENCE_PATH = ROOT / "data" / "gate5-fulltext-evidence.csv"


def apply_gate5(matrix_path: Path, evidence_path: Path) -> int:
    """Apply Gate 5 evidence and return the number of audited records."""

    fieldnames, matrix_rows = read_csv(matrix_path)
    _, evidence_rows = read_csv(evidence_path)
    updated_rows = apply_evidence(
        matrix_rows,
        evidence_rows,
        audit_tag="FULLTEXT_GATE5",
    )
    write_csv(matrix_path, fieldnames, updated_rows)
    return len(evidence_rows)


def main() -> None:
    evidenced = apply_gate5(MATRIX_PATH, EVIDENCE_PATH)
    print(f"Applied {evidenced} Gate 5 evidence records to {MATRIX_PATH}")


if __name__ == "__main__":
    main()
