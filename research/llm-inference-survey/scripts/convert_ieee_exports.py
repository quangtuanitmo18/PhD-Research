#!/usr/bin/env python3
"""Convert immutable IEEE Xplore CSV exports to the common screening format."""

from __future__ import annotations

import argparse
import csv
import json
import re
from pathlib import Path


def normalize_doi(value: str) -> str:
    value = value.strip().casefold()
    value = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", value)
    return value.rstrip(".,; ")


def convert(route: list[str]) -> list[dict[str, str]]:
    query_id, query_family, mapped_rq, source = route
    records: list[dict[str, str]] = []
    with Path(source).open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            doi = normalize_doi(row.get("DOI", ""))
            records.append({
                "query_id": query_id,
                "query_family": query_family,
                "mapped_rq": mapped_rq,
                "title": re.sub(r"\s+", " ", row.get("Document Title", "")).strip(),
                "authors": row.get("Authors", "").strip(),
                "year": row.get("Publication Year", "").strip(),
                "publication_title": row.get("Publication Title", "").strip(),
                "doi": doi,
                "url": f"https://doi.org/{doi}" if doi else row.get("PDF Link", "").strip(),
                "abstract": re.sub(r"\s+", " ", row.get("Abstract", "")).strip(),
                "document_identifier": row.get("Document Identifier", "").strip(),
            })
    return records


def identity(record: dict[str, str]) -> str:
    if record["doi"]:
        return f"doi:{record['doi']}"
    title = re.sub(r"[^\w]+", "", record["title"].casefold())
    return f"title:{title}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--route", nargs=4, action="append", required=True,
        metavar=("QUERY_ID", "FAMILY", "MAPPED_RQ", "CSV"),
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    records = [record for route in args.route for record in convert(route)]
    payload = {"database": "IEEE Xplore", "records": records}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        f"IEEE export converted: route_records={len(records)}; "
        f"unique_records={len({identity(record) for record in records})}"
    )


if __name__ == "__main__":
    main()
