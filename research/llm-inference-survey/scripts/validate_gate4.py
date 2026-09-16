#!/usr/bin/env python3
"""Validate the provisional Gate 4 service/queueing review package."""

from __future__ import annotations

import csv
import json
import re
from collections import Counter
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"


def read_csv(name: str) -> list[dict[str, str]]:
    path = DATA / name
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise AssertionError(f"CSV has no header: {path}")
        rows = list(reader)
    for line_number, row in enumerate(rows, start=2):
        if None in row or any(value is None for value in row.values()):
            raise AssertionError(f"malformed CSV row at {path}:{line_number}")
    return rows


def split_ids(value: str) -> set[str]:
    return {item.strip() for item in value.split(";") if item.strip()}


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def main() -> None:
    matrix = read_csv("literature-matrix.csv")
    evidence = read_csv("gate4-fulltext-evidence.csv")
    additions = read_csv("gate4-new-records.csv")
    evidence_map = read_csv("gate4-evidence-map.csv")
    claims = read_csv("claim-ledger.csv")
    formulas = read_csv("formula-ledger.csv")
    search_log = read_csv("search-log.csv")
    prisma = json.loads((DATA / "prisma-counts.json").read_text(encoding="utf-8"))
    corpus = [
        row for row in matrix
        if row["screening_status"] != "METHOD_REFERENCE_OUTSIDE_CORPUS"
    ]

    paper_ids = [row["paper_id"] for row in matrix]
    require(len(corpus) >= 382, f"expected at least 382 corpus rows, found {len(corpus)}")
    require(len(paper_ids) == len(set(paper_ids)), "duplicate paper_id")
    matrix_by_id = {row["paper_id"]: row for row in matrix}
    dois = [row["doi"].strip().lower() for row in matrix if row["doi"].strip()]
    require(len(dois) == len(set(dois)), "duplicate DOI")

    screening = Counter(row["screening_status"] for row in corpus)
    require(screening["TITLE_ABSTRACT_EXCLUDED"] >= 287,
            f"unexpected title/abstract exclusions: {screening}")
    require(screening["TITLE_ABSTRACT_INCLUDED"]
            + screening["FULL_TEXT_INCLUDED"]
            + screening["FULL_TEXT_EXCLUDED"] >= 95,
            f"later gates cannot reduce the approved included-screening pool: {screening}")
    require(screening["FULL_TEXT_INCLUDED"] >= 17,
            "later gates cannot reduce the approved Gate 4 full-text set")

    require(prisma["logged_search_routes"] == len(search_log) >= 35,
            "search-log route count differs from PRISMA")
    require(prisma["records_exported_raw"] - prisma["duplicates_removed"]
            == prisma["records_after_deduplication"] == len(corpus),
            "PRISMA identification/deduplication counts are inconsistent")
    require(prisma["title_abstract_included"] == screening["TITLE_ABSTRACT_INCLUDED"],
            "PRISMA title/abstract included count differs from matrix")
    require(prisma["title_abstract_excluded"] == screening["TITLE_ABSTRACT_EXCLUDED"],
            "PRISMA title/abstract excluded count differs from matrix")
    require(prisma["full_text_included"] == screening["FULL_TEXT_INCLUDED"],
            "PRISMA full-text included count differs from matrix")
    require(prisma["full_text_assessed"]
            == prisma["full_text_included"] + prisma["full_text_excluded"],
            "PRISMA full-text assessed count is inconsistent")

    evidence_ids = [row["paper_id"] for row in evidence]
    require(len(evidence_ids) == len(set(evidence_ids)) == 17,
            "Gate 4 evidence must contain 17 unique records")
    require(set(evidence_ids) <= set(matrix_by_id), "Gate 4 evidence references unknown paper")
    require({row["paper_id"] for row in evidence_map} == set(evidence_ids),
            "Gate 4 evidence map differs from full-text evidence")
    addition_ids = {row["paper_id"] for row in additions}
    require(addition_ids == {"P0378", "P0379", "P0380", "P0381", "P0382"},
            "unexpected Gate 4 snowball additions")
    for paper_id in evidence_ids:
        paper = matrix_by_id[paper_id]
        require(paper["screening_status"] == "FULL_TEXT_INCLUDED",
                f"Gate 4 paper not marked full-text included: {paper_id}")
        require(paper["full_text_verified"] == "YES",
                f"Gate 4 paper lacks full-text verification: {paper_id}")
        require(paper["notes"].count("FULLTEXT_GATE4=") == 1,
                f"non-idempotent Gate 4 audit note: {paper_id}")
        require(paper["bibtex_key"].strip(), f"missing BibTeX key: {paper_id}")

    claim_ids = [row["claim_id"] for row in claims]
    require(len(claim_ids) == len(set(claim_ids)), "duplicate claim_id")
    require(len(claim_ids) >= 23,
            "later gates cannot remove the approved Gate 4 claim set")
    gate4_claims = [row for row in claims
                    if row["claim_id"].startswith(("C-SERVICE-", "C-QUEUE-"))]
    require(len(gate4_claims) == 12, "Gate 4 must contain 12 service/queue claims")
    require(all(row["status"] == "VERIFIED" for row in gate4_claims),
            "unverified Gate 4 claim")
    require(not any(row["claim_type"] in {"NOVELTY", "GAP"}
                    for row in gate4_claims),
            "a Gate 4 service/queue claim was retroactively changed to novelty/gap")
    claim_id_set = set(claim_ids)
    for claim in claims:
        references = (split_ids(claim["supporting_paper_ids"])
                      | split_ids(claim["contradicting_paper_ids"]))
        require(references <= set(matrix_by_id),
                f"unknown paper in claim {claim['claim_id']}")
    for paper in corpus:
        references = (split_ids(paper["supported_claim_ids"])
                      | split_ids(paper["contradicted_claim_ids"]))
        require(references <= claim_id_set,
                f"unknown claim in matrix record {paper['paper_id']}")

    formula_ids = [row["formula_id"] for row in formulas]
    require(len(formula_ids) == len(set(formula_ids)), "duplicate formula_id")
    require(len(formula_ids) >= 18,
            "later gates cannot remove the approved Gate 4 formula set")
    gate4_formulas = [row for row in formulas
                      if row["formula_id"].startswith(("F-SERVICE-", "F-QUEUE-"))]
    require(len(gate4_formulas) == 9, "Gate 4 must contain nine formula entries")
    allowed_origins = {
        "STANDARD_CITED",
        "ADAPTED_CITED",
        "REVIEW_DEFINITION",
        "REVIEW_MODEL_SCHEMA",
        "NEW_CONTRIBUTION",
    }
    for formula in formulas:
        require(formula["origin_status"] in allowed_origins,
                f"unknown formula origin: {formula['origin_status']}")
        require(split_ids(formula["supporting_paper_ids"]) <= set(matrix_by_id),
                f"unknown paper in formula {formula['formula_id']}")
        require(formula["verification_status"] == "VERIFIED",
                f"unverified formula: {formula['formula_id']}")
    require(not any(row["origin_status"] == "NEW_CONTRIBUTION" for row in gate4_formulas),
            "Gate 4 formula incorrectly marked as a new contribution")

    tex_files = [
        ROOT / "main.tex",
        *sorted((ROOT / "sections").glob("*.tex")),
        *sorted((ROOT / "appendices").glob("*.tex")),
        *sorted((ROOT / "figures").glob("*.tex")),
    ]
    tex = "\n".join(path.read_text(encoding="utf-8") for path in tex_files)
    bibliography = (ROOT / "bibliography" / "references.zotero.bib").read_text(encoding="utf-8")
    bib_keys = re.findall(r"@\w+\{\s*([^,\s]+)", bibliography)
    require(len(bib_keys) == len(set(bib_keys)), "duplicate BibTeX key")
    bib_key_set = set(bib_keys)
    cited_keys: set[str] = set()
    for match in re.finditer(r"\\(?:[A-Za-z]*cite[A-Za-z]*)\s*(?:\[[^]]*\]\s*)*\{([^}]+)\}", tex):
        cited_keys.update(key.strip() for key in match.group(1).split(","))
    require(cited_keys <= bib_key_set,
            f"missing BibTeX keys: {sorted(cited_keys - bib_key_set)}")
    require({matrix_by_id[paper_id]["bibtex_key"] for paper_id in evidence_ids} <= bib_key_set,
            "Gate 4 matrix BibTeX key missing from bibliography")

    labels = re.findall(r"\\label\{([^}]+)\}", tex)
    require(len(labels) == len(set(labels)), "duplicate LaTeX label")
    tex_label_set = set(labels)
    for formula in formulas:
        label = formula["latex_label"].strip()
        require(not label or label in tex_label_set,
                f"formula label absent from LaTeX: {label}")
    for path in tex_files:
        content = path.read_text(encoding="utf-8")
        require(content.count("{") == content.count("}"),
                f"unbalanced braces in {path}")

    print("Gate 4 validation passed")
    print(
        f"matrix={len(matrix)}; full_text={len(evidence_ids)}; "
        f"claims={len(claims)}; formulas={len(formulas)}; routes={len(search_log)}"
    )
    print(
        f"citations={len(cited_keys)}; bib_entries={len(bib_keys)}; labels={len(labels)}"
    )


if __name__ == "__main__":
    main()
