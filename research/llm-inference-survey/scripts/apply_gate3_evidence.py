#!/usr/bin/env python3
"""Apply audited Gate 3 full-text evidence to the literature matrix."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Iterable


ROOT = Path(__file__).resolve().parents[1]
MATRIX_PATH = ROOT / "data" / "literature-matrix.csv"
EVIDENCE_PATH = ROOT / "data" / "gate3-fulltext-evidence.csv"

OVERRIDE_FIELDS = {
    "title_override": "title",
    "authors_override": "authors",
    "year_override": "year",
    "doi_override": "doi",
    "url_override": "url",
    "venue_override": "venue",
    "peer_review_status_override": "peer_review_status",
    "version_status_override": "version_status",
}
CONTROL_FIELDS = {"paper_id", "notes", *OVERRIDE_FIELDS}


def apply_evidence(
    matrix_rows: list[dict[str, str]],
    evidence_rows: Iterable[dict[str, str]],
    *,
    audit_tag: str = "FULLTEXT_GATE3",
) -> list[dict[str, str]]:
    """Return matrix rows with non-empty, paper-id-matched evidence applied."""

    result = [row.copy() for row in matrix_rows]
    by_id = {row.get("paper_id", ""): row for row in result}
    seen: set[str] = set()

    for evidence in evidence_rows:
        paper_id = evidence.get("paper_id", "").strip()
        if paper_id in seen:
            raise ValueError(f"duplicate evidence paper_id: {paper_id}")
        seen.add(paper_id)
        if paper_id not in by_id:
            raise ValueError(f"unknown paper_id: {paper_id}")

        target = by_id[paper_id]
        for source, destination in OVERRIDE_FIELDS.items():
            value = evidence.get(source, "").strip()
            if value:
                target[destination] = value

        for field, raw_value in evidence.items():
            if field in CONTROL_FIELDS or field not in target:
                continue
            value = raw_value.strip()
            if value:
                target[field] = value

        audit_note = evidence.get("notes", "").strip()
        if audit_note:
            tagged_note = f"{audit_tag}={audit_note}"
            existing = target.get("notes", "").strip()
            if tagged_note not in existing:
                target["notes"] = f"{existing}; {tagged_note}" if existing else tagged_note

    return result


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ValueError(f"CSV has no header: {path}")
        rows = list(reader)
        for line_number, row in enumerate(rows, start=2):
            if None in row or any(value is None for value in row.values()):
                raise ValueError(f"malformed CSV row at {path}:{line_number}")
        return reader.fieldnames, rows


def write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    fieldnames, matrix_rows = read_csv(MATRIX_PATH)
    _, evidence_rows = read_csv(EVIDENCE_PATH)
    updated_rows = apply_evidence(matrix_rows, evidence_rows)
    write_csv(MATRIX_PATH, fieldnames, updated_rows)
    print(f"Applied {len(evidence_rows)} Gate 3 evidence records to {MATRIX_PATH}")


if __name__ == "__main__":
    main()
