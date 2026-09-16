#!/usr/bin/env python3
"""Apply the researcher-approved cross-database screening checkpoint.

The operation is append-only for the literature matrix and retrieval manifest,
preserves the proposal file, and deliberately leaves PENDING_REVIEW records
without a final decision.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import unicodedata
from collections import Counter
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
APPROVAL_MARKER = "SCREENING_APPROVED"


def clean(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def normalize_doi(value: object) -> str:
    doi = clean(value).casefold()
    doi = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", doi)
    return doi.rstrip(".,; ")


def normalize_title(value: object) -> str:
    text = unicodedata.normalize("NFKD", clean(value)).casefold()
    return " ".join(re.findall(r"[\w]+", text, flags=re.UNICODE))


def identity_key(row: dict[str, str]) -> str:
    doi = normalize_doi(row.get("doi", ""))
    if doi:
        return f"doi:{doi}"
    title = normalize_title(row.get("title", ""))
    if not title:
        raise ValueError("Record has neither DOI nor title")
    return f"title:{title}"


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError(f"CSV has no header: {path}")
        rows = list(reader)
    if any(None in row or any(value is None for value in row.values()) for row in rows):
        raise ValueError(f"Malformed CSV: {path}")
    return list(reader.fieldnames), rows


def write_csv(path: Path, fields: list[str], rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def append_note(existing: str, marker: str) -> str:
    if marker in clean(existing):
        return clean(existing)
    items = [item.strip() for item in clean(existing).split(";") if item.strip()]
    if marker not in items:
        items.append(marker)
    return "; ".join(items)


def effective_decision(master: dict[str, str]) -> str:
    return clean(master.get("reviewer_decision")) or clean(master.get("proposed_decision"))


def propagate_source_rows(
    rows: list[dict[str, str]],
    identity_to_cluster: dict[str, str],
    masters: dict[str, dict[str, str]],
    approval_date: str,
) -> list[dict[str, str]]:
    output: list[dict[str, str]] = []
    source_status = {
        "TITLE_ABSTRACT_INCLUDE": "TITLE_ABSTRACT_INCLUDE",
        "TITLE_ABSTRACT_EXCLUDE": "TITLE_ABSTRACT_EXCLUDE",
        "FULLTEXT_INCLUDE": "FULL_TEXT_INCLUDED",
        "FULLTEXT_EXCLUDE": "FULL_TEXT_EXCLUDED",
    }
    for original in rows:
        row = dict(original)
        key = identity_key(row)
        if key not in identity_to_cluster:
            raise ValueError(f"Source record is absent from record map: {key}")
        cluster_id = identity_to_cluster[key]
        master = masters[cluster_id]
        decision = effective_decision(master)
        marker = f"{APPROVAL_MARKER}_{approval_date}; CLUSTER={cluster_id}"
        if decision == "DUPLICATE":
            duplicate_id = clean(row.get("duplicate_paper_id")) or clean(master.get("duplicate_paper_ids"))
            if not duplicate_id:
                raise ValueError(f"Duplicate cluster lacks an existing paper ID: {cluster_id}")
            row["duplicate_paper_id"] = duplicate_id.split(";")[0]
            row["final_decision"] = ""
            row["exclusion_reason"] = ""
            row["reviewer_notes"] = append_note(row.get("reviewer_notes", ""), f"{marker}; DUPLICATE")
        elif decision == "PENDING_REVIEW":
            row["final_decision"] = ""
            row["exclusion_reason"] = ""
            row["reviewer_notes"] = append_note(row.get("reviewer_notes", ""), f"{marker}; PENDING_REVIEW")
        elif decision in source_status:
            row["final_decision"] = source_status[decision]
            row["exclusion_reason"] = (
                clean(master.get("reviewer_exclusion_reason")) or clean(master.get("reason_code"))
                if decision.endswith("EXCLUDE") else ""
            )
            row["reviewer_notes"] = append_note(row.get("reviewer_notes", ""), marker)
        else:
            raise ValueError(f"Unsupported approved decision for {cluster_id}: {decision}")
        output.append(row)
    return output


def _max_paper_number(rows: list[dict[str, str]]) -> int:
    numbers = [
        int(match.group(1))
        for row in rows
        if (match := re.fullmatch(r"P(\d+)", clean(row.get("paper_id"))))
    ]
    return max(numbers, default=0)


def _papers_for_rq(value: str) -> str:
    mapping = {"RQ1": "PAPER1", "RQ2": "PAPER1", "RQ3": "PAPER2", "RQ4": "PAPER3"}
    result: list[str] = []
    for rq in clean(value).split(";"):
        paper = mapping.get(rq)
        if paper and paper not in result:
            result.append(paper)
    return ";".join(result)


def _matrix_status(decision: str) -> str:
    return {
        "TITLE_ABSTRACT_INCLUDE": "TITLE_ABSTRACT_INCLUDED",
        "TITLE_ABSTRACT_EXCLUDE": "TITLE_ABSTRACT_EXCLUDED",
        "PENDING_REVIEW": "PENDING_REVIEW",
        "FULLTEXT_INCLUDE": "FULL_TEXT_INCLUDED",
        "FULLTEXT_EXCLUDE": "FULL_TEXT_EXCLUDED",
    }[decision]


def append_matrix_rows(
    existing: list[dict[str, str]],
    fields: list[str],
    masters: list[dict[str, str]],
    reviews: dict[str, dict[str, str]],
    approval_date: str,
) -> tuple[list[dict[str, str]], dict[str, str]]:
    output = [dict(row) for row in existing]
    cluster_to_paper: dict[str, str] = {}
    for row in output:
        match = re.search(r"(?:^|;\s*)CROSS_DATABASE_CLUSTER=([^;]+)", row.get("notes", ""))
        if match:
            cluster_to_paper[match.group(1)] = row["paper_id"]

    next_number = _max_paper_number(output) + 1
    for master in sorted(masters, key=lambda row: clean(row.get("cluster_id"))):
        cluster_id = clean(master.get("cluster_id"))
        if clean(master.get("duplicate_paper_ids")):
            cluster_to_paper[cluster_id] = clean(master["duplicate_paper_ids"]).split(";")[0]
            continue
        if cluster_id in cluster_to_paper:
            continue
        decision = effective_decision(master)
        if decision == "DUPLICATE":
            raise ValueError(f"Duplicate decision lacks duplicate_paper_ids: {cluster_id}")
        review = reviews.get(cluster_id, {})
        paper_id = f"P{next_number:04d}"
        next_number += 1
        row = {field: "" for field in fields}
        row.update({
            "paper_id": paper_id,
            "title": clean(master.get("title")),
            "authors": clean(master.get("authors")),
            "year": clean(master.get("year")),
            "doi": normalize_doi(master.get("doi")),
            "url": clean(master.get("url")),
            "source_database": clean(master.get("source_databases")),
            "search_query_id": clean(master.get("query_ids")),
            "search_date": "2026-09-10",
            "peer_review_status": clean(review.get("publication_status")) or "UNKNOWN",
            "version_status": "PREPRINT_ONLY" if clean(review.get("publication_status")) == "PREPRINT" else "UNKNOWN",
            "evidence_layer": "FOUNDATIONAL" if clean(master.get("proposed_layer")) == "FOUNDATIONAL" else "CORE_LLM",
            "full_text_verified": "YES" if decision in {"FULLTEXT_INCLUDE", "FULLTEXT_EXCLUDE"} else "NO",
            "evidence_strength": (
                "A" if clean(review.get("new_shortlist_role")) == "CORE"
                else "B" if clean(review.get("new_shortlist_role")) == "SUPPORTING"
                else "U"
            ),
            "main_contribution": clean(review.get("evidence_contribution")),
            "limitations": clean(review.get("important_limitation")),
            "relevance_rq": clean(review.get("primary_rq")) or clean(master.get("mapped_rq")),
            "relevance_paper": _papers_for_rq(clean(review.get("primary_rq")) or clean(master.get("mapped_rq"))),
            "screening_status": _matrix_status(decision),
            "exclusion_reason": (
                clean(master.get("reviewer_exclusion_reason")) or clean(master.get("reason_code"))
                if decision in {"TITLE_ABSTRACT_EXCLUDE", "FULLTEXT_EXCLUDE"} else ""
            ),
            "notes": (
                f"CROSS_DATABASE_CLUSTER={cluster_id}; {APPROVAL_MARKER}_{approval_date}; "
                f"DECISION_BASIS={clean(master.get('decision_basis')) or 'TITLE_ABSTRACT'}"
            ),
        })
        output.append(row)
        cluster_to_paper[cluster_id] = paper_id
    return output, cluster_to_paper


def _arxiv_pdf(url: str) -> str:
    match = re.search(r"arxiv\.org/(?:abs|pdf)/([^?#]+)", url)
    if not match:
        return ""
    identifier = match.group(1).removesuffix(".pdf")
    return f"https://arxiv.org/pdf/{identifier}"


def append_retrieval_requests(
    existing: list[dict[str, str]],
    shortlist: list[dict[str, str]],
    cluster_to_paper: dict[str, str],
) -> list[dict[str, str]]:
    output = [dict(row) for row in existing]
    known = {clean(row.get("paper_id")) for row in output}
    for candidate in shortlist:
        cluster_id = clean(candidate.get("cluster_id"))
        paper_id = cluster_to_paper[cluster_id]
        if paper_id in known:
            continue
        url = clean(candidate.get("url"))
        doi = normalize_doi(candidate.get("doi"))
        official = f"https://doi.org/{doi}" if doi else url
        output.append({
            "paper_id": paper_id,
            "title": clean(candidate.get("title")),
            "doi": doi,
            "official_url": official,
            "open_access_url": _arxiv_pdf(url),
            "missing_reason": "Full text not yet retrieved for the approved title/abstract screening queue",
            "priority": clean(candidate.get("priority_band")) or "P3",
            "retrieval_status": "PENDING_RETRIEVAL",
            "pdf_path": "",
            "full_text_verified": "NO",
            "notes": f"CROSS_DATABASE_CLUSTER={cluster_id}; APPROVED_SCREENING_QUEUE_2026-09-14",
        })
        known.add(paper_id)
    return output


def approved_decision_rows(masters: list[dict[str, str]], approval_date: str) -> tuple[list[str], list[dict[str, str]]]:
    fields = [*masters[0].keys(), "approved_decision", "approval_date", "approval_status"]
    output = []
    for master in masters:
        row = dict(master)
        decision = effective_decision(master)
        row.update({
            "approved_decision": "" if decision == "PENDING_REVIEW" else decision,
            "approval_date": approval_date,
            "approval_status": "UNRESOLVED" if decision == "PENDING_REVIEW" else "APPROVED",
        })
        output.append(row)
    return fields, output


def append_search_routes(
    current: list[dict[str, str]], pending: list[dict[str, str]]
) -> list[dict[str, str]]:
    output = [dict(row) for row in current]
    known = {row["query_id"] for row in output}
    for source in pending:
        if source["query_id"] in known:
            continue
        row = dict(source)
        row["prisma_source_type"] = "DATABASE"
        row["notes"] = re.sub(
            r"\s*Pending inter-database deduplication and final reviewer decisions; excluded from the frozen PRISMA checkpoint\.\s*",
            " Screening decisions approved 2026-09-14; cross-database deduplication retained in the cluster audit. ",
            row.get("notes", ""),
        ).strip()
        output.append(row)
        known.add(row["query_id"])
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--approval-text", required=True)
    parser.add_argument("--approval-date", default="2026-09-14")
    args = parser.parse_args()
    if clean(args.approval_text).casefold() != "duyệt screening cuối":
        raise SystemExit("Approval text does not match the recorded user decision")

    master_path = DATA / "cross-database-master-screening-proposals-2026-09-12.csv"
    master_fields, masters = read_csv(master_path)
    master_by_id = {row["cluster_id"]: row for row in masters}
    sha256 = hashlib.sha256(master_path.read_bytes()).hexdigest()
    counts = Counter(effective_decision(row) for row in masters)

    _, record_map = read_csv(DATA / "cross-database-record-map-2026-09-10.csv")
    database_maps: dict[str, dict[str, str]] = {}
    for row in record_map:
        database_maps.setdefault(row["source_database"], {})[identity_key(row)] = row["cluster_id"]

    source_paths = {
        "ACM Digital Library": DATA / "database-screening-acm-2026-09-10.csv",
        "arXiv": DATA / "database-screening-arxiv-2026-09-10.csv",
        "CyberLeninka": DATA / "database-screening-cyberleninka-2026-09-08.csv",
        "IEEE Xplore": DATA / "database-screening-ieee-2026-09-10.csv",
        "ScienceDirect": DATA / "database-screening-sciencedirect-2026-09-10.csv",
    }
    propagated = 0
    for database, path in source_paths.items():
        fields, rows = read_csv(path)
        updated = propagate_source_rows(rows, database_maps[database], master_by_id, args.approval_date)
        write_csv(path, fields, updated)
        propagated += len(updated)

    _, fulltext_rows = read_csv(DATA / "core-paper-fulltext-review-2026-09-11.csv")
    reviews = {row["cluster_id"]: row for row in fulltext_rows}
    matrix_path = DATA / "literature-matrix.csv"
    matrix_fields, matrix = read_csv(matrix_path)
    matrix, cluster_to_paper = append_matrix_rows(
        matrix, matrix_fields, masters, reviews, args.approval_date
    )
    write_csv(matrix_path, matrix_fields, matrix)

    route_path = DATA / "search-log.csv"
    route_fields, routes = read_csv(route_path)
    _, pending_routes = read_csv(DATA / "pending-search-routes-2026-09-10.csv")
    routes = append_search_routes(routes, pending_routes)
    write_csv(route_path, route_fields, routes)

    request_path = DATA / "fulltext-retrieval-requests.csv"
    request_fields, requests = read_csv(request_path)
    _, shortlist = read_csv(DATA / "fulltext-screening-priority-2026-09-12.csv")
    requests = append_retrieval_requests(requests, shortlist, cluster_to_paper)
    write_csv(request_path, request_fields, requests)

    approved_fields, approved_rows = approved_decision_rows(masters, args.approval_date)
    write_csv(
        DATA / f"cross-database-approved-screening-decisions-{args.approval_date}.csv",
        approved_fields,
        approved_rows,
    )
    write_csv(
        DATA / f"cross-database-cluster-paper-map-{args.approval_date}.csv",
        ["cluster_id", "paper_id"],
        [
            {"cluster_id": cluster_id, "paper_id": cluster_to_paper[cluster_id]}
            for cluster_id in sorted(cluster_to_paper)
        ],
    )
    approval = {
        "approval_date": args.approval_date,
        "approval_text": args.approval_text,
        "proposal_file": master_path.name,
        "proposal_sha256": sha256,
        "cluster_count": len(masters),
        "decision_counts": dict(sorted(counts.items())),
        "unresolved_policy": "PENDING_REVIEW records remain unresolved and receive no final decision",
    }
    (DATA / f"screening-approval-{args.approval_date}.json").write_text(
        json.dumps(approval, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps({
        "source_rows_propagated": propagated,
        "matrix_rows": len(matrix),
        "corpus_rows": sum(row["screening_status"] != "METHOD_REFERENCE_OUTSIDE_CORPUS" for row in matrix),
        "search_routes": len(routes),
        "retrieval_requests": len(requests),
        "decision_counts": dict(sorted(counts.items())),
    }, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
