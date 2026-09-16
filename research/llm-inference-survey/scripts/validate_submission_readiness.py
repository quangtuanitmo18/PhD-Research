#!/usr/bin/env python3
"""Validate post-Gate full-text audit integration before corpus freeze."""

from __future__ import annotations

import csv
import json
import re
from collections import Counter
from pathlib import Path

import validate_gate7


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        require(reader.fieldnames is not None, f"CSV has no header: {path}")
        rows = list(reader)
    require(all(None not in row and all(value is not None for value in row.values())
                for row in rows), f"malformed CSV: {path}")
    return list(reader.fieldnames), rows


def split_ids(value: str) -> set[str]:
    return {item.strip() for item in value.split(";") if item.strip()}


def main() -> None:
    validate_gate7.main()

    evidence_fields, evidence = read_csv(DATA / "submission-fulltext-evidence.csv")
    update_fields, update_evidence = read_csv(DATA / "update-search-audit-2026-08-31.csv")
    snowball_fields, snowball_evidence = read_csv(DATA / "snowball-audit-2026-08-31.csv")
    retrieved_fields: set[str] | None = None
    retrieved_evidence: list[dict[str, str]] = []
    for path in sorted(DATA.glob("retrieved-fulltext-evidence-*.csv")):
        fields, rows = read_csv(path)
        retrieved_fields = set(fields) if retrieved_fields is None else retrieved_fields & set(fields)
        retrieved_evidence.extend(rows)
    require(retrieved_fields is not None, "no retrieved full-text audit files found")
    _, matrix = read_csv(DATA / "literature-matrix.csv")
    _, claims = read_csv(DATA / "claim-ledger.csv")
    _, gaps = read_csv(DATA / "gap-ledger.csv")
    prisma = json.loads((DATA / "prisma-counts.json").read_text(encoding="utf-8"))
    corpus = [
        row for row in matrix
        if row["screening_status"] != "METHOD_REFERENCE_OUTSIDE_CORPUS"
    ]

    required_fields = {
        "paper_id", "official_full_text_url", "full_text_verified",
        "screening_decision", "exclusion_reason", "version_checked", "bibtex_key",
        "evidence_strength", "supported_claim_ids", "contradicted_claim_ids",
        "gap_impact", "notes",
    }
    require(required_fields <= set(evidence_fields),
            f"submission evidence schema is incomplete: {sorted(required_fields - set(evidence_fields))}")
    evidence_ids = [row["paper_id"] for row in evidence]
    require(evidence_ids and len(evidence_ids) == len(set(evidence_ids)),
            "submission audit must contain unique records")

    matrix_by_id = {row["paper_id"]: row for row in matrix}
    claim_by_id = {row["claim_id"]: row for row in claims}
    gap_by_claim = {row["claim_id"]: row for row in gaps}
    retrieved_by_id = {row["paper_id"]: row for row in retrieved_evidence}
    require(len(retrieved_by_id) == len(retrieved_evidence),
            "retrieved full-text audit must contain unique records")
    require(set(evidence_ids) <= set(matrix_by_id), "submission evidence references unknown papers")

    bibliography = (ROOT / "bibliography" / "references.zotero.bib").read_text(encoding="utf-8")
    bib_keys = set(re.findall(r"@\w+\{\s*([^,\s]+)", bibliography))
    tex = "\n".join(
        path.read_text(encoding="utf-8")
        for path in [ROOT / "main.tex", *sorted((ROOT / "sections").glob("*.tex"))]
    )
    cited_keys: set[str] = set()
    pattern = r"\\(?:[A-Za-z]*cite[A-Za-z]*)\s*(?:\[[^]]*\]\s*)*\{([^}]+)\}"
    for match in re.finditer(pattern, tex):
        cited_keys.update(key.strip() for key in match.group(1).split(","))

    allowed_gap_impacts = {"NO_CHANGE", "NARROWS", "SUPPORTS", "CONTRADICTS", "NOT_USED"}
    for item in evidence:
        paper_id = item["paper_id"]
        paper = matrix_by_id[paper_id]
        require(item["official_full_text_url"].startswith("https://"),
                f"missing official HTTPS full-text route: {paper_id}")
        decision = item["screening_decision"]
        require(decision in {"FULL_TEXT_INCLUDED", "FULL_TEXT_EXCLUDED"},
                f"unsupported screening decision: {paper_id}")
        require(item["version_checked"].strip(), f"missing version audit: {paper_id}")
        require(item["gap_impact"] in allowed_gap_impacts,
                f"invalid gap impact: {paper_id}")

        if paper_id in retrieved_by_id:
            require(item["screening_decision"] == "FULL_TEXT_EXCLUDED"
                    and item["full_text_verified"] == "NO"
                    and item["exclusion_reason"] == "FULL_TEXT_UNAVAILABLE",
                    f"superseded submission row is not a historical unavailability: {paper_id}")
            continue

        require(paper["screening_status"] == decision
                and paper["full_text_verified"] == item["full_text_verified"],
                f"matrix did not receive submission evidence: {paper_id}")
        require(paper["evidence_strength"] == item["evidence_strength"],
                f"matrix evidence fields differ from audit row: {paper_id}")
        require(paper["notes"].count("FULLTEXT_SUBMISSION=") == 1,
                f"submission audit note is missing or duplicated: {paper_id}")

        if decision == "FULL_TEXT_INCLUDED":
            require(item["full_text_verified"] == "YES",
                    f"included record is not full-text verified: {paper_id}")
            require(not item["exclusion_reason"].strip(),
                    f"included record has an exclusion reason: {paper_id}")
            require(item["evidence_strength"] in {"A", "B", "C"},
                    f"invalid evidence strength: {paper_id}")
            require(paper["bibtex_key"] == item["bibtex_key"]
                    and item["bibtex_key"] in bib_keys,
                    f"missing or inconsistent BibTeX entry: {paper_id}")
            require(item["bibtex_key"] in cited_keys,
                    f"included audited source is not cited: {paper_id}")
        else:
            require(item["exclusion_reason"].strip(),
                    f"excluded record lacks an exclusion reason: {paper_id}")
            require(item["evidence_strength"] == "U",
                    f"excluded record must have ungraded evidence: {paper_id}")
            if item["exclusion_reason"] == "FULL_TEXT_UNAVAILABLE":
                require(item["full_text_verified"] == "NO",
                        f"unavailable report is represented as retrieved: {paper_id}")
            else:
                require(item["full_text_verified"] == "YES",
                        f"eligibility exclusion lacks full-text verification: {paper_id}")

        expected_supported = split_ids(item["supported_claim_ids"])
        expected_contradicted = split_ids(item["contradicted_claim_ids"])
        require(expected_supported <= split_ids(paper["supported_claim_ids"]),
                f"supported claim links were not applied: {paper_id}")
        require(expected_contradicted <= split_ids(paper["contradicted_claim_ids"]),
                f"contradictory claim links were not applied: {paper_id}")
        require((expected_supported | expected_contradicted) <= set(claim_by_id),
                f"audit row references an unknown claim: {paper_id}")
        for claim_id in expected_supported:
            require(paper_id in split_ids(claim_by_id[claim_id]["supporting_paper_ids"]),
                    f"claim ledger lacks reciprocal supporting link: {paper_id} -> {claim_id}")
        if item["gap_impact"] in {"NARROWS", "CONTRADICTS"}:
            gap_support = {claim_id for claim_id in expected_supported
                           if claim_id.startswith("C-GAP-")}
            require(expected_contradicted or gap_support,
                    f"gap-impact record lacks a bounded-gap link: {paper_id}")
        for claim_id in expected_contradicted:
            require(paper_id in split_ids(claim_by_id[claim_id]["contradicting_paper_ids"]),
                    f"claim ledger lacks reciprocal prior-art link: {paper_id} -> {claim_id}")
            if claim_id.startswith("C-GAP-"):
                require(claim_id in gap_by_claim
                        and paper_id in split_ids(gap_by_claim[claim_id]["closest_prior_art_ids"]),
                        f"gap ledger lacks closest-prior-art link: {paper_id} -> {claim_id}")

    compact_required_fields = {
        "paper_id", "official_full_text_url", "full_text_verified",
        "screening_decision", "evidence_strength", "supported_claim_ids",
        "contradicted_claim_ids", "gap_impact", "version_checked", "notes",
    }
    for label, fields, rows, note_marker, route_marker in (
        ("update search", update_fields, update_evidence,
         "UPDATE_SEARCH_20260831", "UPDATE-"),
        ("snowball", snowball_fields, snowball_evidence,
         "SNOWBALL_UPDATE_20260831", "OPENALEX-SNOWBALL-UPDATE-20260831"),
    ):
        require(compact_required_fields <= set(fields),
                f"{label} audit schema is incomplete: "
                f"{sorted(compact_required_fields - set(fields))}")
        audit_ids = [row["paper_id"] for row in rows]
        require(audit_ids and len(audit_ids) == len(set(audit_ids)),
                f"{label} audit must contain unique records")
        require(set(audit_ids) <= set(matrix_by_id),
                f"{label} audit references unknown papers")
        for item in rows:
            paper_id = item["paper_id"]
            paper = matrix_by_id[paper_id]
            decision = item["screening_decision"]
            require(item["official_full_text_url"].startswith("https://"),
                    f"missing official HTTPS route in {label}: {paper_id}")
            require(item["version_checked"].strip(),
                    f"missing version audit in {label}: {paper_id}")
            require(item["gap_impact"] in allowed_gap_impacts,
                    f"invalid gap impact in {label}: {paper_id}")
            require(decision in {"FULL_TEXT_INCLUDED", "FULL_TEXT_EXCLUDED"},
                    f"unsupported decision in {label}: {paper_id}")
            if paper_id in retrieved_by_id:
                require(decision == "FULL_TEXT_EXCLUDED"
                        and item["full_text_verified"] == "NO"
                        and item["evidence_strength"] == "U",
                        f"superseded {label} row is not a historical unavailability: {paper_id}")
                continue
            require(paper["screening_status"] == decision
                    and paper["full_text_verified"] == item["full_text_verified"]
                    and paper["evidence_strength"] == item["evidence_strength"],
                    f"matrix did not receive {label} evidence: {paper_id}")
            require(note_marker in paper["notes"]
                    or route_marker in paper["search_query_id"],
                    f"matrix lacks {label} audit route or note marker: {paper_id}")

            expected_supported = split_ids(item["supported_claim_ids"])
            expected_contradicted = split_ids(item["contradicted_claim_ids"])
            require((expected_supported | expected_contradicted) <= set(claim_by_id),
                    f"{label} row references an unknown claim: {paper_id}")
            require(expected_supported <= split_ids(paper["supported_claim_ids"])
                    and expected_contradicted <= split_ids(paper["contradicted_claim_ids"]),
                    f"claim links were not applied from {label}: {paper_id}")
            for claim_id in expected_supported:
                require(paper_id in split_ids(claim_by_id[claim_id]["supporting_paper_ids"]),
                        f"claim ledger lacks reciprocal support from {label}: "
                        f"{paper_id} -> {claim_id}")
            for claim_id in expected_contradicted:
                require(paper_id in split_ids(claim_by_id[claim_id]["contradicting_paper_ids"]),
                        f"claim ledger lacks reciprocal prior art from {label}: "
                        f"{paper_id} -> {claim_id}")
                if claim_id.startswith("C-GAP-"):
                    require(claim_id in gap_by_claim
                            and paper_id in split_ids(
                                gap_by_claim[claim_id]["closest_prior_art_ids"]),
                            f"gap ledger lacks {label} prior art: "
                            f"{paper_id} -> {claim_id}")

            if decision == "FULL_TEXT_INCLUDED":
                require(item["full_text_verified"] == "YES"
                        and item["evidence_strength"] in {"A", "B", "C"},
                        f"invalid included evidence in {label}: {paper_id}")
                require(paper["bibtex_key"] in bib_keys
                        and paper["bibtex_key"] in cited_keys,
                        f"included {label} source is missing from bibliography or text: {paper_id}")
                if item["gap_impact"] in {"NARROWS", "CONTRADICTS"}:
                    require(expected_contradicted,
                            f"gap-narrowing {label} record lacks contradiction link: {paper_id}")
            else:
                require(item["full_text_verified"] == "NO"
                        and item["evidence_strength"] == "U"
                        and paper["exclusion_reason"] == "FULL_TEXT_UNAVAILABLE",
                        f"excluded {label} record is not a not-retrieved report: {paper_id}")
                require(not expected_supported and not expected_contradicted,
                        f"unavailable {label} report must not support claims: {paper_id}")

    retrieved_required_fields = {
        "paper_id", "zotero_item_key", "bibtex_key", "pdf_path",
        "full_text_verified", "screening_decision", "evidence_strength",
        "version_status", "supported_claim_ids", "contradicted_claim_ids",
        "gap_impact", "notes",
    }
    require(retrieved_required_fields <= retrieved_fields,
            "retrieved full-text schema is incomplete: "
            f"{sorted(retrieved_required_fields - retrieved_fields)}")
    require(set(retrieved_by_id) <= set(matrix_by_id),
            "retrieved full-text audit references unknown papers")
    for paper_id, item in retrieved_by_id.items():
        paper = matrix_by_id[paper_id]
        decision = item["screening_decision"]
        require(item["full_text_verified"] == "YES"
                and decision in {"FULL_TEXT_INCLUDED", "FULL_TEXT_EXCLUDED"}
                and item["evidence_strength"] in {"A", "B", "C"},
                f"retrieved report lacks a verified screening decision: {paper_id}")
        require((ROOT / item["pdf_path"]).is_file(),
                f"retrieved PDF is missing: {paper_id}")
        require((item.get("version_checked", "") or item.get("version_status", "")).strip(),
                f"retrieved report lacks a version check: {paper_id}")
        if decision == "FULL_TEXT_INCLUDED":
            for field in ("zotero_item_key", "bibtex_key"):
                require(paper[field] == item[field] and item[field].strip(),
                        f"retrieved report has inconsistent {field}: {paper_id}")
            require(item["bibtex_key"] in bib_keys and item["bibtex_key"] in cited_keys,
                    f"retrieved report is missing from bibliography or manuscript: {paper_id}")
        else:
            require(not split_ids(item["supported_claim_ids"])
                    and not split_ids(item["contradicted_claim_ids"]),
                    f"excluded retrieved report must not support claims: {paper_id}")
            if "exclusion_reason" in item:
                require(item["exclusion_reason"].strip()
                        and paper["exclusion_reason"] == item["exclusion_reason"],
                        f"excluded retrieved report lacks a synchronized reason: {paper_id}")
        require(paper["screening_status"] == decision
                and paper["full_text_verified"] == "YES"
                and paper["evidence_strength"] == item["evidence_strength"],
                f"matrix did not receive retrieved evidence: {paper_id}")
        require(re.search(r"FULLTEXT_RETRIEVAL_\d{8}=", paper["notes"]),
                f"matrix lacks retrieval provenance: {paper_id}")
        expected_supported = split_ids(item["supported_claim_ids"])
        expected_contradicted = split_ids(item["contradicted_claim_ids"])
        require((expected_supported | expected_contradicted) <= set(claim_by_id),
                f"retrieved row references an unknown claim: {paper_id}")
        require(expected_supported <= split_ids(paper["supported_claim_ids"])
                and expected_contradicted <= split_ids(paper["contradicted_claim_ids"]),
                f"retrieved claim links were not applied: {paper_id}")
        for claim_id in expected_supported:
            require(paper_id in split_ids(claim_by_id[claim_id]["supporting_paper_ids"]),
                    f"claim ledger lacks retrieved support: {paper_id} -> {claim_id}")
        for claim_id in expected_contradicted:
            require(paper_id in split_ids(claim_by_id[claim_id]["contradicting_paper_ids"]),
                    f"claim ledger lacks retrieved prior art: {paper_id} -> {claim_id}")
            if claim_id.startswith("C-GAP-"):
                require(claim_id in gap_by_claim
                        and paper_id in split_ids(gap_by_claim[claim_id]["closest_prior_art_ids"]),
                        f"gap ledger lacks retrieved prior art: {paper_id} -> {claim_id}")

    screening = Counter(row["screening_status"] for row in corpus)
    require(prisma["full_text_included"] == screening["FULL_TEXT_INCLUDED"],
            "current full-text count is not synchronized")
    not_retrieved = sum(
        row["screening_status"] == "FULL_TEXT_EXCLUDED"
        and row["full_text_verified"] == "NO"
        for row in corpus
    )
    require(prisma["reports_not_retrieved"] == not_retrieved,
            "current not-retrieved count is not synchronized")
    require(prisma["full_text_excluded"] + prisma["reports_not_retrieved"]
            == screening["FULL_TEXT_EXCLUDED"],
            "current resolved-exclusion count is not synchronized")
    require(prisma["full_text_assessed"]
            == screening["FULL_TEXT_INCLUDED"] + prisma["full_text_excluded"],
            "current assessed full-text count is not synchronized")
    require(prisma["title_abstract_included"] == screening["TITLE_ABSTRACT_INCLUDED"],
            "current pending full-text count is not synchronized")

    print("Submission-readiness validation passed")
    print(
        f"submission_evidence={len(evidence)}; full_text={screening['FULL_TEXT_INCLUDED']}; "
        f"update_evidence={len(update_evidence)}; snowball_evidence={len(snowball_evidence)}; "
        f"retrieved_evidence={len(retrieved_evidence)}; "
        f"full_text_excluded={screening['FULL_TEXT_EXCLUDED']}; "
        f"not_retrieved={not_retrieved}; "
        f"pending_full_text={screening['TITLE_ABSTRACT_INCLUDED']}; "
        f"narrowing_records={sum(row['gap_impact'] == 'NARROWS' for row in evidence)}"
    )


if __name__ == "__main__":
    main()
