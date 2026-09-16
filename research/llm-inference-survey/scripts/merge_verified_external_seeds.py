#!/usr/bin/env python3
"""Merge already verified external seeds without repeating broad OpenAlex calls.

This is an idempotent fallback for a temporary OpenAlex rate limit. A later
full run of build_openalex_corpus.py will load the same seed file directly.
"""

from __future__ import annotations

import csv
import json
from collections import Counter

import build_openalex_corpus as corpus


def read_csv(path):
    with path.open(newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def main() -> int:
    raw_path = corpus.DATA / "openalex-records.csv"
    matrix_path = corpus.DATA / "literature-matrix.csv"
    log_path = corpus.DATA / "search-log.csv"
    if not raw_path.exists() or not matrix_path.exists() or not log_path.exists():
        raise FileNotFoundError("Run build_openalex_corpus.py successfully before merging external seeds")

    raw_rows = read_csv(raw_path)
    matrix_rows = read_csv(matrix_path)
    log_rows = [row for row in read_csv(log_path) if not row["query_id"].startswith("CONSENSUS-")]
    raw_fields = list(raw_rows[0])
    log_fields = list(log_rows[0])

    existing_dois = {corpus.normalize_doi(row["doi"]) for row in matrix_rows if row["doi"]}
    next_id = max(int(row["paper_id"][1:]) for row in matrix_rows) + 1
    added = 0

    for record in corpus.load_external_seed_records(corpus.DATA / "verified-external-seeds.csv"):
        if record["doi"] in existing_dois:
            continue
        paper_id = f"P{next_id:04d}"
        next_id += 1
        added += 1
        existing_dois.add(record["doi"])
        query_id = next(iter(record["query_ids"]))
        family = next(iter(record["query_families"]))

        raw_rows.append({
            "paper_id": paper_id,
            "openalex_id": "",
            "title": record["title"],
            "authors": record["authors"],
            "year": record["year"],
            "publication_date": "",
            "venue": record["venue"],
            "doi": record["doi"],
            "url": record["url"],
            "publication_type": record["publication_type"],
            "peer_review_status": record["peer_review_status"],
            "cited_by_count": 0,
            "open_access_status": record["open_access_status"],
            "language": record["language"],
            "source_query_ids": query_id,
            "abstract": record["abstract"],
        })

        matrix_row = {field: "" for field in corpus.MATRIX_FIELDS}
        matrix_row.update({
            "paper_id": paper_id,
            "title": record["title"],
            "authors": record["authors"],
            "year": record["year"],
            "venue": record["venue"],
            "doi": record["doi"],
            "url": record["url"],
            "source_database": "arXiv;Consensus;Sider Scholar",
            "search_query_id": query_id,
            "search_date": corpus.SEARCH_DATE,
            "peer_review_status": record["peer_review_status"],
            "version_status": "PREPRINT_ONLY",
            "evidence_layer": next(iter(record["layers"])),
            "full_text_verified": "NO",
            "evidence_strength": "U",
            "relevance_rq": "RQ1" if family == "Q1" else "RQ4",
            "relevance_paper": "PAPER1" if family == "Q1" else "PAPER3",
            "screening_status": "TITLE_ABSTRACT_INCLUDED",
            "notes": (
                "PROVISIONAL_AI_ASSISTED_TITLE_ABSTRACT_SCREENING; MANUAL_OVERRIDE=include; "
                + record["verification_notes"]
            ),
        })
        matrix_rows.append(matrix_row)

    consensus_routes = [
        ("CONSENSUS-Q1-CHECK", "Q1", "token-dependent service time and queueing", 4),
        ("CONSENSUS-Q3-CHECK", "Q3", "fail-slow and recovery", 0),
        ("CONSENSUS-Q5-CHECK", "Q5", "multi-stage workflow latency and retry", 3),
    ]
    for query_id, family, description, exported in consensus_routes:
        log_rows.append({
            "query_id": query_id,
            "query_family": family,
            "corpus_layer": "CORE_LLM",
            "language": "en",
            "database": "Consensus",
            "search_string": f"Consensus narrow check: {description}",
            "date_searched": corpus.SEARCH_DATE,
            "cutoff_date": corpus.CORE_TO,
            "filters": "top-10 narrow claim check",
            "search_status": "RUN",
            "records_found": 10,
            "records_exported": exported,
            "records_after_deduplication": sum(
                1 for row in matrix_rows if query_id in row["search_query_id"].split(";")
            ),
            "notes": "Selected candidates were checked in Consensus and verified on arXiv/Sider before inclusion.",
        })

    corpus.write_csv(raw_path, raw_fields, raw_rows)
    corpus.write_csv(matrix_path, corpus.MATRIX_FIELDS, matrix_rows)
    corpus.write_csv(log_path, log_fields, log_rows)

    status_counts = Counter(row["screening_status"] for row in matrix_rows)
    raw_total = sum(
        int(row["records_exported"] or 0)
        for row in log_rows
        if row["search_status"] == "RUN"
    )
    summary = corpus.build_prisma_summary(
        raw_records=[{}] * raw_total,
        unique_records=matrix_rows,
        counts=status_counts,
        search_rows=log_rows,
    )
    (corpus.DATA / "prisma-counts.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({"external_records_added": added, **summary}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
