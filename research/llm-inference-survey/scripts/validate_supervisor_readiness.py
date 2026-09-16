#!/usr/bin/env python3
"""Strict final checks for the supervisor-delivery package."""

from __future__ import annotations

import csv
import json
import re
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import recompute_prisma_counts
import validate_submission_readiness


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"

FAMILY_RQ = {
    "SF1": {"RQ1"},
    "SF2": {"RQ2"},
    "SF3": {"RQ3"},
    "SF4": {"RQ3"},
    "SF5": {"RQ4"},
    "SF6": {"RQ1", "RQ2", "RQ3", "RQ4"},
}
RETRIEVAL_MODES = {"FULL_EXPORT", "PLATFORM_CAP", "TOP_N_PILOT", "SEED", "SNOWBALL"}
SOURCE_TYPES = {"DATABASE", "OTHER_METHOD", "NOT_COUNTED"}
MANDATORY_DATABASES = {"IEEE Xplore", "ACM Digital Library", "arXiv"}


def split_values(value: str) -> set[str]:
    return {item.strip() for item in value.split(";") if item.strip()}


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError(f"CSV has no header: {path}")
        return list(reader)


def abstract_word_count(text: str) -> int:
    text = re.sub(r"\\[A-Za-z]+\*?(?:\[[^]]*\])?", " ", text)
    text = text.replace("{", " ").replace("}", " ")
    text = text.replace("--", " ")
    return len(re.findall(r"[\w]+", text, flags=re.UNICODE))


def route_taxonomy_issues(
    rows: list[dict[str, str]], *, require_mandatory: bool = True
) -> list[str]:
    issues: list[str] = []
    for row in rows:
        route_id = row.get("query_id", "<missing>")
        families = split_values(row.get("query_family", ""))
        if not families or not families <= set(FAMILY_RQ):
            issues.append(f"{route_id}: invalid search family")
            continue
        expected = set().union(*(FAMILY_RQ[family] for family in families))
        if split_values(row.get("mapped_rq", "")) != expected:
            issues.append(f"{route_id}: SF/RQ mapping is inconsistent")
        if row.get("retrieval_mode") not in RETRIEVAL_MODES:
            issues.append(f"{route_id}: invalid retrieval mode")
        if row.get("prisma_source_type") not in SOURCE_TYPES:
            issues.append(f"{route_id}: invalid PRISMA source type")
    if require_mandatory:
        completed = {
            row.get("database", "")
            for row in rows
            if row.get("search_status") == "RUN"
            and row.get("retrieval_mode") == "FULL_EXPORT"
        }
        for database in sorted(MANDATORY_DATABASES - completed):
            issues.append(f"missing completed FULL_EXPORT route: {database}")
    return issues


def unresolved_retrievals(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    resolved = {"VERIFIED_INCLUDED", "VERIFIED_EXCLUDED"}
    return [row for row in rows if row.get("retrieval_status") not in resolved]


def cited_keys(root: Path) -> set[str]:
    text = "\n".join(
        path.read_text(encoding="utf-8")
        for path in [root / "main.tex", *sorted((root / "sections").glob("*.tex")),
                     *sorted((root / "appendices").glob("*.tex"))]
    )
    keys: set[str] = set()
    pattern = r"\\(?:[A-Za-z]*cite[A-Za-z]*)\s*(?:\[[^]]*\]\s*)*\{([^}]+)\}"
    for match in re.finditer(pattern, text):
        keys.update(key.strip() for key in match.group(1).split(","))
    return keys


def extract_abstracts(main_tex: str) -> tuple[str, str]:
    russian = re.search(
        r"\\begin\{abstract\}(.*?)\\medskip", main_tex, flags=re.DOTALL
    )
    english = re.search(
        r"\\section\*\{Abstract\}(.*?)\\medskip", main_tex, flags=re.DOTALL
    )
    if not russian or not english:
        raise ValueError("Russian or English abstract could not be located")
    return russian.group(1), english.group(1)


def validate(root: Path = ROOT) -> list[str]:
    issues: list[str] = []
    data = root / "data"
    matrix = read_csv(data / "literature-matrix.csv")
    claims = read_csv(data / "claim-ledger.csv")
    gaps = read_csv(data / "gap-ledger.csv")
    routes = read_csv(data / "search-log.csv")
    pending_path = data / "pending-search-routes-2026-09-10.csv"
    pending_routes = read_csv(pending_path) if pending_path.is_file() else []
    issues.extend(route_taxonomy_issues([*routes, *pending_routes]))

    allowed_rq = {"RQ1", "RQ2", "RQ3", "RQ4"}
    for label, rows, field in (
        ("matrix", matrix, "relevance_rq"),
        ("claim ledger", claims, "relevance_rq"),
        ("gap ledger", gaps, "rq"),
    ):
        for row in rows:
            if row.get("screening_status") == "METHOD_REFERENCE_OUTSIDE_CORPUS":
                continue
            values = split_values(row.get(field, ""))
            if values and not values <= allowed_rq:
                issues.append(f"{label}: unsupported RQ in {row.get('paper_id') or row.get('claim_id') or row.get('gap_id')}")
    for claim in claims:
        if claim.get("claim_type") in {"GAP", "NOVELTY"} and claim.get("synthesis_objective") != "SO1":
            issues.append(f"{claim.get('claim_id')}: gap/novelty claim is not assigned to SO1")
    for gap in gaps:
        if len(split_values(gap.get("contradictory_query_ids", ""))) < 3:
            issues.append(f"{gap.get('gap_id')}: fewer than three prior-art routes")
        if not split_values(gap.get("closest_prior_art_ids", "")):
            issues.append(f"{gap.get('gap_id')}: no closest prior art")

    included = [row for row in matrix if row.get("screening_status") == "FULL_TEXT_INCLUDED"]
    for row in included:
        for field in ("zotero_item_key", "bibtex_key"):
            if not row.get(field, "").strip():
                issues.append(f"{row.get('paper_id')}: included record lacks {field}")
        if row.get("full_text_verified") != "YES":
            issues.append(f"{row.get('paper_id')}: included record is not full-text verified")

    bib_text = (root / "bibliography" / "references.zotero.bib").read_text(encoding="utf-8")
    bib_list = re.findall(r"@\w+\{\s*([^,\s]+)", bib_text)
    duplicates = sorted({key for key in bib_list if bib_list.count(key) > 1})
    if duplicates:
        issues.append(f"duplicate BibLaTeX keys: {', '.join(duplicates)}")
    citations = cited_keys(root)
    missing = sorted(citations - set(bib_list))
    if missing:
        issues.append(f"orphan citations: {', '.join(missing)}")

    prisma = json.loads((data / "prisma-counts.json").read_text(encoding="utf-8"))
    derived = recompute_prisma_counts.derive(routes, matrix, prisma["search_date"])
    for key in (
        "logged_search_routes", "completed_search_routes", "failed_search_routes",
        "records_exported_raw", "records_after_deduplication", "duplicates_removed",
        "reports_sought_for_retrieval", "reports_not_retrieved", "full_text_assessed",
        "full_text_included", "full_text_excluded",
    ):
        if prisma.get(key) != derived.get(key):
            issues.append(f"PRISMA mismatch for {key}: stored={prisma.get(key)} derived={derived.get(key)}")

    main_tex = (root / "main.tex").read_text(encoding="utf-8")
    try:
        russian, english = extract_abstracts(main_tex)
        for language, abstract in (("Russian", russian), ("English", english)):
            count = abstract_word_count(abstract)
            if not 220 <= count <= 250:
                issues.append(f"{language} abstract has {count} words; expected 220--250")
    except ValueError as error:
        issues.append(str(error))

    public_text = "\n".join(
        path.read_text(encoding="utf-8")
        for path in [root / "main.tex", *sorted((root / "sections").glob("*.tex"))]
    )
    for stale in ("синхронизация Zotero отложена", "Zotero synchronization is deferred"):
        if stale in public_text:
            issues.append(f"stale Zotero status remains: {stale}")
    for required in (
        root / "appendices" / "prisma-scr-checklist.tex",
        root / "appendices" / "prisma-s-checklist.tex",
        root / "sections" / "12-declarations.tex",
    ):
        if not required.is_file():
            issues.append(f"required reporting artifact is missing: {required.name}")

    for screening_path in sorted(data.glob("database-screening-*.csv")):
        unresolved = [
            row for row in read_csv(screening_path)
            if not row.get("duplicate_paper_id") and not row.get("final_decision")
        ]
        if unresolved:
            issues.append(f"{screening_path.name}: {len(unresolved)} non-duplicate records await reviewer decision")

    requests = read_csv(data / "fulltext-retrieval-requests.csv")
    outstanding = unresolved_retrievals(requests)
    if outstanding:
        issues.append(f"full-text retrieval manifest has {len(outstanding)} unresolved reports")

    pdf = root / "build" / "main.pdf"
    if not pdf.is_file():
        issues.append("build/main.pdf is missing")
    else:
        sources = [root / "main.tex", root / "bibliography" / "references.zotero.bib",
                   *sorted((root / "sections").glob("*.tex")),
                   *sorted((root / "appendices").glob("*.tex")),
                   *sorted((root / "figures").glob("*.tex"))]
        if pdf.stat().st_mtime < max(path.stat().st_mtime for path in sources):
            issues.append("build/main.pdf is older than a manuscript source")
    log = root / "build" / "main.log"
    if log.is_file():
        log_text = log.read_text(encoding="utf-8", errors="replace").casefold()
        for marker in ("undefined citation", "undefined references", "duplicate label"):
            if marker in log_text:
                issues.append(f"LaTeX log contains: {marker}")
    return issues


def main() -> None:
    validate_submission_readiness.main()
    issues = validate(ROOT)
    if issues:
        print("Supervisor-readiness validation failed:", file=sys.stderr)
        for issue in issues:
            print(f"- {issue}", file=sys.stderr)
        raise SystemExit(1)
    print("Supervisor-readiness validation passed")


if __name__ == "__main__":
    main()
