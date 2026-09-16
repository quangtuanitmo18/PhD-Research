#!/usr/bin/env python3
"""Synchronize paper-to-claim links into the claim and gap ledgers."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.apply_gate3_evidence import read_csv, write_csv


def split_ids(value: str) -> list[str]:
    return [item.strip() for item in value.split(";") if item.strip()]


def append_unique(value: str, additions: list[str]) -> str:
    result = split_ids(value)
    seen = set(result)
    for item in additions:
        if item not in seen:
            result.append(item)
            seen.add(item)
    return ";".join(result)


def sync(matrix_path: Path, claims_path: Path, gaps_path: Path) -> None:
    matrix_fields, matrix = read_csv(matrix_path)
    claim_fields, claims = read_csv(claims_path)
    gap_fields, gaps = read_csv(gaps_path)
    claim_by_id = {row["claim_id"]: row for row in claims}
    gap_by_claim = {row["claim_id"]: row for row in gaps}
    matrix_by_id = {row["paper_id"]: row for row in matrix}

    for paper in matrix:
        if paper["screening_status"] != "FULL_TEXT_INCLUDED":
            continue
        for field, destination in (
            ("supported_claim_ids", "supporting_paper_ids"),
            ("contradicted_claim_ids", "contradicting_paper_ids"),
        ):
            for claim_id in split_ids(paper[field]):
                if claim_id not in claim_by_id:
                    raise ValueError(f"unknown claim link: {paper['paper_id']} -> {claim_id}")
                claim = claim_by_id[claim_id]
                claim[destination] = append_unique(
                    claim[destination], [paper["paper_id"]]
                )
                if field == "contradicted_claim_ids" and claim_id.startswith("C-GAP-"):
                    if claim_id not in gap_by_claim:
                        raise ValueError(f"missing gap row for claim: {claim_id}")
                    gap = gap_by_claim[claim_id]
                    gap["closest_prior_art_ids"] = append_unique(
                        gap["closest_prior_art_ids"], [paper["paper_id"]]
                    )

    # The ledgers may contain manually curated links that predate a matrix update.
    # Propagate those links back into the matrix so traceability is reciprocal.
    for claim in claims:
        for source, destination in (
            ("supporting_paper_ids", "supported_claim_ids"),
            ("contradicting_paper_ids", "contradicted_claim_ids"),
        ):
            for paper_id in split_ids(claim[source]):
                if paper_id not in matrix_by_id:
                    raise ValueError(
                        f"unknown paper link: {claim['claim_id']} -> {paper_id}"
                    )
                paper = matrix_by_id[paper_id]
                if paper["screening_status"] != "FULL_TEXT_INCLUDED":
                    raise ValueError(
                        f"claim references non-included paper: "
                        f"{claim['claim_id']} -> {paper_id}"
                    )
                paper[destination] = append_unique(
                    paper[destination], [claim["claim_id"]]
                )
                if (source == "contradicting_paper_ids"
                        and claim["claim_id"].startswith("C-GAP-")):
                    if claim["claim_id"] not in gap_by_claim:
                        raise ValueError(
                            f"missing gap row for claim: {claim['claim_id']}"
                        )
                    gap = gap_by_claim[claim["claim_id"]]
                    gap["closest_prior_art_ids"] = append_unique(
                        gap["closest_prior_art_ids"], [paper_id]
                    )

    write_csv(matrix_path, matrix_fields, matrix)
    write_csv(claims_path, claim_fields, claims)
    write_csv(gaps_path, gap_fields, gaps)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--matrix", type=Path, default=ROOT / "data" / "literature-matrix.csv")
    parser.add_argument("--claims", type=Path, default=ROOT / "data" / "claim-ledger.csv")
    parser.add_argument("--gaps", type=Path, default=ROOT / "data" / "gap-ledger.csv")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    sync(args.matrix, args.claims, args.gaps)
    print("Claim and gap links synchronized")


if __name__ == "__main__":
    main()
