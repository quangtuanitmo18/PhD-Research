#!/usr/bin/env python3
"""Validate the Gate 7 finalization package."""

from __future__ import annotations

import csv
import json
from collections import Counter
from pathlib import Path

import validate_gate6


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def read_csv(name: str) -> list[dict[str, str]]:
    with (DATA / name).open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        require(reader.fieldnames is not None, f"CSV has no header: {name}")
        rows = list(reader)
    require(all(None not in row and all(value is not None for value in row.values())
                for row in rows), f"malformed CSV: {name}")
    return rows


def main() -> None:
    validate_gate6.main()

    matrix = read_csv("literature-matrix.csv")
    claims = read_csv("claim-ledger.csv")
    formulas = read_csv("formula-ledger.csv")
    search_log = read_csv("search-log.csv")
    prisma = json.loads((DATA / "prisma-counts.json").read_text(encoding="utf-8"))
    main_tex = (ROOT / "main.tex").read_text(encoding="utf-8")
    methodology = (ROOT / "sections" / "02-methodology.tex").read_text(encoding="utf-8")
    limitations = (ROOT / "sections" / "10-limitations.tex").read_text(encoding="utf-8")
    conclusion = (ROOT / "sections" / "11-conclusion.tex").read_text(encoding="utf-8")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    summary = (DATA / "gate7-finalization-summary.md").read_text(encoding="utf-8")
    corpus = [
        row for row in matrix
        if row["screening_status"] != "METHOD_REFERENCE_OUTSIDE_CORPUS"
    ]

    screening = Counter(row["screening_status"] for row in corpus)
    pending_review = screening["SCREENING_PENDING"] + screening["PENDING_REVIEW"]
    full_text = [row for row in corpus if row["screening_status"] == "FULL_TEXT_INCLUDED"]
    not_retrieved = [
        row for row in corpus
        if row["screening_status"] == "FULL_TEXT_EXCLUDED"
        and row["full_text_verified"] == "NO"
    ]
    publication = Counter(row["peer_review_status"] for row in full_text)
    strength = Counter(row["evidence_strength"] for row in full_text)

    route_status = Counter(row["search_status"] for row in search_log)
    raw_exports = sum(int(row["records_exported"]) for row in search_log)
    require(prisma["logged_search_routes"] == len(search_log),
            "route count differs between PRISMA and search log")
    require(prisma["completed_search_routes"] == route_status["RUN"],
            "completed-route count differs between PRISMA and search log")
    require(prisma["failed_search_routes"] == route_status["FAILED"],
            "failed-route count differs between PRISMA and search log")
    require(prisma["records_exported_raw"] == raw_exports,
            "raw-export count differs between PRISMA and search log")
    require(prisma["records_exported_raw"] - prisma["duplicates_removed"]
            == prisma["records_after_deduplication"] == len(corpus),
            "unique-record count is inconsistent with deduplication")
    require(screening["TITLE_ABSTRACT_EXCLUDED"]
            == prisma["title_abstract_excluded"],
            "title/abstract exclusion count differs between PRISMA and matrix")
    require(screening["TITLE_ABSTRACT_INCLUDED"]
            + screening["FULL_TEXT_INCLUDED"]
            + screening["FULL_TEXT_EXCLUDED"]
            == prisma["reports_sought_for_retrieval"],
            "retained screening pool differs from reports sought")
    require(screening["TITLE_ABSTRACT_INCLUDED"] == prisma["title_abstract_included"],
            "current retained full-text queue count mismatch")
    require(len(full_text) == prisma["full_text_included"] >= 40,
            "Gate 7 full-text count mismatch")
    require(prisma["reports_sought_for_retrieval"]
            == len(corpus) - screening["TITLE_ABSTRACT_EXCLUDED"] - pending_review,
            "retrieval-stage count differs from the screened matrix")
    require(prisma["reports_not_retrieved"] == len(not_retrieved),
            "Gate 7 not-retrieved count mismatch")
    require(prisma["full_text_assessed"]
            == screening["FULL_TEXT_INCLUDED"] + prisma["full_text_excluded"],
            "Gate 7 assessed full-text count mismatch")
    require(prisma["full_text_excluded"] + prisma["reports_not_retrieved"]
            == screening["FULL_TEXT_EXCLUDED"],
            "Gate 7 resolved-exclusion count mismatch")
    require(sum(publication.values()) == len(full_text)
            and set(publication) <= {"PREPRINT", "PEER_REVIEWED", "THESIS", "BOOK"},
            f"unexpected publication status counts: {publication}")
    require(sum(strength.values()) == len(full_text)
            and set(strength) <= {"A", "B", "C"},
            f"unexpected evidence-strength counts: {strength}")
    require(all(row["status"] == "VERIFIED" for row in claims),
            "a non-verified claim remains at Gate 7")
    require(all(row["verification_status"] == "VERIFIED" for row in formulas),
            "a non-verified formula remains at Gate 7")

    front_matter = main_tex.split(r"\tableofcontents", maxsplit=1)[0]
    numeric_front_matter = front_matter.replace(",", "")
    require(r"\cite" not in front_matter, "abstracts must not introduce citations")
    for number in (str(prisma["logged_search_routes"]),
                   str(prisma["completed_search_routes"]),
                   str(prisma["records_exported_raw"]),
                   str(prisma["records_after_deduplication"]),
                   str(prisma["full_text_included"])):
        require(numeric_front_matter.count(number) >= 2,
                f"both abstracts must report the synchronized count {number}")
    for placeholder in (
        "окончательные выводы и количественные результаты будут добавлены",
        "final claims and quantitative findings will be reported",
        "Раздел будет завершён",
    ):
        require(placeholder not in main_tex + limitations + conclusion,
                f"Gate 7 placeholder remains: {placeholder}")

    for number in (str(prisma["logged_search_routes"]),
                   str(prisma["completed_search_routes"]),
                   str(prisma["failed_search_routes"]),
                   str(prisma["records_exported_raw"]),
                   str(prisma["duplicates_removed"]),
                   str(prisma["records_after_deduplication"]),
                   str(prisma["title_abstract_excluded"]),
                   str(prisma["reports_sought_for_retrieval"]),
                   str(prisma["full_text_assessed"]),
                   str(prisma["full_text_excluded"]),
                   str(prisma["reports_not_retrieved"]),
                   str(prisma["title_abstract_included"]),
                   str(prisma["full_text_included"])):
        require(number in methodology, f"methodology omits synchronized count {number}")
    for disclosure in ("Sider Scholar", "eLIBRARY", "CyberLeninka",
                       str(prisma["title_abstract_included"]),
                       str(prisma["pending_review"]),
                       str(publication["PREPRINT"]), "препринт",
                       str(prisma["reports_not_retrieved"]),
                       "Zotero", "локальный аудиторский след"):
        require(disclosure in limitations,
                f"limitations omit required disclosure: {disclosure}")
    require(r"\cite" not in conclusion, "conclusion must not introduce citations")
    for boundary in ("CTMC", "ограниченными выводами", "Статья~1", "Статья~2",
                     "Статья~3", "не заявляются самостоятельными новшествами"):
        require(boundary in conclusion, f"conclusion boundary missing: {boundary}")

    require("Gate 6 — Synthesis/Research gaps:** đã được người dùng phê duyệt"
            in readme, "README does not record Gate 6 approval")
    require("Gate 7 — Finalization:** đã được người dùng phê duyệt ngày 2026-08-30"
            in readme, "README does not record Gate 7 approval")
    require("đã được người dùng phê duyệt ngày 2026-08-30" in summary,
            "Gate 7 review package does not record user approval")
    require("không đồng nghĩa bản thảo đã sẵn sàng nộp" in summary,
            "Gate 7 package must distinguish approval from submission readiness")

    public_tex = "\n".join(
        path.read_text(encoding="utf-8")
        for path in [ROOT / "main.tex", *sorted((ROOT / "sections").glob("*.tex")),
                     *sorted((ROOT / "appendices").glob("*.tex"))]
    )
    require("Gate~" not in public_tex and "Gate " not in public_tex,
            "internal Gate labels remain in public manuscript text")

    for path in (ROOT / "main.tex", ROOT / "sections" / "02-methodology.tex",
                 ROOT / "sections" / "10-limitations.tex",
                 ROOT / "sections" / "11-conclusion.tex"):
        content = path.read_text(encoding="utf-8")
        require(content.count("{") == content.count("}"),
                f"unbalanced braces in {path}")

    print("Gate 7 validation passed")
    print(
        f"matrix={len(matrix)}; full_text={len(full_text)}; preprints={publication['PREPRINT']}; "
        f"claims={len(claims)}; formulas={len(formulas)}; "
        f"pending_full_text={screening['TITLE_ABSTRACT_INCLUDED']}; "
        f"pending_review={pending_review}; "
        f"not_retrieved={len(not_retrieved)}"
    )


if __name__ == "__main__":
    main()
