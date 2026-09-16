#!/usr/bin/env python3
"""Build a reproducible preliminary multi-route corpus for Gate 2.

OpenAlex supplies the broad search and resolves seeds discovered through
SciSpace, Consensus, and the approved proposal. The script records every route,
reconstructs abstracts, deduplicates records, and performs conservative
rule-assisted title/abstract triage. Decisions remain provisional until the
Gate 2 human review checkpoint.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
SEARCH_DATE = "2026-08-29"
CORE_FROM = "2022-01-01"
CORE_TO = "2026-08-29"
OPENALEX_API = "https://api.openalex.org/works"


@dataclass(frozen=True)
class Query:
    query_id: str
    family: str
    layer: str
    language: str
    text: str
    limit: int


QUERIES = [
    Query("Q1-OA-EN-001", "Q1", "CORE_LLM", "en", "LLM inference service time token length", 30),
    Query("Q1-OA-EN-002", "Q1", "CORE_LLM", "en", "large language model latency prediction output length", 30),
    Query("Q1-OA-EN-003", "Q1", "CORE_LLM", "en", "LLM inference stochastic latency service distribution", 15),
    Query("Q2-OA-EN-001", "Q2", "CORE_LLM", "en", "LLM serving queueing batching scheduling", 30),
    Query("Q2-OA-EN-002", "Q2", "CORE_LLM", "en", "LLM serving continuous batching KV cache", 30),
    Query("Q3-OA-EN-001", "Q3", "CORE_LLM", "en", "LLM inference resource degradation recovery fail slow", 30),
    Query("Q3-OA-EN-002", "Q3", "CORE_LLM", "en", "LLM serving fault tolerance resilient recovery", 30),
    Query("Q4-OA-EN-001", "Q4", "CORE_LLM", "en", "LLM serving reliability availability performability", 30),
    Query("Q4-OA-EN-002", "Q4", "CORE_LLM", "en", "LLM inference state dependent service Markov", 30),
    Query("Q4-OA-EN-003", "Q4", "CORE_LLM", "en", "fault tolerant LLM serving failure recovery", 15),
    Query("Q4-OA-EN-004", "Q4", "CORE_LLM", "en", "resilient LLM inference SLO reliability", 15),
    Query("Q5-OA-EN-001", "Q5", "CORE_LLM", "en", "LLM workflow latency performance reliability", 30),
    Query("Q5-OA-EN-002", "Q5", "CORE_LLM", "en", "agentic workflow serving latency scheduling", 30),
    Query("Q5-OA-EN-003", "Q5", "CORE_LLM", "en", "LLM application end to end latency workflow orchestration", 15),
    Query("Q5-OA-EN-004", "Q5", "CORE_LLM", "en", "multi agent LLM serving workflow latency", 15),
    Query("Q1-OA-RU-001", "Q1", "CORE_LLM", "ru", "инференс больших языковых моделей производительность задержка", 15),
    Query("Q2-OA-RU-001", "Q2", "CORE_LLM", "ru", "теория массового обслуживания LLM инференс", 15),
    Query("Q3-OA-RU-001", "Q3", "CORE_LLM", "ru", "деградация ресурсов восстановление LLM", 15),
    Query("Q4-OA-RU-001", "Q4", "CORE_LLM", "ru", "надежность систем инференса больших языковых моделей", 15),
    Query("Q5-OA-RU-001", "Q5", "CORE_LLM", "ru", "многоэтапные LLM рабочие процессы задержка", 15),
    Query("Q6-OA-EN-001", "Q6", "FOUNDATIONAL", "en", "queueing random environment repairable systems performability", 30),
    Query("Q6-OA-EN-002", "Q6", "FOUNDATIONAL", "en", "stochastic workflow completion time distribution fork join retry", 30),
]


VERIFIED_SEEDS = {
    "10.48550/arxiv.2407.05347": ("Q1", "SCISPACE-Q1-PILOT"),
    "10.48550/arxiv.2505.16881": ("Q1", "SCISPACE-Q1-PILOT"),
    "10.48550/arxiv.2404.08509": ("Q1", "SCISPACE-Q1-PILOT"),
    "10.1287/stsy.2025.0106": ("Q1", "SCISPACE-Q1-PILOT"),
    "10.1145/3642970.3655835": ("Q2", "SCISPACE-Q2-PILOT"),
    "10.48550/arxiv.2412.04504": ("Q2", "SCISPACE-Q2-PILOT"),
    "10.48550/arxiv.2408.08147": ("Q2", "SCISPACE-Q2-PILOT"),
    "10.48550/arxiv.2507.17133": ("Q3", "SCISPACE-Q3-PILOT"),
    "10.48550/arxiv.2511.14116": ("Q3", "SCISPACE-Q3-PILOT"),
    "10.48550/arxiv.2601.01310": ("Q3", "SCISPACE-Q3-PILOT"),
    "10.1145/3754448": ("Q4", "SCISPACE-Q4-PILOT"),
    "10.48550/arxiv.2407.00326": ("Q5", "SCISPACE-Q5-PILOT"),
    "10.48550/arxiv.2510.15330": ("Q5", "SCISPACE-Q5-PILOT"),
    "10.48550/arxiv.2508.06948": ("Q5", "SCISPACE-Q5-PILOT"),
    "10.48550/arxiv.2511.00330": ("Q5", "SCISPACE-Q5-PILOT"),
    "10.1177/10591478241309662": ("Q6", "SCISPACE-Q6-PILOT"),
    "10.1145/3600006.3613165": ("Q2", "SCISPACE-Q2-PILOT"),
    "10.48550/arxiv.2403.02310": ("Q2", "SCISPACE-Q2-PILOT"),
    "10.48550/arxiv.2407.12391": ("Q2", "PROPOSAL-LLM-SEED"),
    "10.48550/arxiv.2601.11589": ("Q2", "PROPOSAL-LLM-SEED"),
    "10.17586/2226-1494-2024-24-2-249-255": ("Q6", "PROPOSAL-GROUP-SEED"),
    "10.17223/19988605/68/5": ("Q6", "PROPOSAL-GROUP-SEED"),
    "10.17586/0021-3454-2024-67-8-647-656": ("Q6", "PROPOSAL-GROUP-SEED"),
    "10.15622/ia.24.3.7": ("Q6", "PROPOSAL-GROUP-SEED"),
    "10.17586/2226-1494-2025-25-5-988-995": ("Q6", "PROPOSAL-GROUP-SEED"),
    "10.17586/0021-3454-2026-69-5-417-427": ("Q6", "PROPOSAL-GROUP-SEED"),
}


LOCAL_FOUNDATIONS = [
    {
        "title": "Теория массового обслуживания",
        "authors": ["М. А. Плескунов"],
        "year": 2022,
        "venue": "Издательство Уральского университета",
        "url": "/Users/quangtuan/Workspace/University/PhD/books/Теория_СМО.pdf",
    },
    {
        "title": "Информационные системы и технологии. Теория надежности",
        "authors": ["В. А. Богатырев"],
        "year": 2022,
        "venue": "Юрайт",
        "url": "/Users/quangtuan/Workspace/University/PhD/books/Теория надёжности.pdf",
    },
]


MATRIX_FIELDS = [
    "paper_id", "zotero_item_key", "bibtex_key", "title", "authors", "year", "venue",
    "doi", "url", "source_database", "search_query_id", "search_date",
    "peer_review_status", "version_status", "evidence_layer", "full_text_verified",
    "evidence_strength", "workload", "arrival_assumption", "service_time_model",
    "token_dependency", "batching_model", "queueing_model", "queue_discipline",
    "stability_condition", "dependence_assumptions", "degradation_mechanism",
    "reliability_model", "workflow_topology", "composition_method", "hardware",
    "serving_engine", "metrics", "validation_method", "dataset_code",
    "main_contribution", "limitations", "relevance_rq", "relevance_paper",
    "supported_claim_ids", "contradicted_claim_ids", "screening_status",
    "exclusion_reason", "notes",
]


def normalize_space(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def normalize_text(value: str) -> str:
    value = unicodedata.normalize("NFKD", value or "").casefold()
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    return re.sub(r"[^a-zа-я0-9]+", " ", value).strip()


def normalize_doi(value: str | None) -> str:
    if not value:
        return ""
    value = value.strip().casefold()
    value = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", value)
    value = re.sub(r"^doi:\s*", "", value)
    return value.strip()


def abstract_from_index(index: dict[str, list[int]] | None) -> str:
    if not index:
        return ""
    positioned: list[tuple[int, str]] = []
    for word, positions in index.items():
        positioned.extend((position, word) for position in positions)
    return normalize_space(" ".join(word for _, word in sorted(positioned)))


def source_name(work: dict[str, Any]) -> str:
    source = ((work.get("primary_location") or {}).get("source") or {})
    return normalize_space(source.get("display_name") or "")


def landing_url(work: dict[str, Any]) -> str:
    doi = normalize_doi(work.get("doi"))
    if doi:
        return f"https://doi.org/{doi}"
    for key in ("best_oa_location", "primary_location"):
        value = (work.get(key) or {}).get("landing_page_url")
        if value:
            return value
    return work.get("id") or ""


def authors(work: dict[str, Any]) -> list[str]:
    result = []
    for authorship in work.get("authorships") or []:
        name = ((authorship.get("author") or {}).get("display_name") or "").strip()
        if name:
            result.append(name)
    return result


def peer_review_status(work: dict[str, Any]) -> str:
    doi = normalize_doi(work.get("doi"))
    kind = (work.get("type") or "").casefold()
    venue = source_name(work).casefold()
    if "arxiv" in doi or kind == "preprint" or venue == "arxiv":
        return "PREPRINT"
    if kind in {"book", "book-chapter"}:
        return "BOOK"
    if kind in {"dissertation"}:
        return "THESIS"
    if kind in {"article", "proceedings-article", "journal-article"}:
        return "PEER_REVIEWED"
    return "UNKNOWN"


def fetch_json(url: str) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "PhD-LLM-Inference-Scoping-Review/0.1"},
    )
    max_attempts = 5
    for attempt in range(1, max_attempts + 1):
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            if exc.code != 429 and not 500 <= exc.code < 600:
                raise
            if attempt == max_attempts:
                raise
            retry_after = exc.headers.get("Retry-After") if exc.headers else None
            delay = float(retry_after) if retry_after and retry_after.isdigit() else float(min(2 ** (attempt - 1), 8))
            print(
                f"warning: OpenAlex HTTP {exc.code}; retrying request "
                f"(attempt {attempt + 1}/{max_attempts}, wait {delay:g}s)",
                file=sys.stderr,
            )
            time.sleep(delay)
        except (TimeoutError, urllib.error.URLError):
            if attempt == max_attempts:
                raise
            delay = float(min(attempt, 5))
            print(
                f"warning: transient network error; retrying request "
                f"(attempt {attempt + 1}/{max_attempts}, wait {delay:g}s)",
                file=sys.stderr,
            )
            time.sleep(delay)
    raise AssertionError("unreachable")


def fetch_query(query: Query) -> tuple[int, list[dict[str, Any]], str]:
    filters = []
    if query.layer == "CORE_LLM":
        filters.extend([
            f"from_publication_date:{CORE_FROM}",
            f"to_publication_date:{CORE_TO}",
        ])
    params = {
        "search": query.text,
        "per-page": str(query.limit),
        "select": ",".join([
            "id", "doi", "title", "display_name", "publication_year", "publication_date",
            "type", "authorships", "primary_location", "best_oa_location", "open_access",
            "cited_by_count", "abstract_inverted_index", "language",
        ]),
    }
    if filters:
        params["filter"] = ",".join(filters)
    url = OPENALEX_API + "?" + urllib.parse.urlencode(params)
    payload = fetch_json(url)
    return int((payload.get("meta") or {}).get("count") or 0), payload.get("results") or [], url


def fetch_seed(doi: str) -> dict[str, Any] | None:
    params = {
        "filter": f"doi:{doi}",
        "per-page": "1",
        "select": ",".join([
            "id", "doi", "title", "display_name", "publication_year", "publication_date",
            "type", "authorships", "primary_location", "best_oa_location", "open_access",
            "cited_by_count", "abstract_inverted_index", "language",
        ])
    }
    url = f"{OPENALEX_API}?{urllib.parse.urlencode(params)}"
    try:
        payload = fetch_json(url)
        results = payload.get("results") or []
        return results[0] if results else None
    except Exception as exc:  # Keep the main corpus reproducible even if one seed is absent.
        print(f"warning: seed lookup failed for {doi}: {exc}", file=sys.stderr)
        return None


def record_from_work(work: dict[str, Any], query: Query | None) -> dict[str, Any]:
    names = authors(work)
    oa = work.get("open_access") or {}
    return {
        "openalex_id": work.get("id") or "",
        "title": normalize_space(work.get("title") or work.get("display_name") or ""),
        "authors_list": names,
        "authors": "; ".join(names),
        "year": work.get("publication_year") or "",
        "publication_date": work.get("publication_date") or "",
        "venue": source_name(work),
        "doi": normalize_doi(work.get("doi")),
        "url": landing_url(work),
        "publication_type": work.get("type") or "",
        "peer_review_status": peer_review_status(work),
        "cited_by_count": int(work.get("cited_by_count") or 0),
        "open_access_status": oa.get("oa_status") or "",
        "language": work.get("language") or "",
        "abstract": abstract_from_index(work.get("abstract_inverted_index")),
        "query_ids": {query.query_id} if query else {"SCISPACE-SEED"},
        "query_families": {query.family} if query else set(),
        "layers": {query.layer} if query else {"CORE_LLM"},
        "alternate_ids": set(),
        "alternate_dois": set(),
    }


def record_from_local_book(book: dict[str, Any]) -> dict[str, Any]:
    names = book["authors"]
    return {
        "openalex_id": "",
        "title": book["title"],
        "authors_list": names,
        "authors": "; ".join(names),
        "year": book["year"],
        "publication_date": "",
        "venue": book["venue"],
        "doi": "",
        "url": book["url"],
        "publication_type": "book",
        "peer_review_status": "BOOK",
        "cited_by_count": 0,
        "open_access_status": "local",
        "language": "ru",
        "abstract": "",
        "query_ids": {"LOCAL-Q6-BOOKS"},
        "query_families": {"Q6"},
        "layers": {"FOUNDATIONAL"},
        "alternate_ids": set(),
        "alternate_dois": set(),
    }


def load_external_seed_records(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    if not path.exists():
        return records
    with path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            names = [name.strip() for name in row["authors"].split(";") if name.strip()]
            records.append({
                "openalex_id": "",
                "title": normalize_space(row["title"]),
                "authors_list": names,
                "authors": "; ".join(names),
                "year": int(row["year"]),
                "publication_date": "",
                "venue": row["venue"],
                "doi": normalize_doi(row["doi"]),
                "url": row["url"],
                "publication_type": row["publication_type"],
                "peer_review_status": row["peer_review_status"],
                "cited_by_count": 0,
                "open_access_status": "green",
                "language": row["language"],
                "abstract": normalize_space(row["abstract"]),
                "query_ids": {row["query_id"]},
                "query_families": {row["query_family"]},
                "layers": {row["evidence_layer"]},
                "alternate_ids": set(),
                "alternate_dois": set(),
                "verification_notes": row["verification_notes"],
            })
    return records


def preference(record: dict[str, Any]) -> tuple[int, int, int, int]:
    return (
        2 if record["peer_review_status"] == "PEER_REVIEWED" else 0,
        1 if record["doi"] else 0,
        len(record["abstract"]),
        record["cited_by_count"],
    )


def merge_record(target: dict[str, Any], other: dict[str, Any]) -> dict[str, Any]:
    if preference(other) > preference(target):
        target, other = other, target
    target["query_ids"].update(other["query_ids"])
    target["query_families"].update(other["query_families"])
    target["layers"].update(other["layers"])
    if other["openalex_id"] and other["openalex_id"] != target["openalex_id"]:
        target["alternate_ids"].add(other["openalex_id"])
    if other["doi"] and other["doi"] != target["doi"]:
        target["alternate_dois"].add(other["doi"])
    target["alternate_ids"].update(other["alternate_ids"])
    target["alternate_dois"].update(other["alternate_dois"])
    return target


def deduplicate(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_doi_or_fallback: dict[str, dict[str, Any]] = {}
    for record in records:
        first_author = normalize_text(record["authors_list"][0]) if record["authors_list"] else ""
        key = f"doi:{record['doi']}" if record["doi"] else (
            f"fallback:{normalize_text(record['title'])}|{record['year']}|{first_author}"
        )
        if key in by_doi_or_fallback:
            by_doi_or_fallback[key] = merge_record(by_doi_or_fallback[key], record)
        else:
            by_doi_or_fallback[key] = record

    # Merge exact-title preprint/published pairs even when the DOI and year differ.
    by_title: dict[str, dict[str, Any]] = {}
    for record in by_doi_or_fallback.values():
        first_author = normalize_text(record["authors_list"][0]) if record["authors_list"] else ""
        key = f"{normalize_text(record['title'])}|{first_author}"
        if key in by_title:
            by_title[key] = merge_record(by_title[key], record)
        else:
            by_title[key] = record
    return list(by_title.values())


def contains_any(text: str, terms: tuple[str, ...]) -> bool:
    return any(term in text for term in terms)


def triage(record: dict[str, Any]) -> tuple[str, str]:
    title = normalize_text(record["title"])
    text = f"{title} {normalize_text(record['abstract'])}"
    layer = "CORE_LLM" if "CORE_LLM" in record["layers"] else "FOUNDATIONAL"

    llm_terms = ("llm", "large language model", "language model serving", "generative model")
    system_terms = (
        "inference", "serving", "latency", "throughput", "service time", "queue", "schedul",
        "batch", "kv cache", "resource", "gpu", "performance", "system", "workload",
        "fault", "failure", "recovery", "degrad", "resilien", "workflow", "pipeline",
        "completion time", "deadline", "availability", "performability",
    )
    output_only = (
        "hallucination", "factuality", "toxicity", "bias", "prompt injection", "jailbreak",
        "clinical knowledge", "medical question", "llm as a judge", "generated text detection",
    )
    training_only = ("training", "fine tuning", "fine-tuning", "pretraining", "data augmentation")

    if layer == "CORE_LLM":
        if not contains_any(text, llm_terms):
            return "TITLE_ABSTRACT_EXCLUDED", "OUT_OF_SCOPE_NOT_LLM"
        if contains_any(title, output_only) and not contains_any(title, system_terms):
            return "TITLE_ABSTRACT_EXCLUDED", "OUTPUT_RELIABILITY_NOT_SYSTEM"
        if contains_any(title, training_only) and not contains_any(title, ("inference", "serving", "latency")):
            return "TITLE_ABSTRACT_EXCLUDED", "TRAINING_ONLY"
        title_signal = sum(1 for term in system_terms if term in title)
        text_signal = sum(1 for term in system_terms if term in text)
        if title_signal >= 2 or (title_signal >= 1 and text_signal >= 4):
            return "TITLE_ABSTRACT_INCLUDED", ""
        if title_signal == 0 and text_signal <= 2:
            return "TITLE_ABSTRACT_EXCLUDED", "NO_SYSTEM_MODEL_OR_MEASUREMENT"
        return "PENDING_REVIEW", "AMBIGUOUS_SCOPE"

    foundation_terms = (
        "queue", "stochastic", "random environment", "markov", "semi markov", "repairable",
        "reliability", "availability", "performability", "workflow", "fork join", "retry",
        "completion time distribution", "response time distribution",
    )
    title_signal = sum(1 for term in foundation_terms if term in title)
    text_signal = sum(1 for term in foundation_terms if term in text)
    if title_signal >= 2 or (title_signal >= 1 and text_signal >= 4):
        return "TITLE_ABSTRACT_INCLUDED", ""
    if title_signal == 0 and text_signal <= 2:
        return "TITLE_ABSTRACT_EXCLUDED", "FOUNDATION_NOT_TRANSFERABLE"
    return "PENDING_REVIEW", "AMBIGUOUS_FOUNDATIONAL_RELEVANCE"


def rq_and_papers(record: dict[str, Any]) -> tuple[str, str]:
    families = record["query_families"]
    rq = set()
    papers = set()
    mapping = {
        "Q1": ({"RQ1"}, {"PAPER1"}),
        "Q2": ({"RQ2"}, {"PAPER1"}),
        "Q3": ({"RQ3"}, {"PAPER2"}),
        "Q4": ({"RQ3"}, {"PAPER2"}),
        "Q5": ({"RQ4"}, {"PAPER3"}),
        "Q6": ({"RQ2", "RQ3", "RQ4"}, {"PAPER1", "PAPER2", "PAPER3"}),
    }
    for family in families:
        mapped = mapping.get(family)
        if mapped:
            rq.update(mapped[0])
            papers.update(mapped[1])
    return ";".join(sorted(rq)), ";".join(sorted(papers))


def write_csv(path: Path, fields: list[str], rows: list[dict[str, Any]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def load_screening_overrides(path: Path) -> dict[tuple[str, str], dict[str, str]]:
    if not path.exists():
        return {}
    overrides: dict[tuple[str, str], dict[str, str]] = {}
    with path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            kind = row["identifier_type"].strip().upper()
            value = row["identifier"].strip()
            normalized = normalize_doi(value) if kind == "DOI" else normalize_text(value)
            key = (kind, normalized)
            if key in overrides:
                raise ValueError(f"duplicate screening override: {key}")
            overrides[key] = row
    return overrides


def build_prisma_summary(
    raw_records: list[dict[str, Any]],
    unique_records: list[dict[str, Any]],
    counts: dict[str, int],
    search_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "search_date": SEARCH_DATE,
        "database": "Multiple documented sources",
        "sources": ["OpenAlex", "SciSpace", "Consensus", "Approved PhD proposal", "Local PhD library"],
        "logged_search_routes": len(search_rows),
        "openalex_query_runs": len(QUERIES),
        "records_exported_raw": len(raw_records),
        "records_after_deduplication": len(unique_records),
        "duplicates_removed": len(raw_records) - len(unique_records),
        "title_abstract_included": counts["TITLE_ABSTRACT_INCLUDED"],
        "title_abstract_excluded": counts["TITLE_ABSTRACT_EXCLUDED"],
        "pending_review": counts["PENDING_REVIEW"],
        "full_text_assessed": 0,
        "full_text_included": 0,
        "full_text_excluded": 0,
        "note": "Preliminary Gate 2 counts; title/abstract decisions require checkpoint review.",
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--execute", action="store_true", help="Fetch and write Gate 2 artifacts")
    args = parser.parse_args()
    if not args.execute:
        parser.error("Use --execute to confirm network retrieval and artifact generation")

    DATA.mkdir(parents=True, exist_ok=True)
    raw_records: list[dict[str, Any]] = []
    search_rows: list[dict[str, Any]] = []

    for query in QUERIES:
        found, works, url = fetch_query(query)
        raw_records.extend(record_from_work(work, query) for work in works)
        search_rows.append({
            "query_id": query.query_id,
            "query_family": query.family,
            "corpus_layer": query.layer,
            "language": query.language,
            "database": "OpenAlex",
            "search_string": query.text,
            "date_searched": SEARCH_DATE,
            "cutoff_date": CORE_TO if query.layer == "CORE_LLM" else SEARCH_DATE,
            "filters": f"publication_date:{CORE_FROM}..{CORE_TO}" if query.layer == "CORE_LLM" else "none",
            "search_status": "RUN",
            "records_found": found,
            "records_exported": len(works),
            "records_after_deduplication": "",
            "notes": f"OpenAlex relevance-ranked first page; reproducible URL: {url}",
        })

    seed_counts: dict[str, int] = defaultdict(int)
    for doi, (family, source_id) in sorted(VERIFIED_SEEDS.items()):
        work = fetch_seed(doi)
        if work:
            record = record_from_work(work, None)
            record["query_ids"] = {source_id}
            record["query_families"] = {family}
            record["layers"] = {"FOUNDATIONAL" if family == "Q6" else "CORE_LLM"}
            raw_records.append(record)
            seed_counts[source_id] += 1

    for record in load_external_seed_records(DATA / "verified-external-seeds.csv"):
        raw_records.append(record)
        for source_id in record["query_ids"]:
            seed_counts[source_id] += 1

    raw_records.extend(record_from_local_book(book) for book in LOCAL_FOUNDATIONS)

    source_meta = {
        "SCISPACE-Q1-PILOT": ("Q1", "CORE_LLM", "en", "SciSpace semantic Q1 pilot", 10),
        "SCISPACE-Q2-PILOT": ("Q2", "CORE_LLM", "en", "SciSpace semantic Q2 pilot", 10),
        "SCISPACE-Q3-PILOT": ("Q3", "CORE_LLM", "en", "SciSpace semantic Q3 pilot", 10),
        "SCISPACE-Q4-PILOT": ("Q4", "CORE_LLM", "en", "SciSpace semantic Q4 pilot", 10),
        "SCISPACE-Q5-PILOT": ("Q5", "CORE_LLM", "en", "SciSpace semantic Q5 pilot", 10),
        "SCISPACE-Q6-PILOT": ("Q6", "FOUNDATIONAL", "en", "SciSpace semantic Q6 pilot", 10),
        "PROPOSAL-LLM-SEED": ("Q2", "CORE_LLM", "en", "LLM-serving seeds from approved PhD proposal", 2),
        "PROPOSAL-GROUP-SEED": ("Q6", "FOUNDATIONAL", "en", "Supervisor-group seeds from approved PhD proposal", 6),
        "CONSENSUS-Q1-CHECK": ("Q1", "CORE_LLM", "en", "Consensus narrow check: token-dependent service time and queueing", 10),
        "CONSENSUS-Q3-CHECK": ("Q3", "CORE_LLM", "en", "Consensus narrow check: fail-slow and recovery", 10),
        "CONSENSUS-Q5-CHECK": ("Q5", "CORE_LLM", "en", "Consensus narrow check: multi-stage workflow latency and retry", 10),
    }
    for source_id, (family, layer, language, description, found) in source_meta.items():
        exported = seed_counts.get(source_id, 0)
        search_rows.append({
            "query_id": source_id,
            "query_family": family,
            "corpus_layer": layer,
            "language": language,
            "database": (
                "SciSpace" if source_id.startswith("SCISPACE")
                else "Consensus" if source_id.startswith("CONSENSUS")
                else "Approved PhD proposal"
            ),
            "search_string": description,
            "date_searched": SEARCH_DATE,
            "cutoff_date": CORE_TO if layer == "CORE_LLM" else SEARCH_DATE,
            "filters": "semantic top-10" if source_id.startswith("SCISPACE") else "seed list",
            "search_status": "RUN",
            "records_found": found,
            "records_exported": exported,
            "records_after_deduplication": "",
            "notes": (
                "Coverage check outside the broad-search count; selected candidates were resolved through OpenAlex."
                if source_id.startswith("CONSENSUS")
                else "Seed route; every imported DOI was resolved again through OpenAlex."
            ),
        })
    search_rows.append({
        "query_id": "LOCAL-Q6-BOOKS",
        "query_family": "Q6",
        "corpus_layer": "FOUNDATIONAL",
        "language": "ru",
        "database": "Local PhD library",
        "search_string": "Two foundational textbooks provided by the supervisor",
        "date_searched": SEARCH_DATE,
        "cutoff_date": SEARCH_DATE,
        "filters": "local PDF",
        "search_status": "RUN",
        "records_found": len(LOCAL_FOUNDATIONS),
        "records_exported": len(LOCAL_FOUNDATIONS),
        "records_after_deduplication": "",
        "notes": "Local full-text files; chapter-level verification remains pending.",
    })

    unique = deduplicate(raw_records)
    unique.sort(key=lambda r: (normalize_text(r["title"]), str(r["year"]), r["openalex_id"]))
    for index, record in enumerate(unique, start=1):
        record["paper_id"] = f"P{index:04d}"

    for row in search_rows:
        row["records_after_deduplication"] = sum(
            1 for record in unique if row["query_id"] in record["query_ids"]
        )

    overrides = load_screening_overrides(DATA / "screening-overrides.csv")
    applied_overrides: set[tuple[str, str]] = set()

    raw_fields = [
        "paper_id", "openalex_id", "title", "authors", "year", "publication_date", "venue",
        "doi", "url", "publication_type", "peer_review_status", "cited_by_count",
        "open_access_status", "language", "source_query_ids", "abstract",
    ]
    raw_rows = []
    matrix_rows = []
    counts = defaultdict(int)
    for record in unique:
        decision, exclusion_reason = triage(record)
        override = None
        override_key = None
        if record["doi"]:
            override_key = ("DOI", normalize_doi(record["doi"]))
            override = overrides.get(override_key)
        if override is None:
            override_key = ("TITLE", normalize_text(record["title"]))
            override = overrides.get(override_key)
        if override is not None:
            decision = override["decision"].strip()
            exclusion_reason = override["exclusion_reason"].strip()
            applied_overrides.add(override_key)
        counts[decision] += 1
        layer = "CORE_LLM" if "CORE_LLM" in record["layers"] else "FOUNDATIONAL"
        if override is not None and override["evidence_layer"].strip():
            layer = override["evidence_layer"].strip()
        rq, papers = rq_and_papers(record)
        alternates = []
        if record["alternate_ids"]:
            alternates.append("alternate_openalex=" + ";".join(sorted(record["alternate_ids"])))
        if record["alternate_dois"]:
            alternates.append("alternate_doi=" + ";".join(sorted(record["alternate_dois"])))
        notes = "PROVISIONAL_AI_ASSISTED_TITLE_ABSTRACT_SCREENING"
        if record.get("verification_notes"):
            notes += "; " + record["verification_notes"]
        if override is not None:
            notes += "; MANUAL_OVERRIDE=" + override["reviewer_notes"].strip()
        if alternates:
            notes += "; " + "; ".join(alternates)
        raw_rows.append({
            **record,
            "source_query_ids": ";".join(sorted(record["query_ids"])),
        })
        matrix_rows.append({
            "paper_id": record["paper_id"],
            "title": record["title"],
            "authors": record["authors"],
            "year": record["year"],
            "venue": record["venue"],
            "doi": record["doi"],
            "url": record["url"],
            "source_database": (
                "Local PhD library" if "LOCAL-Q6-BOOKS" in record["query_ids"]
                else "OpenAlex;Consensus" if any(q.startswith("CONSENSUS-") for q in record["query_ids"])
                else "OpenAlex;SciSpace" if any(q.startswith("SCISPACE-") for q in record["query_ids"])
                else "OpenAlex;Approved PhD proposal" if any(q.startswith("PROPOSAL-") for q in record["query_ids"])
                else "OpenAlex"
            ),
            "search_query_id": ";".join(sorted(record["query_ids"])),
            "search_date": SEARCH_DATE,
            "peer_review_status": record["peer_review_status"],
            "version_status": (
                "PREPRINT_ONLY" if record["peer_review_status"] == "PREPRINT"
                else "PRIMARY_PUBLISHED" if record["peer_review_status"] == "PEER_REVIEWED"
                else "UNKNOWN"
            ),
            "evidence_layer": layer,
            "full_text_verified": "NO",
            "evidence_strength": "U",
            "relevance_rq": rq,
            "relevance_paper": papers,
            "screening_status": decision,
            "exclusion_reason": exclusion_reason,
            "notes": notes,
        })

    unapplied = sorted(set(overrides) - applied_overrides)
    if unapplied:
        raise ValueError(f"screening overrides did not match corpus records: {unapplied}")

    write_csv(DATA / "openalex-records.csv", raw_fields, raw_rows)
    write_csv(DATA / "literature-matrix.csv", MATRIX_FIELDS, matrix_rows)
    write_csv(DATA / "search-log.csv", list(search_rows[0].keys()), search_rows)

    summary = build_prisma_summary(raw_records, unique, counts, search_rows)
    (DATA / "prisma-counts.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
