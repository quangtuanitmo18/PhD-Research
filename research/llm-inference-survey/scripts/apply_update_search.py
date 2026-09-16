#!/usr/bin/env python3
"""Merge the final 2026-08-31 update-search records into the corpus."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.apply_gate3_evidence import read_csv, write_csv
from scripts.apply_gate4_evidence import merge_new_records


MATRIX_PATH = ROOT / "data" / "literature-matrix.csv"
ADDITIONS_PATH = ROOT / "data" / "update-search-new-records-2026-08-31.csv"
AUDIT_PATH = ROOT / "data" / "update-search-audit-2026-08-31.csv"


def apply_update(matrix_path: Path, additions_path: Path, audit_path: Path) -> int:
    fields, matrix_rows = read_csv(matrix_path)
    addition_fields, additions = read_csv(additions_path)
    _, audit = read_csv(audit_path)
    if fields != addition_fields:
        raise ValueError("update-search additions do not match the matrix schema")
    addition_ids = {row["paper_id"] for row in additions}
    audit_ids = {row["paper_id"] for row in audit}
    if len(addition_ids) != len(additions) or addition_ids != audit_ids:
        raise ValueError("update-search additions and audit IDs must match exactly")
    merged = merge_new_records(matrix_rows, additions)
    write_csv(matrix_path, fields, merged)
    return len(merged) - len(matrix_rows)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--matrix", type=Path, default=MATRIX_PATH)
    parser.add_argument("--additions", type=Path, default=ADDITIONS_PATH)
    parser.add_argument("--audit", type=Path, default=AUDIT_PATH)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    added = apply_update(args.matrix, args.additions, args.audit)
    print(f"Added {added} update-search records")


if __name__ == "__main__":
    main()
