#!/usr/bin/env python3
"""Promote verified preprints to their official published metadata."""

from __future__ import annotations

import argparse
import csv
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]
AUDIT_PATH = ROOT / "data" / "preprint-version-audit-2026-08-31.csv"
MATRIX_PATH = ROOT / "data" / "literature-matrix.csv"
EVIDENCE_PATH = ROOT / "data" / "submission-fulltext-evidence.csv"
BIB_PATH = ROOT / "bibliography" / "references.bib"

OFFICIAL_TITLES = {
    "P0144": "FastServe: Iteration-Level Preemptive Scheduling for Large Language Model Inference",
    "P0377": "Agentix: An Efficient Serving Engine for LLM Agents as General Programs",
}


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ValueError(f"CSV has no header: {path}")
        rows = list(reader)
    return list(reader.fieldnames), rows


def write_csv(path: Path, fields: list[str], rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def published_rows(audit_path: Path) -> list[dict[str, str]]:
    _, rows = read_csv(audit_path)
    return [row for row in rows if row["metadata_action"].startswith("UPGRADE_")]


def update_csvs(
    audit_rows: list[dict[str, str]], matrix_path: Path, evidence_path: Path
) -> None:
    matrix_fields, matrix_rows = read_csv(matrix_path)
    evidence_fields, evidence_rows = read_csv(evidence_path)
    matrix_by_id = {row["paper_id"]: row for row in matrix_rows}
    evidence_by_id = {row["paper_id"]: row for row in evidence_rows}

    for audit in audit_rows:
        paper_id = audit["paper_id"]
        if paper_id not in matrix_by_id:
            raise ValueError(f"published-version audit references unknown record: {paper_id}")
        matrix = matrix_by_id[paper_id]
        evidence = evidence_by_id.get(paper_id)
        title = OFFICIAL_TITLES.get(paper_id, audit["title"])

        matrix.update(
            {
                "title": title,
                "year": audit["published_year"],
                "venue": audit["official_venue"],
                "doi": audit["doi"],
                "url": audit["official_url"],
                "peer_review_status": "PEER_REVIEWED",
                "version_status": "PRIMARY_PUBLISHED",
            }
        )
        if evidence is not None:
            evidence.update(
                {
                    "title_override": title,
                    "year_override": audit["published_year"],
                    "venue_override": audit["official_venue"],
                    "doi_override": audit["doi"],
                    "url_override": audit["official_url"],
                    "peer_review_status_override": "PEER_REVIEWED",
                    "version_status_override": "PRIMARY_PUBLISHED",
                }
            )
            marker = "PREPRINT_VERSION_AUDIT_2026_08_31="
            note = evidence.get("notes", "")
            if marker not in note:
                suffix = marker + audit["evidence_note"]
                evidence["notes"] = f"{note}; {suffix}" if note else suffix

    write_csv(matrix_path, matrix_fields, matrix_rows)
    write_csv(evidence_path, evidence_fields, evidence_rows)


def set_bib_field(entry: str, field: str, value: str) -> str:
    pattern = re.compile(rf"^  {re.escape(field)}\s*=.*(?:\n|$)", re.MULTILINE)
    replacement = f"  {field:<12} = {{{value}}},\n"
    if pattern.search(entry):
        return pattern.sub(replacement, entry, count=1)
    return entry[:-2] + replacement + "}\n"


def remove_bib_field(entry: str, field: str) -> str:
    return re.sub(
        rf"^  {re.escape(field)}\s*=.*(?:\n|$)", "", entry, flags=re.MULTILINE
    )


def update_bibliography(audit_rows: list[dict[str, str]], bib_path: Path) -> None:
    text = bib_path.read_text(encoding="utf-8")
    for audit in audit_rows:
        key = audit["bibtex_key"]
        pattern = re.compile(
            rf"@(?P<kind>\w+)\{{{re.escape(key)},\n.*?\n\}}\n?", re.DOTALL
        )
        match = pattern.search(text)
        if not match:
            raise ValueError(f"BibTeX entry not found: {key}")
        entry = match.group(0)
        is_journal = audit["metadata_action"] == "UPGRADE_TO_JOURNAL"
        kind = "article" if is_journal else "inproceedings"
        entry = re.sub(r"^@\w+", f"@{kind}", entry, count=1)
        entry = set_bib_field(
            entry, "title", OFFICIAL_TITLES.get(audit["paper_id"], audit["title"])
        )
        entry = set_bib_field(entry, "year", audit["published_year"])
        entry = set_bib_field(entry, "url", audit["official_url"])
        if audit["doi"]:
            entry = set_bib_field(entry, "doi", audit["doi"])
        else:
            entry = remove_bib_field(entry, "doi")
        if is_journal:
            entry = remove_bib_field(entry, "booktitle")
            entry = set_bib_field(entry, "journaltitle", audit["official_venue"])
        else:
            entry = remove_bib_field(entry, "journaltitle")
            entry = set_bib_field(entry, "booktitle", audit["official_venue"])
        text = text[: match.start()] + entry + text[match.end() :]
    bib_path.write_text(text, encoding="utf-8")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--audit", type=Path, default=AUDIT_PATH)
    parser.add_argument("--matrix", type=Path, default=MATRIX_PATH)
    parser.add_argument("--evidence", type=Path, default=EVIDENCE_PATH)
    parser.add_argument("--bib", type=Path, default=BIB_PATH)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    rows = published_rows(args.audit)
    update_csvs(rows, args.matrix, args.evidence)
    update_bibliography(rows, args.bib)
    print(f"Applied {len(rows)} published-version upgrades")


if __name__ == "__main__":
    main()
