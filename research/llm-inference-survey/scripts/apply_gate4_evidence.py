#!/usr/bin/env python3
"""Apply audited Gate 4 evidence to the literature matrix."""

from __future__ import annotations

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.apply_gate3_evidence import apply_evidence, read_csv, write_csv


MATRIX_PATH = ROOT / "data" / "literature-matrix.csv"
ADDITIONS_PATH = ROOT / "data" / "gate4-new-records.csv"
EVIDENCE_PATH = ROOT / "data" / "gate4-fulltext-evidence.csv"


def normalize_doi(value: str) -> str:
    doi = value.strip().lower()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:"):
        if doi.startswith(prefix):
            return doi[len(prefix):].strip()
    return doi


def merge_new_records(
    matrix_rows: list[dict[str, str]],
    new_rows: list[dict[str, str]],
) -> list[dict[str, str]]:
    """Merge citation-snowballing records into the literature matrix."""

    result = [row.copy() for row in matrix_rows]
    by_id = {row.get("paper_id", "").strip(): row for row in result}
    doi_to_id = {
        normalize_doi(row.get("doi", "")): paper_id
        for paper_id, row in by_id.items()
        if normalize_doi(row.get("doi", ""))
    }

    for new_row in new_rows:
        candidate = new_row.copy()
        paper_id = candidate.get("paper_id", "").strip()
        doi = normalize_doi(candidate.get("doi", ""))
        if paper_id in by_id:
            existing = by_id[paper_id]
            if (
                normalize_doi(existing.get("doi", "")) != doi
                or existing.get("title", "").strip() != candidate.get("title", "").strip()
            ):
                raise ValueError(f"conflicting existing paper_id: {paper_id}")
            continue
        if doi and doi in doi_to_id:
            raise ValueError(
                f"duplicate DOI {doi}: {doi_to_id[doi]} and {paper_id}"
            )
        result.append(candidate)
        by_id[paper_id] = candidate
        if doi:
            doi_to_id[doi] = paper_id

    return result


def apply_gate4(
    matrix_path: Path,
    additions_path: Path,
    evidence_path: Path,
) -> tuple[int, int]:
    """Apply Gate 4 additions and evidence, returning both input counts."""

    fieldnames, matrix_rows = read_csv(matrix_path)
    _, new_rows = read_csv(additions_path)
    _, evidence_rows = read_csv(evidence_path)
    merged_rows = merge_new_records(matrix_rows, new_rows)
    updated_rows = apply_evidence(
        merged_rows,
        evidence_rows,
        audit_tag="FULLTEXT_GATE4",
    )
    write_csv(matrix_path, fieldnames, updated_rows)
    return len(merged_rows) - len(matrix_rows), len(evidence_rows)


def main() -> None:
    added, evidenced = apply_gate4(MATRIX_PATH, ADDITIONS_PATH, EVIDENCE_PATH)
    print(
        f"Added {added} Gate 4 records and applied {evidenced} evidence records "
        f"to {MATRIX_PATH}"
    )


if __name__ == "__main__":
    main()
