#!/usr/bin/env python3
"""Backfill Zotero item keys in the literature matrix from a Zotero JSON export."""

from __future__ import annotations

import argparse
import csv
import json
import re
import unicodedata
from collections import defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def normalize_doi(value: str) -> str:
    value = value.strip().lower()
    value = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", value)
    return value.rstrip("./")


def normalize_title(value: str) -> str:
    folded = unicodedata.normalize("NFKD", value).casefold()
    return "".join(char for char in folded if char.isalnum())


def extract_year(value: str) -> str:
    match = re.search(r"(?:19|20)\d{2}", value or "")
    return match.group(0) if match else ""


def build_indexes(items: list[dict]) -> tuple[dict[str, set[str]], dict[tuple[str, str], set[str]]]:
    by_doi: dict[str, set[str]] = defaultdict(set)
    by_title_year: dict[tuple[str, str], set[str]] = defaultdict(set)
    for item in items:
        data = item.get("data", item)
        key = (item.get("key") or data.get("key") or "").strip()
        if not key:
            continue
        doi = normalize_doi(data.get("DOI", ""))
        if doi:
            by_doi[doi].add(key)
        title = normalize_title(data.get("title", ""))
        year = extract_year(data.get("date", "") or str(data.get("year", "")))
        if title and year:
            by_title_year[(title, year)].add(key)
    return by_doi, by_title_year


def unique_match(candidates: set[str]) -> str:
    return next(iter(candidates)) if len(candidates) == 1 else ""


def backfill(matrix_path: Path, items_path: Path) -> tuple[int, int, list[str]]:
    items = json.loads(items_path.read_text(encoding="utf-8"))
    if not isinstance(items, list):
        raise ValueError("Zotero JSON must contain a list of items")
    by_doi, by_title_year = build_indexes(items)

    with matrix_path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames or "zotero_item_key" not in reader.fieldnames:
            raise ValueError("literature matrix lacks zotero_item_key")
        fields = list(reader.fieldnames)
        rows = list(reader)

    matched = 0
    preserved = 0
    unresolved: list[str] = []
    for row in rows:
        if row["zotero_item_key"].strip():
            preserved += 1
            continue
        match = ""
        doi = normalize_doi(row.get("doi", ""))
        if doi:
            match = unique_match(by_doi.get(doi, set()))
        if not match:
            title_year = (normalize_title(row.get("title", "")), extract_year(row.get("year", "")))
            match = unique_match(by_title_year.get(title_year, set()))
        if match:
            row["zotero_item_key"] = match
            matched += 1
        elif row.get("screening_status") in {
            "FULL_TEXT_INCLUDED", "METHOD_REFERENCE_OUTSIDE_CORPUS"
        }:
            unresolved.append(row.get("paper_id", ""))

    temporary = matrix_path.with_suffix(matrix_path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    temporary.replace(matrix_path)
    return matched, preserved, unresolved


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--matrix", type=Path, default=ROOT / "data" / "literature-matrix.csv"
    )
    parser.add_argument("--items-json", type=Path, required=True)
    args = parser.parse_args()
    matched, preserved, unresolved = backfill(args.matrix, args.items_json)
    print(f"matched={matched}; preserved={preserved}; unresolved={len(unresolved)}")
    if unresolved:
        print("unresolved_ids=" + ";".join(unresolved))


if __name__ == "__main__":
    main()
