#!/usr/bin/env python3
"""Prepare a human-decision sheet from an immutable raw database export."""

from __future__ import annotations

import argparse
import csv
import json
import re
import unicodedata
from collections import OrderedDict
from pathlib import Path


FIELDS = [
    "source_database", "query_ids", "query_families", "mapped_rq", "title",
    "authors", "year", "doi", "url", "abstract", "duplicate_paper_id", "ai_priority",
    "ai_rationale", "final_decision", "exclusion_reason", "reviewer_notes",
]


def normalize_title(value: str) -> str:
    value = unicodedata.normalize("NFKD", value).casefold()
    return re.sub(r"[^\w]+", "", value)


def normalize_doi(value: str) -> str:
    value = value.strip().casefold()
    value = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", value)
    return value.rstrip(".,; ")


def normalize_authors(value: object) -> str:
    if isinstance(value, list):
        return "; ".join(str(item).strip() for item in value if str(item).strip())
    return str(value or "").strip()


def normalize_year(record: dict[str, object]) -> str:
    explicit = str(record.get("year", "")).strip()
    if explicit:
        return explicit
    match = re.search(r"\b(?:19|20)\d{2}\b", str(record.get("publication_date", "")))
    return match.group(0) if match else ""


def split_values(value: str) -> list[str]:
    return [item.strip() for item in value.split(";") if item.strip()]


def merge_ordered(values: list[str]) -> str:
    return ";".join(dict.fromkeys(values))


def priority(title: str) -> tuple[str, str]:
    text = title.casefold()
    llm = any(term in text for term in (
        "llm", "языков", "инференс", "inference", "нейросет",
    ))
    systems = any(term in text for term in (
        "задерж", "очеред", "обслужив", "пакет", "маршрутиз", "gpu",
        "производитель", "отказ", "восстанов", "надеж", "надёж",
        "workflow", "рабочий процесс", "случайн", "полумарков", "markov",
    ))
    if llm and systems:
        return "HIGH", "Title contains both an LLM/inference term and a systems-model term"
    if systems:
        return "MEDIUM", "Title may provide transferable systems or stochastic-method evidence"
    return "LOW", "Title has no explicit performance/reliability modeling signal; inspect before exclusion"


def prepare(raw_path: Path, matrix_path: Path) -> list[dict[str, str]]:
    raw = json.loads(raw_path.read_text(encoding="utf-8"))
    with matrix_path.open(encoding="utf-8-sig", newline="") as handle:
        existing_rows = list(csv.DictReader(handle))
    existing_titles = {
        normalize_title(row.get("title", "")): row.get("paper_id", "")
        for row in existing_rows if row.get("title", "").strip()
    }
    existing_dois = {
        normalize_doi(row.get("doi", "")): row.get("paper_id", "")
        for row in existing_rows if normalize_doi(row.get("doi", ""))
    }

    grouped: OrderedDict[str, dict[str, object]] = OrderedDict()
    for record in raw.get("records", []):
        doi = normalize_doi(record.get("doi", ""))
        title_key = normalize_title(record.get("title", ""))
        if not doi and not title_key:
            continue
        key = f"doi:{doi}" if doi else f"title:{title_key}"
        if key not in grouped:
            grouped[key] = {
                "record": record,
                "query_ids": [],
                "query_families": [],
                "mapped_rq": [],
            }
        group = grouped[key]
        group["query_ids"].append(record.get("query_id", ""))
        group["query_families"].append(record.get("query_family", ""))
        group["mapped_rq"].extend(split_values(record.get("mapped_rq", "")))

    rows: list[dict[str, str]] = []
    for key, group in grouped.items():
        record = group["record"]
        level, rationale = priority(record.get("title", ""))
        doi = normalize_doi(record.get("doi", ""))
        duplicate_id = existing_dois.get(doi, "") if doi else ""
        if not duplicate_id:
            duplicate_id = existing_titles.get(normalize_title(record.get("title", "")), "")
        rows.append({
            "source_database": raw.get("database", ""),
            "query_ids": merge_ordered(group["query_ids"]),
            "query_families": merge_ordered(group["query_families"]),
            "mapped_rq": merge_ordered(group["mapped_rq"]),
            "title": re.sub(r"\s+", " ", str(record.get("title", ""))).strip(),
            "authors": normalize_authors(record.get("authors", "")),
            "year": normalize_year(record),
            "doi": doi,
            "url": record.get("url", ""),
            "abstract": re.sub(r"\s+", " ", str(record.get("abstract", ""))).strip(),
            "duplicate_paper_id": duplicate_id,
            "ai_priority": level,
            "ai_rationale": rationale,
            "final_decision": "",
            "exclusion_reason": "",
            "reviewer_notes": "",
        })
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, required=True)
    parser.add_argument("--matrix", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    rows = prepare(args.raw, args.matrix)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(
        f"Database screening sheet prepared: unique_candidates={len(rows)}; "
        f"known_duplicates={sum(bool(row['duplicate_paper_id']) for row in rows)}; "
        "final_decisions=0"
    )


if __name__ == "__main__":
    main()
