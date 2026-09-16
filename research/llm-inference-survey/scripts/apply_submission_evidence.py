#!/usr/bin/env python3
"""Apply post-Gate full-text evidence to the literature matrix."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.apply_gate3_evidence import apply_evidence, read_csv, write_csv


MATRIX_PATH = ROOT / "data" / "literature-matrix.csv"
EVIDENCE_PATH = ROOT / "data" / "submission-fulltext-evidence.csv"
VALID_DECISIONS = {"FULL_TEXT_INCLUDED", "FULL_TEXT_EXCLUDED", "PENDING_ACCESS"}


def apply_submission(matrix_path: Path, evidence_path: Path) -> int:
    fieldnames, matrix_rows = read_csv(matrix_path)
    _, evidence_rows = read_csv(evidence_path)
    normalized = []
    for row in evidence_rows:
        decision = row.get("screening_decision", "").strip()
        if decision not in VALID_DECISIONS:
            raise ValueError(f"invalid screening_decision for {row.get('paper_id', '')}: {decision}")
        item = row.copy()
        item["screening_status"] = decision
        normalized.append(item)
    evidence_ids = {item["paper_id"] for item in normalized}
    marker = "; FULLTEXT_SUBMISSION="
    for row in matrix_rows:
        if row["paper_id"] not in evidence_ids:
            continue
        notes = row.get("notes", "")
        if marker in notes:
            row["notes"] = notes.split(marker, 1)[0]
        elif notes.startswith("FULLTEXT_SUBMISSION="):
            row["notes"] = ""
    updated = apply_evidence(
        matrix_rows,
        normalized,
        audit_tag="FULLTEXT_SUBMISSION",
    )
    updated_by_id = {row["paper_id"]: row for row in updated}
    for item in normalized:
        if item["screening_status"] == "FULL_TEXT_INCLUDED":
            updated_by_id[item["paper_id"]]["exclusion_reason"] = ""
    write_csv(matrix_path, fieldnames, updated)
    return len(normalized)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--matrix", type=Path, default=MATRIX_PATH)
    parser.add_argument("--evidence", type=Path, default=EVIDENCE_PATH)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    count = apply_submission(args.matrix, args.evidence)
    print(f"Applied {count} submission evidence records to {args.matrix}")


if __name__ == "__main__":
    main()
