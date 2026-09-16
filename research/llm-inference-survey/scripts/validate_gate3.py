#!/usr/bin/env python3
"""Validate Gate 3 evidence, claims, formulas, citations and corpus invariants."""

from __future__ import annotations

import csv
import re
from collections import Counter
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"


def read_csv(name: str) -> list[dict[str, str]]:
    with (DATA / name).open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def split_ids(value: str) -> set[str]:
    return {item.strip() for item in value.split(";") if item.strip()}


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def main() -> None:
    matrix = read_csv("literature-matrix.csv")
    evidence = read_csv("gate3-fulltext-evidence.csv")
    claims = read_csv("claim-ledger.csv")
    formulas = read_csv("formula-ledger.csv")
    corpus = [
        row for row in matrix
        if row["screening_status"] != "METHOD_REFERENCE_OUTSIDE_CORPUS"
    ]

    paper_ids = [row["paper_id"] for row in matrix]
    require(len(corpus) >= 377,
            f"later gates cannot reduce the approved Gate 3 corpus: {len(corpus)}")
    require(len(paper_ids) == len(set(paper_ids)), "duplicate paper_id")
    dois = [row["doi"].lower() for row in matrix if row["doi"].strip()]
    require(len(dois) == len(set(dois)), "duplicate DOI")

    screening = Counter(row["screening_status"] for row in corpus)
    require(set(screening) <= {
        "TITLE_ABSTRACT_EXCLUDED", "TITLE_ABSTRACT_INCLUDED",
        "FULL_TEXT_INCLUDED", "FULL_TEXT_EXCLUDED", "PENDING_REVIEW"
    }, f"unexpected screening status: {screening}")
    require(screening["TITLE_ABSTRACT_EXCLUDED"] >= 287,
            f"later gates cannot remove approved Gate 3 exclusions: {screening}")
    require(screening["TITLE_ABSTRACT_INCLUDED"]
            + screening["FULL_TEXT_INCLUDED"]
            + screening["FULL_TEXT_EXCLUDED"] >= 90,
            f"later gates cannot reduce the approved Gate 3 included pool: {screening}")

    expected_evidence_ids = {row["paper_id"] for row in evidence}
    require(len(evidence) == 7 and len(expected_evidence_ids) == 7,
            "Gate 3 evidence must contain seven unique records")
    matrix_by_id = {row["paper_id"]: row for row in matrix}
    require(expected_evidence_ids <= set(matrix_by_id), "evidence references unknown paper")
    verified_counts = Counter(matrix_by_id[paper_id]["full_text_verified"] for paper_id in expected_evidence_ids)
    require(verified_counts["YES"] >= 5
            and verified_counts["YES"] + verified_counts["PARTIAL"] == 7,
            f"later audits invalidated the approved Gate 3 evidence set: {verified_counts}")
    for paper_id in expected_evidence_ids:
        require(matrix_by_id[paper_id]["notes"].count("FULLTEXT_GATE3=") == 1,
                f"non-idempotent Gate 3 audit note for {paper_id}")

    claim_ids = [row["claim_id"] for row in claims]
    require(len(claim_ids) == len(set(claim_ids)), "duplicate claim_id")
    gate3_claims = [row for row in claims
                    if row["claim_id"].startswith(("C-INTRO-", "C-CONCEPT-"))]
    require(len(gate3_claims) == 11,
            "Gate 3 must contain eleven introduction/concept claims")
    claim_id_set = set(claim_ids)
    require(all(row["status"] == "VERIFIED" for row in gate3_claims),
            "unverified Gate 3 claim")
    require(not any(row["claim_type"] in {"NOVELTY", "GAP"}
                    for row in gate3_claims),
            "Gate 3 must not contain novelty/gap claims")
    for claim in claims:
        references = split_ids(claim["supporting_paper_ids"]) | split_ids(claim["contradicting_paper_ids"])
        require(references <= set(matrix_by_id), f"unknown paper in claim {claim['claim_id']}")
    for paper in corpus:
        references = split_ids(paper["supported_claim_ids"]) | split_ids(paper["contradicted_claim_ids"])
        require(references <= claim_id_set, f"unknown claim in matrix record {paper['paper_id']}")

    formula_ids = [row["formula_id"] for row in formulas]
    require(len(formula_ids) == len(set(formula_ids)), "duplicate formula_id")
    gate3_formulas = [row for row in formulas
                      if row["formula_id"].startswith("F-CONCEPT-")]
    require(len(gate3_formulas) == 9,
            "Gate 3 must contain nine conceptual formula entries")
    allowed_origins = {"STANDARD_CITED", "ADAPTED_CITED", "REVIEW_DEFINITION", "REVIEW_MODEL_SCHEMA", "NEW_CONTRIBUTION"}
    for formula in formulas:
        require(formula["origin_status"] in allowed_origins,
                f"unknown formula origin: {formula['origin_status']}")
        require(split_ids(formula["supporting_paper_ids"]) <= set(matrix_by_id),
                f"unknown paper in formula {formula['formula_id']}")

    tex_files = [ROOT / "main.tex", *sorted((ROOT / "sections").glob("*.tex")),
                 *sorted((ROOT / "appendices").glob("*.tex"))]
    tex = "\n".join(path.read_text(encoding="utf-8") for path in tex_files)
    bibliography = (ROOT / "bibliography" / "references.zotero.bib").read_text(encoding="utf-8")
    bib_keys = set(re.findall(r"@\w+\{\s*([^,\s]+)", bibliography))
    cited_keys: set[str] = set()
    for match in re.finditer(r"\\(?:[A-Za-z]*cite[A-Za-z]*)\s*(?:\[[^]]*\]\s*)*\{([^}]+)\}", tex):
        cited_keys.update(key.strip() for key in match.group(1).split(","))
    require(cited_keys <= bib_keys, f"missing BibTeX keys: {sorted(cited_keys - bib_keys)}")

    labels = re.findall(r"\\label\{([^}]+)\}", tex)
    require(len(labels) == len(set(labels)), "duplicate LaTeX label")
    for path in tex_files:
        content = path.read_text(encoding="utf-8")
        require(content.count("{") == content.count("}"), f"unbalanced braces in {path}")

    print("Gate 3 validation passed")
    included_pool = (screening["TITLE_ABSTRACT_INCLUDED"]
                     + screening["FULL_TEXT_INCLUDED"]
                     + screening["FULL_TEXT_EXCLUDED"])
    print(f"matrix={len(matrix)}; included_pool={included_pool}; excluded={screening['TITLE_ABSTRACT_EXCLUDED']}")
    print(f"full_text_yes={verified_counts['YES']}; full_text_partial={verified_counts['PARTIAL']}; claims={len(claims)}; formulas={len(formulas)}")
    print(f"citations={len(cited_keys)}; bib_entries={len(bib_keys)}; labels={len(labels)}")


if __name__ == "__main__":
    main()
