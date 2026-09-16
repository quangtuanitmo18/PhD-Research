#!/usr/bin/env python3
"""Validate the Gate 6 synthesis and bounded research-gap package."""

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
    additions = read_csv("gate6-new-records.csv")
    evidence = read_csv("gate6-fulltext-evidence.csv")
    evidence_map = read_csv("gate6-evidence-map.csv")
    gap_ledger = read_csv("gap-ledger.csv")
    claims = read_csv("claim-ledger.csv")
    formulas = read_csv("formula-ledger.csv")
    search_log = read_csv("search-log.csv")
    prisma = json.loads((DATA / "prisma-counts.json").read_text(encoding="utf-8"))
    corpus = [
        row for row in matrix
        if row["screening_status"] != "METHOD_REFERENCE_OUTSIDE_CORPUS"
    ]

    paper_ids = [row["paper_id"] for row in matrix]
    require(len(corpus) >= 389, f"expected at least 389 corpus rows, found {len(corpus)}")
    require(len(paper_ids) == len(set(paper_ids)), "duplicate paper_id")
    matrix_by_id = {row["paper_id"]: row for row in matrix}
    dois = [row["doi"].strip().lower() for row in matrix if row["doi"].strip()]
    require(len(dois) == len(set(dois)), "duplicate DOI")

    screening = Counter(row["screening_status"] for row in corpus)
    require(screening["TITLE_ABSTRACT_EXCLUDED"] >= 287,
            "too few title/abstract exclusions for Gate 6")
    require(screening["TITLE_ABSTRACT_INCLUDED"]
            + screening["FULL_TEXT_INCLUDED"]
            + screening["FULL_TEXT_EXCLUDED"] >= 102,
            "later work cannot reduce the Gate 6 retained screening pool")
    require(screening["FULL_TEXT_INCLUDED"] >= 40,
            "too few full-text included records for Gate 6")

    require(prisma["logged_search_routes"] == len(search_log) >= 45,
            "search-log route count differs from PRISMA")
    raw_exports = sum(int(row["records_exported"]) for row in search_log)
    require(prisma["records_exported_raw"] == raw_exports,
            "PRISMA raw exports differ from search-log export sum")
    require(prisma["records_exported_raw"] - prisma["duplicates_removed"]
            == prisma["records_after_deduplication"] == len(corpus),
            "PRISMA identification/deduplication counts are inconsistent")
    require(prisma["title_abstract_included"] == screening["TITLE_ABSTRACT_INCLUDED"],
            "PRISMA title/abstract included count differs from matrix")
    require(prisma["title_abstract_excluded"] == screening["TITLE_ABSTRACT_EXCLUDED"],
            "PRISMA title/abstract excluded count differs from matrix")
    require(prisma["full_text_included"] == screening["FULL_TEXT_INCLUDED"],
            "PRISMA full-text included count differs from matrix")

    expected_additions = {f"P{number:04d}" for number in range(383, 390)}
    require({row["paper_id"] for row in additions} == expected_additions,
            "unexpected Gate 6 addition set")
    expected_full_text = expected_additions - {"P0389"}
    evidence_ids = [row["paper_id"] for row in evidence]
    require(len(evidence_ids) == len(set(evidence_ids)) == 6,
            "Gate 6 evidence must contain six unique records")
    require(set(evidence_ids) == expected_full_text,
            "unexpected Gate 6 full-text evidence set")
    for paper_id in expected_full_text:
        paper = matrix_by_id[paper_id]
        require(paper["screening_status"] == "FULL_TEXT_INCLUDED",
                f"Gate 6 paper not full-text included: {paper_id}")
        require(paper["full_text_verified"] == "YES",
                f"Gate 6 paper lacks full-text verification: {paper_id}")
        require(paper["notes"].count("FULLTEXT_GATE6=") == 1,
                f"non-idempotent Gate 6 audit note: {paper_id}")
        require(paper["bibtex_key"].strip(), f"missing BibTeX key: {paper_id}")
    p0389 = matrix_by_id["P0389"]
    require(p0389["screening_status"] in {"TITLE_ABSTRACT_INCLUDED", "FULL_TEXT_INCLUDED"},
            "P0389 has an invalid post-Gate screening state")
    if p0389["screening_status"] == "TITLE_ABSTRACT_INCLUDED":
        require(p0389["full_text_verified"] == "NO",
                "pending P0389 must not be represented as full-text evidence")
    else:
        require(p0389["full_text_verified"] == "YES"
                and "FULLTEXT_SUBMISSION=" in p0389["notes"],
                "post-Gate P0389 inclusion lacks a submission audit trail")
        require(p0389["relevance_rq"] == "RQ2" and p0389["relevance_paper"] == "PAPER1",
                "P0389 must remain internal-serving RQ2 evidence rather than RQ4 evidence")

    gate6_routes = {f"{source}-G6-G{gap}" for source in ("SIDER", "SCISPACE", "CONSENSUS")
                    for gap in range(1, 4)}
    search_by_id = {row["query_id"]: row for row in search_log}
    require(gate6_routes <= set(search_by_id), "missing Gate 6 search routes")
    failed_routes = [search_by_id[f"SIDER-G6-G{gap}"] for gap in range(1, 4)]
    require(all(row["search_status"] == "FAILED" for row in failed_routes),
            "Sider Gate 6 routes must record the authentication failure")
    require(all(row["records_found"] == row["records_exported"] == "0"
                for row in failed_routes),
            "failed Sider routes must not contribute records")
    require(all(search_by_id[f"{source}-G6-G{gap}"]["search_status"] == "RUN"
                for source in ("SCISPACE", "CONSENSUS") for gap in range(1, 4)),
            "SciSpace and Consensus Gate 6 routes must be recorded as run")

    require(len(evidence_map) >= 10, "Gate 6 evidence map is incomplete")
    mapped_papers: set[str] = set()
    for row in evidence_map:
        mapped_papers |= split_ids(row["representative_paper_ids"])
        require(row["transfer_boundary"].strip(),
                f"missing transfer boundary for model family {row['model_family']}")
    require(expected_full_text <= mapped_papers,
            "a Gate 6 full-text source is absent from the evidence map")

    require(len(gap_ledger) == 3, "gap ledger must contain exactly three bounded gaps")
    require({row["gap_id"] for row in gap_ledger} == {"GAP-001", "GAP-002", "GAP-003"},
            "unexpected gap identifiers")
    require({row["paper_target"] for row in gap_ledger}
            == {"PAPER1", "PAPER2", "PAPER3"},
            "gaps must map one-to-one to Papers 1--3")
    for gap in gap_ledger:
        require(gap["status"] == "VERIFIED", f"unverified gap: {gap['gap_id']}")
        require(gap["full_text_verified"] == "YES",
                f"gap lacks checked full-text evidence: {gap['gap_id']}")
        require(gap["bounded_gap_statement"].startswith(
                    "В пределах проверенного корпуса и даты отсечения"),
                f"unbounded gap wording in {gap['gap_id']}")
        require(split_ids(gap["closest_prior_art_ids"]) <= set(matrix_by_id),
                f"unknown prior art in {gap['gap_id']}")
        require(len(split_ids(gap["closest_prior_art_ids"])) >= 7,
                f"insufficient closest prior art in {gap['gap_id']}")
        require(gap["missing_joint_property"].strip(),
                f"missing joint-property boundary in {gap['gap_id']}")
        require(gap["reviewer_boundary"].startswith("Do not claim"),
                f"missing prohibited broad claim in {gap['gap_id']}")

    gaps_by_id = {row["gap_id"]: row for row in gap_ledger}
    require("native" not in gaps_by_id["GAP-001"]["required_properties"].lower(),
            "GAP-001 must not treat native continuous batching as a novelty property")
    require("platform recalibration" not in
            gaps_by_id["GAP-001"]["required_properties"].lower(),
            "GAP-001 must keep cross-platform recalibration as validation, not novelty")
    require("controlled injection" in gaps_by_id["GAP-002"]["reviewer_boundary"].lower()
            and "natural transition" in gaps_by_id["GAP-002"]["reviewer_boundary"].lower(),
            "GAP-002 must distinguish injection protocol from natural transition intensity")
    require("dependence itself" in gaps_by_id["GAP-003"]["reviewer_boundary"].lower()
            and "independent novelty" in gaps_by_id["GAP-003"]["reviewer_boundary"].lower(),
            "GAP-003 must not present dependence as an independent novelty claim")

    claim_ids = [row["claim_id"] for row in claims]
    require(len(claim_ids) == len(set(claim_ids)) >= 42,
            "claim ledger must contain at least 42 unique claims")
    claim_id_set = set(claim_ids)
    gap_claims = [row for row in claims if row["claim_type"] == "GAP"]
    require({row["claim_id"] for row in gap_claims}
            == {"C-GAP-001", "C-GAP-002", "C-GAP-003"},
            "Gate 6 must contain exactly three GAP claims")
    for claim in gap_claims:
        require(claim["status"] == "VERIFIED", f"unverified gap claim: {claim['claim_id']}")
        require(claim["full_text_verified"] == "YES",
                f"gap claim lacks full-text verification: {claim['claim_id']}")
        require(claim["claim_text_en"].startswith(
                    "Within the checked corpus and search cutoff"),
                f"unbounded English gap wording in {claim['claim_id']}")
        require(split_ids(claim["supporting_paper_ids"]),
                f"gap claim lacks supporting sources: {claim['claim_id']}")
        require(split_ids(claim["contradicting_paper_ids"]),
                f"gap claim lacks closest contradictory sources: {claim['claim_id']}")
        references = (split_ids(claim["supporting_paper_ids"])
                      | split_ids(claim["contradicting_paper_ids"]))
        require(references <= set(matrix_by_id),
                f"unknown paper in gap claim {claim['claim_id']}")
    require({row["claim_id"] for row in gap_ledger}
            == {row["claim_id"] for row in gap_claims},
            "gap ledger and claim ledger differ")
    for paper in corpus:
        references = (split_ids(paper["supported_claim_ids"])
                      | split_ids(paper["contradicted_claim_ids"]))
        require(references <= claim_id_set,
                f"unknown claim in matrix record {paper['paper_id']}")
    for paper_id in expected_full_text:
        require(split_ids(matrix_by_id[paper_id]["contradicted_claim_ids"])
                & {"C-GAP-001", "C-GAP-002", "C-GAP-003"},
                f"new closest prior art lacks reciprocal gap link: {paper_id}")

    formula_ids = [row["formula_id"] for row in formulas]
    require(len(formula_ids) == len(set(formula_ids)) >= 29,
            "formula ledger must contain at least 29 unique entries")
    require(any(row["formula_id"] == "F-SYN-001"
                and row["origin_status"] == "REVIEW_MODEL_SCHEMA"
                and row["verification_status"] == "VERIFIED"
                for row in formulas),
            "Gate 6 evidence-unit schema is missing from the formula ledger")

    tex_files = [
        ROOT / "main.tex",
        *sorted((ROOT / "sections").glob("*.tex")),
        *sorted((ROOT / "appendices").glob("*.tex")),
        *sorted((ROOT / "figures").glob("*.tex")),
    ]
    tex = "\n".join(path.read_text(encoding="utf-8") for path in tex_files)
    gate6_tex = "\n".join(
        (ROOT / "sections" / name).read_text(encoding="utf-8")
        for name in ("08-comparative-analysis.tex", "09-research-gaps.tex")
    )
    bibliography = (ROOT / "bibliography" / "references.zotero.bib").read_text(encoding="utf-8")
    bib_keys = re.findall(r"@\w+\{\s*([^,\s]+)", bibliography)
    require(len(bib_keys) == len(set(bib_keys)), "duplicate BibTeX key")
    bib_key_set = set(bib_keys)
    citation_pattern = r"\\(?:[A-Za-z]*cite[A-Za-z]*)\s*(?:\[[^]]*\]\s*)*\{([^}]+)\}"
    cited_keys: set[str] = set()
    gate6_cited_keys: set[str] = set()
    for match in re.finditer(citation_pattern, tex):
        cited_keys.update(key.strip() for key in match.group(1).split(","))
    for match in re.finditer(citation_pattern, gate6_tex):
        gate6_cited_keys.update(key.strip() for key in match.group(1).split(","))
    require(cited_keys <= bib_key_set,
            f"missing BibTeX keys: {sorted(cited_keys - bib_key_set)}")
    gate6_bib_keys = {matrix_by_id[paper_id]["bibtex_key"]
                      for paper_id in expected_full_text}
    require(gate6_bib_keys <= bib_key_set,
            "Gate 6 matrix BibTeX key missing from bibliography")
    require(gate6_bib_keys <= gate6_cited_keys,
            "Gate 6 evidence source is not cited in the Gate 6 sections")

    labels = re.findall(r"\\label\{([^}]+)\}", tex)
    require(len(labels) == len(set(labels)), "duplicate LaTeX label")
    label_set = set(labels)
    for formula in formulas:
        label = formula["latex_label"].strip()
        require(not label or label in label_set,
                f"formula label absent from LaTeX: {label}")
    for path in tex_files:
        content = path.read_text(encoding="utf-8")
        require(content.count("{") == content.count("}"),
                f"unbalanced braces in {path}")
    for placeholder in ("Заполнить после screening", "подлежащее проверке"):
        require(placeholder not in gate6_tex, f"Gate 6 placeholder remains: {placeholder}")
    for boundary in ("В пределах проверенного корпуса", "не являются свободной нишей",
                     "впервые в мире", "Sider Scholar",
                     "не является оценкой естественной интенсивности переходов"):
        require(boundary in gate6_tex, f"Gate 6 boundary missing from LaTeX: {boundary}")

    gap_text_bundle = "\n".join(
        [gate6_tex, (DATA / "gate6-synthesis-gaps-summary.md").read_text(encoding="utf-8")]
        + [row["bounded_gap_statement"] + " " + row["required_properties"]
           for row in gap_ledger]
        + [row["claim_text_ru"] + " " + row["claim_text_en"] for row in gap_claims]
    ).lower()
    require("native continuous batching" not in gap_text_bundle,
            "obsolete native-continuous-batching novelty wording remains")
    require("after platform recalibration" not in gap_text_bundle,
            "platform recalibration remains incorrectly embedded in the gap claim")

    print("Gate 6 validation passed")
    print(
        f"matrix={len(matrix)}; gate6_full_text={len(evidence_ids)}; "
        f"all_full_text={screening['FULL_TEXT_INCLUDED']}; gaps={len(gap_ledger)}; "
        f"claims={len(claims)}; formulas={len(formulas)}; routes={len(search_log)}"
    )
    print(
        f"citations={len(cited_keys)}; gate6_citations={len(gate6_cited_keys)}; "
        f"bib_entries={len(bib_keys)}; labels={len(labels)}"
    )


if __name__ == "__main__":
    main()
