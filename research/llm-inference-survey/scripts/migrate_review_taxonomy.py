#!/usr/bin/env python3
"""Migrate review metadata from ambiguous Q families to SF/RQ/SO taxonomy."""

from __future__ import annotations

import argparse
import csv
from pathlib import Path


FAMILY_MAP = {
    "Q1": "SF1",
    "Q2": "SF2",
    "Q3": "SF3",
    "Q4": "SF4",
    "Q5": "SF5",
    "Q6": "SF6",
    "SF1": "SF1",
    "SF2": "SF2",
    "SF3": "SF3",
    "SF4": "SF4",
    "SF5": "SF5",
    "SF6": "SF6",
}

FAMILY_RQ_MAP = {
    "SF1": ("RQ1",),
    "SF2": ("RQ2",),
    "SF3": ("RQ3",),
    "SF4": ("RQ3",),
    "SF5": ("RQ4",),
    "SF6": ("RQ1", "RQ2", "RQ3", "RQ4"),
}

DATABASE_SOURCES = {
    "ACM Digital Library",
    "arXiv",
    "CyberLeninka",
    "eLIBRARY",
    "IEEE Xplore",
    "OpenAlex",
    "Scopus",
    "Sider Scholar",
    "SpringerLink",
    "Web of Science",
}


def split_values(value: str) -> list[str]:
    return [item.strip() for item in value.split(";") if item.strip()]


def ordered_unique(values: list[str], order: tuple[str, ...]) -> str:
    available = set(values)
    return ";".join(item for item in order if item in available)


def migrate_family(value: str) -> str:
    migrated: list[str] = []
    for family in split_values(value):
        if family not in FAMILY_MAP:
            raise ValueError(f"unsupported query family: {family}")
        migrated.append(FAMILY_MAP[family])
    return ordered_unique(migrated, tuple(f"SF{i}" for i in range(1, 7)))


def mapped_rq(families: str) -> str:
    rq_values: list[str] = []
    for family in split_values(families):
        rq_values.extend(FAMILY_RQ_MAP[family])
    return ordered_unique(rq_values, ("RQ1", "RQ2", "RQ3", "RQ4"))


def retrieval_mode(row: dict[str, str]) -> str:
    database = row.get("database", "")
    query_id = row.get("query_id", "").upper()
    notes = row.get("notes", "").lower()
    filters = row.get("filters", "").lower()
    if "SNOWBALL" in query_id or "citation snowballing" in database.lower():
        return "SNOWBALL"
    if database in {"Approved PhD proposal", "Local PhD library"} or "seed list" in filters:
        return "SEED"
    if "first page" in notes or "top-" in filters or "first results" in notes:
        return "TOP_N_PILOT"
    if "platform cap" in notes or "export cap" in notes:
        return "PLATFORM_CAP"
    return "FULL_EXPORT"


def prisma_source_type(row: dict[str, str]) -> str:
    if row.get("search_status") != "RUN":
        return "NOT_COUNTED"
    if row.get("database", "") in DATABASE_SOURCES:
        return "DATABASE"
    return "OTHER_METHOD"


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ValueError(f"CSV has no header: {path}")
        return list(reader.fieldnames), list(reader)


def write_csv(path: Path, fields: list[str], rows: list[dict[str, str]]) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    temporary.replace(path)


def insert_after(fields: list[str], anchor: str, additions: list[str]) -> list[str]:
    result = [field for field in fields if field not in additions]
    index = result.index(anchor) + 1 if anchor in result else len(result)
    result[index:index] = additions
    return result


def migrate(root: Path) -> dict[str, int]:
    data = root / "data"
    search_fields, search_rows = read_csv(data / "search-log.csv")
    claim_fields, claim_rows = read_csv(data / "claim-ledger.csv")
    _, matrix_rows = read_csv(data / "literature-matrix.csv")

    rq5_papers = [row.get("paper_id", "") for row in matrix_rows
                  if "RQ5" in split_values(row.get("relevance_rq", ""))]
    if rq5_papers:
        raise ValueError(f"RQ5 remains in literature matrix: {rq5_papers}")

    for row in search_rows:
        row["query_family"] = migrate_family(row.get("query_family", ""))
        row["mapped_rq"] = mapped_rq(row["query_family"])
        row["retrieval_mode"] = retrieval_mode(row)
        row["prisma_source_type"] = prisma_source_type(row)
    search_fields = insert_after(
        search_fields,
        "query_family",
        ["mapped_rq", "retrieval_mode", "prisma_source_type"],
    )

    for row in claim_rows:
        row["synthesis_objective"] = (
            "SO1" if row.get("claim_type") in {"GAP", "NOVELTY"} else ""
        )
    claim_fields = insert_after(
        claim_fields,
        "relevance_paper",
        ["synthesis_objective"],
    )

    write_csv(data / "search-log.csv", search_fields, search_rows)
    write_csv(data / "claim-ledger.csv", claim_fields, claim_rows)
    return {
        "search_routes": len(search_rows),
        "claims": len(claim_rows),
        "papers": len(matrix_rows),
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="Survey project root",
    )
    return parser.parse_args()


def main() -> None:
    result = migrate(parse_args().root.resolve())
    print(
        "Review taxonomy migration passed: "
        f"routes={result['search_routes']}; claims={result['claims']}; "
        f"papers={result['papers']}"
    )


if __name__ == "__main__":
    main()
