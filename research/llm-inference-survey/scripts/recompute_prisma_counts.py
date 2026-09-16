#!/usr/bin/env python3
"""Derive the PRISMA checkpoint from the search log and literature matrix."""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError(f"CSV has no header: {path}")
        rows = list(reader)
    if any(None in row or any(value is None for value in row.values()) for row in rows):
        raise ValueError(f"Malformed CSV: {path}")
    return rows


def as_int(value: str) -> int:
    return int(value.strip()) if value and value.strip() else 0


def derive(search_log: list[dict[str, str]], matrix: list[dict[str, str]], search_date: str) -> dict:
    corpus = [
        row for row in matrix
        if row["screening_status"] != "METHOD_REFERENCE_OUTSIDE_CORPUS"
    ]
    status = Counter(row["screening_status"] for row in corpus)
    completed_routes = sum(row.get("search_status") == "RUN" for row in search_log)
    failed_routes = sum(row.get("search_status") == "FAILED" for row in search_log)
    raw = sum(as_int(row.get("records_exported", "")) for row in search_log)
    unique = len(corpus)
    if raw < unique:
        raise ValueError("Raw export count is smaller than the deduplicated corpus")

    assessed_excluded = sum(
        row["screening_status"] == "FULL_TEXT_EXCLUDED"
        and row.get("full_text_verified") == "YES"
        for row in corpus
    )
    not_retrieved = sum(
        row["screening_status"] == "FULL_TEXT_EXCLUDED"
        and row.get("full_text_verified") == "NO"
        and row.get("exclusion_reason") == "FULL_TEXT_UNAVAILABLE"
        for row in corpus
    )
    full_text_included = status["FULL_TEXT_INCLUDED"]
    awaiting_retrieval = status["TITLE_ABSTRACT_INCLUDED"]
    reports_sought = awaiting_retrieval + full_text_included + assessed_excluded + not_retrieved
    sources = sorted({
        row.get("database", "").strip()
        for row in search_log
        if row.get("database", "").strip()
    })
    openalex_runs = sum(
        row.get("search_status") == "RUN" and "openalex" in row.get("database", "").casefold()
        for row in search_log
    )
    note = (
        f"Automatically derived checkpoint dated {search_date}. "
        f"Among {reports_sought} reports sought, {awaiting_retrieval} await retrieval or "
        f"full-text assessment, {full_text_included + assessed_excluded} "
        f"were retrieved and assessed, {full_text_included} were included, "
        f"{assessed_excluded} were excluded after full-text assessment, and "
        f"{not_retrieved} were not retrieved. Historical top-N pilot exports are "
        "reported as exports rather than as all results returned by each platform."
    )
    return {
        "search_date": search_date,
        "database": "Multiple documented sources",
        "sources": sources,
        "logged_search_routes": len(search_log),
        "completed_search_routes": completed_routes,
        "failed_search_routes": failed_routes,
        "openalex_query_runs": openalex_runs,
        "records_exported_raw": raw,
        "records_after_deduplication": unique,
        "duplicates_removed": raw - unique,
        "title_abstract_included": status["TITLE_ABSTRACT_INCLUDED"],
        "title_abstract_excluded": status["TITLE_ABSTRACT_EXCLUDED"],
        "pending_review": status["SCREENING_PENDING"] + status["PENDING_REVIEW"],
        "reports_sought_for_retrieval": reports_sought,
        "reports_awaiting_retrieval": awaiting_retrieval,
        "reports_not_retrieved": not_retrieved,
        "full_text_assessed": full_text_included + assessed_excluded,
        "full_text_included": full_text_included,
        "full_text_excluded": assessed_excluded,
        "note": note,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--search-log", type=Path, default=DATA / "search-log.csv")
    parser.add_argument("--matrix", type=Path, default=DATA / "literature-matrix.csv")
    parser.add_argument("--output", type=Path, default=DATA / "prisma-counts.json")
    parser.add_argument("--search-date", default="2026-09-09")
    args = parser.parse_args()
    counts = derive(read_csv(args.search_log), read_csv(args.matrix), args.search_date)
    args.output.write_text(
        json.dumps(counts, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        "PRISMA counts updated: "
        f"raw={counts['records_exported_raw']}; unique={counts['records_after_deduplication']}; "
        f"included={counts['full_text_included']}; not_retrieved={counts['reports_not_retrieved']}"
    )


if __name__ == "__main__":
    main()
