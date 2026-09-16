#!/usr/bin/env python3
"""Apply the audited 2026-09-08 full-text retrieval batch idempotently."""

from __future__ import annotations

import argparse
import csv
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
DEFAULT_MARKER_DATE = "20260908"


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
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    temporary.replace(path)


def split_ids(value: str) -> list[str]:
    return [item.strip() for item in value.split(";") if item.strip()]


def merge_ids(existing: str, additions: str) -> str:
    result = split_ids(existing)
    for item in split_ids(additions):
        if item not in result:
            result.append(item)
    return ";".join(result)


def replace_marker(notes: str, value: str, marker_date: str) -> str:
    stale_fragments = {
        "do not use as evidence",
        "full text unavailable",
        "automated access was blocked",
        "publisher metadata verified but full text unavailable",
        "used only as adjacent evidence that service performance changes",
    }
    kept = []
    for raw_part in notes.split(";"):
        part = raw_part.strip()
        lowered = part.casefold()
        if (not part or part.startswith("FULLTEXT_RETRIEVAL_")
                or part.startswith("FULLTEXT_SUBMISSION=")
                or part.startswith("PREVIOUS_STATUS=FULL_TEXT_UNAVAILABLE")):
            continue
        if any(fragment in lowered for fragment in stale_fragments):
            continue
        if part not in kept:
            kept.append(part)
    kept.append("PREVIOUS_STATUS=FULL_TEXT_UNAVAILABLE resolved 2026-09-08")
    kept.append(f"FULLTEXT_RETRIEVAL_{marker_date}={value}")
    return "; ".join(kept)


def apply(
    matrix_path: Path,
    claims_path: Path,
    gaps_path: Path,
    manifest_path: Path,
    evidence_path: Path,
    marker_date: str = DEFAULT_MARKER_DATE,
) -> int:
    matrix_fields, matrix = read_csv(matrix_path)
    claim_fields, claims = read_csv(claims_path)
    gap_fields, gaps = read_csv(gaps_path)
    manifest_fields, manifest = read_csv(manifest_path)
    evidence_fields, evidence = read_csv(evidence_path)

    required = {
        "paper_id", "zotero_item_key", "bibtex_key", "full_text_verified",
        "screening_decision", "evidence_strength", "supported_claim_ids",
        "contradicted_claim_ids", "gap_impact", "notes",
    }
    if missing := required - set(evidence_fields):
        raise ValueError(f"Evidence schema is incomplete: {sorted(missing)}")
    evidence_ids = [row["paper_id"] for row in evidence]
    if len(evidence_ids) != len(set(evidence_ids)):
        raise ValueError("Evidence contains duplicate paper IDs")

    matrix_by_id = {row["paper_id"]: row for row in matrix}
    claims_by_id = {row["claim_id"]: row for row in claims}
    gaps_by_claim = {row["claim_id"]: row for row in gaps}
    manifest_by_id = {row["paper_id"]: row for row in manifest}
    if unknown := set(evidence_ids) - set(matrix_by_id):
        raise ValueError(f"Evidence references unknown matrix IDs: {sorted(unknown)}")
    if missing_manifest := set(evidence_ids) - set(manifest_by_id):
        raise ValueError(f"Evidence lacks retrieval-manifest rows: {sorted(missing_manifest)}")

    direct_map = {
        "zotero_item_key": "zotero_item_key",
        "bibtex_key": "bibtex_key",
        "full_text_verified": "full_text_verified",
        "evidence_strength": "evidence_strength",
        "peer_review_status": "peer_review_status",
        "version_status": "version_status",
        "workload": "workload",
        "arrival_assumption": "arrival_assumption",
        "service_time_model": "service_time_model",
        "token_dependency": "token_dependency",
        "batching_model": "batching_model",
        "queueing_model": "queueing_model",
        "queue_discipline": "queue_discipline",
        "stability_condition": "stability_condition",
        "dependence_assumptions": "dependence_assumptions",
        "degradation_mechanism": "degradation_mechanism",
        "reliability_model": "reliability_model",
        "workflow_topology": "workflow_topology",
        "composition_method": "composition_method",
        "hardware": "hardware",
        "serving_engine": "serving_engine",
        "metrics": "metrics",
        "validation_method": "validation_method",
        "dataset_code": "dataset_code",
        "main_contribution": "main_contribution",
        "limitations": "limitations",
    }

    for item in evidence:
        paper_id = item["paper_id"]
        paper = matrix_by_id[paper_id]
        decision = item["screening_decision"]
        if decision not in {"FULL_TEXT_INCLUDED", "FULL_TEXT_EXCLUDED"}:
            raise ValueError(f"Unsupported screening decision for {paper_id}: {decision}")
        if decision == "FULL_TEXT_INCLUDED" and item["full_text_verified"] != "YES":
            raise ValueError(f"Included report is not verified: {paper_id}")
        for evidence_field, matrix_field in direct_map.items():
            if evidence_field in item and item[evidence_field].strip() and matrix_field in matrix_fields:
                paper[matrix_field] = item[evidence_field].strip()
        paper["screening_status"] = decision
        if decision == "FULL_TEXT_INCLUDED":
            paper["exclusion_reason"] = ""
        elif item.get("exclusion_reason", "").strip():
            paper["exclusion_reason"] = item["exclusion_reason"].strip()
        paper["supported_claim_ids"] = merge_ids(
            paper.get("supported_claim_ids", ""), item["supported_claim_ids"]
        )
        paper["contradicted_claim_ids"] = merge_ids(
            paper.get("contradicted_claim_ids", ""), item["contradicted_claim_ids"]
        )
        paper["notes"] = replace_marker(
            paper.get("notes", ""), item["notes"], marker_date
        )

        for claim_id in split_ids(item["supported_claim_ids"]):
            if claim_id not in claims_by_id:
                raise ValueError(f"Unknown supporting claim {claim_id} for {paper_id}")
            claim = claims_by_id[claim_id]
            claim["supporting_paper_ids"] = merge_ids(claim["supporting_paper_ids"], paper_id)
        for claim_id in split_ids(item["contradicted_claim_ids"]):
            if claim_id not in claims_by_id:
                raise ValueError(f"Unknown contradicting claim {claim_id} for {paper_id}")
            claim = claims_by_id[claim_id]
            claim["contradicting_paper_ids"] = merge_ids(claim["contradicting_paper_ids"], paper_id)
            if claim_id.startswith("C-GAP-"):
                if claim_id not in gaps_by_claim:
                    raise ValueError(f"No gap-ledger row for {claim_id}")
                gap = gaps_by_claim[claim_id]
                gap["closest_prior_art_ids"] = merge_ids(gap["closest_prior_art_ids"], paper_id)

        request = manifest_by_id[paper_id]
        request["retrieval_status"] = (
            "VERIFIED_INCLUDED" if decision == "FULL_TEXT_INCLUDED" else "VERIFIED_EXCLUDED"
        )
        request["full_text_verified"] = "TRUE" if item["full_text_verified"] == "YES" else "FALSE"
        if "pdf_path" in item and item["pdf_path"].strip():
            request["pdf_path"] = item["pdf_path"].strip()
        request["notes"] = item["notes"]

    write_csv(matrix_path, matrix_fields, matrix)
    write_csv(claims_path, claim_fields, claims)
    write_csv(gaps_path, gap_fields, gaps)
    write_csv(manifest_path, manifest_fields, manifest)
    return len(evidence)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--matrix", type=Path, default=DATA / "literature-matrix.csv")
    parser.add_argument("--claims", type=Path, default=DATA / "claim-ledger.csv")
    parser.add_argument("--gaps", type=Path, default=DATA / "gap-ledger.csv")
    parser.add_argument("--manifest", type=Path, default=DATA / "fulltext-retrieval-requests.csv")
    parser.add_argument(
        "--evidence", type=Path, default=DATA / "retrieved-fulltext-evidence-2026-09-08.csv"
    )
    parser.add_argument("--marker-date", default=DEFAULT_MARKER_DATE)
    args = parser.parse_args()
    count = apply(
        args.matrix, args.claims, args.gaps, args.manifest, args.evidence, args.marker_date
    )
    print(f"Applied {count} retrieved full-text decisions")


if __name__ == "__main__":
    main()
